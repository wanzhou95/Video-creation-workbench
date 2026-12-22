"""漫剧①长剧情增量编辑：版本历史/diff/纯增量新集/修改标过期/续写。

覆盖：首版与存量迁移、回滚留新版、纯追加识别+新集续排+已有集
不动、修改已制作集影响计数与②③④⑤过期、删除场次、非增量不清
勾选不清⑤登记、续写 mock 追加走预览与取消不落盘、Muse 草稿
确认闸门、付费闸门/熔断/隔离/串写 409、前端守卫。
零费用：付费文本链全 mock/sentinel，绝不真调 API。
"""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient
from app.tests._adapter_src import adapter_source
from app import manju_source as msrc

ROOT = Path(__file__).resolve().parents[2]
ADAPTER = adapter_source()
INDEX = (ROOT / "app/web/index.html").read_text(encoding="utf-8")


def _dlg(ch, j):
    return f"第{ch}章第{j}句台词，我们把事情说清楚再走，谁也别想糊弄过去，今天必须有个结果。"


def _chapter(ch, lines=30):
    body = "\n".join(f"**林小满**：{_dlg(ch, j)}"
                     for j in range(1, lines + 1))
    return f"第{ch}章 标题{ch}\n{body}"


SOURCE = "\n\n".join(_chapter(i) for i in (1, 2, 3))
TABLE = (
    "| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n|---|---|---|---|---|\n"
    "| 林小满 | 26岁 | 林家二女儿，县城服装厂质检员，隐瞒了夜校学历 | "
    "洗得发白的藏青工装外套配灰色直筒裤，黑布鞋，高马尾，左手腕红绳 | "
    "嘴硬心软、认死理；推动每场对质 |\n")
SEG_DOC = (
    "# 视频提示词\n\n"
    "## 段 1｜场 1｜服装厂车间 · 对质｜0:00–0:10｜10s｜1分镜\n\n"
    "**上传素材**：图片 1 = `01_林小满_前期.jpg`（林小满前期）、"
    "图片 2 = `s1_服装厂车间.jpg`（服装厂车间）\n\n"
    "```\n国漫3D半写实，服装厂车间白天。林小满参考图片1。\n"
    "分镜1（0-10s）：中景，林小满站在流水线前，林小满说："
    "\"这笔账今天必须说清楚。\"\n```\n")


def _adapted(ch):
    lines = "\n".join(f"**林小满**：（认真）{_dlg(ch, j)}"
                      for j in range(1, 31))
    return (f"# EP00{ch} 改编剧本\n\n## 人物表\n\n{TABLE}\n"
            f"#### 第1场｜服装厂车间 0:00–3:00\n"
            f"**场景**｜县城服装厂车间，白天\n**人物**｜林小满\n\n"
            f"【段落1｜180s｜中景】林小满站在流水线前。\n{lines}\n")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, web_common, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    users.create_user("alice", "alice-pass-1", "user")
    users.create_user("bob", "bob-pass-1", "user")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE",
                        tmp_path / "sessions.json")
    monkeypatch.setattr(settings, "projects_root", tmp_path / "projects")
    # 零费用 sentinel：续写付费链默认禁止真调，专测用例自行 mock
    def _boom(prefer=None):
        raise AssertionError("零费用测试禁止真调付费文本链")
    monkeypatch.setattr(msrc, "_llm_client_factory", _boom)
    return TestClient(main.app)


def _login(client, name):
    r = client.post("/api/login", json={"username": name,
                                        "password": f"{name}-pass-1"})
    assert r.status_code == 200, r.text


def _project(client, pid="manju_inc", select=(1, 2)):
    r = client.post("/api/projects", json={
        "id": pid, "title": "增量漫剧", "aspect": "16:9",
        "target_seconds": None, "form": "漫剧新流程", "note": ""})
    assert r.status_code == 201, r.text
    r = client.put(f"/api/projects/{pid}/manju/source",
                   json={"text": SOURCE, "filename": "原著.txt"})
    assert r.status_code == 200, r.text
    if select:
        r = client.put(f"/api/projects/{pid}/manju/selection",
                       json={"episodes": list(select)})
        assert r.status_code == 200, r.text
    return pid


def _root(pid="manju_inc"):
    from app.config import settings
    return settings.projects_root / pid


def _apply(client, pid, body):
    return client.post(f"/api/projects/{pid}/manju/source/apply",
                       json={"confirm": True, **body})


# ------------------------------------------------------------ 版本/diff
def test_first_version_history_and_rollback(client):
    _login(client, "alice")
    _project(client)
    got = client.get("/api/projects/manju_inc/manju/source").json()
    assert got["source_version"] == 1
    assert len(got["source_versions"]) == 1
    v1 = got["source_versions"][0]
    assert v1["is_current"] and v1["dialogue_lines"] == 90
    assert v1["chars"] == len(SOURCE)
    # 纯追加预览不落盘
    new_text = SOURCE + "\n\n" + _chapter(4)
    r = client.post("/api/projects/manju_inc/manju/source/preview",
                    json={"text": new_text, "expected_version": 1})
    assert r.status_code == 200, r.text
    pre = r.json()
    assert pre["diff"]["kind"] == "pure_append"
    assert pre["diff"]["pure_append"] is True
    assert pre["diff"]["scenes_added"] == 1
    assert pre["diff"]["dialogue_delta"] == 30
    assert [e["episode"] for e in pre["new_episodes"]] == [4]
    assert (_root() / "输入/原著.md").read_text(
        encoding="utf-8") == SOURCE
    # 未确认写回被闸门拦
    r = client.post("/api/projects/manju_inc/manju/source/apply",
                    json={"text": new_text})
    assert r.status_code == 400 and "confirm" in r.json()["detail"]
    # 确认写回留 v2，新集续排、已有集不动、勾选保留
    before = got["plan"]["episodes"]
    r = _apply(client, "manju_inc",
               {"text": new_text, "expected_version": 1})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source_version"] == 2
    assert body["selected_episodes"] == [1, 2]
    assert body["plan"]["episode_count"] == 4
    assert body["plan"]["episodes"][:3] == before
    new_ep = body["plan"]["episodes"][3]
    assert new_ep["origin"] == "增量v2"
    assert new_ep["added_in_version"] == 2
    assert "增量v2" in new_ep["duration_source"]
    assert [e["episode"] for e in body["new_episodes"]] == [4]
    # 查看旧版全文不改当前版；回滚生成新版本不丢历史
    r = client.get("/api/projects/manju_inc/manju/source/versions/1")
    assert r.json()["text"] == SOURCE
    assert r.json()["current_version"] == 2
    r = client.post("/api/projects/manju_inc/manju/source/preview",
                    json={"rollback_of": 1, "expected_version": 2})
    assert r.json()["diff"]["scenes_deleted"] == 1
    r = _apply(client, "manju_inc",
               {"rollback_of": 1, "expected_version": 2})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source_version"] == 3
    assert [v["version"] for v in body["source_versions"]] == [1, 2, 3]
    assert body["source_versions"][2]["source"] == "回滚到 v1"
    assert body["source_text"] == SOURCE
    assert body["selected_episodes"] == [1, 2]


def test_legacy_source_migrates_to_first_version(client):
    from app.config import settings
    root = settings.projects_root / "manju_legacy_src"
    (root / "输入").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps({
        "title": "存量漫剧", "owner": "alice",
        "manju_drama": {"flow": "manju10", "selected_episodes": [1]},
        "format": {"aspect_ratio": "16:9"}}, ensure_ascii=False),
        encoding="utf-8")
    (root / "输入/原著.md").write_text(SOURCE, encoding="utf-8")
    _login(client, "alice")
    got = client.get(
        "/api/projects/manju_legacy_src/manju/source").json()
    assert got["source_version"] == 1
    assert "存量" in got["source_versions"][0]["source"]
    assert got["source_migrated"]


def test_pure_append_new_episode_selectable_limit(client):
    _login(client, "alice")
    _project(client)
    new_text = SOURCE + "\n\n" + _chapter(4)
    r = _apply(client, "manju_inc", {"text": new_text})
    assert r.status_code == 200, r.text
    # 已勾 2 集再勾新集超限明示先取消一集
    r = client.put("/api/projects/manju_inc/manju/selection",
                   json={"episodes": [1, 2, 4]})
    assert r.status_code == 400 and "先取消一集" in r.json()["detail"]
    # 取消一集后新集可勾选进②
    r = client.put("/api/projects/manju_inc/manju/selection",
                   json={"episodes": [2, 4]})
    assert r.status_code == 200
    st = client.get("/api/projects/manju_inc/manju/adapt").json()
    assert [e["episode"] for e in st["episodes"]] == [2, 4]
    assert st["episodes"][1]["slice_error"] == ""
    assert st["episodes"][1]["estimate"]["dialogue_lines"] == 30


def test_modify_made_episode_impact_and_stale(client, monkeypatch):
    from app import media, pd_assets
    monkeypatch.setattr(media, "_DB_PATH",
                        _root().parent / "media.db")
    monkeypatch.setattr(
        pd_assets, "ensure_character_prompts",
        lambda *a, **k: {"status": "fallback", "note": "test mock"})
    _login(client, "alice")
    _project(client)
    root = _root()
    # ②保存完成 + ③段文档 + ④图 + ⑤版本登记（手工登记，不真生成）
    r = client.put("/api/projects/manju_inc/manju/adapt/1/doc",
                   json={"text": _adapted(1)})
    assert r.json()["episode_state"]["status"] == "done"
    ep_dir = root / "剧集/EP001"
    (ep_dir / "视频提示词.md").write_text(SEG_DOC, encoding="utf-8")
    home = root / "设定图"
    home.mkdir(exist_ok=True)
    (home / "01_林小满_前期.jpg").write_bytes(b"fake")
    (home / "s1_服装厂车间.jpg").write_bytes(b"fake")
    video = ep_dir / "制作成果/视频/SEG-01_v1.mp4"
    video.parent.mkdir(parents=True, exist_ok=True)
    video.write_bytes(b"fake-mp4")
    (ep_dir / "段版本.json").write_text(json.dumps({
        "1": {"versions": [{"version": 1,
                            "path": "剧集/EP001/制作成果/视频/SEG-01_v1.mp4",
                            "model": "muse", "cost": 0}],
              "selected": 1}}, ensure_ascii=False), encoding="utf-8")
    old = time.time() - 100
    for f in (ep_dir / "改编剧本.md", ep_dir / "视频提示词.md", video):
        os.utime(f, (old, old))
    # 修改第1章一句台词：预览影响计数
    changed = SOURCE.replace(_dlg(1, 1), "改过的新台词，今天这笔账必须当面算清楚，谁也别想躲。")
    r = client.post("/api/projects/manju_inc/manju/source/preview",
                    json={"text": changed})
    assert r.status_code == 200, r.text
    pre = r.json()
    assert pre["diff"]["kind"] == "modified"
    assert pre["diff"]["scenes_modified"] == 1
    assert [a["episode"] for a in pre["affected_episodes"]] == [1]
    products = pre["affected_episodes"][0]["products"]
    assert products["adapt_doc"] == 1
    assert products["segment_count"] == 1
    assert products["asset_ref_count"] == 2
    assert products["asset_ready_count"] == 2
    assert products["video_versions"] == 1
    assert products["video_selected_segments"] == 1
    # 写回：勾选不清、⑤登记不清、集号不重排
    r = _apply(client, "manju_inc", {"text": changed})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["selected_episodes"] == [1, 2]
    assert body["plan"]["episode_count"] == 3
    ep1 = body["plan"]["episodes"][0]
    assert ep1["source_changed_in_version"] == 2
    assert "重估" in ep1["duration_source"]
    reg = json.loads((ep_dir / "段版本.json").read_text(encoding="utf-8"))
    assert reg["1"]["selected"] == 1 and len(reg["1"]["versions"]) == 1
    assert video.is_file()
    # ②③④⑤过期标注；未受影响第2集不假过期
    adapt = client.get("/api/projects/manju_inc/manju/adapt").json()
    assert adapt["episodes"][0]["status"] == "stale"
    assert "原文 v2" in adapt["episodes"][0]["stale_reason"]
    assert adapt["episodes"][1]["status"] == "missing"
    segs = client.get("/api/projects/manju_inc/manju/segments").json()
    assert segs["episodes"][0]["status"] == "stale"
    assert "原文 v2" in segs["episodes"][0]["stale_reason"]
    assets = client.get(
        "/api/projects/manju_inc/manju/assets?episode=1").json()
    assert "原文 v2" in assets["source_stale_reason"]
    video_st = client.get(
        "/api/projects/manju_inc/manju/video/segments?episode=1").json()
    seg1 = video_st["segments"][0]
    assert seg1.get("source_stale") is True
    assert "保留段不清除" in seg1["source_stale_reason"]


def test_delete_scene_and_expected_conflict_isolation(client):
    _login(client, "alice")
    _project(client)
    deleted = "\n\n".join([_chapter(1), _chapter(3)])
    r = client.post("/api/projects/manju_inc/manju/source/preview",
                    json={"text": deleted})
    pre = r.json()
    assert pre["diff"]["scenes_deleted"] == 1
    assert [a["episode"] for a in pre["affected_episodes"]] == [2]
    # 串写冲突 409 明示刷新
    r = client.post("/api/projects/manju_inc/manju/source/preview",
                    json={"text": deleted, "expected_version": 99})
    assert r.status_code == 409 and "刷新" in r.json()["detail"]
    r = _apply(client, "manju_inc",
               {"text": deleted, "expected_mtime": 1})
    assert r.status_code == 409
    # 隔离：bob 读不到也改不了
    client.post("/api/logout")
    _login(client, "bob")
    assert client.get(
        "/api/projects/manju_inc/manju/source").status_code == 404
    assert client.post(
        "/api/projects/manju_inc/manju/source/preview",
        json={"text": deleted}).status_code == 404
    assert client.get(
        "/api/projects/manju_inc/manju/source/versions/1"
    ).status_code == 404


# ------------------------------------------------------------ 系统续写
class _FakeReply:
    text = ""
    usage = {"prompt": 100, "completion": 50, "cached": 0}
    finish_reason = "stop"


class _FakeClient:
    used_label = "DeepSeek-V4.1-Flash（火山方舟）"
    cost_context = None

    def __init__(self, draft):
        self.draft = draft
        self.prompts = []

    def chat(self, messages, tools):
        self.prompts.append(messages[-1]["content"])
        reply = _FakeReply()
        reply.text = self.draft
        return reply


def test_continue_paid_mock_preview_cancel_and_apply(client, monkeypatch):
    _login(client, "alice")
    _project(client)
    # 人物表注入防改名
    client.put("/api/projects/manju_inc/manju/character-table",
               json={"text": "# 人物表\n\n" + TABLE})
    draft = _chapter(4)
    fake = _FakeClient(draft)
    monkeypatch.setattr(msrc, "_llm_client_factory",
                        lambda prefer=None: fake)
    # 预览估算不调用模型
    r = client.post(
        "/api/projects/manju_inc/manju/source/continue/preview",
        json={"target_chars": 6000, "instruction": "结尾留悬念",
              "text_provider": "ark"})
    assert r.status_code == 200, r.text
    pre = r.json()
    assert pre["estimate"]["based_on_version"] == 1
    assert pre["estimate"]["fuse_warning"] is False
    assert "火山方舟" in pre["model"]
    assert fake.prompts == []
    # 未确认不调用
    r = client.post(
        "/api/projects/manju_inc/manju/source/continue/generate",
        json={"target_chars": 6000, "text_provider": "ark"})
    assert r.status_code == 400 and fake.prompts == []
    # 确认生成只回草稿+diff 预览，原文不落盘（取消即放弃）
    r = client.post(
        "/api/projects/manju_inc/manju/source/continue/generate",
        json={"target_chars": 6000, "instruction": "结尾留悬念",
              "text_provider": "ark", "confirm": True})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["draft_text"] == draft
    assert out["preview"]["diff"]["kind"] == "pure_append"
    assert [e["episode"] for e in out["preview"]["new_episodes"]] == [4]
    assert (_root() / "输入/原著.md").read_text(
        encoding="utf-8") == SOURCE
    prompt = fake.prompts[0]
    assert "结尾留悬念" in prompt and "林小满" in prompt
    assert "台词格式与原文保持一致" in prompt
    assert _dlg(3, 30) in prompt          # 衔接上一版结尾
    # 修改意见持久化可见
    got = client.get("/api/projects/manju_inc/manju/source").json()
    assert got["continue_instruction"] == "结尾留悬念"
    assert got["source_version"] == 1     # 取消/未确认追加不留版本
    # 确认追加走同一 apply，来源标注系统续写+模型
    r = _apply(client, "manju_inc", {
        "append_text": out["draft_text"], "source_kind": "系统续写",
        "model_label": out["model"], "expected_version": 1})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source_version"] == 2
    assert "系统续写" in body["source_versions"][1]["source"]
    assert "火山方舟" in body["source_versions"][1]["source"]
    assert body["plan"]["episodes"][3]["origin"] == "增量v2"
    assert body["selected_episodes"] == [1, 2]


def test_continue_paid_gate_and_fuse(client, monkeypatch):
    from app import users
    _login(client, "alice")
    _project(client)
    fake = _FakeClient(_chapter(4))
    monkeypatch.setattr(msrc, "_llm_client_factory",
                        lambda prefer=None: fake)
    users.set_paid_enabled("alice", False)
    r = client.post(
        "/api/projects/manju_inc/manju/source/continue/generate",
        json={"text_provider": "ark", "confirm": True})
    assert r.status_code == 403 and fake.prompts == []
    users.set_paid_enabled("alice", True)
    # 熔断：目标拉满 + 伪造大上下文估算走 confirm_fuse 闸门
    monkeypatch.setattr(msrc, "CONTINUE_CONTEXT_CHARS", 300_000)
    big = SOURCE + "\n" + ("叙述填充。" * 40000)
    r = _apply(client, "manju_inc", {"text": big})
    assert r.status_code == 200, r.text
    r = client.post(
        "/api/projects/manju_inc/manju/source/continue/generate",
        json={"target_chars": 30000, "text_provider": "ark",
              "confirm": True})
    assert r.status_code == 409 and "费用熔断" in r.json()["detail"]
    assert fake.prompts == []


def test_continue_muse_draft_gate(client):
    _login(client, "alice")
    _project(client)
    r = client.post(
        "/api/projects/manju_inc/manju/source/continue/generate",
        json={"text_provider": "muse", "confirm": True,
              "target_chars": 6000, "instruction": "下一段对质"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["suite"] == "muse" and out["created"] is True
    root = _root()
    tasks = list((root / "剧集/EP001/.muse-tasks").glob("*.json"))
    assert len(tasks) == 1
    manifest = json.loads(tasks[0].read_text(encoding="utf-8"))
    assert manifest["mode"] == "manju_continue"
    assert manifest["status"] == "pending"     # 绝不自确认
    assert "不要自行确认" in manifest["prompt"]
    assert "不要直接改 输入/原著.md" in manifest["prompt"]
    # 草稿未回写预览明确报错；模拟巡检回写后预览+确认追加
    r = client.post(
        "/api/projects/manju_inc/manju/source/continue/draft/preview",
        json={})
    assert r.status_code == 400 and "还没有回写" in r.json()["detail"]
    (root / "输入/续写草稿.md").write_text(_chapter(4),
                                           encoding="utf-8")
    got = client.get("/api/projects/manju_inc/manju/source").json()
    assert got["continue_draft"]["exists"] is True
    assert got["source_version"] == 1          # 回写草稿不自动追加
    r = client.post(
        "/api/projects/manju_inc/manju/source/continue/draft/preview",
        json={})
    assert r.json()["preview"]["diff"]["kind"] == "pure_append"
    r = _apply(client, "manju_inc", {"append_draft": True})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source_version"] == 2
    assert "Muse" in body["source_versions"][1]["source"]
    assert body["plan"]["episode_count"] == 4
    assert not (root / "输入/续写草稿.md").exists()
    manifest = json.loads(tasks[0].read_text(encoding="utf-8"))
    assert manifest["status"] == "done"
    # 放弃草稿路径
    client.post("/api/projects/manju_inc/manju/source/continue/generate",
                json={"text_provider": "muse", "confirm": True})
    (root / "输入/续写草稿.md").write_text(_chapter(5),
                                           encoding="utf-8")
    r = client.post(
        "/api/projects/manju_inc/manju/source/continue/draft/discard",
        json={})
    assert r.status_code == 200
    assert not (root / "输入/续写草稿.md").exists()
    got = client.get("/api/projects/manju_inc/manju/source").json()
    assert got["source_version"] == 2          # 放弃不动原文


def test_frontend_incremental_guards():
    for text in ("长剧情持续编辑窗口", "版本历史", "当前版", "回滚到此版",
                 "预览 diff 后保存原文（零费用）", "保存前预览",
                 "纯增量", "影响范围", "将标过期", "确认写回并留新版本",
                 "取消（不落盘）", "系统续写下一段剧情", "续写下一段剧情",
                 "目标字数", "Muse · ¥0（半自动队列）", "费用熔断",
                 "覆盖警告：无", "预览草稿追加（diff）", "放弃草稿",
                 "新增·", "时长", "勾新集请先取消一集",
                 "还没有原文：把首版完整剧本/小说粘贴到下方",
                 "expected_version", "source_versions",
                 "continue_draft", "affected_episodes", "new_episodes",
                 "/manju/source/preview", "/manju/source/apply",
                 "/manju/source/versions/", "/manju/source/continue/generate",
                 "/manju/source/continue/draft/preview",
                 "change_label"):
        assert text in ADAPTER, text
    assert 'src="adapter-manju.js?v=20261222-manju-rewrite1"' in INDEX

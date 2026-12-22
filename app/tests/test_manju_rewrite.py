"""漫剧剧本灵活改写（方案最后一项）：想法两级 + 四种改动。

覆盖：全局/局部想法持久化·清空明示·最高优先级注入（简报+改写
提示词）、整集重写/指定场重写/续写下一集/按建议局部修改、
范围外逐字保留与越界拦截（多场/错场/场外前言）、草稿 diff+
影响计数、确认写回留版本/取消不落盘、Muse ¥0 草稿不自确认、
手动编辑与 AI 统一版本+回滚、一致性拦截与原文差异标注、
共享人物表冲突明示、付费闸门/熔断/隔离/空状态、前端守卫。
零费用：付费文本链全 mock/sentinel，绝不真调 API。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient
from app.tests._adapter_src import adapter_source
from app import manju_adapt as ma
from app import manju_rewrite as mr
from app import manju_source as msrc

ADAPTER = adapter_source()
ROOT = Path(__file__).resolve().parents[2]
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


def _scene(ch, scene, lo, hi, clock, extra=""):
    lines = "\n".join(f"**林小满**：（认真）{_dlg(ch, j)}"
                      for j in range(lo, hi + 1))
    return (f"#### 第{scene}场｜服装厂车间{scene} {clock}\n"
            f"**场景**｜县城服装厂车间，白天\n**人物**｜林小满\n\n"
            f"【段落{scene}｜90s｜中景】林小满站在流水线前。{extra}\n"
            f"{lines}\n")


def _adapted(ch=1, table=TABLE):
    return (f"# EP00{ch} 改编剧本\n\n## 人物表\n\n{table}\n"
            + _scene(ch, 1, 1, 15, "0:00–1:30") + "\n"
            + _scene(ch, 2, 16, 30, "1:30–3:00"))


SEG_DOC = (
    "# 视频提示词\n\n"
    "## 段 1｜场 1｜服装厂车间 · 对质｜0:00–0:10｜10s｜1分镜\n\n"
    "**上传素材**：图片 1 = `01_林小满_前期.jpg`（林小满前期）、"
    "图片 2 = `s1_服装厂车间.jpg`（服装厂车间）\n\n"
    "```\n国漫3D半写实，服装厂车间白天。林小满参考图片1。\n"
    "分镜1（0-10s）：中景，林小满站在流水线前，林小满说："
    "\"这笔账今天必须说清楚。\"\n```\n")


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

    def _boom(prefer=None):
        raise AssertionError("零费用测试禁止真调付费文本链")
    monkeypatch.setattr(mr, "_llm_client_factory", _boom)
    monkeypatch.setattr(msrc, "_llm_client_factory", _boom)
    return TestClient(main.app)


def _login(client, name):
    r = client.post("/api/login", json={"username": name,
                                        "password": f"{name}-pass-1"})
    assert r.status_code == 200, r.text


def _project(client, pid="manju_rw", select=(1, 2), adapt=True):
    r = client.post("/api/projects", json={
        "id": pid, "title": "灵活改写漫剧", "aspect": "16:9",
        "target_seconds": None, "form": "漫剧新流程", "note": ""})
    assert r.status_code == 201, r.text
    r = client.put(f"/api/projects/{pid}/manju/source",
                   json={"text": SOURCE, "filename": "原著.txt"})
    assert r.status_code == 200, r.text
    if select:
        r = client.put(f"/api/projects/{pid}/manju/selection",
                       json={"episodes": list(select)})
        assert r.status_code == 200, r.text
    if adapt and select:
        r = client.put(f"/api/projects/{pid}/manju/adapt/1/doc",
                       json={"text": _adapted(1)})
        assert r.status_code == 200, r.text
    return pid


def _root(pid="manju_rw"):
    from app.config import settings
    return settings.projects_root / pid


def _doc(pid="manju_rw", ep="EP001"):
    return (_root(pid) / "剧集" / ep / "改编剧本.md").read_text(
        encoding="utf-8")


class _FakeReply:
    usage = {"prompt": 100, "completion": 50, "cached": 0}
    finish_reason = "stop"

    def __init__(self, text):
        self.text = text


class _FakeClient:
    used_label = "DeepSeek-V4.1-Flash（火山方舟）"
    cost_context = None

    def __init__(self, draft):
        self.draft = draft
        self.prompts = []

    def chat(self, messages, tools):
        self.prompts.append(messages[-1]["content"])
        return _FakeReply(self.draft)


def _mock(monkeypatch, draft, module=mr):
    fake = _FakeClient(draft)
    monkeypatch.setattr(module, "_llm_client_factory",
                        lambda prefer=None: fake)
    return fake


def _gen(client, body, pid="manju_rw", ep=1):
    return client.post(
        f"/api/projects/{pid}/manju/adapt/{ep}/rewrite/generate",
        json={"text_provider": "ark", "confirm": True, **body})


# ------------------------------------------------------------ 想法两级
def test_ideas_two_levels_persist_clear_and_inject(client, monkeypatch):
    _login(client, "alice")
    _project(client)
    got = client.get("/api/projects/manju_rw/manju/adapt").json()
    assert got["ideas"] == {"global": "", "local": {}}
    r = client.put("/api/projects/manju_rw/manju/ideas", json={
        "scope": "global", "text": "结局改为林小满离开县城创业"})
    assert r.status_code == 200 and "已保存" in r.json()["message"]
    r = client.put("/api/projects/manju_rw/manju/ideas", json={
        "scope": "episode", "episode": 1, "text": "本集结尾留悬念"})
    assert r.json()["key"] == "EP001"
    r = client.put("/api/projects/manju_rw/manju/ideas", json={
        "scope": "scene", "episode": 1, "scene": 2,
        "text": "第2场当场揭穿账本"})
    assert r.json()["key"] == "EP001:2"
    got = client.get("/api/projects/manju_rw/manju/adapt").json()
    assert got["ideas"]["global"] == "结局改为林小满离开县城创业"
    assert got["ideas"]["local"] == {"EP001": "本集结尾留悬念",
                                     "EP001:2": "第2场当场揭穿账本"}
    ep = got["episodes"][0]
    assert ep["ideas"]["local_episode"] == "本集结尾留悬念"
    assert [s["scene"] for s in ep["scenes"]] == [1, 2]
    # 注入：改写提示词两级都在且标最高优先级；②简报同源注入
    from app.project import Project
    p = Project(_root())
    prompt = mr.build_prompt(p, 1, "scene", 2)
    assert "【全局想法" in prompt and "离开县城创业" in prompt
    assert "【局部想法（EP001 本集" in prompt and "结尾留悬念" in prompt
    assert "【局部想法（EP001 第2场" in prompt and "揭穿账本" in prompt
    assert "最高优先级" in prompt
    brief = ma.build_brief(p, "EP001")
    assert "离开县城创业" in brief and "结尾留悬念" in brief
    # 清空明示且不再注入
    r = client.put("/api/projects/manju_rw/manju/ideas", json={
        "scope": "global", "text": ""})
    assert r.json()["cleared"] is True
    assert "已清空" in r.json()["message"]
    assert "不再注入" in r.json()["message"]
    got = client.get("/api/projects/manju_rw/manju/adapt").json()
    assert got["ideas"]["global"] == ""
    assert "离开县城" not in mr.build_prompt(p, 1, "scene", 2)
    # 局部缺集/缺场拒绝
    r = client.put("/api/projects/manju_rw/manju/ideas", json={
        "scope": "scene", "episode": 1, "text": "x"})
    assert r.status_code == 400 and "场号" in r.json()["detail"]


# ------------------------------------------------------------ 范围拼接
def test_splice_scope_and_out_of_bounds():
    current = _adapted(1)
    new_scene = _scene(1, 2, 16, 30, "1:30–3:00",
                       extra="她把账本拍在桌上。")
    new_text, scope = mr.splice_draft("scene", 1, 2, current, new_scene)
    assert scope["outside_unchanged"] is True
    blocks_old = mr.scene_blocks(current)
    blocks_new = mr.scene_blocks(new_text)
    assert blocks_new[0]["text"] == blocks_old[0]["text"]  # 场1逐字
    assert "账本拍在桌上" in blocks_new[1]["text"]
    assert new_text[:blocks_old[1]["start"]] == \
        current[:blocks_old[1]["start"]]
    # 越界：多场 / 错场 / 场外前言 / 无此场
    with pytest.raises(ValueError, match="越界拦截"):
        mr.splice_draft("scene", 1, 2, current,
                        _scene(1, 1, 1, 15, "0:00–1:30") + new_scene)
    with pytest.raises(ValueError, match="越界拦截"):
        mr.splice_draft("scene", 1, 2, current,
                        _scene(1, 1, 1, 15, "0:00–1:30"))
    with pytest.raises(ValueError, match="越界拦截"):
        mr.splice_draft("local", 1, 2, current, "好的，改好了：\n" + new_scene)
    with pytest.raises(ValueError, match="没有第9场"):
        mr.splice_draft("scene", 1, 9, current, new_scene)


def test_scene_rewrite_paid_draft_preview_apply_version(client, monkeypatch):
    _login(client, "alice")
    _project(client)
    # ③④⑤已有产物影响计数：段文档 + 选定段登记
    ep_dir = _root() / "剧集/EP001"
    (ep_dir / "视频提示词.md").write_text(SEG_DOC, encoding="utf-8")
    (ep_dir / "段版本.json").write_text(json.dumps(
        {"1": {"versions": [{"file": "a.mp4"}], "selected": "a.mp4"}}),
        encoding="utf-8")
    before = _doc()
    draft = _scene(1, 2, 16, 29, "1:30–3:00",
                   extra="她把账本拍在桌上。") + \
        "**林小满**：（决绝）这账，今天必须算清。\n"
    fake = _mock(monkeypatch, draft)
    # 估算不调用模型、明示范围/输入
    r = client.post("/api/projects/manju_rw/manju/adapt/1/rewrite/estimate",
                    json={"mode": "scene", "scene": 2,
                          "text_provider": "ark"})
    assert r.status_code == 200, r.text
    pre = r.json()
    assert "第2场" in pre["scope"] and "逐字保留" in pre["scope"]
    assert "火山方舟" in pre["model"] and fake.prompts == []
    # 未确认不调用
    r = client.post("/api/projects/manju_rw/manju/adapt/1/rewrite/generate",
                    json={"mode": "scene", "scene": 2,
                          "text_provider": "ark"})
    assert r.status_code == 400 and fake.prompts == []
    # 生成只回草稿+diff+影响，②不落盘
    r = _gen(client, {"mode": "scene", "scene": 2})
    assert r.status_code == 200, r.text
    out = r.json()
    assert _doc() == before
    pv = out["preview"]
    assert pv["diff"]["scenes_modified"] == 1
    assert pv["dialogue_removed"] >= 1 and pv["dialogue_added"] >= 1
    assert pv["impact"]["segment_count"] == 1
    assert pv["impact"]["video_selected_segments"] == 1
    assert "标过期" in pv["impact"]["note"]
    assert pv["scope"]["outside_unchanged"] is True
    # 台词与原文差异标注口径（警告不拦截）
    assert pv["validation"]["blockers"] == []
    assert any("与原文差异口径" in w for w in pv["validation"]["warnings"])
    # 未确认写回被闸门拦
    r = client.post(
        "/api/projects/manju_rw/manju/adapt/1/rewrite/draft/apply",
        json={"mode": "scene"})
    assert r.status_code == 400 and _doc() == before
    # 确认写回留版本，场1逐字保留、草稿清除
    r = client.post(
        "/api/projects/manju_rw/manju/adapt/1/rewrite/draft/apply",
        json={"mode": "scene", "confirm": True})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["version"]["version"] == 2
    assert "灵活改写·指定场重写" in body["version"]["source"]
    after = _doc()
    assert mr.scene_blocks(after)[0]["text"] == \
        mr.scene_blocks(before)[0]["text"]
    assert "账本拍在桌上" in after
    got = client.get("/api/projects/manju_rw/manju/adapt").json()
    ep = got["episodes"][0]
    assert ep["rewrite_draft"]["exists"] is False
    assert ep["adapt_versions"]["current_version"] == 2
    assert [v["source"] for v in ep["adapt_versions"]["versions"]][0] \
        == "手动编辑"


def test_out_of_bounds_paid_blocked_and_discard(client, monkeypatch):
    _login(client, "alice")
    _project(client)
    before = _doc()
    _mock(monkeypatch, "改好了：\n" + _scene(1, 2, 16, 30, "1:30–3:00"))
    r = _gen(client, {"mode": "local", "scene": 2})
    assert r.status_code == 400 and "越界拦截" in r.json()["detail"]
    assert _doc() == before
    got = client.get("/api/projects/manju_rw/manju/adapt").json()
    assert got["episodes"][0]["rewrite_draft"]["exists"] is False
    # 正常草稿放弃：不落盘
    _mock(monkeypatch, _scene(1, 2, 16, 30, "1:30–3:00", extra="新动作。"))
    r = _gen(client, {"mode": "local", "scene": 2})
    assert r.status_code == 200, r.text
    r = client.post(
        "/api/projects/manju_rw/manju/adapt/1/rewrite/draft/discard",
        json={"mode": "local"})
    assert r.status_code == 200 and "未改动" in r.json()["message"]
    assert _doc() == before


def test_episode_rewrite_and_consistency_blocker(client, monkeypatch):
    _login(client, "alice")
    _project(client)
    before = _doc()
    # 整集重写但缺人物表：预览 blockers 拦截确认
    bad = ("# EP001 改编剧本\n\n"
           + _scene(1, 1, 1, 15, "0:00–1:30") + "\n"
           + _scene(1, 2, 16, 30, "1:30–3:00"))
    _mock(monkeypatch, bad)
    r = _gen(client, {"mode": "episode"})
    assert r.status_code == 200, r.text
    assert r.json()["preview"]["validation"]["blockers"]
    r = client.post(
        "/api/projects/manju_rw/manju/adapt/1/rewrite/draft/apply",
        json={"mode": "episode", "confirm": True})
    assert r.status_code == 400 and "一致性校验未过" in r.json()["detail"]
    assert _doc() == before
    # 人物表同名冲突预览明示 + 整集确认写回
    conflict_table = TABLE.replace("26岁", "27岁")
    good = _adapted(1, table=conflict_table).replace(
        "站在流水线前。", "站在流水线前，攥紧账本。", 1)
    _mock(monkeypatch, good)
    r = _gen(client, {"mode": "episode"})
    assert r.status_code == 200, r.text
    pv = r.json()["preview"]
    assert pv["character_merge_preview"]["conflicts"]
    assert any("同名冲突" in w for w in pv["validation"]["warnings"])
    r = client.post(
        "/api/projects/manju_rw/manju/adapt/1/rewrite/draft/apply",
        json={"mode": "episode", "confirm": True})
    assert r.status_code == 200, r.text
    assert r.json()["character_merge"]["conflicts"]
    shared = (_root() / "人物表.md").read_text(encoding="utf-8")
    assert "26岁" in shared and "27岁" not in shared  # 不静默覆盖


def test_continue_next_paid_and_muse(client, monkeypatch):
    _login(client, "alice")
    _project(client)
    client.put("/api/projects/manju_rw/manju/ideas", json={
        "scope": "global", "text": "下一集让陈大山倒向主角"})
    draft = _chapter(4)
    fake = _mock(monkeypatch, draft, module=msrc)
    r = _gen(client, {"mode": "continue", "target_chars": 6000})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["preview"]["diff"]["kind"] == "pure_append"
    assert [e["episode"] for e in out["preview"]["new_episodes"]] == [4]
    assert "陈大山倒向主角" in fake.prompts[0]      # 全局想法注入续写
    assert (_root() / "输入/原著.md").read_text(encoding="utf-8") == SOURCE
    r = client.post(
        "/api/projects/manju_rw/manju/adapt/1/rewrite/draft/apply",
        json={"mode": "continue", "confirm": True,
              "append_text": out["draft_text"],
              "model_label": out["model"]})
    assert r.status_code == 200, r.text
    assert r.json()["source"]["current_version"] == 2
    got = client.get("/api/projects/manju_rw/manju/source").json()
    assert got["plan"]["episodes"][3]["origin"] == "增量v2"
    assert got["selected_episodes"] == [1, 2]
    # Muse 续写建任务回写草稿通道
    r = client.post("/api/projects/manju_rw/manju/adapt/1/rewrite/generate",
                    json={"mode": "continue", "text_provider": "muse",
                          "confirm": True, "target_chars": 6000})
    assert r.status_code == 200, r.text
    assert r.json()["suite"] == "muse" and r.json()["created"] is True


def test_muse_rewrite_draft_no_self_confirm(client):
    _login(client, "alice")
    _project(client)
    before = _doc()
    r = client.post("/api/projects/manju_rw/manju/adapt/1/rewrite/generate",
                    json={"mode": "scene", "scene": 2,
                          "text_provider": "muse", "confirm": True})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["suite"] == "muse" and out["created"] is True
    assert _doc() == before
    # 草稿未回写预览明示
    r = client.post(
        "/api/projects/manju_rw/manju/adapt/1/rewrite/draft/preview",
        json={"mode": "scene"})
    assert r.status_code == 400 and "还没有回写" in r.json()["detail"]
    # 模拟巡检回写草稿（不自确认：②仍未改）
    draft_f = _root() / "剧集/EP001/改写草稿.md"
    draft_f.write_text(_scene(1, 2, 16, 30, "1:30–3:00",
                              extra="巡检回写的新动作。"), encoding="utf-8")
    assert _doc() == before
    r = client.post(
        "/api/projects/manju_rw/manju/adapt/1/rewrite/draft/preview",
        json={"mode": "scene"})
    assert r.status_code == 200, r.text
    assert r.json()["diff"]["scenes_modified"] == 1
    r = client.post(
        "/api/projects/manju_rw/manju/adapt/1/rewrite/draft/apply",
        json={"mode": "scene", "confirm": True})
    assert r.status_code == 200, r.text
    assert "巡检回写的新动作" in _doc()
    assert r.json()["version"]["model"] == "Muse · ¥0"
    tasks = list((_root() / "剧集/EP001/.muse-tasks").glob("*.json"))
    assert tasks and json.loads(
        tasks[0].read_text(encoding="utf-8"))["status"] == "done"


def test_manual_ai_unified_versions_and_rollback(client, monkeypatch):
    _login(client, "alice")
    _project(client)
    got = client.get("/api/projects/manju_rw/manju/adapt").json()
    hist = got["episodes"][0]["adapt_versions"]
    assert hist["current_version"] == 1
    assert hist["versions"][0]["source"] == "手动编辑"
    assert hist["versions"][0]["dialogue_lines"] == 30
    # 手动再保存留 v2
    edited = _adapted(1).replace("站在流水线前。", "站在流水线前发呆。", 1)
    r = client.put("/api/projects/manju_rw/manju/adapt/1/doc",
                   json={"text": edited})
    assert r.status_code == 200 and r.json()["version"]["version"] == 2
    # 查看 v1 全文 + 回滚留 v3
    r = client.get("/api/projects/manju_rw/manju/adapt/1/versions/1")
    assert r.status_code == 200 and "发呆" not in r.json()["text"]
    r = client.post(
        "/api/projects/manju_rw/manju/adapt/1/versions/1/rollback",
        json={})
    assert r.status_code == 400
    r = client.post(
        "/api/projects/manju_rw/manju/adapt/1/versions/1/rollback",
        json={"confirm": True})
    assert r.status_code == 200, r.text
    assert r.json()["version"]["version"] == 3
    assert r.json()["version"]["rollback_of"] == 1
    assert "发呆" not in _doc()


def test_gates_isolation_empty_state(client, monkeypatch):
    from app import users
    _login(client, "alice")
    _project(client, pid="manju_rw_empty", select=(), adapt=False)
    got = client.get("/api/projects/manju_rw_empty/manju/adapt").json()
    assert got["episodes"] == [] and got["ideas"]["global"] == ""
    _project(client)
    fake = _mock(monkeypatch, _scene(1, 2, 16, 30, "1:30–3:00"))
    users.set_paid_enabled("alice", False)
    r = _gen(client, {"mode": "scene", "scene": 2})
    assert r.status_code == 403 and fake.prompts == []
    users.set_paid_enabled("alice", True)
    # 熔断：估算伪造大输入走 confirm_fuse 闸门
    orig = mr.estimate

    def _big(p, episode, mode, scene=None, target_chars=None):
        est = orig(p, episode, mode, scene, target_chars=target_chars)
        return {**est, "fuse_warning": True, "prompt_tokens": 300000,
                "cost_max_yuan": 9.99}
    monkeypatch.setattr(mr, "estimate", _big)
    r = _gen(client, {"mode": "scene", "scene": 2})
    assert r.status_code == 409 and "费用熔断" in r.json()["detail"]
    assert fake.prompts == []
    monkeypatch.setattr(mr, "estimate", orig)
    # 未勾选集拒绝
    r = client.post("/api/projects/manju_rw/manju/adapt/3/rewrite/generate",
                    json={"mode": "episode", "text_provider": "ark",
                          "confirm": True})
    assert r.status_code == 400 and "未在①勾选" in r.json()["detail"]
    # 隔离：bob 读不到也改不了
    client.post("/api/logout")
    _login(client, "bob")
    assert client.get("/api/projects/manju_rw/manju/adapt").status_code == 404
    assert client.put("/api/projects/manju_rw/manju/ideas", json={
        "scope": "global", "text": "x"}).status_code == 404
    assert client.post(
        "/api/projects/manju_rw/manju/adapt/1/rewrite/generate",
        json={"mode": "episode", "confirm": True}).status_code == 404


def test_frontend_guards():
    for needle in ("全局想法", "局部想法", "剧本灵活改写", "整集重写",
                   "指定场重写", "续写下一集", "按建议局部修改",
                   "diff 预览（未写回）", "确认写回并留版本",
                   "先不写回（保留草稿）", "清空全局想法", "清空局部想法",
                   "手动编辑与 AI 改动统一历史", "回滚到此版",
                   "/rewrite/estimate", "/rewrite/generate",
                   "/rewrite/draft/preview", "/rewrite/draft/apply",
                   "/rewrite/draft/discard", "/manju/ideas"):
        assert needle in ADAPTER, needle
    assert "adapter-manju.js?v=20261222-manju-rewrite1" in INDEX

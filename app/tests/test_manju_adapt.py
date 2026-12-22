"""漫剧新流程第1b步：②改编剧本。

覆盖：选中集切片（超长再拆切片不重复）、台词覆盖闸门（缺句/改句
不完成+缺失清单）、人物表五列/空话闸门、两集独立与共享人物表
合并（新增/补空/冲突不静默覆盖）、画风规则推荐与定版、手动
预览/保存拦截与草稿、付费闸门与 Muse ¥0 建任务、空状态、隔离、
engine 假客户端生成校验、Muse 确认闸门。零费用：付费链全 mock。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient
from app.tests._adapter_src import adapter_source
from app import manju_adapt as ma
from app.manju_plan import plan_episodes

ADAPTER = adapter_source()


def _dlg(ch, j):
    return f"第{ch}章第{j}句台词，我们把事情说清楚再走，谁也别想糊弄过去，今天必须有个结果。"


def _chapter(ch, lines=30, extra=""):
    body = "\n".join(f"**林小满**：{_dlg(ch, j)}" for j in range(1, lines + 1))
    return f"第{ch}章 标题{ch}\n{extra}{body}"


SOURCE = "\n\n".join(_chapter(i) for i in (1, 2, 3))

TABLE = (
    "| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n|---|---|---|---|---|\n"
    "| 林小满 | 26岁 | 林家二女儿，县城服装厂质检员，隐瞒了夜校学历 | "
    "洗得发白的藏青工装外套配灰色直筒裤，黑布鞋，高马尾，左手腕红绳 | "
    "嘴硬心软、认死理；推动每场对质 |\n")


def _adapted(ch, drop=(), table=TABLE):
    lines = "\n".join(f"**林小满**：（认真）{_dlg(ch, j)}"
                      for j in range(1, 31) if j not in drop)
    return (f"# EP00{ch} 改编剧本\n\n## 人物表\n\n{table}\n"
            f"#### 第1场｜服装厂车间 0:00–3:00\n"
            f"**场景**｜县城服装厂车间，白天\n**人物**｜林小满\n\n"
            f"【段落1｜180s｜中景】林小满站在流水线前。\n{lines}\n")


# ------------------------------------------------------------ 纯逻辑
def test_slice_oversize_split_no_duplication():
    text = "第一章 长章\n" + "\n\n".join(
        "\n".join(f"**甲**：第{i}段第{j}句独特台词，"
                  + "内容测试填充文字把事情说清楚。" * 3
                  for j in range(10)) for i in range(9))
    plan = plan_episodes(text)
    assert plan["episode_count"] >= 2
    slices = [e["slice_text"] for e in plan["episodes"]]
    joined = "\n".join(slices)
    for i in range(9):
        assert joined.count(f"第{i}段第1句") == 1  # 切片不重复不丢


def test_dialogue_coverage_missing_and_changed():
    src = _chapter(1)
    ok = ma.validate_adapted(src, _adapted(1))
    assert ok["ok"], ok["errors"]
    miss = ma.validate_adapted(src, _adapted(1, drop=(3, 7)))
    assert not miss["ok"]
    assert miss["coverage"]["missing_count"] == 2
    assert any("缺 2 句" in e and "续写只补缺失" in e
               for e in miss["errors"])
    changed = _adapted(1).replace(_dlg(1, 5), "这句被改掉了，意思完全不同。")
    bad = ma.validate_adapted(src, changed)
    assert not bad["ok"] and bad["coverage"]["missing_count"] == 1
    # 散文里抄台词不算覆盖（只认对白行）
    prose = _adapted(1, drop=(2,)) + f"\n她心里想着：{_dlg(1, 2)}\n"
    assert ma.dialogue_coverage(src, prose)["missing_count"] == 1


def test_character_table_gate():
    src = _chapter(1)
    filler = TABLE.replace("洗得发白的藏青工装外套配灰色直筒裤，黑布鞋，高马尾，左手腕红绳",
                           "普通服装")
    bad = ma.validate_adapted(src, _adapted(1, table=filler))
    assert not bad["ok"] and any("空话" in e for e in bad["errors"])
    no_table = ma.validate_adapted(src, _adapted(1, table=""))
    assert not no_table["ok"]
    preview = ma.parse_preview(_adapted(1), src)
    assert preview["scenes"] == 1 and preview["dialogue_lines"] == 30
    assert preview["has_character_table"] and preview["characters"] == 1
    assert preview["blockers"] == [] and preview["validation_ok"]
    assert ma.parse_preview("只有散文没有场次", src)["blockers"]


def test_character_merge_no_silent_overwrite():
    existing = [{"name": "林小满", "age": "26岁", "identity": "质检员",
                 "look": "藏青工装", "personality": ""}]
    incoming = [
        {"name": "林小满", "age": "27岁", "identity": "质检员",
         "look": "藏青工装", "personality": "嘴硬心软；推动对质"},
        {"name": "陈大山", "age": "40岁", "identity": "厂长",
         "look": "灰夹克", "personality": "圆滑；阻力来源"}]
    merged, report = ma.merge_character_rows(existing, incoming)
    assert report["added"] == ["陈大山"]
    assert report["filled"] == ["林小满·性格/功能"]
    assert report["conflicts"] == [{"name": "林小满", "field": "年龄",
                                     "kept": "26岁", "incoming": "27岁"}]
    assert merged[0]["age"] == "26岁"          # 同名不静默覆盖
    assert merged[0]["personality"].startswith("嘴硬心软")


def test_style_recommendation_rule_source():
    rec = ma.recommend_style("他穿越到玄幻世界，靠系统修炼灵气。")
    assert rec["style_id"] == "guoman3d"
    assert "规则匹配" in rec["source"] and "非模型判断" in rec["source"]
    assert "穿越" in rec["matched"]
    rec2 = ma.recommend_style("县城工厂里婆媳创业的故事。")
    assert rec2["style_id"] == "photoreal_drama"
    rec3 = ma.recommend_style("平平无奇的一天。")
    assert rec3["style_id"] == "guoman3d" and rec3["matched"] == []


# ------------------------------------------------------------ API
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
    return TestClient(main.app)


def _login(client, name):
    r = client.post("/api/login", json={"username": name,
                                        "password": f"{name}-pass-1"})
    assert r.status_code == 200, r.text


def _project(client, pid="manju_b1", select=(1, 2)):
    r = client.post("/api/projects", json={
        "id": pid, "title": "玄幻穿越漫剧", "aspect": "16:9",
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


def test_adapt_state_empty_and_selected(client):
    _login(client, "alice")
    _project(client, select=())
    st = client.get("/api/projects/manju_b1/manju/adapt").json()
    assert st["episodes"] == [] and st["selected_episodes"] == []
    assert st["style_recommendation"]["style_id"] == "guoman3d"
    assert "规则匹配" in st["style_recommendation"]["source"]
    assert {m["id"] for m in st["text_models"]} == {"ark", "zhipu"}
    client.put("/api/projects/manju_b1/manju/selection",
               json={"episodes": [1, 2]})
    st = client.get("/api/projects/manju_b1/manju/adapt").json()
    assert [e["status"] for e in st["episodes"]] == ["missing", "missing"]
    assert st["episodes"][0]["estimate"]["input_chars"] > 0
    assert st["episodes"][0]["estimate"]["cost_max_yuan"] >= \
        st["episodes"][0]["estimate"]["cost_min_yuan"]


def test_manual_save_two_episodes_independent_and_merge(client):
    from app.config import settings
    _login(client, "alice")
    _project(client)
    # 解析不到场次/人物表拒绝落盘，不强制保存出空下游
    r = client.put("/api/projects/manju_b1/manju/adapt/1/doc",
                   json={"text": "只有散文"})
    assert r.status_code == 400 and "未保存" in r.json()["detail"]
    # 缺句可存草稿但未完成
    r = client.put("/api/projects/manju_b1/manju/adapt/1/doc",
                   json={"text": _adapted(1, drop=(4,))})
    assert r.status_code == 200, r.text
    assert r.json()["episode_state"]["status"] == "incomplete"
    assert r.json()["episode_state"]["validation"]["missing"]
    # 补齐保存→完成；第二集独立保存不覆盖第一集
    r = client.put("/api/projects/manju_b1/manju/adapt/1/doc",
                   json={"text": _adapted(1)})
    assert r.json()["episode_state"]["status"] == "done"
    table2 = TABLE + ("| 陈大山 | 40岁 | 服装厂厂长，林小满的舅舅，"
                      "隐瞒挪用货款 | 灰色夹克配黑西裤，皮鞋，短发微秃，"
                      "腰间钥匙串 | 圆滑怕事；剧情阻力来源 |\n")
    r = client.put("/api/projects/manju_b1/manju/adapt/2/doc",
                   json={"text": _adapted(2, table=table2)})
    assert r.status_code == 200, r.text
    merge = r.json()["character_merge"]
    assert merge["added"] == ["陈大山"] and merge["total"] == 2
    root = settings.projects_root / "manju_b1"
    assert _dlg(1, 1) in (root / "剧集/EP001/改编剧本.md").read_text(
        encoding="utf-8")
    assert _dlg(2, 1) in (root / "剧集/EP002/改编剧本.md").read_text(
        encoding="utf-8")
    shared = (root / "人物表.md").read_text(encoding="utf-8")
    assert "林小满" in shared and "陈大山" in shared
    # 未勾选集不可编辑
    assert client.put("/api/projects/manju_b1/manju/adapt/3/doc",
                      json={"text": _adapted(3)}).status_code == 400
    # 预览不落盘
    r = client.post("/api/projects/manju_b1/manju/adapt/1/preview",
                    json={"text": _adapted(1)})
    assert r.json()["scenes"] == 1 and r.json()["validation_ok"]


def test_style_and_instruction_and_character_table_put(client):
    _login(client, "alice")
    _project(client)
    r = client.put("/api/projects/manju_b1/manju/style",
                   json={"style_id": "guoman3d"})
    assert r.status_code == 200, r.text
    assert "贯穿③" in r.json()["message"]
    assert r.json()["style"]["current"]["style_id"] == "guoman3d"
    assert client.put("/api/projects/manju_b1/manju/style",
                      json={"style_id": "nope"}).status_code == 400
    r = client.put("/api/projects/manju_b1/manju/adapt/1/instruction",
                   json={"instruction": "节奏放慢"})
    assert r.json()["instruction"] == "节奏放慢"
    st = client.get("/api/projects/manju_b1/manju/adapt").json()
    assert st["episodes"][0]["instruction"] == "节奏放慢"
    assert st["episodes"][1]["instruction"] == ""   # 按集隔离不串
    r = client.put("/api/projects/manju_b1/manju/character-table",
                   json={"text": "没有表格"})
    assert r.status_code == 400
    r = client.put("/api/projects/manju_b1/manju/character-table",
                   json={"text": TABLE})
    assert r.status_code == 200 and "1 人" in r.json()["message"]


def test_paid_gate_and_muse_task(client, monkeypatch):
    from app import users
    _login(client, "alice")
    _project(client)
    users.set_paid_enabled("alice", False)
    # 付费文本模型切换被闸门拦；Muse ¥0 可切
    r = client.put("/api/projects/manju_b1/manju/settings",
                   json={"text_provider": "ark"})
    assert r.status_code == 403 and "Muse ¥0" in r.json()["detail"]
    r = client.put("/api/projects/manju_b1/manju/settings",
                   json={"text_provider": "muse"})
    assert r.status_code == 200 and r.json()["suite"] == "muse"
    # Muse 生成只建任务 ¥0，不调付费 API
    r = client.post("/api/projects/manju_b1/run/manju-adapt",
                    params={"ep": "EP001"})
    assert r.status_code == 202, r.text
    assert r.json()["suite"] == "muse"
    # 未勾选集生成被前置校验拦下并引导回①
    r = client.post("/api/projects/manju_b1/run/manju-adapt",
                    params={"ep": "EP003"})
    assert r.status_code in (400, 409) and "①" in r.text
    # 付费套 + 付费禁用：生成被闸门拦（不真调 API）
    users.set_paid_enabled("alice", True)
    client.put("/api/projects/manju_b1/manju/settings",
               json={"text_provider": "ark"})
    users.set_paid_enabled("alice", False)
    r = client.post("/api/projects/manju_b1/run/manju-adapt",
                    params={"ep": "EP001"})
    assert r.status_code == 403


def test_adapt_isolation(client):
    _login(client, "alice")
    _project(client)
    client.post("/api/logout")
    _login(client, "bob")
    assert client.get("/api/projects/manju_b1/manju/adapt").status_code == 404
    assert client.put("/api/projects/manju_b1/manju/style",
                      json={"style_id": "ink"}).status_code == 404


# ------------------------------------------------------------ 引擎/队列
def _disk_project(tmp_path):
    from app.project import Project
    root = tmp_path / "proj"
    (root / "输入").mkdir(parents=True)
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps({
        "title": "玄幻穿越漫剧",
        "manju_drama": {"flow": "manju10", "selected_episodes": [1, 2]},
        "format": {"aspect_ratio": "16:9"}}, ensure_ascii=False),
        encoding="utf-8")
    (root / "输入" / "原著.md").write_text(SOURCE, encoding="utf-8")
    plan = plan_episodes(SOURCE)
    for e in plan["episodes"]:
        e.pop("slice_text", None)
    (root / "输入" / "分集规划.json").write_text(
        json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    return Project(root)


def test_engine_fake_client_generation_and_gate(tmp_path):
    from app import engine
    from app.llm import Reply, ToolCall
    p = _disk_project(tmp_path)
    ma.prepare_episode(p, 1)

    class Fake:
        used_fallback = False
        used_degraded_vision = False

        def __init__(self, doc):
            self.doc, self.calls = doc, 0

        def chat(self, messages, tools):
            self.calls += 1
            if self.calls == 1:
                return Reply(text="", tool_calls=[ToolCall(
                    id="1", name="write_file", arguments={
                        "path": "剧集/EP001/改编剧本.md",
                        "content": self.doc, "mode": "overwrite"})],
                    usage={"prompt": 100, "completion": 100})
            return Reply(text="写完了", usage={"prompt": 10,
                                              "completion": 10})

    r = engine.run_stage(p, "EP001", "manju-adapt", "",
                         client=Fake(_adapted(1)))
    assert r.ok, r.incomplete_reason or r.check_output
    # 缺句产出不标完成
    r2 = engine.run_stage(p, "EP001", "manju-adapt", "",
                          client=Fake(_adapted(1, drop=(1, 2, 3))),
                          max_fix_rounds=0)
    assert not r2.ok


def test_muse_confirm_gate_blocks_missing_dialogue(tmp_path):
    from app import node_queue
    p = _disk_project(tmp_path)
    ma.prepare_episode(p, 1)
    doc = p.ep_dir("EP001") / "改编剧本.md"
    doc.write_text(_adapted(1, drop=(5,)), encoding="utf-8")
    task = {"id": "t1", "kind": "text",
            "params": {"stage": "manju-adapt"}, "status": "written_back",
            "target": {"path": "剧集/EP001/改编剧本.md"},
            "checker": {"no_check_stage": True}}
    with pytest.raises(Exception) as ei:
        node_queue._confirm_stage_task(p, "EP001", task)
    assert "台词" in str(ei.value)
    doc.write_text(_adapted(1), encoding="utf-8")
    node_queue._confirm_stage_task(p, "EP001", task)   # 通过且合并人物表
    assert (p.root / "人物表.md").exists()


def test_node_workbench_manju10_docs(tmp_path):
    from app import nodes
    p = _disk_project(tmp_path)
    assert nodes.flow_key(p) == "manju10"
    prof = nodes.FLOW_PROFILES["manju10"]
    assert [d[0] for d in prof["docs"]] == ["原著.md", "改编剧本.md",
                                            "人物表.md", "视频提示词.md"]
    agg = nodes.aggregate(p, "EP001")
    assert agg["flow"]["key"] == "manju10"
    assert [t["name"] for t in agg["texts"]] == ["原著.md", "改编剧本.md",
                                                 "人物表.md", "视频提示词.md"]


def test_frontend_adapt_page_controls():
    assert "function s2ManjuNew(p)" in ADAPTER
    assert "规则匹配（题材关键词），非模型判断" in ADAPTER or \
        "rec.source" in ADAPTER
    assert "确认画风" in ADAPTER and "文本模型（②改编实际使用）" in ADAPTER
    assert "修改意见（最高优先级硬约束，按集保存）" in ADAPTER
    assert "续写补齐（只补缺失）" in ADAPTER
    assert "解析预览" in ADAPTER and "保存改编稿（免费）" in ADAPTER
    assert "人物表（全剧共享" in ADAPTER
    assert "尚未勾选集：先回①" in ADAPTER
    assert "③段提示词（未开放）" not in ADAPTER
    assert "③段提示词 →" in ADAPTER
    assert "runStage('manju-adapt'" in ADAPTER
    assert "预计费用" in ADAPTER and "平台流水为准" in ADAPTER
    assert "window._loadManjuAdapt" in ADAPTER

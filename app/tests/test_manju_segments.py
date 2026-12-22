"""漫剧新流程③段提示词（后端）。

覆盖：系统规划 5–28s/长集多段/台词分配不重不漏、覆盖缺句、
重复、挂载上限与漏挂、语速压缩、手动解析/保存闸门（0段/半数/
mtime）、两集独立、过期双向（②/画风）、未选集不显示、②未完成
拦截、付费闸门 mock + Muse ¥0 建任务、隔离、engine 假客户端
（工具循环/直调批/续写只补缺失/取消不回滚）、Muse 确认同闸门、
节点文档集/阶段链/画风注入。零费用：付费链全 mock/拦截。
"""
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient

from app import manju_segments as ms
from app import pd_segments
from app.manju_plan import plan_episodes


def _dlg(ch, j):
    return f"第{ch}章第{j}句台词，我们把事情说清楚再走，谁也别想糊弄过去，今天必须有个结果。"


def _chapter(ch, lines=30):
    body = "\n".join(f"**林小满**：{_dlg(ch, j)}" for j in range(1, lines + 1))
    return f"第{ch}章 标题{ch}\n{body}"


SOURCE = "\n\n".join(_chapter(i) for i in (1, 2, 3))

TABLE = (
    "| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n|---|---|---|---|---|\n"
    "| 林小满 | 26岁 | 林家二女儿，县城服装厂质检员，隐瞒了夜校学历 | "
    "洗得发白的藏青工装外套配灰色直筒裤，黑布鞋，高马尾，左手腕红绳 | "
    "嘴硬心软、认死理；推动每场对质 |\n"
    "| 陈大山 | 40岁 | 服装厂厂长，林小满的舅舅，隐瞒挪用货款 | "
    "灰色夹克配黑西裤，皮鞋，短发微秃，腰间钥匙串 | "
    "圆滑怕事；剧情阻力来源 |\n")


def _adapted(ch, drop=()):
    lines = "\n".join(f"**林小满**：（认真）{_dlg(ch, j)}"
                      for j in range(1, 31) if j not in drop)
    return (f"# EP00{ch} 改编剧本\n\n## 人物表\n\n{TABLE}\n"
            f"#### 第1场｜服装厂车间 0:00–3:00\n"
            f"**场景**｜县城服装厂车间，白天\n**人物**｜林小满\n\n"
            f"【段落1｜180s｜中景】林小满站在流水线前。\n{lines}\n")


def _clock(sec):
    sec = int(round(sec))
    return f"{sec // 60}:{sec % 60:02d}"


def _segment_blocks(adapt, drop_texts=(), extra_uploads=0,
                    visible_extra="", compress_first=False):
    """按系统规划造一份合格③文档的段块（测试夹具，台词逐字）。"""
    plan = pd_segments.plan_segment_dialogues(adapt, 0)
    blocks = {}
    cursor = 0.0
    for seg in plan["segments"]:
        budget = float(seg["budget_seconds"])
        shots = []
        t = 0.0
        for ln in seg["lines"]:
            dur = round(len(ln["normalized"]) / 5.6 + 0.3, 1)
            if ln["text"] in drop_texts:
                shots.append((dur, "林小满站在流水线前沉默地看着对方，"
                                   "手指攥紧衣角（无台词反应）"))
            else:
                shots.append((dur, f"中景，林小满站在车间里，"
                                   f"情绪：平静叙事，林小满说：\"{ln['text']}\""))
        speech = round(sum(d for d, _ in shots), 1)
        if budget - speech >= 1:
            shots.append((round(budget - speech, 1),
                          "林小满转身走向车间门口，脚步停顿回头（无台词动作）"
                          if seg["speakers"] else
                          "车间流水线运转，窗外光线缓缓变化（无台词空镜）"))
        elif shots:
            d, txt = shots[-1]
            shots[-1] = (round(d + budget - speech, 1), txt)
        if compress_first and seg["index"] == 1 and shots:
            d, txt = shots[0]
            shots[0] = (1.0, txt)
            shots.append((round(d - 1.0, 1),
                          "林小满低头整理工装袖口（无台词动作）"))
        uploads = list(seg["uploads"])
        for k in range(extra_uploads):
            uploads.append({"n": len(uploads) + 1,
                            "file": f"道具{k + 1}.jpg",
                            "name": f"道具{k + 1}"})
        up_line = "、".join(
            f"图片 {u['n']} = `{u['file']}`（{u['name']}）" for u in uploads)
        refs = "，".join(f"{u['name']}参考图片{u['n']}" for u in uploads)
        shot_lines, t = [], 0.0
        for i, (dur, txt) in enumerate(shots, 1):
            extra = visible_extra if (seg["index"] == 1 and i == 1) else ""
            shot_lines.append(
                f"分镜{i}（{t:g}-{round(t + dur, 1):g}s）：{txt}{extra}")
            t = round(t + dur, 1)
        blocks[seg["index"]] = (
            f"## 段 {seg['index']}｜场 {seg['scene']}｜服装厂车间 · "
            f"对质{seg['index']}｜{_clock(cursor)}–{_clock(cursor + budget)}"
            f"｜{budget:g}s｜{len(shots)}分镜\n"
            f"**上传素材**：{up_line}\n\n```\n"
            f"国漫3D半写实，县城服装厂车间白天，冷白光。{refs}。\n"
            + "\n".join(shot_lines)
            + "\n音效：车间机器低鸣，远处人声\n"
              "风格：国漫3D半写实，冷白光，浅景深\n"
            f"负向：{pd_segments.SEGMENT_NEGATIVE_CN}\n```\n")
        cursor += budget
    return blocks


def _segments_doc(adapt, **kw):
    blocks = _segment_blocks(adapt, **kw)
    return ("# 视频提示词（Seedance 2.5 / Ciyuan）\n\n"
            "## 通用负向词（每段都带）\n```\nno subtitles, no watermark\n"
            "```\n\n" + "\n".join(blocks[i] for i in sorted(blocks)))


CHARS = {"林小满": {}, "陈大山": {}}


# ------------------------------------------------------------ 纯逻辑
def test_plan_long_episode_5_to_28_and_allocation():
    adapt = _adapted(1)
    plan = pd_segments.plan_segment_dialogues(adapt, 0)
    assert plan["segment_count"] >= 8          # 长集多段
    assert plan["dialogue_lines"] == 30
    assert all(5 <= s["budget_seconds"] <= 28 for s in plan["segments"])
    assert plan["total_budget_seconds"] == round(
        sum(s["budget_seconds"] for s in plan["segments"]), 1)
    allocated = [ln["text"] for s in plan["segments"] for ln in s["lines"]]
    assert allocated == [_dlg(1, j) for j in range(1, 31)]  # 不重不漏有序
    # 短集：总时长是结果不凑配额
    short = ("## 人物表\n\n" + TABLE
             + "\n#### 第1场｜车间 0:00–0:10\n**场景**｜车间\n"
               "**人物**｜林小满\n\n"
             + f"**林小满**：（认真）{_dlg(1, 1)}\n")
    plan2 = pd_segments.plan_segment_dialogues(short, 0)
    assert plan2["segment_count"] == 1
    assert 5 <= plan2["segments"][0]["budget_seconds"] <= 28


def test_validate_complete_missing_duplicate_mount_limit_speech():
    adapt = _adapted(1)
    ok = ms.validate_doc(adapt, _segments_doc(adapt), CHARS)
    assert ok["ok"], ok["errors"][:5]
    assert ok["dialogue"] == {"covered": 30, "total": 30, "missing": []}

    miss = ms.validate_doc(
        adapt, _segments_doc(adapt, drop_texts={_dlg(1, 3)}), CHARS)
    assert not miss["ok"]
    assert miss["dialogue"]["covered"] == 29
    assert any(_dlg(1, 3) in m for m in miss["dialogue"]["missing"])

    blocks = _segment_blocks(adapt)
    dup_doc = _segments_doc(adapt).replace(blocks[2], blocks[1].replace(
        "## 段 1｜", "## 段 2｜", 1))
    dup = ms.validate_doc(adapt, dup_doc, CHARS)
    assert not dup["ok"] and any("重复" in e for e in dup["errors"])

    over = ms.validate_doc(
        adapt, _segments_doc(adapt, extra_uploads=9), CHARS)
    assert not over["ok"]
    assert any("超上限 10" in e for e in over["errors"])

    leak = ms.validate_doc(
        adapt, _segments_doc(
            adapt, visible_extra="，陈大山站在门口看着"), CHARS)
    assert not leak["ok"]
    assert any("漏挂" in e and "陈大山" in e for e in leak["errors"])

    fast = ms.validate_doc(
        adapt, _segments_doc(adapt, compress_first=True), CHARS)
    assert not fast["ok"]
    assert any("压缩" in e or "语速" in e for e in fast["errors"])


def test_repair_dedupe_and_negative_fill(tmp_path):
    p = _disk_project(tmp_path)
    adapt = _adapted(1)
    (p.ep_dir("EP001") / "改编剧本.md").write_text(adapt, encoding="utf-8")
    doc = _segments_doc(adapt)
    doc = re.sub(r"(?m)^负向：.*\n", "", doc)          # 缺负向
    blocks = _segment_blocks(adapt)
    doc += "\n" + blocks[1]                              # 重复段1条目
    f = p.ep_dir("EP001") / "视频提示词.md"
    f.write_text(doc, encoding="utf-8")
    assert ms.completeness_errors(p, "EP001") == []
    fixed = f.read_text(encoding="utf-8")
    parsed = pd_segments.parse_segment_prompts(fixed)
    assert len(parsed["segments"]) == len(blocks)       # 去重回规划段数
    assert "负向：" in fixed                            # 负向已补齐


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


def _project(client, pid="manju_s1", select=(1, 2), adapt_eps=(1, 2)):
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
    for ch in adapt_eps:
        r = client.put(f"/api/projects/{pid}/manju/adapt/{ch}/doc",
                       json={"text": _adapted(ch)})
        assert r.status_code == 200, r.text
        assert r.json()["episode_state"]["status"] == "done"
    return pid


def test_segments_state_preview_save_gates_two_episodes(client):
    from app.config import settings
    _login(client, "alice")
    _project(client)
    st = client.get("/api/projects/manju_s1/manju/segments").json()
    assert st["selected_episodes"] == [1, 2]
    assert [e["ep"] for e in st["episodes"]] == ["EP001", "EP002"]
    e1 = st["episodes"][0]
    assert e1["adapt_status"] == "done" and e1["status"] == "not_started"
    assert e1["plan"]["dialogue_count"] == 30
    assert e1["plan"]["segment_count"] >= 8 and e1["mtime"] is None
    assert e1["doc"] == "" and e1["instruction"] == ""
    # 未选集不显示、不可操作
    assert client.post("/api/projects/manju_s1/manju/segments/3/preview",
                       json={"text": "x"}).status_code == 400
    assert client.put("/api/projects/manju_s1/manju/segments/3/doc",
                      json={"text": "x"}).status_code == 400
    assert client.put(
        "/api/projects/manju_s1/manju/segments/3/instruction",
        json={"instruction": "x"}).status_code == 400

    doc1 = _segments_doc(_adapted(1))
    pv = client.post("/api/projects/manju_s1/manju/segments/1/preview",
                     json={"text": doc1}).json()
    assert pv["can_save"] and pv["errors"] == [], pv["errors"][:3]
    assert pv["dialogue"] == {"covered": 30, "total": 30, "missing": []}
    assert pv["segment_count"] == e1["plan"]["segment_count"]
    bad = client.post("/api/projects/manju_s1/manju/segments/1/preview",
                      json={"text": "只有散文没有段"}).json()
    assert not bad["can_save"] and bad["segment_count"] == 0
    assert bad["diagnosis"]

    r = client.put("/api/projects/manju_s1/manju/segments/1/doc",
                   json={"text": doc1})
    assert r.status_code == 200, r.text
    saved = r.json()
    assert saved["status"] == "complete" and saved["mtime"]
    assert saved["segment_count"] == pv["segment_count"]
    st = client.get("/api/projects/manju_s1/manju/segments").json()
    assert st["episodes"][0]["status"] == "complete"
    assert st["episodes"][1]["status"] == "not_started"   # 两集独立

    # 0段拒绝 + 格式诊断；不足半数拒绝且不覆盖
    r = client.put("/api/projects/manju_s1/manju/segments/1/doc",
                   json={"text": "散文"})
    assert r.status_code == 400 and "解析不到" in r.json()["detail"]
    blocks = _segment_blocks(_adapted(1))
    half = "\n".join(blocks[i] for i in (1, 2))
    r = client.put("/api/projects/manju_s1/manju/segments/1/doc",
                   json={"text": half})
    assert r.status_code == 400 and "半数" in r.json()["detail"]
    assert client.get("/api/projects/manju_s1/manju/segments").json(
    )["episodes"][0]["status"] == "complete"
    # expected_mtime 防串写
    r = client.put("/api/projects/manju_s1/manju/segments/1/doc",
                   json={"text": doc1, "expected_mtime": 1})
    assert r.status_code == 409
    # 覆盖前备份历史
    r = client.put("/api/projects/manju_s1/manju/segments/1/doc",
                   json={"text": doc1,
                         "expected_mtime": saved["mtime"]})
    assert r.status_code == 200, r.text
    hist = settings.projects_root / "manju_s1/剧集/EP001/历史"
    assert hist.is_dir() and list(hist.glob("视频提示词*"))

    # 第二集缺句可存草稿 incomplete、缺失明示，不影响第一集
    doc2 = _segments_doc(_adapted(2), drop_texts={_dlg(2, 5)})
    r = client.put("/api/projects/manju_s1/manju/segments/2/doc",
                   json={"text": doc2})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "incomplete"
    assert any(_dlg(2, 5) in m for m in r.json()["dialogue"]["missing"])
    st = client.get("/api/projects/manju_s1/manju/segments").json()
    assert st["episodes"][0]["status"] == "complete"

    # 修改意见按集持久化且不覆盖②意见
    r = client.put("/api/projects/manju_s1/manju/segments/1/instruction",
                   json={"instruction": "节奏放慢，多给反应镜头"})
    assert r.json() == {"episode": 1, "instruction": "节奏放慢，多给反应镜头"}
    st = client.get("/api/projects/manju_s1/manju/segments").json()
    assert st["episodes"][0]["instruction"] == "节奏放慢，多给反应镜头"
    assert st["episodes"][1]["instruction"] == ""
    adapt_st = client.get("/api/projects/manju_s1/manju/adapt").json()
    assert adapt_st["episodes"][0]["instruction"] == ""


def test_segments_stale_both_ways(client):
    from app.config import settings
    _login(client, "alice")
    _project(client)
    doc1 = _segments_doc(_adapted(1))
    assert client.put("/api/projects/manju_s1/manju/segments/1/doc",
                      json={"text": doc1}).json()["status"] == "complete"
    root = settings.projects_root / "manju_s1"
    adapt_f = root / "剧集/EP001/改编剧本.md"
    seg_f = root / "剧集/EP001/视频提示词.md"
    now = time.time()
    # ②晚于③ -> stale + reason
    os.utime(seg_f, (now - 100, now - 100))
    os.utime(adapt_f, (now - 50, now - 50))
    e1 = client.get("/api/projects/manju_s1/manju/segments").json(
    )["episodes"][0]
    assert e1["status"] == "stale" and "②" in e1["stale_reason"]
    # ③新于②且校验全过 -> complete，不假过期
    os.utime(seg_f, (now - 10, now - 10))
    e1 = client.get("/api/projects/manju_s1/manju/segments").json(
    )["episodes"][0]
    assert e1["status"] == "complete" and e1["stale_reason"] == ""
    # 画风切换晚于③ -> stale；③重新生成（mtime 更新）-> complete
    client.put("/api/projects/manju_s1/manju/style",
               json={"style_id": "guoman3d"})
    os.utime(seg_f, (now - 10, now - 10))
    client.put("/api/projects/manju_s1/manju/style",
               json={"style_id": "ink"})
    e1 = client.get("/api/projects/manju_s1/manju/segments").json(
    )["episodes"][0]
    assert e1["status"] == "stale" and "画风" in e1["stale_reason"]
    later = time.time() + 10
    os.utime(seg_f, (later, later))
    e1 = client.get("/api/projects/manju_s1/manju/segments").json(
    )["episodes"][0]
    assert e1["status"] == "complete"


def test_adapt_incomplete_blocks_run_and_paid_gate_muse(client):
    from app import users
    _login(client, "alice")
    _project(client, adapt_eps=(1,))
    # ②未生成：③生成前置拦截引导回②（不建任务不计费）
    r = client.post("/api/projects/manju_s1/run/manju-segments",
                    params={"ep": "EP002"})
    assert r.status_code == 400 and "②" in r.text
    # 未勾选集同样拦截引导回①
    r = client.post("/api/projects/manju_s1/run/manju-segments",
                    params={"ep": "EP003"})
    assert r.status_code == 400 and "①" in r.text
    # 付费套 + 付费禁用：闸门拦（mock 口径，不真调 API）
    users.set_paid_enabled("alice", False)
    r = client.post("/api/projects/manju_s1/run/manju-segments",
                    params={"ep": "EP001"})
    assert r.status_code == 403
    # Muse ¥0：只建任务，简报含规划/无产品，inputs 只含本集②
    r = client.put("/api/projects/manju_s1/manju/settings",
                   json={"text_provider": "muse"})
    assert r.status_code == 200
    r = client.post("/api/projects/manju_s1/run/manju-segments",
                    params={"ep": "EP001"})
    assert r.status_code == 202, r.text
    assert r.json()["suite"] == "muse"
    assert r.json()["stage"] == "manju-segments"
    task = r.json()["muse_task"]
    assert "系统分段规划" in task["prompt"]
    assert "无产品图" in task["prompt"] and "广告段落在全片" not in task["prompt"]
    paths = [i["path"] for i in task["inputs"]]
    assert "剧集/EP001/改编剧本.md" in paths
    assert not any("EP002" in pth for pth in paths)


def test_segments_isolation_and_old_form(client):
    _login(client, "alice")
    _project(client)
    r = client.post("/api/projects", json={
        "id": "minsu_old", "title": "旧项目", "aspect": "16:9",
        "target_seconds": None, "form": "", "note": ""})
    assert r.status_code == 201, r.text
    assert client.get(
        "/api/projects/minsu_old/manju/segments").status_code == 400
    client.post("/api/logout")
    _login(client, "bob")
    assert client.get(
        "/api/projects/manju_s1/manju/segments").status_code == 404
    assert client.put(
        "/api/projects/manju_s1/manju/segments/1/instruction",
        json={"instruction": "x"}).status_code == 404


# ------------------------------------------------------------ 引擎/队列
def _disk_project(tmp_path):
    from app.project import Project
    root = tmp_path / "proj"
    (root / "输入").mkdir(parents=True)
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "剧集" / "EP002").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps({
        "title": "玄幻穿越漫剧",
        "manju_drama": {"flow": "manju10", "selected_episodes": [1, 2],
                        "segment_instructions": {"EP001": "多给反应镜头"}},
        "format": {"aspect_ratio": "16:9"}}, ensure_ascii=False),
        encoding="utf-8")
    (root / "输入" / "原著.md").write_text(SOURCE, encoding="utf-8")
    plan = plan_episodes(SOURCE)
    for e in plan["episodes"]:
        e.pop("slice_text", None)
    (root / "输入" / "分集规划.json").write_text(
        json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    (root / "人物表.md").write_text(
        "# 人物表（全剧共享，跨集复用）\n\n" + TABLE, encoding="utf-8")
    (root / "剧集" / "EP001" / "改编剧本.md").write_text(
        _adapted(1), encoding="utf-8")
    return Project(root)


def test_brief_and_registration(tmp_path):
    from app import node_queue, nodes, styles
    from app.skills import STAGES
    p = _disk_project(tmp_path)
    brief = ms.build_brief(p, "EP001")
    assert "系统分段规划" in brief and "无产品图" in brief
    assert "林小满" in brief and "陈大山" in brief      # 共享人物表注入
    assert "多给反应镜头" in brief                      # 修改意见注入
    assert "广告段落在全片" not in brief
    assert "产品段把产品图" not in brief
    assert STAGES["manju-segments"].target == "视频提示词.md"
    assert "manju-segments" in styles.STYLE_STAGES
    assert node_queue.STAGE_LABELS["manju-segments"] == "段提示词"
    assert node_queue._stage_chain(p) == ("manju-adapt", "manju-segments")
    docs = nodes.FLOW_PROFILES["manju10"]["docs"]
    assert ("视频提示词.md", "剧集/{ep}/视频提示词.md",
            "manju-segments", 3, "段提示词") in docs


def test_engine_tool_loop_and_gate_and_cancel(tmp_path):
    import threading

    from app import engine
    from app.llm import Reply, ToolCall
    p = _disk_project(tmp_path)
    adapt = _adapted(1)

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
                        "path": "剧集/EP001/视频提示词.md",
                        "content": self.doc, "mode": "overwrite"})],
                    usage={"prompt": 100, "completion": 100})
            return Reply(text="写完了", usage={"prompt": 10,
                                              "completion": 10})

    r = engine.run_stage(p, "EP001", "manju-segments", "",
                         client=Fake(_segments_doc(adapt)), max_turns=10)
    assert r.ok, r.incomplete_reason or r.check_output
    # 缺句产出不标完成
    r2 = engine.run_stage(
        p, "EP001", "manju-segments", "",
        client=Fake(_segments_doc(adapt, drop_texts={_dlg(1, 2)})),
        max_turns=10, max_fix_rounds=0)
    assert not r2.ok
    # 取消不回滚已落盘内容
    before = (p.ep_dir("EP001") / "视频提示词.md").read_text(
        encoding="utf-8")
    ev = threading.Event()
    ev.set()
    r3 = engine.run_stage(p, "EP001", "manju-segments", "",
                          client=Fake("不该写入"), max_turns=10,
                          cancel_event=ev)
    assert r3.cancelled
    assert (p.ep_dir("EP001") / "视频提示词.md").read_text(
        encoding="utf-8") == before


def test_engine_direct_batches_and_continue(tmp_path):
    from app import engine
    from app.llm import Reply, ToolCall
    p = _disk_project(tmp_path)
    adapt = _adapted(1)
    blocks = _segment_blocks(adapt)

    est = engine.estimate_direct_stage(p, "EP001", "manju-segments")
    assert est and est["calls"] >= 1 and est["units"].endswith("段")
    assert est["cost_max_yuan"] >= est["cost_min_yuan"]

    class DirectFake:
        used_fallback = False
        used_degraded_vision = False

        def chat(self, messages, tools):
            card = messages[-1]["content"]
            idx = [int(n) for n in re.findall(r"- 段(\d+)｜场", card)]
            assert idx, card[:200]
            return Reply(text="\n".join(blocks[i] for i in idx),
                         usage={"prompt": 100, "completion": 100,
                                "cached": 0})

    r = engine.run_stage(p, "EP001", "manju-segments", "",
                         client=DirectFake())
    assert r.ok, r.incomplete_reason or r.check_output

    # 续写只补缺失：删掉最后一段，append 补回，已有段不重写
    last = max(blocks)
    doc = _segments_doc(adapt).replace(blocks[last], "")
    f = p.ep_dir("EP001") / "视频提示词.md"
    f.write_text(doc, encoding="utf-8")

    class ContinueFake:
        used_fallback = False
        used_degraded_vision = False

        def __init__(self):
            self.calls = 0

        def chat(self, messages, tools):
            self.calls += 1
            if self.calls == 1:
                return Reply(text="", tool_calls=[ToolCall(
                    id="1", name="write_file", arguments={
                        "path": "剧集/EP001/视频提示词.md",
                        "content": blocks[last], "mode": "append"})],
                    usage={"prompt": 100, "completion": 100})
            return Reply(text="补完了", usage={"prompt": 10,
                                              "completion": 10})

    r2 = engine.run_stage(p, "EP001", "manju-segments", "",
                          client=ContinueFake(), max_turns=10,
                          user_instruction="续写补齐：只补缺失段")
    assert r2.ok, r2.incomplete_reason or r2.check_output
    assert blocks[1].strip()[:60] in f.read_text(encoding="utf-8")


def test_muse_confirm_gate_segments(tmp_path):
    from app import node_queue
    p = _disk_project(tmp_path)
    adapt = _adapted(1)
    doc = p.ep_dir("EP001") / "视频提示词.md"
    doc.write_text(_segments_doc(adapt, drop_texts={_dlg(1, 4)}),
                   encoding="utf-8")
    task = {"id": "t1", "kind": "text",
            "params": {"stage": "manju-segments"},
            "status": "written_back",
            "target": {"path": "剧集/EP001/视频提示词.md"},
            "checker": {"no_check_stage": True}}
    with pytest.raises(Exception) as ei:
        node_queue._confirm_stage_task(p, "EP001", task)
    assert "台词" in str(ei.value)
    doc.write_text(_segments_doc(adapt), encoding="utf-8")
    node_queue._confirm_stage_task(p, "EP001", task)   # 同闸门通过

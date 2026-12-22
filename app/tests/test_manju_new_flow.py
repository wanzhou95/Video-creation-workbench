"""漫剧新流程第1a步：地基+①原著来源/混合拆集。

覆盖：章节界、超15分钟再拆、过短合并、无标题回落、引号对白计数、
场次打包、/manju 入口、manju10 标识、旧漫剧下线守卫、账号隔离/空账号、
勾选1-2集持久化与覆盖确认、前端五步壳（②第1b步/③段提示词/④设定图开放、⑤诚实未开放）。零费用。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient
from app.tests._adapter_src import adapter_source
from app.manju_plan import plan_episodes, estimate_seconds

ROOT = Path(__file__).resolve().parents[2]
ADAPTER = adapter_source()
INDEX = (ROOT / "app/web/index.html").read_text(encoding="utf-8")


def _lines(n, chars=60):
    return "\n".join(f"**甲**：{'台词内容测试' * (chars // 6)}" for _ in range(n))


def test_chapter_boundaries():
    text = "\n\n".join(f"第{i}章 标题{i}\n{_lines(30)}" for i in (1, 2, 3))
    plan = plan_episodes(text)
    assert plan["episode_count"] == 3
    assert [e["title"] for e in plan["episodes"]] == \
        ["第1章 标题1", "第2章 标题2", "第3章 标题3"]
    assert all(e["dialogue_lines"] == 30 for e in plan["episodes"])
    assert all(180 <= e["estimated_seconds"] <= 900 for e in plan["episodes"])
    assert plan["episodes"][0]["source_range"].startswith("原文第1–")


def test_oversize_chapter_splits_under_15min():
    text = f"第一章 长章\n" + "\n\n".join(_lines(10) for _ in range(9))
    plan = plan_episodes(text)
    assert plan["episode_count"] >= 2
    assert all(e["estimated_seconds"] <= 900 for e in plan["episodes"])
    assert sum(e["dialogue_lines"] for e in plan["episodes"]) == 90
    assert any("再拆" in " ".join(e["notes"]) for e in plan["episodes"])


def test_short_chapter_merges_with_next():
    text = f"第一章 短章\n{_lines(2)}\n\n第二章 正章\n{_lines(30)}"
    plan = plan_episodes(text)
    assert plan["episode_count"] == 1
    assert plan["episodes"][0]["chapters"] == ["第一章 短章", "第二章 正章"]
    assert any("跨章合并" in n for n in plan["episodes"][0]["notes"])


def test_no_heading_fallback_and_quote_dialogue():
    paras = ["他推开门。“你终于来了，我等了你整整三年。”她说。" * 3
             for _ in range(40)]
    plan = plan_episodes("\n\n".join(paras))
    assert "回落" in plan["source"]
    assert plan["episode_count"] >= 1
    assert plan["total_dialogue_lines"] == 120
    stats = estimate_seconds("“你好呀朋友。”")
    assert stats["dialogue_lines"] == 1 and stats["dialogue_chars"] >= 5


def test_scenes_pack_within_chapter():
    scenes = "\n\n".join(f"第{i}场 室内\n{_lines(10)}" for i in range(1, 7))
    plan = plan_episodes(f"第一章 开局\n{scenes}")
    assert plan["source"] == "按章节/场次标题拆分"
    assert plan["episode_count"] == 2
    assert all(len(e["unit_titles"]) == 3 for e in plan["episodes"])


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, web_common, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    users.create_user("alice", "alice-pass-1", "user")
    users.create_user("bob", "bob-pass-1", "user")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE", tmp_path / "sessions.json")
    monkeypatch.setattr(settings, "projects_root", tmp_path / "projects")
    return TestClient(main.app)


def _login(client, name):
    r = client.post("/api/login", json={"username": name,
                                        "password": f"{name}-pass-1"})
    assert r.status_code == 200, r.text


def test_manju_route_shell_and_unauth_api(client):
    home = client.get("/")
    manju = client.get("/manju")
    assert manju.status_code == 200 and manju.text == home.text
    assert client.get("/manju/").status_code == 200
    assert client.get("/api/projects").status_code == 401
    assert client.get("/adapter-manju.js").status_code == 200


def test_create_manju10_source_plan_selection_isolation(client):
    _login(client, "alice")
    # 空账号：列表为空不报错
    assert client.get("/api/projects").json() == []
    r = client.post("/api/projects", json={
        "id": "manju_new_1", "title": "新漫剧", "aspect": "16:9",
        "target_seconds": None, "form": "漫剧新流程", "note": ""})
    assert r.status_code == 201, r.text
    meta = r.json()
    assert meta["manju_drama"]["flow"] == "manju10"
    assert meta["seconds"] is None          # 手动时长默认空，不回落假秒数
    assert meta["title"] == "新漫剧" and meta["id"] == "manju_new_1"

    text = "\n\n".join(f"第{i}章 标题{i}\n{_lines(30)}" for i in (1, 2, 3))
    r = client.put("/api/projects/manju_new_1/manju/source",
                   json={"text": text, "filename": "原著.txt"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["plan"]["episode_count"] == 3
    assert body["selected_episodes"] == []
    assert "零费用" in body["message"]

    # 勾选 1-2 集持久化；3 集与不存在集拒绝
    r = client.put("/api/projects/manju_new_1/manju/selection",
                   json={"episodes": [1, 2]})
    assert r.status_code == 200 and r.json()["selected_episodes"] == [1, 2]
    assert client.put("/api/projects/manju_new_1/manju/selection",
                      json={"episodes": [1, 2, 3]}).status_code == 400
    assert client.put("/api/projects/manju_new_1/manju/selection",
                      json={"episodes": [9]}).status_code == 400
    got = client.get("/api/projects/manju_new_1/manju/source").json()
    assert got["selected_episodes"] == [1, 2]
    assert got["source_filename"] == "原著.txt"

    # 已有勾选时覆盖原文/重新规划须确认，不静默清勾选
    assert client.put("/api/projects/manju_new_1/manju/source",
                      json={"text": text}).status_code == 409
    assert client.post("/api/projects/manju_new_1/manju/plan",
                       json={}).status_code == 409
    r = client.post("/api/projects/manju_new_1/manju/plan",
                    json={"confirm_overwrite": True})
    assert r.status_code == 200 and r.json()["selected_episodes"] == []

    # 账号隔离：bob 看不到也读不到 alice 的项目
    client.post("/api/logout")
    _login(client, "bob")
    assert client.get("/api/projects").json() == []
    assert client.get("/api/projects/manju_new_1/manju/source").status_code == 404


def test_legacy_manju_rejected_and_only_notice(client, tmp_path):
    from app.config import settings
    root = settings.projects_root / "manju_old_1"
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps({
        "title": "旧漫剧", "owner": "alice",
        "creator_authority": {"production_profile": {"choices": {"form": "二维动态漫"}}},
        "format": {"aspect_ratio": "16:9"}}, ensure_ascii=False), encoding="utf-8")
    _login(client, "alice")
    meta = client.get("/api/projects/manju_old_1").json()
    assert meta["manju_drama"] == {}        # 存量旧项目无新标记（前端只给下线提示）
    r = client.get("/api/projects/manju_old_1/manju/source")
    assert r.status_code == 400 and "旧漫剧" in r.json()["detail"]
    # 旧 form 不许新建、不许改型成旧 form；原样改标题允许，改成新流程写标记
    r = client.post("/api/projects", json={"id": "manju_old_2", "title": "旧",
                                           "form": "二维动态漫"})
    assert r.status_code == 400 and "已下线" in r.json()["detail"]
    assert not (settings.projects_root / "manju_old_2").exists()
    r = client.patch("/api/projects/manju_old_1",
                     json={"title": "旧漫剧改名", "form": "二维动态漫"})
    assert r.status_code == 200, r.text
    r = client.put("/api/projects/manju_old_1/form", params={"form": "国漫二次元"})
    assert r.status_code == 400 and "已下线" in r.json()["detail"]
    r = client.patch("/api/projects/manju_old_1", json={"form": "漫剧新流程"})
    assert r.status_code == 200 and r.json()["manju_drama"]["flow"] == "manju10"


def test_frontend_manju_mode_and_steps():
    assert r"const MANJU_MODE = /^\/manju\/?$/.test(location.pathname);" in ADAPTER
    assert "(MANJU_MODE ? 'manju' : null)" in ADAPTER
    assert "if (MANJU_MODE) return isManju10Project(p);" in ADAPTER
    assert "async function manjuLanding()" in ADAPTER
    assert "else if (MANJU_MODE) manjuLanding(); else reload();" in ADAPTER
    assert "items = items.filter(t => t.flow === 'manju10')" in ADAPTER
    assert "FORM_OPTIONS.filter(o => o.form === '漫剧新流程')" in ADAPTER
    assert "还没有漫剧项目" in ADAPTER
    # 五步步名 + ②③④⑤已开放
    assert "const MANJU_STEPS = ['原著来源', '改编剧本', '段提示词', '设定图', '逐段生成']" in ADAPTER
    assert "function s5ManjuNew(p)" in ADAPTER and "⑤逐段生成（未开放）" not in ADAPTER
    assert "function s2ManjuNew(p)" in ADAPTER
    assert "else if (step === 2) h += s2ManjuNew(p);" in ADAPTER
    assert "预览 diff 后保存原文（零费用）" in ADAPTER
    assert "一次最多勾选 2 集" in ADAPTER
    # 主页面漫剧入口带 /manju 单独打开链接；旧七步页面已删除
    assert 'href="/manju"' in INDEX
    assert "J_STEPS" not in INDEX and "J_STEPS" not in ADAPTER
    assert "function s1Manju(p)" not in INDEX
    assert "function s2Manju(p)" not in INDEX
    assert "旧流程·二维动态漫" not in ADAPTER          # 新建无旧类型选项
    assert "{ label: '🎭 漫剧（五步）', form: '漫剧新流程' }" in ADAPTER
    assert "sManjuLegacyRemoved" in ADAPTER              # 旧项目只给下线提示
    assert "旧漫剧（已下线）" in ADAPTER
    assert "studioPage !== 'manju' || isManju10Project(p)" in ADAPTER  # 选择器只列 manju10
    assert "key !== 'manju' || isManju10Project(p)" in ADAPTER         # 列表漫剧组只含 manju10
    assert "bindNovel" not in ADAPTER and "__uploadNovel" not in ADAPTER
    assert "novel-analyze" not in ADAPTER.split("STEP_STAGE")[1].split("};")[0]
    # 民宿/商品入口不受影响
    assert "{ label: '🏠 民宿 / 实拍宣传片', form: '实拍' }" in ADAPTER
    assert "{ label: '🛒 商品短剧', form: '商品短剧' }" in ADAPTER
    assert 'src="adapter-manju.js?v=' in INDEX


def test_frontend_manju_segments_step3():
    """③段提示词前端守卫：逐集tab/状态/②未完成禁用/生成续写/警告恢复/
    手动预览保存/契约字段引用；③④未开放文案移除，⑤仍诚实未开放。"""
    assert "function s3ManjuNew(p)" in ADAPTER
    assert "if (step === 3) return s3ManjuNew(p);" in ADAPTER
    assert "③段提示词（未开放）" not in ADAPTER
    assert "③段提示词 →" in ADAPTER
    assert "④设定图（未开放）" not in ADAPTER
    assert "④设定图 →" in ADAPTER
    assert "function s4ManjuNew(p)" in ADAPTER
    # 契约端点与字段
    assert "/manju/segments" in ADAPTER
    assert "/manju/segments/' + ep.episode + '/preview'" in ADAPTER
    assert "/manju/segments/' + ep.episode + '/doc'" in ADAPTER
    assert "/manju/segments/' + ep.episode + '/instruction'" in ADAPTER
    for field in ("selected_episodes", "adapt_status", "stale_reason",
                  "segment_count", "total_seconds", "dialogue",
                  "warnings", "instruction", "doc", "mtime", "plan",
                  "dialogue_count", "can_save", "diagnosis", "errors",
                  "expected_mtime"):
        assert field in ADAPTER, field
    # 状态文案 + 单位 + 台词覆盖
    for label in ("未生成", "未完成", "已完成", "已过期"):
        assert label in ADAPTER
    assert "段·共" in ADAPTER and "秒 · 台词" in ADAPTER
    assert "台词覆盖" in ADAPTER
    # ②未完成：引导回② + 生成禁用说明（非死按钮）
    assert "②改编剧本尚未完成" in ADAPTER
    assert "回②完成改编" in ADAPTER
    assert "②未完成，生成禁用：先回②完成改编" in ADAPTER
    assert "genDisabled" in ADAPTER
    # 生成/重新生成/续写补齐走通用 runStage，stage 与 ep 正确
    assert "runStage('manju-segments'" in ADAPTER
    assert "{ ep: epId, instruction: runInstruction, skipConfirm: true }" in ADAPTER
    assert "续写补齐（只补缺失）" in ADAPTER
    assert "ep.status === 'incomplete' && missing.length > 0" in ADAPTER
    assert "已取消，未触发生成" in ADAPTER
    # 模型选择器复用② settings 并标注实际模型
    assert 'id="manjuSegTextModel"' in ADAPTER
    assert "/manju/settings" in ADAPTER
    assert "文本模型（③分段实际使用，与②同一设置）" in ADAPTER
    # 确认框：集/模型/台词句数/预估段数总秒/费用区间口径/覆盖警告
    assert "预计费用区间" in ADAPTER and "平台流水为准" in ADAPTER
    assert "费用熔断" in ADAPTER
    assert "重新生成将覆盖" in ADAPTER
    # 警告/缺句逐条 + 恢复入口（续写/回②/手动编辑）
    assert "data-manju-seg-action" in ADAPTER
    for act in ("'continue'", "'back2'", "'edit'"):
        assert act in ADAPTER
    assert "缺失台词" in ADAPTER
    # 手动路径：预览在保存前、不可保存拒绝、无强制保存、编辑绑定项目+集
    assert "保存前必先解析预览" in ADAPTER
    assert "无强制保存" in ADAPTER
    assert "仍要保存" not in ADAPTER.split("function s3ManjuNew")[1]
    assert "_stashManjuSegEdits" in ADAPTER
    assert "_manjuSeg.pid + ':' + ep.episode" in ADAPTER
    assert "expected_mtime: ep.mtime || null" in ADAPTER
    assert 'id="manjuSegFile"' in ADAPTER and ".txt,.md" in ADAPTER
    # 空状态回①、回②/进④、步条③完成态同步、脚本版本号
    assert "回①勾选集" in ADAPTER
    assert "jump(\\'manju\\',2)" in ADAPTER and "jump(\\'manju\\',4)" in ADAPTER
    assert "_syncManjuSegStepBar" in ADAPTER
    assert 'src="adapter-manju.js?v=20261222-manju-rewrite1"' in INDEX

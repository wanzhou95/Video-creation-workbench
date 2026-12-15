"""步骤不设门禁回归（2026-12-15 用户要求）：任意一步可直接打开，
只在生成时校验前置，缺什么提示去对应步骤补；后端同步拦截不建任务不计费。

覆盖：前端 jump/studioHead 无锁定、pdStepNav 下一步直跳、生成前置
提示+跳转接线；后端 drama10 ②③④⑤ 与其他工作室阶段缺前置返回可读
错误且不建 Muse 任务；前置补齐后生成正常走原路径（mock）。
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient

WEB = Path(__file__).resolve().parent.parent / "web"
INDEX = WEB / "index.html"
ADAPTER = WEB / "adapter.js"


# ---------- 前端：步骤无门禁 ----------

def test_no_step_gating_in_index():
    html = INDEX.read_text(encoding="utf-8")
    # 旧门禁逻辑不得回归：无 frontier/furthest/maxStep 锁定、无置灰、无拦截跳转
    assert "const furthest = done.reduce" not in html
    assert "const locked = s > maxStep" not in html
    assert "已跳到待完成步" not in html
    assert "opacity:.38" not in html
    # jump 直接打开任意步（仅钳制步号范围）
    assert "步骤不设门禁：任意一步可直接打开" in html
    assert "showPage(k); state.step[k]=step; render();" in html
    # 步骤条每一步都可点，✓/过期/当前步视觉状态保留
    assert "onclick=\"jump(\\''+k+'\\','+s+')\"" in html
    assert "●过期" in html
    assert "(done[i]?'✓':s)" in html


def test_pd_step_nav_next_direct_jump():
    js = ADAPTER.read_text(encoding="utf-8")
    assert "当前步还没完成" not in js
    assert "next.onclick = () => jump('product', step + 1);" in js
    assert "prev.onclick = () => jump('product', step - 1);" in js


def test_frontend_prereq_dialog_wiring():
    js = ADAPTER.read_text(encoding="utf-8")
    # 生成入口先校验前置，缺失弹提示并可一键跳对应步骤
    assert "async function checkStagePrereq(stage)" in js
    assert "const pre = await checkStagePrereq(stage);" in js
    assert "if (pre) return showPrereqDialog(pre);" in js
    assert "title: '还缺前置内容'" in js
    assert "okText: '去' + pre.stepLabel + '补齐'" in js
    # 商品短剧②③与民宿/漫剧阶段的前置口径
    for frag in ("生成植入版剧本需要①原剧本", "还缺产品信息",
                 "生成段提示词需要②植入版剧本", "生成原剧本需要输入",
                 "生成视觉设定需要③剧本", "生成分镜需要④视觉设定",
                 "生成视频提示词需要⑤分镜"):
        assert frag in js, frag
    # ④缺商品图去①、⑤缺设定图点名去④、空状态有跳转按钮
    assert "还缺商品图：产品图必须用上传原图" in js
    assert "还缺设定图：" in js
    assert 'id="pdGoStep3"' in js and 'id="pdGoStep4"' in js
    # 缺图段生成按钮不再 disabled 置灰（点了给提示+跳转）
    assert "${s.missing.length ? 'disabled' : ''}" not in js


def test_left_nav_order_product_before_nodes_and_muse():
    adapter = ADAPTER.read_text(encoding="utf-8")
    assert "document.querySelector('.nav-item[data-nav=\"product\"]')\n        || document.querySelector('.nav-item[data-nav=\"manju\"]')" in adapter
    assert "['nodes', 'muse-auto'].forEach(nav => {" in adapter


# ---------- 后端：生成缺前置拦截 ----------

@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, media, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    monkeypatch.setattr(main, "_SESSIONS_FILE", tmp_path / "sessions.json")
    root = tmp_path / "projects"
    root.mkdir()
    monkeypatch.setattr(settings, "projects_root", root)
    monkeypatch.setattr(settings, "app_data_dir", tmp_path / "data")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    c = TestClient(main.app)
    r = c.post("/api/login", json={"username": "boss", "password": "boss-pass-1"})
    assert r.status_code == 200, r.text
    return c, tmp_path


def _mk_drama(c, pid="nav_drama"):
    r = c.post("/api/projects", json={"id": pid, "title": "步骤导航测试",
                                     "aspect": "16:9", "target_seconds": 600,
                                     "form": "商品短剧"})
    assert r.status_code == 201, r.text
    assert c.put(f"/api/projects/{pid}/nodes/suite",
                 json={"model": "muse"}).status_code == 200
    return pid


def _task_count(tmp, pid):
    d = tmp / "projects" / pid / "剧集" / "EP001" / ".muse-tasks"
    return len(list(d.glob("*.json"))) if d.is_dir() else 0


def test_drama_stage_prereq_blocks_without_task(env):
    c, tmp = env
    pid = _mk_drama(c)
    base = f"/api/projects/{pid}"
    # ①无灵感无参考视频
    r = c.post(f"{base}/run/script-source")
    assert r.status_code == 400 and "①剧本来源" in r.json()["detail"]
    # ②缺原剧本 -> 去①
    r = c.post(f"{base}/run/product-implant")
    assert r.status_code == 400 and "①原剧本" in r.json()["detail"]
    # ③缺植入版剧本 -> 去②
    r = c.post(f"{base}/run/segment-prompts")
    assert r.status_code == 400 and "②植入版剧本" in r.json()["detail"]
    assert _task_count(tmp, pid) == 0
    # 补原剧本但没填产品名 -> 提示在本步补产品信息
    ep = tmp / "projects" / pid / "剧集" / "EP001"
    (ep / "原剧本.md").write_text("# 原剧本\n\n女主在便利店夜班，故事开始。\n",
                                  encoding="utf-8")
    r = c.post(f"{base}/run/product-implant")
    assert r.status_code == 400 and "产品信息" in r.json()["detail"]
    assert _task_count(tmp, pid) == 0
    # 补齐产品名后正常建 Muse 任务（¥0 mock 路径）
    c.put(f"{base}/product-drama/settings",
          json={"product": {"name": "测试纸巾", "selling_points": "吸水",
                            "price": "9.9"}})
    r = c.post(f"{base}/run/product-implant")
    assert r.status_code == 202 and r.json()["suite"] == "muse", r.text
    assert _task_count(tmp, pid) == 1


def test_drama_assets_segments_splice_prereq(env):
    c, tmp = env
    from tests.test_product_drama_segments import DOC
    pid = _mk_drama(c)
    base = f"/api/projects/{pid}"
    ep = tmp / "projects" / pid / "剧集" / "EP001"
    # ④无段提示词 -> 去③
    r = c.post(f"{base}/product-drama/assets/generate", json={})
    assert r.status_code == 400 and "③段提示词" in r.json()["detail"]
    # ⑤无段 -> 一键全部/拼接都提示去③
    r = c.post(f"{base}/product-drama/segments/generate-all", json={})
    assert r.status_code == 400 and "③段提示词" in r.json()["detail"]
    r = c.post(f"{base}/product-drama/splice")
    assert r.status_code == 400 and "③段提示词" in r.json()["detail"]
    # 有段提示词（含产品图素材）但没上传商品图 -> ④整批拦下去①，不建任务
    (ep / "视频提示词.md").write_text(DOC, encoding="utf-8")
    r = c.post(f"{base}/product-drama/assets/generate", json={})
    assert r.status_code == 400 and "①" in r.json()["detail"]
    assert "商品图" in r.json()["detail"]
    assert _task_count(tmp, pid) == 0
    # ⑤段缺设定图：一键全部点名缺图去④；单段同样
    r = c.post(f"{base}/product-drama/segments/generate-all", json={})
    assert r.status_code == 400 and "④设定图" in r.json()["detail"]
    assert ".jpg" in r.json()["detail"] or ".png" in r.json()["detail"]
    r = c.post(f"{base}/product-drama/segments/1/generate", json={})
    assert r.status_code == 400 and "④" in r.json()["detail"]
    assert _task_count(tmp, pid) == 0


def test_other_studio_stage_prereq(env):
    c, tmp = env
    r = c.post("/api/projects", json={"id": "nav_minsu", "title": "民宿导航测试",
                                     "aspect": "16:9", "target_seconds": 60,
                                     "form": "实拍"})
    assert r.status_code == 201, r.text
    assert c.put("/api/projects/nav_minsu/nodes/suite",
                 json={"model": "muse"}).status_code == 200
    base = "/api/projects/nav_minsu"
    for stage, frag in (("assets", "③剧本"), ("storyboard", "③剧本"),
                        ("video-prompts", "⑤分镜"), ("write", "①")):
        r = c.post(f"{base}/run/{stage}")
        assert r.status_code == 400 and frag in r.json()["detail"], (stage, r.text)
    assert _task_count(tmp, "nav_minsu") == 0
    # 补剧本后④可生成；⑤分镜仍缺视觉设定 -> 去④
    ep = tmp / "projects" / "nav_minsu" / "剧集" / "EP001"
    (ep / "剧本.md").write_text("# EP001 剧本\n\n场1 民宿大堂，清晨迎客。\n",
                                encoding="utf-8")
    r = c.post(f"{base}/run/storyboard")
    assert r.status_code == 400 and "④视觉设定" in r.json()["detail"]
    r = c.post(f"{base}/run/assets")
    assert r.status_code == 202 and r.json()["suite"] == "muse", r.text

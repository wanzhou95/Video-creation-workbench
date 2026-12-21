"""/short 独立路由：同一 index.html + 前端 short 模式，只保留商品短剧工作室。

覆盖：路由返回与主页面同源、未登录页面壳可下发而 API 仍 401（弹登录卡）、
模式标记/路由守卫/项目与回收站只列 drama10/新建锁定商品短剧、主页面入口不受影响。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient
from app.tests._adapter_src import adapter_source

ROOT = Path(__file__).resolve().parents[2]
ADAPTER = adapter_source()
INDEX = (ROOT / "app/web/index.html").read_text(encoding="utf-8")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, web_common, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE", tmp_path / "sessions.json")
    monkeypatch.setattr(settings, "projects_root", tmp_path / "projects")
    return TestClient(main.app)


def test_short_route_serves_same_shell_as_home(client):
    home = client.get("/")
    short = client.get("/short")
    assert home.status_code == 200 and short.status_code == 200
    assert short.text == home.text          # 同一 index.html，不复制页面
    assert client.get("/short/").status_code == 200
    # 相对路径引 adapter.js：/short 下解析为 /adapter.js，仍可达
    assert 'src="adapter-init.js?v=' in short.text
    assert 'src="adapter-core.js?v=' in short.text
    assert client.get("/adapter-init.js").status_code == 200


def test_short_unauthenticated_shell_but_api_401(client):
    # 与主页面一致：页面壳下发，API 未登录 401 -> 前端弹应用内登录卡
    assert client.get("/short").status_code == 200
    assert client.get("/api/projects").status_code == 401
    # 登录后同一 session 在 /short 下可用（账号隔离口径不变）
    assert client.post("/api/login",
                       json={"username": "boss", "password": "boss-pass-1"}).status_code == 200
    assert client.get("/api/projects").status_code == 200


def test_short_mode_markers_and_guard():
    assert r"const SHORT_MODE = /^\/short\/?$/.test(location.pathname);" in ADAPTER
    assert "window.__SHORT_MODE__ = SHORT_MODE;" in ADAPTER
    # 路由守卫：非 projects/product 一律回项目列表，跳不去其他工作室
    assert "if (STUDIO_MODE && id !== 'projects' && id !== STUDIO_MODE) id = 'projects';" in ADAPTER
    # 节点工作台/Muse 自动运行入口在 short/video 不建、直调也拦
    assert ADAPTER.count("if (STUDIO_MODE || VIDEO_MODE) return;") == 2
    assert "本页只有单个工作室，节点工作台请回主页面" in ADAPTER
    # 左导航只留 projects/product，移动 tab 只留项目/商品短剧
    assert "if (!['projects', 'product'].includes(n.dataset.nav)) n.style.display = 'none';" in ADAPTER
    # 落地：drama10 项目直进五步，否则项目列表；登录成功重新落地
    assert "async function shortLanding()" in ADAPTER
    assert "else if (SHORT_MODE) shortLanding(); else if (MINSU_MODE) minsuLanding(); else if (MANJU_MODE) manjuLanding(); else reload();" in ADAPTER
    assert "else if (SHORT_MODE) shortLanding();\nelse if (MINSU_MODE) minsuLanding();\n" in ADAPTER


def test_short_projects_only_drama10_and_new_locked():
    assert "if (STUDIO_MODE) list = list.filter(studioModeProject);" in ADAPTER
    assert "if (SHORT_MODE) return isDrama10Project(p);" in ADAPTER
    assert "studioModeProject(p)" in ADAPTER                        # 换项目选择器
    assert "items = items.filter(t => t.flow === 'drama10')" in ADAPTER  # 回收站
    assert "SHORT_MODE ? [['product', '🛒 商品短剧工作室']]" in ADAPTER
    # 新建直接商品短剧（后端据此建 drama10）且类型下拉只剩这一项
    assert "_openProjectForm(null, STUDIO_MODE || undefined)" in ADAPTER
    assert "FORM_OPTIONS.filter(o => o.form === '商品短剧')" in ADAPTER
    # 空状态（新账号无 drama10 项目）有明确文案，不误报后端断连
    assert "还没有商品短剧项目" in ADAPTER


def test_main_page_unaffected():
    # 主页面入口都在，short 隐藏全靠模式标记，主页面不走守卫
    for nav in ('data-nav="home"', 'data-nav="canvas"', 'data-nav="assets"',
                'data-nav="minsu"', 'data-nav="manju"', 'data-nav="history"'):
        assert nav in INDEX
    assert "injectProductTab" in ADAPTER and "ensureNodePage" in ADAPTER


def test_trash_meta_carries_flow_for_short_filter(tmp_path):
    from app import main, web_common
    d = tmp_path / "gone__20261215"
    d.mkdir()
    (d / "short-drama.json").write_text(json.dumps(
        {"title": "旧短剧", "form": "商品短剧",
         "product_drama": {"flow": "drama10"}}, ensure_ascii=False), encoding="utf-8")
    meta = main._trash_item_meta(d)
    assert meta["form"] == "商品短剧" and meta["flow"] == "drama10"


def test_short_mode_buttons_enlarged_scoped():
    # /short 按钮放大样式只挂 body.short-mode 作用域，主页面按钮口径不变
    assert "body.short-mode .btn{" in INDEX
    assert "body.short-mode .btn-sm{" in INDEX
    assert "body.short-mode .btn-primary{" in INDEX
    assert "body.short-mode .btn-ghost{" in INDEX
    assert "body.short-mode .steps .st{" in INDEX
    assert "body.short-mode .studio-head select" in INDEX
    assert "body.short-mode .nav-item{" in INDEX
    assert "body.short-mode input[type=file]::file-selector-button" in INDEX
    # 放大数值：主按钮 15.5px/46px 热区，小按钮 14.5px/42px
    assert "font-size:15.5px;font-weight:700;min-height:46px" in INDEX
    assert "font-size:14.5px;min-height:42px" in INDEX
    # 禁用态仍可辨、窄屏不溢出
    assert "body.short-mode .btn:disabled{" in INDEX
    assert "@media (max-width:640px)" in INDEX
    # 主页面原按钮样式未被改动（无作用域的 .btn 仍是 13.5px）
    assert ".btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;padding:10px 16px;border-radius:11px;font-size:13.5px" in INDEX
    # short-mode 类只在 /short 由前端添加，主页面不加
    assert "document.body.classList.add('short-mode');" in ADAPTER

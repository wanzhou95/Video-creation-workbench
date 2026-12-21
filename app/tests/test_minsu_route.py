"""/minsu 独立路由 + 工作室单独入口↗（架构拆分3b顺带，用户已批准）。

覆盖：/minsu 与主页面同壳、未登录壳下发而 API 401、模式标记/守卫/
项目与回收站只列民宿/新建锁定实拍、民宿与商品 nav 右侧常驻↗新标签
单独打开（漫剧不做）、主页面入口不受影响。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient
from app.tests._adapter_src import adapter_source, adapter_files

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


def test_minsu_route_serves_same_shell_as_home(client):
    home = client.get("/")
    minsu = client.get("/minsu")
    assert home.status_code == 200 and minsu.status_code == 200
    assert minsu.text == home.text          # 同一 index.html，不复制页面
    assert client.get("/minsu/").status_code == 200
    # 3b 分段 script 相对路径在 /minsu 下仍可达，canvas3 最后
    assert 'src="adapter-projects.js?v=20261221-dur"' in minsu.text
    assert 'src="adapter-creation.js?v=20261221-dur"' in minsu.text
    assert adapter_files() == ["adapter-core.js", "adapter-confirm.js",
                               "adapter-account.js", "adapter-projects.js",
                               "adapter-creation.js", "adapter-cost.js",
                               "adapter-video.js", "adapter-pd-segcards.js",
                               "adapter-pd-assets.js", "adapter-muse-queue.js",
                               "adapter-nodes.js", "adapter-studio-common.js",
                               "adapter-pd-steps.js", "adapter-parse-load.js",
                               "adapter-scenes-boot.js", "adapter-init.js"]
    assert client.get("/adapter-projects.js").status_code == 200
    assert client.get("/adapter-creation.js").status_code == 200


def test_minsu_unauthenticated_shell_but_api_401(client):
    assert client.get("/minsu").status_code == 200
    assert client.get("/api/projects").status_code == 401
    assert client.post("/api/login",
                       json={"username": "boss", "password": "boss-pass-1"}).status_code == 200
    assert client.get("/api/projects").status_code == 200


def test_minsu_mode_markers_and_guard():
    assert r"const MINSU_MODE = /^\/minsu\/?$/.test(location.pathname);" in ADAPTER
    assert "window.__MINSU_MODE__ = MINSU_MODE;" in ADAPTER
    assert "const STUDIO_MODE = SHORT_MODE ? 'product' : (MINSU_MODE ? 'minsu' : null);" in ADAPTER
    # 路由守卫与节点/Muse 入口守卫按 STUDIO_MODE 走，/minsu 跳不去其他工作室
    assert "if (STUDIO_MODE && id !== 'projects' && id !== STUDIO_MODE) id = 'projects';" in ADAPTER
    assert ADAPTER.count("if (STUDIO_MODE || VIDEO_MODE) return;") == 2
    # 左导航只留 projects/minsu，移动 tab 只留项目/民宿
    assert "if (!['projects', 'minsu'].includes(n.dataset.nav)) n.style.display = 'none';" in ADAPTER
    assert "document.body.classList.add('minsu-mode');" in ADAPTER
    # 落地：民宿项目直进工作室，否则项目列表；登录成功重新落地
    assert "async function minsuLanding()" in ADAPTER
    assert "else if (MINSU_MODE) minsuLanding(); else reload();" in ADAPTER


def test_minsu_projects_only_minsu_and_new_locked():
    assert "if (MINSU_MODE) return studioOfForm(p && p.form) === 'minsu';" in ADAPTER
    assert "if (STUDIO_MODE) list = list.filter(studioModeProject);" in ADAPTER
    assert "items = items.filter(t => studioOfForm(t.form) === 'minsu')" in ADAPTER  # 回收站
    assert ": MINSU_MODE ? [['minsu', '🏠 民宿工作室']]" in ADAPTER
    # 新建直接民宿（实拍）且类型下拉只剩这一项
    assert "_openProjectForm(null, STUDIO_MODE || undefined)" in ADAPTER
    assert "FORM_OPTIONS.filter(o => o.form === '实拍')" in ADAPTER
    assert "还没有民宿项目" in ADAPTER


def test_studio_open_links_resident_new_tab():
    # 民宿↗在 index 静态 nav，商品↗在 adapter 动态 nav；常驻不藏菜单、新标签、链接可复制
    assert '<a class="nav-open" href="/minsu" target="_blank" rel="noopener"' in INDEX
    assert '<a class="nav-open" href="/short" target="_blank" rel="noopener"' in ADAPTER
    # 点↗不触发当前页 nav 跳转（点名称才在当前工作台进入）
    assert INDEX.count('onclick="event.stopPropagation()"') >= 1
    assert 'onclick="event.stopPropagation()">↗</a>' in ADAPTER
    # 漫剧等新流程，本刀不做单独入口
    assert 'href="/manju"' not in INDEX and 'href="/manju"' not in ADAPTER
    # 单独入口页内不再显示↗（已在单独页）
    assert "body.short-mode .nav-open,body.minsu-mode .nav-open{display:none}" in INDEX
    # 主页面三工作室入口都在
    for nav in ('data-nav="minsu"', 'data-nav="manju"'):
        assert nav in INDEX

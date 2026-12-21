"""商品短剧①②③文档点击编辑/空白粘贴保存（2026-12-16 用户原话
「提示词这里要点击进去能够修改的」「空白的时候也能点击直接复制全部剧本进去」）：
空文档粘贴整份保存落盘同源文档、下游 mtime 标过期、保存后前置校验认粘贴文档、
空内容保存拦截不覆盖、expected_mtime 冲突 409、③保存前预览解析 0 段可检出、
付费禁用账号可编辑保存、前端点击编辑/空状态粘贴/未保存提醒接线。tmp mock，不计费。"""
import os
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient
from app.tests._adapter_src import adapter_source

WEB = Path(__file__).resolve().parent.parent / "web"

SCRIPT = ("# 《粘贴的原剧本》\n\n## 第1场｜街道 · 开场\n\n小林：你好，这段台词足够长。\n\n"
          "## 第2场｜店里 · 转折\n\n老板：欢迎光临，这段台词也足够长。\n")
PROMPTS = ("# 视频提示词\n\n## 通用负向词（每段都带）\n\n```\nno watermark\n```\n\n"
           "## 段 1｜场 1｜街道 · 开场\n\n"
           "**上传素材**：图 1 = `01_小林.jpg`（小林）\n\n"
           "```\n人物形象参考图1。分镜1（0-11.8s）：中景，小林走进街道。\n```\n")


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, web_common, media, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    users.create_user("alice", "alice-pass", "user")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE", tmp_path / "sessions.json")
    root = tmp_path / "projects"
    root.mkdir()
    monkeypatch.setattr(settings, "projects_root", root)
    monkeypatch.setattr(settings, "app_data_dir", tmp_path / "data")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    c = TestClient(main.app)
    assert c.post("/api/login", json={"username": "boss",
                                      "password": "boss-pass-1"}).status_code == 200
    r = c.post("/api/projects", json={"id": "edit_drama", "title": "编辑粘贴测试",
                                      "aspect": "9:16", "target_seconds": 600,
                                      "form": "商品短剧"})
    assert r.status_code == 201, r.text
    return c, tmp_path


def _ep(tmp):
    return tmp / "projects" / "edit_drama" / "剧集" / "EP001"


def _save(c, name, content, mtime=0, pid="edit_drama"):
    return c.put(f"/api/projects/{pid}/nodes/text", params={"ep": "EP001"},
                 json={"name": name, "content": content, "expected_mtime": mtime})


def test_empty_doc_paste_save_and_downstream_stale(env):
    c, tmp = env
    ep = _ep(tmp)
    ep.mkdir(parents=True, exist_ok=True)
    # 下游已有产物（mtime 设旧）：粘贴保存新原剧本后标过期不删除
    old = time.time() - 3600
    for name in ("剧本.md", "视频提示词.md"):
        (ep / name).write_text("# 下游旧产物\n内容足够长的一段文字。\n", encoding="utf-8")
        os.utime(ep / name, (old, old))
    assert not (ep / "原剧本.md").exists()  # 空白状态
    r = _save(c, "原剧本.md", SCRIPT, mtime=0)
    assert r.status_code == 200, r.text
    assert (ep / "原剧本.md").read_text(encoding="utf-8") == SCRIPT
    assert (ep / "剧本.md").exists() and (ep / "视频提示词.md").exists()
    from app import main, web_common
    from app import nodes as node_layer
    stale = node_layer.stage_stale_map(main._project("edit_drama"), "EP001")
    assert stale["product-implant"]["stale"] is True
    assert stale["segment-prompts"]["stale"] is True
    # 粘贴保存后②前置校验认这份文档（只剩产品信息未填）
    assert "产品信息" in (main._stage_prereq_error(
        main._project("edit_drama"), "EP001", "product-implant") or "")


def test_edit_save_prompts_and_zero_segment_preview(env):
    c, tmp = env
    ep = _ep(tmp)
    ep.mkdir(parents=True, exist_ok=True)
    # ③空白粘贴整份段提示词保存落盘
    r = _save(c, "视频提示词.md", PROMPTS, mtime=0)
    assert r.status_code == 200, r.text
    assert (ep / "视频提示词.md").read_text(encoding="utf-8") == PROMPTS
    # 保存前预览解析：正常提示词段数>0，乱写内容 0 段可检出（前端据此警告确认）
    pv = c.post("/api/projects/edit_drama/product-drama/segment-prompts/preview-upload",
                files={"file": ("视频提示词.md", PROMPTS.encode("utf-8"),
                                "text/markdown")}).json()
    assert pv["segment_count"] == 1 and pv["can_import"] is True
    pv0 = c.post("/api/projects/edit_drama/product-drama/segment-prompts/preview-upload",
                 files={"file": ("视频提示词.md", "随手写的没有段标题".encode("utf-8"),
                                 "text/markdown")}).json()
    assert pv0["segment_count"] == 0 and pv0["can_import"] is False


def test_empty_save_rejected_without_overwrite(env):
    c, tmp = env
    ep = _ep(tmp)
    ep.mkdir(parents=True, exist_ok=True)
    (ep / "剧本.md").write_text(SCRIPT, encoding="utf-8")
    mtime = int((ep / "剧本.md").stat().st_mtime)
    for content in ("", "   \n\n  "):
        r = _save(c, "剧本.md", content, mtime=mtime)
        assert r.status_code == 400, r.text
        assert "空" in r.json()["detail"]
    assert (ep / "剧本.md").read_text(encoding="utf-8") == SCRIPT


def test_mtime_conflict_rejected(env):
    c, tmp = env
    ep = _ep(tmp)
    ep.mkdir(parents=True, exist_ok=True)
    (ep / "原剧本.md").write_text(SCRIPT, encoding="utf-8")
    mtime = int((ep / "原剧本.md").stat().st_mtime)
    r = _save(c, "原剧本.md", SCRIPT + "\n改了一行。\n", mtime=mtime - 100)
    assert r.status_code == 409, r.text
    assert (ep / "原剧本.md").read_text(encoding="utf-8") == SCRIPT
    # mtime 对得上时整篇编辑保存成功（剧本类文档不走字段白名单吞改动）
    r = _save(c, "原剧本.md", SCRIPT + "\n改了一行。\n", mtime=mtime)
    assert r.status_code == 200, r.text
    assert (ep / "原剧本.md").read_text(encoding="utf-8").endswith("改了一行。\n")


def test_paid_disabled_user_can_edit_save(env):
    c, tmp = env
    c.post("/api/logout")
    assert c.post("/api/login", json={"username": "alice",
                                      "password": "alice-pass"}).status_code == 200
    r = c.post("/api/projects", json={"id": "alice_edit", "title": "alice短剧",
                                      "aspect": "9:16", "target_seconds": 600,
                                      "form": "商品短剧"})
    assert r.status_code == 201, r.text
    c.post("/api/logout")
    c.post("/api/login", json={"username": "boss", "password": "boss-pass-1"})
    assert c.put("/api/admin/users/alice/paid",
                 json={"paid_enabled": False}).status_code == 200
    c.post("/api/logout")
    c.post("/api/login", json={"username": "alice", "password": "alice-pass"})
    r = _save(c, "原剧本.md", SCRIPT, mtime=0, pid="alice_edit")
    assert r.status_code == 200, r.text


def test_frontend_click_edit_wiring():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    js = adapter_source()
    # ①②③共用可点击编辑面板：编辑按钮/空状态粘贴区/编辑器/保存取消
    assert "function pdDocPanel" in html
    assert "data-pd-doc-panel" in html and "data-pd-doc-edit" in html
    assert "data-pd-doc-editor" in html and "data-pd-doc-text" in html
    assert "data-pd-doc-save" in html and "data-pd-doc-cancel" in html
    assert "点击这里粘贴全部" in html and "粘贴/编辑" in html
    assert "保存后即可进下一步" in html
    # 接线：进入编辑拉全文、保存走 nodes/text 带 expected_mtime、空拦截、0 段警告
    assert "function bindPdDocEditor" in js
    assert "bindPdDocEditor(root, ep)" in js
    assert "/nodes/text?ep=" in js and "expected_mtime: _pdDocEdit.mtime" in js
    assert "内容为空，已拦截" in js
    assert "解析不到段落" in js and "preview-upload?ep=" in js
    # 未保存提醒：取消/切步/关页面；编辑中刷新不冲掉、外部写回提示二选一
    assert "放弃未保存改动" in js and "有未保存改动" in js
    assert "beforeunload" in js
    assert "已更新" in js and "载入新版" in js and "保留编辑" in js
    # 节点文本空状态粘贴提示 + 空保存拦截同口径
    assert "点击这里粘贴全部内容，保存后即可进下一步" in js
    # /short 点击无反应回归：先开编辑器再后台拉全文、重渲染恢复编辑态、
    # 漏绑时全局委托兜底（文档+人物表）、缺元素不占位锁死
    assert "先用内存快照立刻打开编辑器" in js
    assert "重渲染后恢复编辑态" in js and "__pdEnterEdit" in js
    assert "__pdDocDelegated" in js and "data-char-table-open" in js
    assert "元素齐了才算绑好" in js
    # 编辑框自动换行不横向截断（①②③面板+节点文本同口径）
    assert "white-space:pre-wrap;overflow-wrap:anywhere" in html
    assert "white-space:pre-wrap;overflow-wrap:anywhere" in js
    assert "white-space:pre\">" not in html


def test_frontend_edit_state_bound_to_project():
    """编辑态跨项目残留回归（2026-12-20 团2③编辑中切项目仍显示旧项目）：
    ①②③编辑态绑定 pid/ep/doc，同名文档跨项目不恢复、保存只认绑定项目；
    切项目/切步骤/删项目/登出有未保存改动三选（保存/放弃/取消）；
    人物表/提示词双框弹窗捕获打开时项目；节点文本同口径。"""
    js = adapter_source()
    # 编辑态绑定与匹配判定
    assert "_pdDocEdit = { pid: pidAtOpen, ep, doc" in js
    assert "_pdDocEditFor = (doc, ep)" in js
    assert "_pdDocEdit.pid === PID" in js
    # 跨项目残留清掉、不恢复旧内容
    assert "跨项目残留编辑态直接清" in js
    assert "切到新项目/剧集/文档后旧编辑态不恢复" in js
    assert "同项目重渲染后恢复编辑态；跨项目不恢复" in js
    # 保存目标只认绑定项目，绝不保存到新项目
    assert "const editPid = _pdDocEdit.pid" in js
    assert "项目已切换，未保存到新项目" in js
    # 切换守卫三选 + 各切换入口接线
    assert "_confirmLeavePdDocEdit" in js
    assert "extraAction: { label: '放弃改动' + act }" in js
    assert "保存并' + act" in js and "取消' + act" in js
    assert "_confirmLeavePdDocEdit(pid)" in js          # 项目选择器/项目列表
    assert "_confirmLeavePdDocEdit(urlPid)" in js       # showPage URL 项目
    assert "_confirmLeavePdDocEdit(rememberedPid)" in js  # showPage 记忆项目
    assert "_confirmLeavePdDocEdit(null, '切换步骤')" in js
    assert "_confirmLeavePdDocEdit(null, '删除项目')" in js
    assert "__confirmLeavePdDocEdit(null, '退出登录')" in js
    # 人物表/双框弹窗捕获打开时项目
    assert "const pidAtOpen = PID" in js
    assert "人物表未保存到新项目" in js
    assert "const pidAtBind = PID" in js
    assert "差异框未保存到新项目" in js
    # 节点文本同口径：绑定 pid/ep/doc + 切换守卫
    assert "_nodeTextEdit = { pid: PID, ep: d.episode, doc: doc.name" in js
    assert "_confirmLeaveNodeText" in js
    assert "放弃改动切换" in js and "保存并切换" in js and "取消切换" in js


def test_node_text_edit_declared_at_iife_top_level():
    # 2026-12-20 8001 红条回归：_nodeTextEdit/_confirmLeaveNodeText 曾声明在
    # enhanceHome() 内部，fetchAll/切项目/beforeunload 在函数外引用，
    # 页面加载即 ReferenceError「_nodeTextEdit is not defined」挂后端未连接。
    # 3f第二刀后编辑态声明随nodes段为全局let（adapter-nodes.js排在adapter.js
    # 残余之前加载，残余守卫裸名读写同一变量），守卫仍在残余顶层。
    from app.tests._adapter_src import adapter_files
    nodes = (WEB / "adapter-nodes.js").read_text(encoding="utf-8")
    js = (WEB / "adapter-parse-load.js").read_text(encoding="utf-8")
    assert nodes.count("let _nodeTextEdit") == 1
    assert js.count("let _nodeTextEdit") == 0
    assert js.count("async function _confirmLeaveNodeText") == 1
    assert adapter_files().index("adapter-nodes.js") < adapter_files().index("adapter-parse-load.js")
    guard = js.index("async function _confirmLeaveNodeText")
    home = js.index("async function enhanceHome")
    assert guard < home

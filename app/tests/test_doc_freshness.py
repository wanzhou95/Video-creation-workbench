"""两处剧本不一致回归：工作室页内存快照 vs 节点工作台实时拉取。

根因：工作室渲染 reload() 时的 __REAL__.docs 快照，进入工作室/切换步骤不重拉；
节点项目文本每次实时拉 /docs，于是同一文件两处版本不同。
修复口径：进入工作室/切换步骤/窗口聚焦时比对 mtime+内容，变了 reload 并提示；
节点保存同步共享快照。两处共用同一 /docs 数据源。
"""
from pathlib import Path

ADAPTER = Path(__file__).resolve().parents[1] / "web" / "adapter.js"


def _src():
    return ADAPTER.read_text(encoding="utf-8")


def test_fetchall_captures_doc_mtimes():
    s = _src()
    assert "docMtimes[n] = got[i].mtime || 0" in s
    assert "doc_mtimes: data.docMtimes" in s


def test_refresh_docs_if_stale_compares_and_reloads_with_notice():
    s = _src()
    assert "async function refreshDocsIfStale()" in s
    assert "(got[i].mtime || 0) !== ((real.doc_mtimes || {})[n] || 0)" in s
    assert "if (stale) await reload(true)" in s
    assert "文档已更新：" in s and "已同步最新版" in s


def test_enter_studio_and_jump_and_focus_trigger_freshness_check():
    s = _src()
    assert "if (STUDIO_PAGES[id] && !_skipPick) refreshDocsIfStale()" in s
    # jump 带未保存编辑守卫（2026-12-16 点击编辑）：确认放弃后才跳步并核对新鲜度
    assert "window.jump = async function (k, step)" in s
    assert "_origJump(k, step); refreshDocsIfStale();" in s
    assert "window.addEventListener('focus'" in s


def test_node_text_save_syncs_shared_snapshot():
    s = _src()
    assert "window.__REAL__.docs[doc.name] = doc.content" in s


def test_stale_stage_banner_with_regen_button():
    s = _src()
    assert "function addStaleBanner(root)" in s
    assert "staleStageBanner" in s
    assert "重新生成" in s and "继承指令" in s
    assert s.count("addStaleBanner(root)") >= 3  # 三工作室都挂


def test_confirm_next_buttons_have_feedback():
    s = _src()
    assert "function bindConfirmNextButtons(root)" in s
    assert "已确认定稿" in s
    assert "无待确认任务" in s
    assert "任务还在生成中" in s
    assert s.count("bindConfirmNextButtons(root)") >= 3

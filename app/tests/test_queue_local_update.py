"""队列确认体验回归：横幅图标去重 + 确认/轮询局部更新不整表重渲染。

复现：确认后横幅「✅ ✅ 已确认选定」两个✔（toast 图标 + 文案自带），
且点击确认走 openNodeWorkbench 整页重载，列表刷新闪动/跳动。
"""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"
INDEX = WEB / "index.html"
ADAPTER = WEB / "adapter.js"


def test_toast_strips_leading_icon_from_text():
    html = INDEX.read_text(encoding="utf-8")
    # 文案开头自带图标被去掉，只留横幅 ticon 一个
    assert "const display = s.replace(/^\\s*(?:✅|✔️|✔|✓|⚠️|❌|ℹ️)\\s*/, '');" in html
    assert "tx.textContent = display" in html
    assert "full.textContent = display" in html


def test_confirm_text_has_no_duplicate_check():
    js = ADAPTER.read_text(encoding="utf-8")
    assert "'✅ 已确认选定'" not in js
    assert "'已确认选定'" in js


def test_queue_action_updates_locally_not_full_reload():
    js = ADAPTER.read_text(encoding="utf-8")
    handler = js.split("body.querySelectorAll('[data-task-act]')")[1].split("ensureNodePage();")[0]
    # 确认后局部合并任务状态 + patch 卡片，不再整页重载
    assert "mergeInto(NODE.queueTasks)" in handler
    assert "patchMuseQueue()" in handler
    assert "openNodeWorkbench" not in handler
    # 防重复点击
    assert "b.disabled = true" in handler


def test_poll_skips_unchanged_and_patches_changed():
    js = ADAPTER.read_text(encoding="utf-8")
    poll = js.split("function ensureMuseQueuePoll()")[1].split("function ensureNodePage()")[0]
    # 无变化不重渲染
    assert "if (sig === NODE.queueSig) return;" in poll
    # 有变化先局部 patch，patch 不了才整表兜底
    assert "if (!patchMuseQueue())" in poll
    patch = js.split("function patchMuseQueue()")[1].split("function museQueueHtml()")[0]
    # 只替换签名变化的卡片，未变化 DOM 原地保留
    assert "NODE.queueCardSig[id] !== sig" in patch
    # 保留滚动位置与已展开文档摘要
    assert "window.scrollTo(0, scrollY)" in patch
    assert "oldPre.style.display !== 'none'" in patch
    # 卡片带稳定标记供定位
    assert 'data-task-card="' in js
    assert 'id="museQueueList"' in js

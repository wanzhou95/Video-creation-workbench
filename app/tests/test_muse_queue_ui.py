"""Muse 队列独立视图前端回归：队列不混视频页、认领说明、自动运行禁用、轮询。"""
from pathlib import Path
from app.tests._adapter_src import adapter_source

ROOT = Path(__file__).resolve().parents[2]
JS = adapter_source()


def test_queue_is_own_node_view_with_filters():
    assert "['queue', '🤖 Muse 队列']" in JS
    assert "if (NODE.view === 'queue') return museQueueHtml();" in JS
    for kind in ("'text', '文本'", "'image', '图片'", "'video', '视频'", "'voice', '配音'"):
        assert kind in JS
    for status in ("待认领", "已认领生成中", "待确认", "已完成", "失败可重试"):
        assert status in JS
    assert "data-qkind" in JS and "data-qstatus" in JS
    # 队列项显示目标路径与创建时间
    assert "(t.target || {}).path" in JS and "t.created_at" in JS


def test_video_page_only_shows_video_tasks():
    assert "(d.muse_tasks || []).filter(t => t.kind === 'video')" in JS
    assert "打开 Muse 队列（全部类型）" in JS
    assert "data-goto-queue" in JS


def test_claim_button_respects_auto_run():
    # 自动开启：禁用并标注自动巡检；关闭：保留认领并说明手动认领后到旁聊生成
    assert "自动巡检认领中" in JS
    assert "手动认领后到旁聊生成" in JS
    assert "NODE.museAuto" in JS and "/api/muse-auto" in JS


def test_queue_polling_stops_off_view():
    assert "setInterval(refresh, 5000)" in JS
    assert "clearInterval(NODE.queueTimer)" in JS
    assert "NODE.view !== 'queue'" in JS


def test_boot_does_not_notify_project_loaded():
    # 登录/页面载入自动载入项目不弹「已载入项目」横幅，其他横幅不受影响
    assert "已载入项目" not in JS
    assert "if (!d.live && !NEED_LOGIN) showBackendBanner();" in JS

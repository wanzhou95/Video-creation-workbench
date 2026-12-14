"""创作页视频生成前端回归：控件真实接线，不再是摆设 pill。"""
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
ADAPTER = (WEB / "adapter.js").read_text(encoding="utf-8")
INDEX = (WEB / "index.html").read_text(encoding="utf-8")


def test_composer_controls_exist():
    for cid in ("cvPlus", "cvFiles", "cvThumbs", "cvModel", "cvMode",
                "cvAspect", "cvDuration", "cvResolution", "cvPrice",
                "cvSend", "cvResults"):
        assert f'id="{cid}"' in INDEX, cid
    # 旧摆设已移除
    assert 'id="homeModel"' not in INDEX
    assert "比例 / 时长 <b>按项目配置</b>" not in INDEX


def test_wiring_preview_confirm_poll():
    assert "/api/create-video/models" in ADAPTER
    assert "/api/create-video/preview" in ADAPTER
    assert "/confirm" in ADAPTER and "appConfirm" in ADAPTER
    assert "cvPaintRecords" in ADAPTER and "cvPoll" in ADAPTER
    # 接线在 enhanceHome 外共用作用域，enhanceHome 只调用 init
    assert ADAPTER.index("async function initCreateVideo") < ADAPTER.index("async function enhanceHome")
    assert "initCreateVideo();" in ADAPTER
    # 画布切换与技能 chips 保留
    assert 'id="mode-canvas"' in INDEX and "民宿宣传片" in INDEX

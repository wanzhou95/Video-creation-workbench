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


def test_dropdown_options_visible_and_not_empty():
    # 原生下拉展开是白底，option 必须有深色底/浅字之外的可见配色，防白底白字
    assert "select option{color:#e9ebef;background:#1b1e26}" in INDEX
    # 生成类型含图片生成；模型/时长/分辨率有静态兜底选项，JS 填充前不为空
    assert '<option value="image">图片生成</option>' in INDEX
    assert '<option value="muse">Muse（¥0）</option>' in INDEX
    assert '<option value="10" selected>10 秒</option>' in INDEX
    assert "<option selected>720P</option>" in INDEX


def test_model_fetch_independent_and_retryable():
    # 视频/图片模型接口独立拉取，任一失败不拖垮整组下拉
    assert "Promise.allSettled" in ADAPTER
    # 绑定标记只能在拉取成功后置位，失败可重试（不能先 bound 再 return）
    init = ADAPTER[ADAPTER.index("async function initCreateVideo"):]
    assert init.index("Promise.allSettled") < init.index("CV.bound = true")

"""创作页视频生成前端回归：控件真实接线，不再是摆设 pill。"""
from pathlib import Path
from app.tests._adapter_src import adapter_source

WEB = Path(__file__).resolve().parent.parent / "web"
ADAPTER = adapter_source()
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
    # 生成类型含图片生成；模型/分辨率有静态兜底选项，JS 填充前不为空
    assert '<option value="image">图片生成</option>' in INDEX
    assert '<option value="muse">Muse · ¥0 半自动</option>' in INDEX
    assert '<option value="happywan">HappyWan</option>' in INDEX
    assert "<option selected>720P</option>" in INDEX


def test_model_fetch_independent_and_retryable():
    # 视频/图片模型接口独立拉取，任一失败不拖垮整组下拉
    assert "Promise.allSettled" in ADAPTER
    # 控件绑定与模型拉取解耦：先绑（兜底注册表），拉取失败靠 modelsLoaded 标记重试
    assert "function cvBind()" in ADAPTER
    init = ADAPTER[ADAPTER.index("async function initCreateVideo"):]
    assert "CV.modelsLoaded" in init and "CV.loadError" in init


def test_duration_compact_presets_not_long_dropdown():
    # 时长不再是逐秒原生下拉（HappyWan 2-45 秒一长串），改预设档位+步进微调
    assert '<select id="cvDuration"' not in INDEX
    assert 'id="cvDuration" class="cdur"' in INDEX
    assert "data-cdur-step" in INDEX and "data-cdur-preset" in INDEX
    assert "CV_DURATION_PRESETS = [5, 10, 15, 20, 30, 45]" in ADAPTER
    # 预设按模型范围过滤、当前值夹紧、价格预览联动、提交参数走 CV.duration
    assert "cvPaintDuration" in ADAPTER and "cvSetDuration" in ADAPTER
    assert "duration: CV.duration" in ADAPTER
    # 图片模式隐藏时长控件
    assert "cvEl('cvDuration').style.display = CV.kind === 'image' ? 'none' : ''" in ADAPTER

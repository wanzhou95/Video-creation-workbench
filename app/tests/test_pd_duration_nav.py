"""商品短剧①时长选择/加载挂死/切套按钮消失/五步导航回归。"""
import sys
from pathlib import Path
from app.tests._adapter_src import adapter_source
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
WEB = Path(__file__).resolve().parent.parent / "web"
HTML = (WEB / "index.html").read_text(encoding="utf-8")
JS = adapter_source()


def test_inspiration_area_has_duration_picker():
    i = HTML.index('id="pdInspiration"')
    seg = HTML[i:i + 1600]
    assert 'id="pdTargetMin"' in seg and "pdDurPreset" in seg
    for m in (1, 3, 5, 10):
        assert f"data-min=\"'+m+'\"" in HTML or f'data-min="{m}"' in seg or "[1,3,5,10]" in seg
    assert 'id="pdPlanHint"' in seg


def test_loading_not_stuck_on_rerender_or_failure():
    # 元素级标记（重渲染新元素可重绑），不用 root 级标记吞掉新面板
    assert "root.dataset.pd1" not in JS and "root.dataset.pd2" not in JS
    assert "pdBox1.dataset.pdBound" in JS and "pdBox2.dataset.pdBound" in JS
    # 失败可见 + 重试
    assert "pdLoadError" in JS and "重试加载" in JS
    # enhance 签名覆盖全文+套/模型，切模型不再误跳过接线（生成按钮消失根因）
    assert "root.innerHTML.slice(0, 120)" not in JS
    seg = JS[JS.index("签名必须覆盖全文"):][:700]
    assert "META.generation_suite" in seg and "_html.length" in seg


def test_gen_button_survives_suite_switch():
    # 已有按钮更新文案/动作而非直接 return
    assert "root.querySelectorAll('#genBtn')" in JS  # 按钮下移后全 root 找，防重复累积
    assert "建 Muse 任务 · ' + label" in JS


def test_duration_autosave_and_confirm_flush():
    assert "target_seconds_manual: true" in JS
    assert "target_seconds: 0, target_seconds_manual: false" in JS  # 清空回实际
    assert "留空=实际" in HTML and "留空按上传剧本/视频实际" in HTML
    assert "duration_source" in JS and "来源：" in JS  # 确认框标来源
    assert "目标时长用原片时长" in JS  # 参考视频可改覆盖
    assert "确认框前先落盘" in JS


def test_five_step_nav():
    assert "function pdStepNav" in JS and "pdNextStep" in JS and "pdPrevStep" in JS
    # 步骤不设门禁：下一步直接跳，不再弹「当前步还没完成」确认
    assert "当前步还没完成" not in JS
    assert "next.onclick = () => jump('product', step + 1);" in JS
    # ⑤底部不再有「完成：拼接成片 / 回看①」按钮（2026-12-16 用户要求去掉）
    assert "pdFinishStep" not in JS and "完成：拼接成片" not in JS

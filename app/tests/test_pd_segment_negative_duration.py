"""③每段负向 + 段时长按剧情变（5–28s）：规则/解析/完整性/提交补齐。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import pd_duration, pd_segments, pd_video


def _seg(n, dur=12, negative=True, start=0):
    end = int(start + dur)
    neg = "\n负向：不要字幕、水印、变脸、多指" if negative else ""
    return f"""## 段 {n}｜场 1｜街道 · 段{n}｜0:{start:02d}–0:{end:02d}｜{dur:g}s｜6分镜

**上传素材**：图片 1 = `s1_街道.jpg`（场景首帧）、图片 2 = `01_小林.jpg`（小林）

```
写实短剧，街道第{n}处。本段 {dur:g} 秒，六个分镜。人物参考图片2，场景参考图片1。
分镜1（0-{dur/6:g}s）：全景。
分镜6（{dur*5/6:g}-{dur:g}s）：全景。
音效：环境声。
风格：胶片。{neg}
```
"""


def _doc(specs):
    head = "## 通用负向词（每段都带）\n\n```\nNo subtitles\n```\n\n"
    return head + "".join(_seg(i + 1, dur, neg, i * 12)
                           for i, (dur, neg) in enumerate(specs))


def test_plan_variable_duration_range():
    plan = pd_duration.plan_segments(630, "seedance-2.5")
    assert plan["count"] == 53  # 630/平均12 估算，不固定段数
    assert plan["duration_min"] == 5 and plan["duration_max"] == 28
    assert plan["segment_seconds"] == 12
    assert abs(plan["total_seconds"] - 630) < 1
    assert all(5 <= x <= 28 for x in plan["durations"])
    # 模型上限更低时取交集
    assert pd_duration.segment_duration_range("seedance") == (5, 15)
    assert pd_duration.segment_duration_range("h3") == (5, 15)
    assert pd_duration.segment_duration_range("wan3") == (5, 28)


def test_format_block_negative_and_variable_duration():
    block = pd_segments.segment_format_block("seedance-2.5", 630)
    assert "5–28 秒" in block and "禁止默认12s锚定" in block
    assert "默认约 12" not in block
    assert "负向：" in block and "不要字幕" in block
    assert "禁止均分" in block and "起止时间码" in block
    assert "11.8" not in block
    assert "5–15 秒" in pd_segments.segment_format_block("seedance", 600)


def test_parse_segment_negative_and_missing_marked():
    parsed = pd_segments.parse_segment_prompts(_doc([(12, True), (18, False)]))
    s1, s2 = parsed["segments"]
    assert s1["negative_missing"] is False and "不要字幕" in s1["negative"]
    assert s2["negative_missing"] is True
    assert s2["negative"] == pd_segments.SEGMENT_NEGATIVE_CN  # 有效负向自动补齐
    comp = pd_segments.segment_completeness(parsed, 30, "seedance-2.5")
    assert comp["negative_missing_count"] == 1
    assert comp["negative_missing_segments"] == ["段2"]
    assert comp["complete"] is True  # 缺负向不阻断，⑤提交自动补


def test_completeness_by_total_not_fixed_count():
    # 30 段 × 21s = 630s：段数少于估算也完整（长段按剧情）
    parsed = pd_segments.parse_segment_prompts(_doc([(21, True)] * 30))
    comp = pd_segments.segment_completeness(parsed, 630, "seedance-2.5")
    assert comp["actual_count"] == 30 and comp["complete"] is True
    assert comp["missing_count"] == 0
    # 旧固定 11.8s 文档兼容：段号完整无重复即完整（时长只警告）
    old = pd_segments.parse_segment_prompts(_doc([(11.8, False)] * 54))
    comp = pd_segments.segment_completeness(old, 630, "seedance-2.5")
    assert comp["complete"] is True and comp["negative_missing_count"] == 54


def test_completeness_remaining_plans_segments():
    # 新口径：总时长不足只警告偏差，不按剩余时长规划续写凑数
    parsed = pd_segments.parse_segment_prompts(_doc([(12, True)] * 10))
    comp = pd_segments.segment_completeness(parsed, 630, "seedance-2.5")
    assert comp["remaining_seconds"] == 510
    assert comp["missing_count"] == 0 and comp["missing_segments"] == []
    assert comp["complete"] is True and "偏差" in comp["duration_warning"]


def test_validate_strict_duration_and_negative():
    bad = pd_segments.parse_segment_prompts(_doc([(4, False), (29, True)]))
    errs = pd_segments.validate_segments(bad, "seedance-2.5",
                                require_segment_negative=True,
                                strict_duration_range=True)
    assert any("缺每段负向" in e for e in errs)
    assert sum("不在" in e and "5–28" in e for e in errs) == 2
    # 默认口径兼容旧文档：4s 在 API 范围内、缺负向不报错
    errs = pd_segments.validate_segments(bad, "seedance-2.5")
    assert not any("缺每段负向" in e for e in errs)
    assert sum("不在" in e for e in errs) == 0  # 4s/29s 都在 API 4–30 内不报


def test_submit_prompt_always_has_negative():
    filled = pd_video.prompt_with_negatives("提示词正文", "No subtitles")
    assert "负向：不要字幕" in filled and "负向清单：No subtitles" in filled
    kept = pd_video.prompt_with_negatives("正文\n负向：不要现代物件", "No subtitles")
    assert kept.count("负向：") == 1 and "不要现代物件" in kept
    body = pd_video.ciyuan_payload("正文", [], duration=18, ratio="9:16",
                             resolution="480P", negative="No subtitles")
    assert "负向：不要字幕" in body["prompt"]
    assert body["seconds"] == 18

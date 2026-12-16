"""③段数完整性：占位行拦截、缺口对照、截断打回续写（mock 不计费）。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import product_drama as pd
from app.engine import _Toolkit, _stage_completeness
from app.project import Project
from app.skills import STAGES

SEG = """## 段 {n}｜场 1｜街道 · 段{n}

**上传素材**：图 1 = `s1_街道.jpg`（场景首帧）、图 2 = `01_小林.jpg`（小林）

```
写实短剧，街道。11.8 秒，六个分镜。人物参考图2，场景参考图1。
分镜1（0-2s）：全景。
分镜2（2-3.9s）：中景。
分镜3（3.9-5.9s）：近景。
分镜4（5.9-7.9s）：特写。
分镜5（7.9-9.8s）：中景。
分镜6（9.8-11.8s）：全景。
音效：环境声。风格：胶片。
```
"""


def _doc(n, placeholder=False):
    text = "## 通用负向词（每段都带）\n\n```\nNo subtitles\n```\n\n" + "".join(
        SEG.format(n=i) for i in range(1, n + 1))
    if placeholder:
        text += "[2860 字符已写入 剧集/EP001/视频提示词.md，正文见文件，不要重复重写]\n"
    return text


def test_completeness_gap_23_of_54():
    parsed = pd.parse_segment_prompts(_doc(23, placeholder=True))
    comp = pd.segment_completeness(parsed, 630, "seedance-2.5")
    assert comp["target_count"] == 54 and comp["actual_count"] == 23
    assert comp["missing_count"] == 31 and comp["complete"] is False
    assert comp["placeholder_count"] == 1
    assert any("占位符" in e for e in pd.validate_segments(parsed, "seedance-2.5"))


def test_completeness_full():
    parsed = pd.parse_segment_prompts(_doc(54))
    assert pd.segment_completeness(parsed, 630, "seedance-2.5")["complete"] is True


def test_write_tool_rejects_placeholder(tmp_path):
    p = Project.init(tmp_path / "proj", title="t", aspect="9:16")
    p.scaffold_episode("EP001", title="t")
    kit = _Toolkit(p, "EP001", STAGES["segment-prompts"])
    out = kit.write_file("剧集/EP001/视频提示词.md",
                         "[5802 字符已写入 剧集/EP001/视频提示词.md，正文见文件，不要重复重写]")
    assert out.startswith("[拒绝]") and not kit.wrote


def test_stage_completeness_segment_and_script(tmp_path):
    p = Project.init(tmp_path / "proj", title="t", aspect="9:16")
    p.scaffold_episode("EP001", title="t")
    p.set_product_drama({"flow": "drama10", "target_seconds": 630,
                         "target_model": "seedance-2.5"})
    ep = p.ep_dir("EP001")
    (ep / "视频提示词.md").write_text(_doc(23, placeholder=True), encoding="utf-8")
    errs = _stage_completeness(p, "EP001", "segment-prompts")
    assert any("23/目标 54" in e for e in errs)
    (ep / "原剧本.md").write_text(
        "### 场 1｜街道｜0:00–0:48\n正文\n### 场 2｜店｜0:48–2:15\n正文\n",
        encoding="utf-8")
    errs = _stage_completeness(p, "EP001", "script-source")
    assert any("覆盖不足" in e for e in errs)
    (ep / "原剧本.md").write_text(
        "### 场 8｜老街｜8:50–10:10\n" + "正文台词。" * 500, encoding="utf-8")
    assert _stage_completeness(p, "EP001", "script-source") == []


def test_frontend_completeness_wiring():
    js = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(
        encoding="utf-8")
    assert "pdCompletenessHtml" in js and "pdContinueSegs" in js
    assert "续写补齐" in js and "段数不足" in js


def test_completeness_counts_unique_not_entries():
    # 段1–41 + 段36–41 重复追加两轮 + 占位行：条数53，唯一41
    text = _doc(41) + "".join(SEG.format(n=i) for i in range(36, 42)) * 2
    text += "[2860 字符已写入 剧集/EP001/视频提示词.md，正文见文件，不要重复重写]\n"
    comp = pd.segment_completeness(pd.parse_segment_prompts(text), 630,
                                   "seedance-2.5")
    assert comp["entry_count"] == 53 and comp["actual_count"] == 41
    assert comp["duplicate_segments"] == [f"段{i}" for i in range(36, 42)]
    assert comp["missing_segments"] == list(range(42, 55))
    assert comp["missing_count"] == 13 and comp["complete"] is False
    assert comp["total_seconds"] == round(41 * 11.8, 1)


def test_cleanup_duplicate_segments_keeps_latest_and_backup(tmp_path):
    p = Project.init(tmp_path / "proj", title="t", aspect="9:16")
    p.scaffold_episode("EP001", title="t")
    ep = p.ep_dir("EP001")
    text = _doc(41) + "".join(SEG.format(n=i) for i in range(36, 42))
    text += "[144 字符已写入 剧集/EP001/视频提示词.md，正文见文件，不要重复重写]\n"
    (ep / "视频提示词.md").write_text(text, encoding="utf-8")
    r = pd.cleanup_duplicate_segments(p, "EP001")
    assert r["removed_entries"] == 6 and r["placeholder_removed"] == 1
    assert r["segment_count"] == 41 and r["backup"]
    assert (p.root / r["backup"]).is_file()
    comp = pd.segment_completeness(pd.load_segments(p.root, "EP001"), 630,
                                   "seedance-2.5")
    assert comp["duplicate_count"] == 0 and comp["placeholder_count"] == 0
    assert comp["missing_segments"] == list(range(42, 55))


def test_regenerate_first_write_must_overwrite_and_no_dup_append(tmp_path):
    p = Project.init(tmp_path / "proj", title="t", aspect="9:16")
    p.scaffold_episode("EP001", title="t")
    ep = p.ep_dir("EP001")
    (ep / "视频提示词.md").write_text(_doc(23), encoding="utf-8")
    kit = _Toolkit(p, "EP001", STAGES["segment-prompts"],
                   require_overwrite_first=True)
    out = kit.write_file("剧集/EP001/视频提示词.md", SEG.format(n=24),
                         mode="append")
    assert out.startswith("[拒绝]") and "overwrite" in out
    out = kit.write_file("剧集/EP001/视频提示词.md", _doc(6),
                         mode="overwrite")
    assert out.startswith("[已写入")
    out = kit.write_file("剧集/EP001/视频提示词.md", SEG.format(n=6),
                         mode="append")
    assert out.startswith("[拒绝]") and "段6" in out
    out = kit.write_file("剧集/EP001/视频提示词.md", SEG.format(n=7),
                         mode="append")
    assert out.startswith("[已写入")


def test_continue_append_only_missing_segments(tmp_path):
    p = Project.init(tmp_path / "proj", title="t", aspect="9:16")
    p.scaffold_episode("EP001", title="t")
    ep = p.ep_dir("EP001")
    (ep / "视频提示词.md").write_text(_doc(39), encoding="utf-8")
    kit = _Toolkit(p, "EP001", STAGES["segment-prompts"])
    out = kit.write_file("剧集/EP001/视频提示词.md", SEG.format(n=39),
                         mode="append")
    assert out.startswith("[拒绝]")
    out = kit.write_file("剧集/EP001/视频提示词.md", SEG.format(n=40),
                         mode="append")
    assert out.startswith("[已写入")


def test_frontend_banner_states_wiring():
    js = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(
        encoding="utf-8")
    for s in ("唯一段号已有", "段数超额", "清理重复并续写补齐",
              "pdCleanupSegs", "cleanup-duplicates", "running_stage",
              "段提示词生成中"):
        assert s in js, s

"""③段数完整性：占位行拦截、缺口对照、截断打回续写（mock 不计费）。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import pd_common, pd_segments
from app.engine import _Toolkit, _stage_completeness
from app.project import Project
from app.skills import STAGES
from app.tests._adapter_src import adapter_source

SEG = """## 段 {n}｜场 1｜街道 · 段{n}

**上传素材**：图 1 = `s1_街道.jpg`（场景首帧）、图 2 = `01_小林.jpg`（小林）

```
写实短剧，街道第{n}处。11.8 秒，六个分镜。人物参考图2，场景参考图1。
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
    # 2026-12-18 新口径：完成=台词全覆盖+无重复+段号完整，
    # 总时长偏差只警告不续写凑数；无②时段号无缺口即不续写，
    # 占位行仍判未完成。remaining 仅作偏差参考保留。
    parsed = pd_segments.parse_segment_prompts(_doc(23, placeholder=True))
    comp = pd_segments.segment_completeness(parsed, 630, "seedance-2.5")
    assert comp["actual_count"] == 23
    assert comp["missing_count"] == 0 and comp["complete"] is False
    assert comp["remaining_seconds"] == 358.6
    assert comp["missing_segments"] == []
    assert "偏差" in comp["duration_warning"]
    assert comp["placeholder_count"] == 1
    assert any("占位符" in e for e in pd_segments.validate_segments(parsed, "seedance-2.5"))


def test_completeness_full():
    parsed = pd_segments.parse_segment_prompts(_doc(54))
    assert pd_segments.segment_completeness(parsed, 630, "seedance-2.5")["complete"] is True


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
    # 无②剧本且段号无缺口：不因总时长不足打回续写凑数
    errs = _stage_completeness(p, "EP001", "segment-prompts")
    assert not any("总时长不足" in e for e in errs)
    (ep / "原剧本.md").write_text(
        "### 场 1｜街道｜0:00–0:48\n正文\n### 场 2｜店｜0:48–2:15\n正文\n",
        encoding="utf-8")
    errs = _stage_completeness(p, "EP001", "script-source")
    assert any("覆盖不足" in e for e in errs)
    (ep / "原剧本.md").write_text(
        "## 人物表\n\n| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n"
            "|---|---|---|---|---|\n| 小满 | 30 | 店主 | 米白大衣低马尾 | 坚定；主角 |\n"
            "### 场 1｜老街｜0:00–10:10\n**场景**｜外景·老街·清晨\n"
            "**人物**｜小满\n" + "正文台词。" * 500, encoding="utf-8")
    assert _stage_completeness(p, "EP001", "script-source") == []


def test_frontend_completeness_wiring():
    js = adapter_source()
    assert "pdCompletenessHtml" in js and "pdContinueSegs" in js
    assert "续写补齐台词" in js and "台词覆盖" in js


def test_completeness_counts_unique_not_entries():
    # 段1–41 + 段36–41 重复追加两轮 + 占位行：条数53，唯一41
    text = _doc(41) + "".join(SEG.format(n=i) for i in range(36, 42)) * 2
    text += "[2860 字符已写入 剧集/EP001/视频提示词.md，正文见文件，不要重复重写]\n"
    comp = pd_segments.segment_completeness(pd_segments.parse_segment_prompts(text), 630,
                                   "seedance-2.5")
    assert comp["entry_count"] == 53 and comp["actual_count"] == 41
    assert comp["duplicate_segments"] == [f"段{i}" for i in range(36, 42)]
    # 新口径：重复条目判未完成，但不按总时长规划续写段号
    assert comp["missing_segments"] == []
    assert comp["missing_count"] == 0 and comp["complete"] is False
    assert comp["total_seconds"] == round(41 * 11.8, 1)


def test_cleanup_duplicate_segments_keeps_latest_and_backup(tmp_path):
    p = Project.init(tmp_path / "proj", title="t", aspect="9:16")
    p.scaffold_episode("EP001", title="t")
    ep = p.ep_dir("EP001")
    text = _doc(41) + "".join(SEG.format(n=i) for i in range(36, 42))
    text += "[144 字符已写入 剧集/EP001/视频提示词.md，正文见文件，不要重复重写]\n"
    (ep / "视频提示词.md").write_text(text, encoding="utf-8")
    r = pd_segments.cleanup_duplicate_segments(p, "EP001")
    assert r["removed_entries"] == 6 and r["placeholder_removed"] == 1
    assert r["segment_count"] == 41 and r["backup"]
    assert (p.root / r["backup"]).is_file()
    comp = pd_segments.segment_completeness(pd_common.load_segments(p.root, "EP001"), 630,
                                   "seedance-2.5")
    assert comp["duplicate_count"] == 0 and comp["placeholder_count"] == 0
    assert comp["missing_segments"] == [] and comp["complete"] is True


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
    js = adapter_source()
    for s in ("唯一段号已有", "段数超额", "清理重复并续写补齐台词",
              "pdCleanupSegs", "cleanup-duplicates", "running_stage",
              "段提示词生成中"):
        assert s in js, s


NEW_PH = "（历史参数已省略 3510 字符，正文已落盘；此说明不是正文，禁止抄入文件）\n"


def test_strip_placeholder_both_wordings_keeps_body():
    text = _doc(51) + NEW_PH * 3 + "[100 字符已写入 x，正文见文件，不要重复重写]\n"
    cleaned, removed = pd_segments.strip_placeholder_lines(text)
    assert removed == 4 and cleaned == _doc(51)
    parsed = pd_segments.parse_segment_prompts(text)
    assert parsed["placeholder_count"] == 4
    comp = pd_segments.segment_completeness(parsed, 630, "seedance-2.5")
    assert comp["actual_count"] == 51
    assert comp["missing_segments"] == [] and comp["complete"] is False


def test_write_tool_strips_placeholder_and_rejects_pure(tmp_path):
    p = Project.init(tmp_path / "proj", title="t", aspect="9:16")
    p.scaffold_episode("EP001", title="t")
    ep = p.ep_dir("EP001")
    (ep / "视频提示词.md").write_text(_doc(51) + NEW_PH * 2, encoding="utf-8")
    kit = _Toolkit(p, "EP001", STAGES["segment-prompts"])
    # 纯占位批次拒绝，不动已有 51 段
    out = kit.write_file("剧集/EP001/视频提示词.md", NEW_PH * 5, mode="append")
    assert out.startswith("[拒绝]")
    assert (ep / "视频提示词.md").read_text(encoding="utf-8") == _doc(51) + NEW_PH * 2
    # 续写 52-54 混入占位行：自动剔除，只 append 缺失段，已有段原样
    batch = NEW_PH + "".join(SEG.format(n=i) for i in (52, 53, 54)) + NEW_PH
    out = kit.write_file("剧集/EP001/视频提示词.md", batch, mode="append")
    assert out.startswith("[已写入") and "剔除占位行 2 行" in out
    final = (ep / "视频提示词.md").read_text(encoding="utf-8")
    assert final.startswith(_doc(51) + NEW_PH * 2)
    assert "历史参数已省略" not in final[len(_doc(51)) + len(NEW_PH) * 2:]
    comp = pd_segments.segment_completeness(pd_common.load_segments(p.root, "EP001"), 630,
                                   "seedance-2.5")
    assert comp["actual_count"] == 54 and comp["missing_count"] == 0


def test_history_args_no_copyable_text():
    from types import SimpleNamespace
    from app.engine import _history_args
    tc = SimpleNamespace(name="write_file", arguments={
        "path": "剧集/EP001/视频提示词.md", "mode": "append",
        "content": "正文" * 500})
    args = _history_args(tc)
    # 历史形状必须带 content 字段：只留 path/mode 时模型照抄成
    # 缺 content 空调用（山珍海味②③连发空调用到无进展早停）；
    # 占位串带系统标记，抄回会被占位剔除拒绝，不进正文
    assert set(args) == {"path", "mode", "content"}
    assert "系统占位" in args["content"]
    assert "content_omitted" not in args and "content_chars" not in args
    assert "历史参数已省略" not in str(args)


def test_save_text_strips_placeholder(tmp_path):
    from app import nodes
    p = Project.init(tmp_path / "proj", title="t", aspect="9:16")
    p.scaffold_episode("EP001", title="t")
    r = nodes.save_text(p, "EP001", "视频提示词.md", _doc(3) + NEW_PH * 2)
    assert r["placeholder_removed"] == 2
    saved = (p.ep_dir("EP001") / "视频提示词.md").read_text(encoding="utf-8")
    assert saved == _doc(3)


def test_script_completeness_auto_cleans_placeholder(tmp_path):
    p = Project.init(tmp_path / "proj", title="t", aspect="9:16")
    p.scaffold_episode("EP001", title="t")
    p.set_product_drama({"flow": "drama10", "target_seconds": 630,
                         "target_model": "seedance-2.5"})
    ep = p.ep_dir("EP001")
    body = ("## 人物表\n\n| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n"
            "|---|---|---|---|---|\n| 小满 | 30 | 店主 | 米白大衣低马尾 | 坚定；主角 |\n"
            "### 场 1｜老街｜0:00–10:10\n**场景**｜外景·老街·清晨\n"
            "**人物**｜小满\n" + "正文台词。" * 500)
    (ep / "原剧本.md").write_text(body + NEW_PH * 3, encoding="utf-8")
    # 占位行系统自动清理（备份历史/），不再打回烧 token
    assert _stage_completeness(p, "EP001", "script-source") == []
    assert (ep / "原剧本.md").read_text(encoding="utf-8") == body + "\n"
    assert list((ep / "历史").glob("原剧本_v*.md"))

"""③段格式硬校验+确定性修复：超28s拆分/乱序重排/上传去重/
重复段号不聚合/未识别标题明示/生成落盘闸门/⑤拦截。

夹具脱敏仿山珍海味真实标题形态（### 段N｜场M｜…｜起止｜Xs｜
N分镜、## 段N 尾段、段39标题带后缀说明）。
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import pd_segments


def _seg(n, scene, shots, start=0, uploads=None, head="###",
         title=None, suffix=""):
    """shots: [(dur, dialogue)] 顺序分镜。"""
    total = sum(d for d, _ in shots)
    end = start + total
    fmt = lambda s: f"{int(s)//60}:{int(s)%60:02d}"
    up = uploads or "图片1=S01_院子.jpg（场景首帧）、图片2=01_阿青.jpg（阿青）"
    lines, acc = [], 0
    for i, (d, dlg) in enumerate(shots, 1):
        lines.append(f"分镜{i}（{acc:g}-{acc+d:g}s）：院子。阿青：「{dlg}」")
        acc += d
    return (f"{head} 段 {n}｜场 {scene}｜院子 · {title or f'段{n}'}｜"
            f"{fmt(start)}–{fmt(end)}｜{total:g}s｜{len(shots)}分镜{suffix}\n\n"
            f"上传素材：{up}\n\n```text\n写实短剧，院子。人物参考图片2，"
            f"场景参考图片1。本段 {total:g} 秒。\n" + "\n".join(lines) +
            "\n负向：不要字幕、水印、变脸\n```\n\n")


def _doc(*blocks):
    return "## 通用负向词\n\n```\nNo subtitles\n```\n\n" + "".join(blocks)


def test_42s_detected_and_split_dialogue_kept():
    doc = _doc(_seg(1, 1, [(10, "你说谁傻"), (10, "三十万买方子"),
                            (10, "这字不能签"), (12, "走着瞧")]))
    parsed = pd_segments.parse_segment_prompts(doc)
    assert parsed["segments"][0]["duration"] == 42.0
    errs = pd_segments.validate_segments(parsed, "seedance-2.5",
                                strict_duration_range=True)
    assert any("42" in e and "5–28" in e for e in errs), errs
    comp = pd_segments.segment_completeness(parsed, 42, "seedance-2.5")
    assert comp["complete"] is False
    assert comp["duration_out_of_range_detail"]
    fixed, plan = pd_segments.repair_segment_format_text(doc, renumber=True)
    assert plan["before_count"] == 1 and plan["after_count"] == 2
    assert plan["splits"][0]["to_seconds"] == [20.0, 22.0]
    assert plan["dialogue_chars_before"] == plan["dialogue_chars_after"]
    assert plan["before_seconds"] == plan["after_seconds"] == 42.0
    segs = pd_segments.parse_segment_prompts(fixed)["segments"]
    assert [s["duration"] for s in segs] == [20.0, 22.0]
    for dlg in ("你说谁傻", "三十万买方子", "这字不能签", "走着瞧"):
        assert dlg in fixed
    assert plan["remaining_issues"] == []


def test_32s_and_29s_30s_split_strict():
    doc = _doc(
        _seg(1, 1, [(8, "一勺粉"), (7, "来处"), (9, "当着大伙"), (8, "再说一遍")]),
        _seg(2, 1, [(15, "记得"), (14, "光头")], start=32),
        _seg(3, 1, [(16, "她傻不傻"), (14, "")], start=61,
             suffix="——见下段拆分说明"))
    parsed = pd_segments.parse_segment_prompts(doc)
    assert [s["duration"] for s in parsed["segments"]] == [32.0, 29.0, 30.0]
    # 非 strict（API 4–30）旧口径放行 29/30，strict 必须报
    errs = pd_segments.validate_segments(parsed, "seedance-2.5",
                                strict_duration_range=True)
    assert sum("不在 Seedance 2.5（Ciyuan） 5–28s" in e for e in errs) == 3, errs
    fixed, plan = pd_segments.repair_segment_format_text(doc, renumber=True)
    assert plan["after_count"] == 6
    assert all(5 <= s["duration"] <= 28
               for s in pd_segments.parse_segment_prompts(fixed)["segments"])
    assert plan["dialogue_chars_before"] == plan["dialogue_chars_after"]


def test_normal_28s_not_flagged():
    doc = _doc(_seg(1, 1, [(14, "好"), (14, "行")]))
    parsed = pd_segments.parse_segment_prompts(doc)
    errs = pd_segments.validate_segments(parsed, "seedance-2.5",
                                strict_duration_range=True)
    assert not any("段时长" in e and "范围" in e for e in errs), errs
    fixed, plan = pd_segments.repair_segment_format_text(doc, renumber=True)
    assert plan["splits"] == [] and plan["blocked"] == []


def test_out_of_order_sorted_and_renumbered():
    doc = _doc(
        _seg(1, 1, [(10, "一")]),
        _seg(3, 2, [(10, "结局先写")], start=600, head="##"),
        _seg(2, 1, [(10, "二")], start=10, head="##"))
    parsed = pd_segments.parse_segment_prompts(doc)
    assert [s["declared_index"] for s in parsed["segments"]] == [1, 3, 2]
    comp = pd_segments.segment_completeness(parsed, 30, "seedance-2.5")
    assert comp["complete"] is False and comp["segment_order_errors"]
    fixed, plan = pd_segments.repair_segment_format_text(doc, renumber=True)
    assert plan["order_sorted"] is True
    segs = pd_segments.parse_segment_prompts(fixed)["segments"]
    assert [s["declared_index"] for s in segs] == [1, 2, 3]
    assert "二" in segs[1]["prompt"] and "结局先写" in segs[2]["prompt"]


def test_duplicate_upload_deduped_refs_synced():
    up = ("图片1=S01_院子.jpg（场景首帧）、图片2=01_阿青.jpg（阿青）、"
          "图片3=01_村婶.jpg（村婶）、图片4=01_村婶.jpg（村婶）")
    doc = _doc(_seg(1, 1, [(10, "出锅前一勺")], uploads=up))
    parsed = pd_segments.parse_segment_prompts(doc)
    errs = pd_segments.validate_segments(parsed, "seedance-2.5",
                                strict_duration_range=True)
    assert any("上传素材文件名重复" in e and "01_村婶.jpg" in e
               for e in errs), errs
    fixed, plan = pd_segments.repair_segment_format_text(doc, renumber=True)
    assert plan["deduped_uploads"][0]["files"] == ["01_村婶.jpg"]
    assert fixed.count("01_村婶.jpg") == 1
    seg = pd_segments.parse_segment_prompts(fixed)["segments"][0]
    files = [u["file"] for u in seg["uploads"]]
    assert len(files) == len(set(files))


def test_duplicate_declared_not_aggregated():
    doc = _doc(_seg(1, 1, [(10, "甲")]),
               _seg(1, 1, [(12, "乙")], start=10))
    parsed = pd_segments.parse_segment_prompts(doc)
    # 解析不按段号聚合相加：两段各算各的时长
    assert [s["duration"] for s in parsed["segments"]] == [10.0, 12.0]
    assert parsed["total_seconds"] == 22.0
    fmt = pd_segments.segment_format_issues(parsed)
    assert fmt["duplicate_declared"], fmt
    assert any("段号重复" in m for m in fmt["messages"])


def test_unparsed_heading_warned_not_merged():
    doc = _doc(_seg(1, 1, [(10, "好")])) + (
        "【段落2】院子后半\n\n上传素材：图片1=S01_院子.jpg（场景首帧）\n\n"
        "```text\n分镜1（0-10s）：院子。阿青：「走。」\n负向：无字幕\n```\n")
    parsed = pd_segments.parse_segment_prompts(doc)
    assert parsed["unparsed_headings"]
    assert parsed["unparsed_headings"][0]["text"].startswith("【段落2】")
    errs = pd_segments.validate_segments(parsed, "seedance-2.5",
                                strict_duration_range=True)
    assert any("未被解析识别" in e for e in errs), errs
    comp = pd_segments.segment_completeness(parsed, 10, "seedance-2.5")
    assert comp["complete"] is False


def test_raw_headings_match_parsed_sequence():
    """文档原始标题序列 vs 解析序列一致（乱序在文档不在解析）。"""
    doc = _doc(_seg(1, 1, [(20, "一")]), _seg(2, 1, [(42 // 2, "二"), (21, "三")], start=20),
               _seg(4, 2, [(10, "结局")], start=600, head="##"),
               _seg(3, 1, [(10, "补")], start=62, head="##"))
    import re
    raw = [int(m) for m in re.findall(r"(?m)^#{2,3}\s*段\s*(\d+)", doc)]
    parsed = pd_segments.parse_segment_prompts(doc)
    assert raw == [s["declared_index"] for s in parsed["segments"]] == [1, 2, 4, 3]
    assert parsed["unparsed_headings"] == []


def test_single_shot_over_28_blocked_not_truncated():
    doc = _doc(_seg(1, 1, [(35, "一镜到底说很久")]))
    fixed, plan = pd_segments.repair_segment_format_text(doc, renumber=True)
    assert plan["blocked"] and "单镜" in plan["blocked"][0]
    assert "35" in fixed  # 原样保留，不静默截断


def test_engine_write_gate_numbering_and_split(tmp_path):
    from app.engine import _Toolkit
    from app.project import Project
    from app.skills import STAGES
    proj = Project.init(tmp_path / "proj", title="段格式", aspect="9:16",
                        target_seconds=600)
    proj.scaffold_episode("EP001", title="段格式")
    proj.set_product_drama({"flow": "drama10", "target_seconds": 600})
    kit = _Toolkit(proj, "EP001", STAGES["segment-prompts"],
                   require_overwrite_first=True)
    # 跳号首批拒绝落盘（应从段1写，收到段37）
    r = kit.write_file("视频提示词.md",
                       _seg(37, 11, [(18, "先处处看")]), mode="overwrite")
    assert r.startswith("[拒绝]") and "段1" in r, r
    assert not kit.target.exists()
    # 42s 段落盘前系统拆上/下，台词保留
    r = kit.write_file("视频提示词.md",
                       _doc(_seg(1, 1, [(10, "甲"), (10, "乙"),
                                        (10, "丙"), (12, "丁")])),
                       mode="overwrite")
    assert "已写入" in r and "拆为" in r, r
    segs = pd_segments.parse_segment_prompts(
        kit.target.read_text(encoding="utf-8"))["segments"]
    assert [s["label"] for s in segs] == ["段1上", "段1下"]
    # append 跳号拒绝（应写段2，收到段5）
    r = kit.write_file("视频提示词.md",
                       _seg(5, 1, [(10, "跳")], start=42), mode="append")
    assert r.startswith("[拒绝]") and "段2" in r, r
    # append 正常段2 通过
    r = kit.write_file("视频提示词.md",
                       _seg(2, 1, [(10, "二")], start=42), mode="append")
    assert "已写入" in r, r
    # 单镜>28s 本批拒绝落盘打回拆镜
    r = kit.write_file("视频提示词.md",
                       _seg(3, 1, [(35, "一镜到底")], start=52), mode="append")
    assert r.startswith("[拒绝]") and "单镜" in r, r


def test_repair_preview_confirm_backup_registry(tmp_path):
    from app.project import Project
    proj_obj = Project.init(tmp_path / "p1", title="修复", aspect="9:16",
                            target_seconds=600)
    proj_obj.scaffold_episode("EP001", title="修复")
    proj = proj_obj.root
    ep_dir = proj / "剧集" / "EP001"
    doc = _doc(_seg(1, 1, [(10, "甲"), (10, "乙"), (10, "丙"), (12, "丁")]),
               _seg(2, 1, [(10, "二")], start=42))
    (ep_dir / "视频提示词.md").write_text(doc, encoding="utf-8")
    (ep_dir / "段版本.json").write_text(
        '{"1": {"selected": 1, "versions": '
        '[{"version": 1, "file": "v1.mp4"}]}, "2": {"selected": 1, '
        '"versions": [{"version": 1, "file": "v2.mp4"}]}}',
        encoding="utf-8")

    pv = pd_segments.repair_segment_format(proj_obj, "EP001", confirm=False)
    assert pv["before_count"] == 2 and pv["after_count"] == 3
    assert (ep_dir / "视频提示词.md").read_text(encoding="utf-8") == doc
    out = pd_segments.repair_segment_format(
        proj_obj, "EP001", confirm=True,
        expected_mtime=pv["existing_mtime"])
    assert out["backup"]
    segs = pd_segments.parse_segment_prompts(
        (ep_dir / "视频提示词.md").read_text(encoding="utf-8"))["segments"]
    assert [s["duration"] for s in segs] == [20.0, 22.0, 10.0]
    assert list((proj / "历史").glob("*")) or list(ep_dir.glob("历史/*")) \
        or out["backup"]


def test_parenthetical_head_and_xx_placeholder_repaired():
    # 山珍海味段31/32真实形态：段号后括号备注 + 11:xx占位起止。
    # 旧解析整行不认、段并入上一段；现认标题、占位进格式问题、
    # 存量修复按累计时长回填确切时间码。
    seg31 = (
        "## 段 31（补写场11结尾·替牛/她傻不傻）｜场 11｜"
        "岳家老屋院里（夕阳更暖、院角小牛）·牵牛绳交到小满手上｜"
        "11:xx–11:xx｜22s｜2分镜\n\n"
        "上传素材：图片1=s11_岳家老屋院里.jpg（场景首帧）、"
        "图片2=01_小满.jpg（小满）\n\n```text\n院里。\n"
        "分镜1（0-11s）：小满：「她傻不傻」\n"
        "分镜2（11-22s）：小满：「替牛」\n"
        "负向：不要字幕\n```\n\n")
    seg32 = seg31.replace("段 31（补写场11结尾·替牛/她傻不傻）",
                          "段 32（补号场11收尾定格·产品与院落全貌）") \
        .replace("22s｜2分镜", "5s｜1分镜") \
        .replace("分镜1（0-11s）：小满：「她傻不傻」\n"
                 "分镜2（11-22s）：小满：「替牛」",
                 "分镜1（0-5s）：院落定格（无台词）")
    doc = _doc(_seg(30, 11, [(10, "先处处看")], start=640), seg31, seg32)
    parsed = pd_segments.parse_segment_prompts(doc)
    assert [x["declared_index"] for x in parsed["segments"]] == [30, 31, 32]
    assert parsed["unparsed_headings"] == []
    assert parsed["segments"][1]["header_placeholder"] is True
    fmt = pd_segments.segment_format_issues(parsed)
    assert len(fmt["placeholder_timecodes"]) == 2
    comp = pd_segments.segment_completeness(parsed, 660, "seedance-2.5")
    assert comp["complete"] is False
    fixed, plan = pd_segments.repair_segment_format_text(doc, renumber=True)
    assert "xx" not in fixed
    segs = pd_segments.parse_segment_prompts(fixed)["segments"]
    # 累计连续无占位（语速修复可缩拖延镜，秒数以修复后为准）
    assert segs[0]["header_start"] == 640.0
    for a, b in zip(segs, segs[1:]):
        assert a["header_end"] == b["header_start"]
    for x in segs:
        assert x["header_end"] - x["header_start"] == x["duration"]
    assert pd_segments.segment_format_issues(
        pd_segments.parse_segment_prompts(fixed))["placeholder_timecodes"] == []
    assert plan["remaining_issues"] == []


def test_existing_duplicate_uploads_deduped_in_append_repair():
    # 段21村婶甲/乙各重复：续写 append 只修本批时已有段重复
    # 上传也要清（旧口径整段跳过，横幅一直留）
    up = ("图片1=S01_院子.jpg（场景首帧）、图片2=01_村婶乙.jpg（村婶乙）、"
          "图片3=01_村婶甲.jpg（村婶甲）、图片4=01_村婶乙.jpg（村婶乙）、"
          "图片5=01_村婶甲.jpg（村婶甲）")
    doc = _doc(_seg(21, 8, [(10, "一勺粉")], uploads=up),
               _seg(22, 8, [(10, "来处")], start=10))
    fixed, plan = pd_segments.repair_segment_format_text(
        doc, renumber=False, only_labels={"段22"})
    assert fixed.count("01_村婶乙.jpg") == 1
    assert fixed.count("01_村婶甲.jpg") == 1
    assert plan["deduped_uploads"][0]["label"] == "段21"
    assert sorted(plan["deduped_uploads"][0]["files"]) == [
        "01_村婶乙.jpg", "01_村婶甲.jpg"]


def test_normal_title_no_placeholder_false_positive():
    doc = _doc(_seg(1, 1, [(10, "好")]))
    parsed = pd_segments.parse_segment_prompts(doc)
    assert parsed["segments"][0]["header_placeholder"] is False
    assert pd_segments.segment_format_issues(parsed)["placeholder_timecodes"] == []

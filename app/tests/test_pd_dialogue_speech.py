"""③台词完整+情绪语速+重复防线+12s锚定+重写指定段（脱敏夹具，mock不计费）。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import pd_common, pd_doc_edit, pd_duration, pd_script, pd_segments, pd_video
from app import pd_looks
from app.project import Project
from app.tests._adapter_src import adapter_source

SCRIPT = """### 场 1｜街道｜0:00–1:00
**场景**｜外景·街道·清晨
**人物**｜小林、阿婆
**画面**：小林扶阿婆过街，车流很急。
- **小林**（扶住阿婆）：阿婆，您慢点走，我扶您过这条街。
- **阿婆**（哽咽）：孩子，谢谢你，我这腿脚不中用了。
- **旁白**：清晨的街道，暖意先到了。
### 场 2｜店里｜1:00–2:00
**场景**｜内景·小店·上午
**人物**｜小林
- **小林**（对镜头口播）：家人们，这块抹布擦桌子就几秒，清水一泡就干净。
【广告植入】
- **小林**：今天九块九发十块，赶紧拍一单回家试试。
"""


def _seg(n, dur, shots, scene=1, title=None):
    body = "\n".join(
        f"分镜{i + 1}（{a}-{b}s）：{t}" for i, (a, b, t) in enumerate(shots))
    return (f"## 段 {n}｜场 {scene}｜街道 · {title or f'段{n}'}｜{dur}s\n\n"
            "**上传素材**：图片 1 = `s1_街道.jpg`（场景首帧）、"
            "图片 2 = `01_小林_现在.jpg`（小林现在造型）\n\n```\n"
            f"写实短剧。本段{dur}秒。人物参考图片2，场景参考图片1。\n"
            f"{body}\n音效：环境声。风格：胶片。\n"
            f"负向：{pd_segments.SEGMENT_NEGATIVE_CN}\n```\n\n")


def _doc(*segs):
    return "## 通用负向词（每段都带）\n\n```\nNo subtitles\n```\n\n" + "".join(segs)


FULL = _doc(
    _seg(1, 14, [(0, 4, '中景，情绪：平静叙事，小林说："阿婆，您慢点走，我扶您过这条街。"'),
                 (4, 9, '近景，情绪：悲伤哽咽，阿婆说："孩子，谢谢你，我这腿脚不中用了。"'),
                 (9, 14, '全景，旁白说："清晨的街道，暖意先到了。"')]),
    _seg(2, 16, [(0, 8, '中景，情绪：口播带货，小林说："家人们，这块抹布擦桌子就几秒，清水一泡就干净。"'),
                 (8, 16, '近景，小林说："今天九块九发十块，赶紧拍一单回家试试。"')],
         scene=2))


def test_dialogue_extraction_skips_stage_directions():
    lines = pd_segments.extract_script_dialogues(SCRIPT)
    assert [x["speaker"] for x in lines] == \
        ["小林", "阿婆", "旁白", "小林", "小林"]
    assert lines[1]["emotion"] == "悲伤哽咽"
    assert all("画面" not in x["text"] for x in lines)


def test_missing_dialogue_located_and_incomplete():
    doc = _doc(_seg(1, 8, [(0, 8, '小林说："阿婆，您慢点走，我扶您过这条街。"')]))
    comp = pd_segments.segment_completeness(pd_segments.parse_segment_prompts(doc), 120,
                                   "seedance-2.5", script_text=SCRIPT)
    assert comp["complete"] is False
    cov = comp["dialogue_coverage"]
    assert cov["covered_lines"] == 1 and cov["missing_count"] == 4
    assert cov["missing"][0]["scene"] == 1
    assert cov["missing"][0]["speaker"] == "阿婆"
    assert comp["missing_scenes"] == [2]
    assert comp["missing_count"] >= 1  # 续写只补缺失台词


def test_full_coverage_short_total_no_continue():
    # 台词全覆盖但总时长远低于目标：不自动续写凑数，只警告偏差
    comp = pd_segments.segment_completeness(pd_segments.parse_segment_prompts(FULL), 600,
                                   "seedance-2.5", script_text=SCRIPT)
    assert comp["dialogue_coverage"]["coverage"] == 1.0
    assert comp["complete"] is True
    assert comp["missing_count"] == 0
    assert "偏差" in comp["duration_warning"]


def test_long_dialogue_short_shot_compressed():
    doc = _doc(_seg(1, 6, [(0, 2, '小林说："' + "这句话真的很长很长要说好一会儿呢" * 2 + '"'),
                           (2, 6, "全景，街道空镜。")]))
    rep = pd_segments.speech_rate_report(pd_segments.parse_segment_prompts(doc))
    assert rep["compressed"] and rep["compressed"][0]["segment"] == 1
    assert "压缩" in rep["compressed"][0]["message"]


def test_short_dialogue_long_shot_dragged():
    doc = _doc(_seg(1, 12, [(0, 10, '小林说："走吧。"'),
                            (10, 12, "全景。")]))
    rep = pd_segments.speech_rate_report(pd_segments.parse_segment_prompts(doc))
    assert rep["dragged"]


def test_emotion_rates_same_chars_different_duration_pass():
    text = "我真的没有想到事情会变成今天这个样子啊"  # 19字
    sad = _doc(_seg(1, 10, [(0, 5, f'情绪：悲伤哽咽，小林说："{text}"'),
                            (5, 10, "近景，沉默。")]))
    angry = _doc(_seg(1, 10, [(0, 3.5, f'情绪：急促怒斥，小林喊："{text}"'),
                              (3.5, 10, "近景。")]))
    assert not pd_segments.speech_rate_report(
        pd_segments.parse_segment_prompts(sad))["issues"]
    assert not pd_segments.speech_rate_report(
        pd_segments.parse_segment_prompts(angry))["issues"]
    assert pd_duration.SPEECH_RATES["悲伤哽咽"] < pd_duration.SPEECH_RATES["急促怒斥"]


def test_duplicate_body_incomplete_and_validate():
    seg = _seg(1, 10, [(0, 5, '小林说："阿婆，您慢点走，我扶您过这条街。"'),
                       (5, 10, "全景，街道。")])
    doc = _doc(seg, seg.replace("段 1", "段 2", 1))
    parsed = pd_segments.parse_segment_prompts(doc)
    comp = pd_segments.segment_completeness(parsed, 120, "seedance-2.5",
                                   script_text=SCRIPT)
    assert comp["complete"] is False
    assert comp["duplicate_bodies"]["exact_groups"]
    errs = pd_segments.validate_segments(parsed, "seedance-2.5",
                                script_text=SCRIPT)
    assert any("正文完全重复" in e for e in errs)
    assert any("台词缺失" in e for e in errs)


def test_anchor_warning_and_format_block_no_12():
    segs = []
    for i in range(1, 13):
        chars = "字" * (10 + i * 8)
        segs.append(_seg(i, 12, [(0, 6, f'小林说："{chars}"'),
                                 (6, 12, f"全景，街道第{i}处。")],
                         title=f"标题{i}"))
    rep = pd_segments.speech_rate_report(pd_segments.parse_segment_prompts(_doc(*segs)))
    assert rep["anchor_warning"]
    block = pd_segments.segment_format_block("seedance-2.5", 660)
    assert "禁止默认12s锚定" in block
    assert "台词完整" in block and "5.6" in block and "4.6" in block
    assert "默认约 12" not in block and "默认约12" not in block
    plan = pd_duration.plan_segments(660, "seedance-2.5")
    assert plan["count_range"][0] < plan["count"] < plan["count_range"][1]


def test_dense_segment_long_sparse_short_suggested():
    dense = _doc(_seg(1, 22, [(0, 22, '小林说："' + "台词" * 50 + '"')]))
    sparse = _doc(_seg(1, 7, [(0, 3, '小林说："走吧，回家。"'),
                              (3, 7, "全景，收口。")]))
    d = pd_segments.speech_rate_report(pd_segments.parse_segment_prompts(dense))
    s = pd_segments.speech_rate_report(pd_segments.parse_segment_prompts(sparse))
    assert d["per_segment"][1]["suggested_seconds"] >= 18
    assert s["per_segment"][1]["suggested_seconds"] <= 8
    # 提交时长=标注时长小数向上取整，不回落12
    assert pd_duration.platform_seconds("seedance-2.5", 13.5) == 14
    assert pd_duration.platform_seconds("seedance-2.5", 22) == 22


def test_mount_recognizes_numbered_look_suffix():
    assert pd_looks.normalize_character_name(
        "沈知夏现在造型", "01_沈知夏_现在.jpg") == ("沈知夏", "现在")
    assert pd_looks.normalize_character_name(
        "沈知夏十年前造型", "01_沈知夏_十年前.jpg") == ("沈知夏", "十年前")
    doc = _doc(_seg(1, 10, [(0, 5, "中景，小林扶着阿婆走过街道。"),
                            (5, 10, "近景，小林回头。")]))
    parsed = pd_segments.parse_segment_prompts(doc)
    rep = pd_segments.segment_mount_report(
        parsed, {"小林": {"looks": [{"label": "现在"}]}}, "seedance-2.5")
    assert not [x for x in rep["missing_items"] if x["name"] == "小林"]


def test_rewrite_replace_only_specified_segments(tmp_path):
    p = Project.init(tmp_path / "proj", title="t", aspect="9:16")
    p.scaffold_episode("EP001", title="t")
    ep = p.ep_dir("EP001")
    (ep / "剧本.md").write_text(SCRIPT, encoding="utf-8")
    (ep / "视频提示词.md").write_text(FULL, encoding="utf-8")
    assert pd_doc_edit.parse_segment_spec("37,41-54") == [37] + list(range(41, 55))
    candidate = _seg(2, 18, [(0, 9, '情绪：口播带货，小林说："家人们，这块抹布擦桌子就几秒，清水一泡就干净。"'),
                            (9, 18, '小林说："今天九块九发十块，赶紧拍一单回家试试。"')],
                     scene=2, title="重写版")
    out = pd_doc_edit.apply_rewrite_segments(p, "EP001", "2", candidate)
    final = (ep / "视频提示词.md").read_text(encoding="utf-8")
    assert "重写版" in final and out["backup"]
    # 段1逐字不动
    assert _seg(1, 14, [(0, 4, '中景，情绪：平静叙事，小林说："阿婆，您慢点走，我扶您过这条街。"'),
                        (4, 9, '近景，情绪：悲伤哽咽，阿婆说："孩子，谢谢你，我这腿脚不中用了。"'),
                        (9, 14, '全景，旁白说："清晨的街道，暖意先到了。"')]) in final
    assert out["completeness"]["dialogue_coverage"]["coverage"] == 1.0


def test_rewrite_preview_paid_requires_confirm_and_muse_task(tmp_path):
    p = Project.init(tmp_path / "proj", title="t", aspect="9:16")
    p.scaffold_episode("EP001", title="t")
    ep = p.ep_dir("EP001")
    (ep / "剧本.md").write_text(SCRIPT, encoding="utf-8")
    (ep / "视频提示词.md").write_text(FULL, encoding="utf-8")
    try:
        pd_doc_edit.rewrite_segments_preview(p, "EP001", "2", suite="api",
                                    confirm=False)
        raise AssertionError("付费未确认应拦截")
    except ValueError as e:
        assert "confirm" in str(e)
    out = pd_doc_edit.rewrite_segments_preview(p, "EP001", "2", suite="muse")
    assert out["status"] == "muse_task" and out["task_id"]
    # 原文档未被改动
    assert (ep / "视频提示词.md").read_text(encoding="utf-8") == FULL


def test_frontend_wiring():
    js = adapter_source()
    for s in ("重写指定段", "pdRewriteSegs", "台词覆盖", "语速异常",
              "syncTopbarCost", "正文完全重复", "不锚定12s"):
        assert s in js, s
    assert "默认约12s" not in js


def test_quality_gate_and_state_consistency(tmp_path):
    """处理好了结果有问题：复制/丢台词在③质量门当场拦；
    完成状态只认文档校验，重复解析结果一致不回退。"""
    from app.engine import _stage_completeness
    p = Project.init(tmp_path / "proj", title="t", aspect="9:16")
    p.scaffold_episode("EP001", title="t")
    p.set_product_drama({"target_seconds": 600})
    ep = p.ep_dir("EP001")
    (ep / "剧本.md").write_text(SCRIPT, encoding="utf-8")
    seg = _seg(1, 10, [(0, 5, '小林说："阿婆，您慢点走，我扶您过这条街。"'),
                       (5, 10, "全景，街道。")])
    (ep / "视频提示词.md").write_text(
        _doc(seg, seg.replace("段 1", "段 2", 1)), encoding="utf-8")
    # 引擎先清理重复段条目再校验：重复被清、缺失台词仍打回续写
    errs = _stage_completeness(p, "EP001", "segment-prompts")
    assert errs and any("台词" in e for e in errs)
    comp = pd_segments.segment_completeness(pd_common.load_segments(p.root, "EP001"),
                                   600, "seedance-2.5",
                                   script_text=SCRIPT)
    assert comp["complete"] is False
    # 修复后文档校验即完成，连续两次判定一致（不残留过期未完成）
    (ep / "视频提示词.md").write_text(FULL, encoding="utf-8")
    assert _stage_completeness(p, "EP001", "segment-prompts") == []
    comp1 = pd_segments.segment_completeness(pd_common.load_segments(p.root, "EP001"),
                                    600, "seedance-2.5",
                                    script_text=SCRIPT)
    comp2 = pd_segments.segment_completeness(pd_common.load_segments(p.root, "EP001"),
                                    600, "seedance-2.5",
                                    script_text=SCRIPT)
    assert comp1["complete"] is comp2["complete"] is True


def test_duration_source_priority():
    # 手动留空：按参考视频实际
    ref = pd_duration.effective_target_seconds(
        {"reference": {"file": "x.mp4", "duration": 850}})
    assert ref["source"] == "reference" and ref["seconds"] == 850
    assert "参考视频实际时长" in ref["label"]
    # 手动留空：按剧本标注；改编说明原作 14:13/853 不得误读
    scr = pd_duration.effective_target_seconds(
        {}, "## 11分00秒竖屏带货短剧 · 仿写剧本\n"
            "> **原作**：《两根油条》（14分13秒）\n"
            "| 总时长 | 14:13（853 秒） | **11:00（660 秒）** |\n" + SCRIPT)
    assert scr["source"] == "script_annotated" and scr["seconds"] == 660
    scr2 = pd_duration.effective_target_seconds({}, "总时长 11:00\n" + SCRIPT)
    assert scr2["source"] == "script_annotated" and scr2["seconds"] == 660
    est = pd_duration.effective_target_seconds({}, SCRIPT * 8)
    assert est["source"] == "script_estimated" and est["seconds"] > 0
    # 灵感原创留空：系统默认约10分钟并明示
    insp = pd_duration.effective_target_seconds({})
    assert insp["source"] == "default" and insp["seconds"] == 600
    assert "系统默认" in insp["label"]
    # 手动填了：覆盖实际并警告；已有旧值（无标记）保留不清除
    man = pd_duration.effective_target_seconds(
        {"target_seconds": 660, "target_seconds_manual": True},
        "总时长 14:13\n" + SCRIPT)
    assert man["source"] == "manual" and man["seconds"] == 660
    assert "手动设定" in man["label"] and man["warning"]
    # 无手动标记旧值（旧默认600）不算手动：有上传实际时以上传为准
    # （团2：600旧默认 vs 参考视频850.2）
    legacy = pd_duration.effective_target_seconds(
        {"target_seconds": 600,
         "reference": {"file": "x.mp4", "duration": 850.2}})
    assert legacy["source"] == "reference" and legacy["seconds"] == 850.2
    legacy_scr = pd_duration.effective_target_seconds(
        {"target_seconds": 600}, "总时长 14:10\n" + SCRIPT)
    assert legacy_scr["source"] == "script_annotated"
    assert legacy_scr["seconds"] == 850
    legacy_insp = pd_duration.effective_target_seconds({"target_seconds": 660})
    assert legacy_insp["source"] == "default"
    assert legacy_insp["seconds"] == 600
    comp = pd_segments.segment_completeness(
        pd_segments.parse_segment_prompts(FULL), legacy["seconds"],
        "seedance-2.5", script_text=SCRIPT, duration_source=legacy)
    assert comp["target_seconds"] == 850.2
    assert comp["duration_source"]["source"] == "reference"
    # 清空手动：回实际来源
    cleared = pd_duration.effective_target_seconds(
        {"target_seconds": 660, "target_seconds_manual": False},
        "总时长 11:00\n" + SCRIPT)
    assert cleared["source"] == "script_annotated" and cleared["seconds"] == 660


def test_cost_fuse_and_prune_keeps_dialogue_checklist():
    from app import engine
    msgs = [{"role": "system", "content": "规则"},
            {"role": "tool", "content": "台词清单：" + "句" * 30000},
            {"role": "tool", "content": "已落盘段落" * 8000}]
    n = engine.prune_history(msgs, limit=1000)
    assert n >= 1
    assert "台词清单" in msgs[1]["content"] and len(msgs[1]["content"]) > 30000
    assert "已省略" in msgs[2]["content"]
    src = (Path(__file__).resolve().parent.parent / "app" / "engine.py"
           ).read_text(encoding="utf-8")
    assert "费用熔断暂停" in src and "200_000" in src
    assert "禁止 read_file 读图片" in pd_script.product_brief(
        {"target_seconds": 600}, "segment-prompts")


# ---- 台词级重复检测 + 安全删段（2026-12-18，脱敏自造台词）----
_L1 = "阿婆您慢点走这条街车多我扶您过去再给您买碗热粥"
_L2 = "孩子谢谢你我这腿脚不中用了走几步就喘得厉害"
_L3 = "家人们这块抹布擦桌子只要几秒清水一泡就干净了"


def _dlg_doc():
    # 17=19 形态：台词逐字相同、画面描述改写（正文相似度低）
    return _doc(
        _seg(1, 14, [(0, 7, f'中景推镜，小林说："{_L1}"'),
                     (7, 14, f'近景，阿婆说："{_L2}"')], title="过街"),
        _seg(2, 10, [(0, 10, f'中景，小林说："{_L3}"')],
             scene=2, title="口播"),
        _seg(3, 13, [(0, 6, f'全景俯拍完全不同的机位与光线，小林说："{_L1}"'),
                     (6, 13, f'特写手部与拐杖，阿婆说："{_L2}"')],
             title="换个拍法"),
        _seg(4, 10, [(0, 10, f'俯拍桌面特写，小林说："{_L3}"')],
             scene=2, title="再拍一遍"))


_DLG_SCRIPT = f"""### 场 1｜街道
- **小林**：{_L1}
- **阿婆**：{_L2}
### 场 2｜店里
- **小林**（口播）：{_L3}
"""


def test_dialogue_exact_dup_different_visuals_detected():
    parsed = pd_segments.parse_segment_prompts(_dlg_doc())
    comp = pd_segments.segment_completeness(parsed, 120, "seedance-2.5",
                                   script_text=_DLG_SCRIPT)
    assert comp["complete"] is False
    assert not comp["duplicate_bodies"]["exact_groups"]  # 正文不重复
    groups = comp["duplicate_dialogues"]["exact_groups"]
    assert [g["all_indices"] for g in groups] == [[1, 3], [2, 4]]
    # 只报超出②出现次数的后出现段，首现段不拦
    assert [g["indices"] for g in groups] == [[3], [4]]
    assert all(g["chars"] >= 20 and g["preview"] for g in groups)
    errs = pd_segments.validate_segments(parsed, "seedance-2.5",
                                script_text=_DLG_SCRIPT)
    assert any("台词完全重复" in e and "段1=段3" in e for e in errs)


def test_dialogue_intentional_repeat_in_script_allowed():
    script = f"### 场 1｜街道\n- **小林**：{_L1}\n- **小林**：{_L1}\n"
    two = _doc(_seg(1, 10, [(0, 10, f'小林说："{_L1}"')]),
               _seg(2, 10, [(0, 10, f'回声机位，小林说："{_L1}"')],
                    title="回声"))
    rep = pd_segments.duplicate_dialogue_report(
        pd_segments.parse_segment_prompts(two), script)
    assert not rep["exact_groups"]  # ②出现2次放行2段
    three = two + _seg(3, 10, [(0, 10, f'又一遍，小林说："{_L1}"')],
                       title="第三遍")
    rep3 = pd_segments.duplicate_dialogue_report(
        pd_segments.parse_segment_prompts(three), script)
    assert rep3["exact_groups"][0]["indices"] == [3]  # 超出才报
    assert rep3["exact_groups"][0]["script_allowance"] == 2


def test_dialogue_short_lines_not_flagged():
    doc = _doc(_seg(1, 6, [(0, 3, '小林说："嗯。"'),
                            (3, 6, '阿婆说："推了。"')]),
               _seg(2, 6, [(0, 3, '小林说："嗯。"'),
                           (3, 6, '阿婆说："推了。"')], title="短句"))
    rep = pd_segments.duplicate_dialogue_report(pd_segments.parse_segment_prompts(doc), "")
    assert not rep["exact_groups"] and not rep["similar_pairs"]


def test_same_scene_different_dialogue_not_flagged():
    # 团2式：同场景同机位、正文高度相像但台词不同，不误报
    doc = _doc(
        _seg(1, 12, [(0, 12, f'固定机位小店柜台前小林擦桌子，小林说："{_L1}"')]),
        _seg(2, 12, [(0, 12, f'固定机位小店柜台前小林擦桌子，小林说："{_L3}"')],
             title="同场景"))
    rep = pd_segments.duplicate_dialogue_report(
        pd_segments.parse_segment_prompts(doc), _DLG_SCRIPT)
    assert not rep["exact_groups"] and not rep["similar_pairs"]


def test_dialogue_similar_warns_but_complete():
    a = "清晨的街道上小林扶着阿婆慢慢走过路口她说这条路她走了整整四十年了"
    b = a[:-1] + "啦"
    script = f"### 场 1｜街道\n- **旁白**：{a}\n"
    doc = _doc(_seg(1, 10, [(0, 10, f'旁白说："{a}"')]),
               _seg(2, 10, [(0, 10, f'旁白说："{b}"')], title="近似"))
    comp = pd_segments.segment_completeness(pd_segments.parse_segment_prompts(doc), 120,
                                   "seedance-2.5", script_text=script)
    assert comp["duplicate_dialogues"]["similar_pairs"]
    assert not comp["duplicate_dialogues"]["exact_groups"]
    assert comp["complete"] is True  # 高相似仅警告可人工放行


def test_dialogue_unquoted_narration_counted():
    line = "清晨的街道暖意先到了小林扶着阿婆慢慢往前走去"
    doc = _doc(_seg(1, 10, [(0, 10, f"全景，旁白：{line}")]),
               _seg(2, 10, [(0, 10, f"俯拍，画外音：{line}")],
                    title="旁白重复"))
    rep = pd_segments.duplicate_dialogue_report(pd_segments.parse_segment_prompts(doc), "")
    assert rep["exact_groups"][0]["indices"] == [2]


def _proj_with_doc(tmp_path, doc, script=_DLG_SCRIPT):
    p = Project.init(tmp_path / "proj", title="t", aspect="9:16")
    p.scaffold_episode("EP001", title="t")
    ep = p.ep_dir("EP001")
    (ep / "剧本.md").write_text(script, encoding="utf-8")
    (ep / "视频提示词.md").write_text(doc, encoding="utf-8")
    return p, ep


def test_duplicate_dialogue_blocks_generation(tmp_path):
    p, ep = _proj_with_doc(tmp_path, _dlg_doc())
    home = pd_common.asset_home(p.root, "EP001")
    home.mkdir(parents=True, exist_ok=True)
    (home / "s1_街道.jpg").write_bytes(b"x")
    (home / "01_小林_现在.jpg").write_bytes(b"x")
    st = pd_video.segments_status(p, "EP001")
    flags = {s["index"]: s["duplicate_dialogue"] for s in st["segments"]}
    assert flags == {1: False, 2: False, 3: True, 4: True}
    # API 单段（含前端总传的未改 prompt_override）与 Muse 建任务都拦
    seg3 = next(s for s in st["segments"] if s["index"] == 3)
    for override in (None, seg3["prompt"]):
        try:
            pd_video.run_segment_api(p, "EP001", 3, model="seedance-2.5",
                               prompt_override=override)
            raise AssertionError("台词重复段应拦截")
        except ValueError as e:
            assert "台词" in str(e) and "完全重复" in str(e)
    try:
        pd_video.create_segment_muse_task(p, "EP001", 4)
        raise AssertionError("Muse 台词重复段应拦截")
    except ValueError as e:
        assert "完全重复" in str(e)


def test_delete_segments_preview_apply_and_registry(tmp_path):
    import json as _json
    p, ep = _proj_with_doc(tmp_path, _dlg_doc())
    vid = ep / "制作成果" / "视频"
    vid.mkdir(parents=True, exist_ok=True)
    reg = {}
    for i in range(1, 5):
        f = vid / f"SEG-{i:02d}_v1.mp4"
        f.write_bytes(b"v")
        reg[str(i)] = {"versions": [{
            "version": 1, "path": f.relative_to(p.root).as_posix(),
            "model": "m", "cost": 1.0, "source": "api"}],
            "selected": 1}
    (ep / "段版本.json").write_text(
        _json.dumps(reg, ensure_ascii=False), encoding="utf-8")
    pv = pd_doc_edit.delete_segments_preview(p, "EP001", "3,4")
    assert pv["before_count"] == 4 and pv["after_count"] == 2
    assert pv["before_seconds"] == 47 and pv["after_seconds"] == 24
    assert pv["coverage_before"]["covered_lines"] == 3
    assert pv["coverage_after"]["covered_lines"] == 3  # 删重复不丢台词
    assert pv["duplicate_dialogues_after"]["exact_groups"] == []
    assert [x["selected"] for x in pv["deleted"]] == [1, 1]
    # 预览不写盘
    assert "段 3" in (ep / "视频提示词.md").read_text(encoding="utf-8")
    out = pd_doc_edit.delete_segments(p, "EP001", "3,4",
                             expected_mtime=pv["existing_mtime"])
    assert out["ok"] and out["backup"] and out["registry_backup"]
    parsed = pd_common.load_segments(p.root, "EP001")
    assert [s["index"] for s in parsed["segments"]] == [1, 2]
    assert parsed["total_seconds"] == 24
    comp = pd_segments.segment_completeness(parsed, 120, "seedance-2.5",
                                   script_text=_DLG_SCRIPT)
    assert comp["complete"] is True
    new_reg = _json.loads((ep / "段版本.json").read_text(encoding="utf-8"))
    assert sorted(new_reg) == ["1", "2"]
    assert new_reg["1"]["selected"] == 1
    # 视频文件不删
    assert (vid / "SEG-03_v1.mp4").is_file()
    assert (vid / "SEG-04_v1.mp4").is_file()


def test_delete_middle_renumbers_and_migrates_selected(tmp_path):
    import json as _json
    doc = _doc(*[_seg(i, 10, [(0, 10, f'小林说："{_L1}第{i}遍不一样的尾巴{i}"')])
                 for i in range(1, 5)])
    p, ep = _proj_with_doc(tmp_path, doc, script="")
    reg = {str(i): {"versions": [{"version": 1,
                                  "path": f"剧集/EP001/制作成果/视频/SEG-{i:02d}_v1.mp4"}],
                    "selected": 1} for i in range(1, 5)}
    (ep / "段版本.json").write_text(
        _json.dumps(reg, ensure_ascii=False), encoding="utf-8")
    pv = pd_doc_edit.delete_segments_preview(p, "EP001", "2")
    assert pv["declared_mapping"] == {"3": 2, "4": 3}
    assert [(x["from"], x["to"]) for x in pv["affected_selected"]] == \
        [(3, 2), (4, 3)]
    pd_doc_edit.delete_segments(p, "EP001", "2",
                       expected_mtime=pv["existing_mtime"])
    text = (ep / "视频提示词.md").read_text(encoding="utf-8")
    assert "段 4" not in text and "段 3｜" in text
    new_reg = _json.loads((ep / "段版本.json").read_text(encoding="utf-8"))
    # 旧段3登记迁到新段2、旧段4迁到新段3，选定版随段走
    assert new_reg["2"]["versions"][0]["path"].endswith("SEG-03_v1.mp4")
    assert new_reg["3"]["versions"][0]["path"].endswith("SEG-04_v1.mp4")
    assert new_reg["2"]["selected"] == 1
    # 拼接/下载口径：选定清单按新段号认迁移后的登记
    vid = ep / "制作成果" / "视频"
    vid.mkdir(parents=True, exist_ok=True)
    for i in (1, 3, 4):
        (vid / f"SEG-{i:02d}_v1.mp4").write_bytes(b"v")
    plan = pd_video.selected_download_plan(p, "EP001")
    assert [x["index"] for x in plan["items"]] == [1, 2, 3]
    assert plan["missing"] == []


def test_delete_segments_conflict_and_guards(tmp_path):
    p, ep = _proj_with_doc(tmp_path, _dlg_doc())
    before = (ep / "视频提示词.md").read_text(encoding="utf-8")
    try:
        pd_doc_edit.delete_segments(p, "EP001", "3,4", expected_mtime=1)
        raise AssertionError("文档已改动应冲突拦截")
    except ValueError as e:
        assert "已被修改" in str(e)
    assert (ep / "视频提示词.md").read_text(encoding="utf-8") == before
    for spec in ("9", "1-4"):
        try:
            pd_doc_edit.delete_segments_preview(p, "EP001", spec)
            raise AssertionError(f"{spec} 应拦截")
        except ValueError:
            pass


def test_frontend_delete_and_dialogue_dup_wiring():
    js = adapter_source()
    for s in ("删除指定段", "pdDeleteSegs", "delete-preview",
              "台词完全重复", "duplicate_dialogue", "台词高度相似"):
        assert s in js, s

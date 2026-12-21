"""③出镜必挂 + 参考素材上限（图片≤10/视频≤5/音频≤5）mock 测试。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import pd_segments, pd_video

CHARS = {"宋屿": {"looks": []}, "许助理": {"looks": []},
         "周小满": {"looks": []}, "宋秀英": {"looks": []}}


def _seg(n, uploads, shots, start=0):
    ups = "、".join(f"图片 {i+1} = `{f}`（{nm}）"
                    for i, (f, nm) in enumerate(uploads))
    refs = "".join(f"参考图片{i+1}（{nm}）。" for i, (f, nm) in enumerate(uploads))
    body = "\n".join(f"分镜{i+1}（{i*2}-{i*2+2}s）：{t}"
                     for i, t in enumerate(shots))
    return (f"## 段 {n}｜场 1｜街道 · 段{n}｜0:{start:02d}–0:{start+12:02d}｜12s｜6分镜\n\n"
            f"**上传素材**：{ups}\n\n```\n{refs}\n{body}\n"
            "音效：环境声。\n风格：胶片。\n负向：不要字幕、变脸\n```\n")


def _doc(*segs):
    return "## 通用负向词（每段都带）\n\n```\nNo subtitles\n```\n\n" + "".join(segs)


BASE = [("s1_街道.jpg", "街道"), ("01_宋屿.jpg", "宋屿")]


def test_reaction_shot_missing_detected():
    doc = _doc(
        _seg(1, BASE + [("02_许助理.jpg", "许助理")],
             ["宋屿走来。", "许助理说：\"好。\""]),
        _seg(2, BASE, ["宋屿吃饭。", "宋屿抬头。", "宋屿放下碗。",
                       "宋屿起身。", "宋屿看向门口。",
                       "反应镜头：许助理站在门口握紧文件。"], start=12))
    parsed = pd_segments.parse_segment_prompts(doc)
    rep = pd_segments.segment_mount_report(parsed, CHARS, "seedance-2.5")
    assert rep["missing_count"] == 1
    item = rep["missing_items"][0]
    assert item["segment"] == 2 and item["name"] == "许助理"
    assert item["priority"] == "reaction"
    assert item["asset_file"] == "02_许助理.jpg"
    # 旧文档默认不阻断；新生成严格校验打回
    assert not any("漏挂" in e for e in
                   pd_segments.validate_segments(parsed, "seedance-2.5",
                                        characters=CHARS))
    errs = pd_segments.validate_segments(parsed, "seedance-2.5",
                                require_mounts=True, characters=CHARS)
    assert any("段2" in e and "许助理" in e and "漏挂" in e for e in errs)
    comp = pd_segments.segment_completeness(parsed, 24, "seedance-2.5",
                                   characters=CHARS)
    assert comp["mount_missing_count"] == 1 and comp["complete"] is True


def test_dialogue_mention_and_extras_not_flagged():
    doc = _doc(_seg(1, BASE, [
        "宋屿说：\"我让许助理拔的，秀英的名字在档案里。\"",
        "宋屿想起许助理，转身离开。两个药店男人擦肩而过，护士推床。",
        "宋屿看向招牌。"]))
    rep = pd_segments.segment_mount_report(pd_segments.parse_segment_prompts(doc),
                                  CHARS, "seedance-2.5")
    assert rep["missing_items"] == []


def test_wrong_look_stage_detected():
    doc = _doc(
        _seg(1, BASE + [("03_宋秀英_前期.jpg", "宋秀英前期"),
                        ("04_宋秀英_伪装.jpg", "宋秀英伪装")],
             ["宋秀英前期走来。"]),
        _seg(2, BASE + [("03_宋秀英_前期.jpg", "宋秀英前期")],
             ["伪装秀英低头扫地，宋屿看着她。"], start=12))
    rep = pd_segments.segment_mount_report(pd_segments.parse_segment_prompts(doc),
                                  CHARS, "seedance-2.5")
    items = [x for x in rep["missing_items"] if x["segment"] == 2]
    assert len(items) == 1 and items[0]["wrong_look"] is True
    assert items[0]["look"] == "伪装"
    assert items[0]["asset_file"] == "04_宋秀英_伪装.jpg"


def test_childhood_alias_and_prop_missing():
    doc = _doc(
        _seg(1, BASE + [("05_周小满_童年.jpg", "周小满童年"),
                        ("铜鱼.jpg", "铜鱼")],
             ["童年小满拉宋屿上岸，握着铜鱼。"]),
        _seg(2, BASE, ["宋屿坐在岸边。", "小满特写拉他上岸说：\"上来。\"",
                       "铜鱼特写被捏起照光。"], start=12))
    rep = pd_segments.segment_mount_report(pd_segments.parse_segment_prompts(doc),
                                  CHARS, "seedance-2.5")
    names = {(x["segment"], x["name"]) for x in rep["missing_items"]}
    assert (2, "周小满") in names and (2, "铜鱼") in names


def test_ref_image_limit_11_detected_10_passes():
    ups10 = [("s1_街道.jpg", "街道")] + \
        [(f"{i:02d}_道具{i}.jpg", f"道具{i}") for i in range(1, 10)]
    doc10 = _doc(_seg(1, ups10, ["宋屿走来。"]))
    # 宋屿未挂会漏挂，但超限口径只看张数
    errs10 = pd_segments.validate_segments(pd_segments.parse_segment_prompts(doc10),
                                  "seedance-2.5")
    assert not any("超上限" in e for e in errs10)
    ups11 = ups10 + [("10_道具10.jpg", "道具10")]
    doc11 = _doc(_seg(1, ups11, ["全景。"]))
    parsed11 = pd_segments.parse_segment_prompts(doc11)
    errs11 = pd_segments.validate_segments(parsed11, "seedance-2.5")
    assert any("参考图 11 张超上限 10 张" in e for e in errs11)
    rep = pd_segments.segment_mount_report(parsed11, CHARS, "seedance-2.5")
    assert rep["over_limit_segments"][0]["segment"] == 1
    # HappyWan 接口 50 张，③口径仍封顶 10
    assert pd_video.ref_limits("happywan")["image"] == 10
    assert pd_video.ref_limits("seedance")["image"] == 9
    assert pd_video.ref_limits("seedance-2.5") == {
        "image": 10, "video": 5, "audio": 5}


def test_ref_video_audio_limit():
    seg = _seg(1, BASE, ["宋屿走来。"]).replace(
        "**上传素材**：", "**上传素材**：视频 1 = `a.mp4`、视频 2 = `b.mp4`、"
        "视频 3 = `c.mp4`、视频 4 = `d.mp4`、视频 5 = `e.mp4`、"
        "视频 6 = `f.mp4`、音频 1 = `a.wav`、音频 2 = `b.wav`、"
        "音频 3 = `c.wav`、音频 4 = `d.wav`、音频 5 = `e.wav`、"
        "音频 6 = `f.wav`、")
    errs = pd_segments.validate_segments(pd_segments.parse_segment_prompts(_doc(seg)),
                                "seedance-2.5")
    assert any("参考视频" in e and "超上限 5" in e for e in errs)
    assert any("参考音频" in e and "超上限 5" in e for e in errs)


def test_tradeoff_when_at_cap():
    # 已挂满 10 张，反应人物漏挂=取舍明示，严格校验不打回该项
    ups = [("s1_街道.jpg", "街道"), ("01_宋屿.jpg", "宋屿"),
           ("02_许助理.jpg", "许助理")] + \
        [(f"{i:02d}_道具{i}.jpg", f"道具{i}") for i in range(3, 10)]
    assert len(ups) == 10
    doc = _doc(
        _seg(1, ups, ["宋屿与许助理说话。"]),
        _seg(2, [u for u in ups if "许助理" not in u[0]] +
             [("10_道具10.jpg", "道具10")],
             ["宋屿吃饭。", "宋屿抬头。", "宋屿放下碗。", "宋屿起身。",
              "宋屿看门口。", "反应镜头：许助理站在门口。"], start=12))
    parsed = pd_segments.parse_segment_prompts(doc)
    rep = pd_segments.segment_mount_report(parsed, CHARS, "seedance-2.5")
    assert rep["tradeoff_items"] and \
        rep["tradeoff_items"][0]["name"] == "许助理"
    errs = pd_segments.validate_segments(parsed, "seedance-2.5",
                                require_mounts=True, characters=CHARS)
    assert not any("许助理" in e and "漏挂" in e for e in errs)


def test_format_block_mount_and_limits():
    block = pd_segments.segment_format_block("seedance-2.5", 630)
    assert "出镜必挂" in block and "反应镜头" in block
    assert "图片最多 10 张" in block and "视频 5 条" in block
    assert "音频 5 条" in block and "11 张图" in block
    assert "台词" in block and "群演" in block


def test_fix_mounts_one_click(tmp_path):
    from app.project import Project
    root = tmp_path / "proj"
    ep_dir = root / "剧集" / "EP001"
    ep_dir.mkdir(parents=True)
    (root / "short-drama.json").write_text(
        '{"title":"t","product_drama":{"target_model":"seedance-2.5",'
        '"target_seconds":24}}', encoding="utf-8")
    doc = _doc(
        _seg(1, BASE + [("02_许助理.jpg", "许助理")],
             ["宋屿走来。", "许助理说：\"好。\""]),
        _seg(2, BASE, ["宋屿吃饭。", "宋屿抬头。", "宋屿放下碗。",
                       "宋屿起身。", "宋屿看门口。",
                       "反应镜头：许助理站在门口。"], start=12))
    (ep_dir / "视频提示词.md").write_text(doc, encoding="utf-8")
    (ep_dir / "剧本.md").write_text(
        "## 人物表\n\n| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n"
        "|---|---|---|---|---|\n| 宋屿 | 30 | 主角 | 外套 | 沉稳 |\n"
        "| 许助理 | 28 | 助理 | 西装 | 干练 |\n", encoding="utf-8")
    p = Project(root)
    r = pd_segments.fix_segment_mounts(p, "EP001")
    assert len(r["fixed"]) == 1 and r["backup"]
    assert r["report"]["missing_count"] == 0
    text = (ep_dir / "视频提示词.md").read_text(encoding="utf-8")
    assert "02_许助理.jpg" in text.split("## 段 2")[1]
    assert "参考图片3（许助理）" in text

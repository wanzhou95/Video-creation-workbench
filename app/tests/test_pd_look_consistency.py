"""人物一致性：多造型人物图（三视图+人脸同图）、段参考图挂载。

用户定版（2026-12-16）：每套造型一张人物图，图内三视图全身
（锁服装）+人脸近景（锁脸）同图；不同场景不同穿着按造型拆图；
⑤挂对应造型一张图，超限按人物>场景>产品>道具舍弃并提示。
tmp 项目 mock，不计费，不碰真实数据。
"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import media, pd_looks, product_drama, styles
from app.config import settings
from app.project import Project

TABLE = (
    "# 人物表\n\n"
    "| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n|---|---|---|---|---|\n"
    "| 苏晚 | 26岁 | 羽绒服厂厂长 | 前期（路口/医院）：香槟色礼服裙+蓝色工装外套，"
    "低马尾，几乎素颜，平底浅口鞋；后期（车间/直播区）：蓝色工装外套+素色针织衫"
    "+直筒长裤，低马尾，素颜，挂工牌 | 善良果决；产品实测第一人 |\n"
    "| 陆则 | 28岁 | 集团继承人 | 深灰色西装+白衬衫，短发，皮鞋 | 优柔寡断；袖手旁观 |\n")
PROMPTS = (
    "## 段 1｜场 1｜城市路口 · 路口救人\n\n"
    "**上传素材**：图 1 = `s1_路口救人.jpg`（场景首帧）、"
    "图 2 = `01_苏晚.jpg`（苏晚）、图 3 = `02_陆则.jpg`（陆则）\n\n"
    "```text\n城市路口清晨。人物形象参考图2（苏晚），场景参考图1。苏晚造型：前期。\n"
    "分镜1（0-2s）：苏晚穿香槟色礼服裙站在路口。\n```\n\n"
    "## 段 2｜场 2｜车间 · 直播\n\n"
    "**上传素材**：图 1 = `s2_车间.jpg`（场景首帧）、"
    "图 2 = `01_苏晚.jpg`（苏晚）\n\n"
    "```text\n车间直播区。人物形象参考图2（苏晚），场景参考图1。苏晚造型：后期。\n"
    "分镜1（0-2s）：苏晚穿工装外套挂工牌介绍产品。\n```\n")


def _proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    preset = styles._PRESET_BY_ID["photoreal_drama"]
    cfg = {"title": "demo", "generation_suite": "api",
           "creator_authority": {"production_profile": {"choices": {"form": "商品短剧"}}},
           "product_drama": {"flow": "drama10", "target_model": "seedance-2.5",
                             "product": {"name": "湿巾"}},
           "style_id": "photoreal_drama", "style_name": preset["name"],
           "style_prompt": preset["prompt"], "style_negative": preset["negative"]}
    (root / "short-drama.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(settings, "volcengine_image_configured", True)
    ep = root / "剧集" / "EP001"
    (ep / "视频提示词.md").write_text(PROMPTS, encoding="utf-8")
    (ep / "人物表.md").write_text(TABLE, encoding="utf-8")
    return Project(root)


def test_multi_look_one_sheet_per_look(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    assets = product_drama.assets_status(p, "EP001")["assets"]
    files = [a["file"] for a in assets]
    for f in ("01_苏晚_前期.jpg", "01_苏晚_后期.jpg", "02_陆则.jpg"):
        assert f in files, files
    assert not any("_三视图" in f or "_人脸" in f for f in files), files
    by = {a["file"]: a for a in assets}
    early = by["01_苏晚_前期.jpg"]["prompt"]
    late = by["01_苏晚_后期.jpg"]["prompt"]
    assert "香槟色礼服裙" in early and "挂工牌" not in early
    assert "挂工牌" in late and "不要礼服裙" in late  # 前期服饰只在负向排除出现
    # 一张图含三视图全身 + 人脸近景
    assert "正面、侧面、背面" in early and "人脸近景" in early
    assert "full-body front, side and back views" in early
    assert "close-up portrait of the same face" in early
    assert "photo collage of the same real person" in early
    for bad in ("设定图", "character sheet", "表情拼图", "4个表情", "半身肖像"):
        assert bad not in early, bad
    assert by["01_苏晚_前期.jpg"]["group"] == "苏晚·前期"
    assert "锁脸" in by["01_苏晚_前期.jpg"]["consistency_note"]
    # 后套造型以首套为参考保脸；首套无参考
    assert by["01_苏晚_后期.jpg"]["reference"]["file"] == "01_苏晚_前期.jpg"
    assert by["01_苏晚_前期.jpg"]["reference"] is None


def test_segment_refs_mount_matching_look_sheet(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    home = product_drama.asset_home(p.root, "EP001")
    home.mkdir(parents=True, exist_ok=True)
    for f in ("s1_路口救人.jpg", "s2_车间.jpg", "01_苏晚_前期.jpg",
              "01_苏晚_后期.jpg", "02_陆则.jpg"):
        (home / f).write_bytes(b"img")
    st = product_drama.segments_status(p, "EP001", model="seedance-2.5")
    seg1, seg2 = st["segments"]
    assert [r["file"] for r in seg1["refs"]] == [
        "s1_路口救人.jpg", "01_苏晚_前期.jpg", "02_陆则.jpg"]
    assert [r["file"] for r in seg2["refs"]] == [
        "s2_车间.jpg", "01_苏晚_后期.jpg"]
    assert not seg1["missing"] and not seg2["missing"]
    out = pd_looks.rewrite_ref_numbers(seg1["prompt"], seg1["refs"], word="图片")
    assert "图片2（苏晚三视图+人脸锁脸锁服装）" in out


def test_missing_look_image_reported_not_silent(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    st = product_drama.segments_status(p, "EP001", model="seedance-2.5")
    assert "01_苏晚_后期.jpg" in st["segments"][1]["missing"]
    ep = p.root / "剧集" / "EP001"
    (ep / "视频提示词.md").write_text(
        PROMPTS.replace("苏晚造型：后期。", "").replace("车间", "室内")
        .replace("直播", "室内"), encoding="utf-8")
    st2 = product_drama.segments_status(p, "EP001", model="seedance-2.5")
    assert any("未标注当前造型" in w
               for w in st2["segments"][1]["ref_warnings"])


def test_ref_priority_drops_prop_before_character(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    seg = {"scene": "路口", "title": "t", "prompt": "苏晚造型：前期",
           "uploads": [{"n": 1, "file": "s1_路口.jpg", "name": "场景首帧"},
                       {"n": 2, "file": "01_苏晚.jpg", "name": "苏晚"},
                       {"n": 3, "file": "保温杯.jpg", "name": "保温杯"},
                       {"n": 4, "file": "_ref_product.png", "name": "湿巾包装"}]}
    characters = product_drama.load_character_table(p.root, "EP001")["characters"]
    home = product_drama.asset_home(p.root, "EP001")
    res = pd_looks.resolve_segment_refs(
        seg, home=home, project_root=p.root, characters=characters,
        asset_kind_fn=product_drama.asset_kind, max_refs=3)
    kept = [r["file"] for r in res["refs"]]
    assert "01_苏晚_前期.jpg" in kept
    assert "保温杯.jpg" in [d["file"] for d in res["dropped"]]
    assert any("优先级舍弃" in w for w in res["warnings"])


def test_batch_second_look_uses_first_as_reference(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    seen = []

    def fake_run_image(prompt, **kw):
        seen.append(kw)
        out = Path(kw["out_dir"]) / f"{kw['anchor_label']}_v1.jpeg"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"img")
        return {"output_path": str(out), "version": 1}

    monkeypatch.setattr(media, "run_image", fake_run_image)
    product_drama.generate_assets(
        p, "EP001", suite="api", confirm=True,
        files=["01_苏晚_前期.jpg", "01_苏晚_后期.jpg"])
    assert seen[0]["aspect_ratio"] == "16:9"
    assert seen[1]["aspect_ratio"] == "16:9"
    assert seen[1]["reference_image"].endswith("01_苏晚_前期.jpg")


def test_segment_format_rule_look_annotation():
    block = product_drama.segment_format_block("seedance-2.5", 600)
    assert "造型：前期/后期" in block
    assert "01_<人物名>_前期.jpg" in block
    assert "不要拿前期服装图生成后期段落" in block


def test_frontend_group_and_warning_wiring():
    adapter = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(
        encoding="utf-8")
    assert "a.consistency_note" in adapter
    assert "a.group || a.name" in adapter
    assert "s.ref_warnings" in adapter



def test_look_card_segments_split_by_look(tmp_path, monkeypatch):
    # 回归：后期卡曾标「段1、2、3等64段引用」与前期重复——展开时
    # 每套造型复制了人物全部引用段。引用段须按造型拆分，未标注段
    # 归第一套并注明，不同时算给两张卡。
    p = _proj(tmp_path, monkeypatch)
    ep = p.root / "剧集" / "EP001"
    (ep / "视频提示词.md").write_text(
        PROMPTS +
        "## 段 3｜场 3｜室内 · 谈话\n\n"
        "**上传素材**：图 1 = `s3_室内.jpg`（场景首帧）、"
        "图 2 = `01_苏晚.jpg`（苏晚）\n\n"
        "```text\n室内谈话。人物形象参考图2（苏晚），场景参考图1。\n"
        "分镜1（0-2s）：苏晚坐在桌边说话。\n```\n" +
        "## 段 4｜场 4｜医院走廊 · 垫付\n\n"
        "**上传素材**：图 1 = `s4_医院.jpg`（场景首帧）、"
        "图 2 = `01_苏晚.jpg`（苏晚）\n\n"
        "```text\n医院走廊。人物形象参考图2（苏晚），场景参考图1。\n"
        "分镜1（0-2s）：苏晚站在缴费窗口前。\n```\n",
        encoding="utf-8")
    assets = product_drama.assets_status(p, "EP001")["assets"]
    by = {a["file"]: a for a in assets}
    early, late = by["01_苏晚_前期.jpg"], by["01_苏晚_后期.jpg"]
    # 段1标注前期、段4场景词医院命中前期、段3未标注暂按前期；段2后期
    assert early["segments"] == [1, 3, 4], early["segments"]
    assert late["segments"] == [2], late["segments"]
    assert early["segments_unmarked"] == [3]
    assert "未标注造型·暂按前期" in early["segments_note"]
    assert late["segments_note"] == ""
    # 两张卡引用段不重叠、合计等于人物全部引用段
    assert not set(early["segments"]) & set(late["segments"])
    # ⑤缺图同口径：后期图缺失只影响段2，前期段不报后期图缺失
    st = product_drama.segments_status(p, "EP001", model="seedance-2.5")
    missing = {s["index"]: s["missing"] for s in st["segments"]}
    assert "01_苏晚_后期.jpg" in missing[2]
    assert all("01_苏晚_后期.jpg" not in missing[i] for i in (1, 3, 4))
    # 前端缺图占位显示未标注说明
    adapter = (Path(__file__).resolve().parent.parent / "web"
               / "adapter.js").read_text(encoding="utf-8")
    assert "a.segments_note" in adapter

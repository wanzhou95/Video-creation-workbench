"""上传③素材清单格式兼容回归（2026-12-18 丝瓜抹布）。

根因：外部文件每段写「**上传素材（按顺序）**：@图片1 = …」，
解析器只认「上传素材」后紧跟冒号，56 段 uploads 全空、④清单
为零、165 处假漏挂；②末尾「逐场对应」表沿用人物表表头被误
注册成人物（38 处假漏挂）；上传预览素材数=0 不警告静默导入。
修复：放宽上传行+嵌套括号名清洗、人物表标题/新表头重置、
预览硬警告、④空状态分情形、商品名匹配映射产品图。
夹具为同格式脱敏最小样本，tmp mock，不计费，不碰真实数据。
"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import media, product_drama, styles
from app.project import Project
from app.tests._adapter_src import adapter_source

WEB = Path(__file__).resolve().parent.parent / "web"

# 外部文件格式：段头带场/时间码/秒数，上传行带（按顺序）限定语，
# @图片N 引用，括号名嵌套描述，商品写 p1_ 道具编码
EXTERNAL_DOC = (
    "# 《测试剧》分镜提示词（全片 2 段）\n\n"
    "## 段 1｜场 1｜十年前·茶馆·雨夜｜0:00.0–0:12.0｜12.0s｜3 分镜\n"
    "**上传素材（按顺序）**：@图片1 = `s1_茶馆.jpg`（茶馆（十年前，雨夜））；"
    "@图片2 = `01_阿青.jpg`（阿青（十年前：青布衫，低马尾））；"
    "@图片3 = `02_老周.jpg`（老周（十年前：灰夹克））\n\n"
    "```text\n"
    "场景参考@图片1，人物形象参考@图片2（阿青）、@图片3（老周）。\n"
    "分镜1（0-6s）：中景，阿青推门进茶馆，老周抬头。\n"
    "分镜2（6-12s）：近景，阿青说：\"我回来了。\"\n"
    "负向：无字幕无水印\n"
    "```\n\n"
    "## 段 2｜场 2｜十年后·茶馆·清晨｜0:12.0–0:24.0｜12.0s｜3 分镜\n"
    "**上传素材（按顺序）**：@图片1 = `s1_茶馆.jpg`（茶馆（十年后，清晨））；"
    "@图片2 = `01_阿青.jpg`（阿青（十年后：米色风衣））；"
    "@图片3 = `p1_吸水抹布.jpg`（吸水抹布（包装正面））\n\n"
    "```text\n"
    "场景参考@图片1，人物形象参考@图片2（阿青），产品参考@图片3。\n"
    "分镜1（0-6s）：中景，阿青拿起吸水抹布擦桌子。\n"
    "分镜2（6-12s）：特写，桌面一擦就干。\n"
    "负向：无字幕无水印\n"
    "```\n")

# 系统生成格式（既有口径不回归）
GENERATED_DOC = (
    "## 段 1｜场 1｜街道 · 开场｜0:00–0:12｜12s｜2分镜\n"
    "**上传素材**：图 1 = `s1_街道.jpg`（场景首帧）、"
    "图 2 = `01_小林.jpg`（小林）、图 3 = `C02`（阿May）\n\n"
    "```text\n"
    "场景参考图 1，人物形象参考图 2（小林）、图 3（阿May）。\n"
    "分镜1（0-6s）：中景，小林走在街道上。\n"
    "分镜2（6-12s）：近景，阿May挥手。\n"
    "负向：无字幕无水印\n"
    "```\n")

SCRIPT_WITH_TAIL_TABLE = (
    "# 《测试剧》\n\n## 人物表\n\n"
    "| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n"
    "|---|---|---|---|---|\n"
    "| 阿青 | 28 | 茶馆继承人 | 青布衫，低马尾 | 话少 |\n"
    "| 老周 | 55 | 茶馆老板 | 灰夹克 | 嘴硬心软 |\n\n"
    "## 与原作逐场对应\n\n"
    "| 场次 | 原作场景 | 仿写场景 |\n"
    "|---|---|---|\n"
    "| 场 1 | 十年前·老街/日用品厂 | 十年前·茶馆 |\n"
    "| 场 2 | 十年后·老街/日用品厂 | 十年后·茶馆 |\n")


def _proj(tmp_path, monkeypatch, prompts=EXTERNAL_DOC,
          product_name="超强吸水抹布"):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    preset = styles._PRESET_BY_ID["photoreal_drama"]
    cfg = {"title": "demo", "generation_suite": "api",
           "creator_authority": {"production_profile": {
               "choices": {"form": "商品短剧"}}},
           "product_drama": {"flow": "drama10",
                             "target_model": "seedance-2.5",
                             "product": {"name": product_name}},
           "style_id": "photoreal_drama", "style_name": preset["name"],
           "style_prompt": preset["prompt"],
           "style_negative": preset["negative"]}
    (root / "short-drama.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    (root / "剧集" / "EP001" / "视频提示词.md").write_text(
        prompts, encoding="utf-8")
    return Project(root)


def test_external_upload_line_with_qualifier_parsed():
    parsed = product_drama.parse_segment_prompts(EXTERNAL_DOC)
    assert len(parsed["segments"]) == 2
    assert parsed["total_seconds"] == 24.0
    assert [len(s["uploads"]) for s in parsed["segments"]] == [3, 3]
    # 嵌套括号名清洗干净，不带描述串
    names = [u["name"] for s in parsed["segments"] for u in s["uploads"]]
    assert names == ["茶馆", "阿青", "老周", "茶馆", "阿青", "吸水抹布"]
    assets = product_drama.extract_assets(parsed)
    assert {a["file"] for a in assets} == {
        "s1_茶馆.jpg", "01_阿青.jpg", "02_老周.jpg", "p1_吸水抹布.jpg"}
    kinds = {a["file"]: a["kind"] for a in assets}
    assert kinds["s1_茶馆.jpg"] == "scene"
    assert kinds["01_阿青.jpg"] == "character"
    # 出镜人物都已挂载，不再假漏挂
    chars = product_drama.parse_character_table(SCRIPT_WITH_TAIL_TABLE)
    report = product_drama.segment_mount_report(parsed, chars)
    assert report["missing_items"] == []


def test_generated_format_still_parsed():
    parsed = product_drama.parse_segment_prompts(GENERATED_DOC)
    assert len(parsed["segments"]) == 1
    uploads = parsed["segments"][0]["uploads"]
    assert [u["file"] for u in uploads] == [
        "s1_街道.jpg", "01_小林.jpg", "C02.jpg"]
    assert [u["name"] for u in uploads] == ["场景首帧", "小林", "阿May"]


def test_tail_table_not_registered_as_characters():
    chars = product_drama.parse_character_table(SCRIPT_WITH_TAIL_TABLE)
    assert set(chars) == {"阿青", "老周"}
    # 无标题分隔、直接接另一张表时同样不误注册
    no_heading = SCRIPT_WITH_TAIL_TABLE.replace(
        "## 与原作逐场对应\n\n", "")
    chars2 = product_drama.parse_character_table(no_heading)
    assert set(chars2) == {"阿青", "老周"}


def test_preview_warns_when_no_assets_recognized(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    no_list = (
        "## 段 1｜场 1｜茶馆 · 开场｜0:00–0:12｜12s｜2分镜\n\n"
        "```text\n分镜1（0-6s）：中景，阿青进门。\n"
        "分镜2（6-12s）：近景，老周抬头。\n负向：无字幕\n```\n")
    pv = product_drama.preview_segment_prompt_upload(
        p, "EP001", no_list.encode("utf-8"), "视频提示词.md")
    assert pv["can_import"] is True and pv["segment_count"] == 1
    assert pv["asset_count"] == 0
    assert any("素材清单未识别，④将为空" in w for w in pv["warnings"])
    # 清单可识别时无此警告
    pv2 = product_drama.preview_segment_prompt_upload(
        p, "EP001", EXTERNAL_DOC.encode("utf-8"), "视频提示词.md")
    assert pv2["asset_count"] == 4
    assert not any("素材清单未识别" in w for w in pv2["warnings"])


def test_product_name_maps_prop_asset_to_product(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    d = product_drama.assets_status(p, "EP001")
    assert d["segment_count"] == 2
    by_file = {a["file"]: a for a in d["assets"]}
    assert set(by_file) == {"s1_茶馆.jpg", "01_阿青.jpg",
                            "02_老周.jpg", "p1_吸水抹布.jpg"}
    # p1_ 商品按产品名映射为产品图（用上传原图不 AI 重绘）
    assert by_file["p1_吸水抹布.jpg"]["kind"] == "product"
    assert "原图" in by_file["p1_吸水抹布.jpg"]["prompt"]


def test_frontend_warning_and_empty_state_wiring():
    js = adapter_source()
    # 上传预览硬警告 + 确认按钮明示后果
    assert "素材清单未识别，④将为空" in js
    assert "仍要导入（④将为空）" in js
    # ④空状态分情形：③已有段不引导重新生成
    assert "③已有 " in js and "去③检查素材清单" in js
    assert "不用重新生成③" in js
    assert "去③生成段提示词" in js  # 还没有③时原引导保留


def test_scene_name_containing_alias_not_missing():
    # 场景名含人物简称（永福日用品厂 vs 周永福）不算出镜漏挂；
    # 人物真以简称出镜仍报漏挂
    doc = (
        "## 段 1｜场 1｜永福日用品厂·车间｜0:00–0:12｜12s｜2分镜\n"
        "**上传素材（按顺序）**：@图片1 = `s2_永福日用品厂.jpg`（永福日用品厂车间）；"
        "@图片2 = `08_孙师傅.jpg`（孙师傅）\n\n"
        "```text\n场景参考@图片1，人物形象参考@图片2（孙师傅）。\n"
        "分镜1（0-6s）：中景，永福日用品厂车间，孙师傅摇头。\n"
        "分镜2（6-12s）：永福日用品厂车间，孙师傅说：{两天内到账。}\n"
        "负向：无字幕\n```\n\n"
        "## 段 2｜场 1｜永福日用品厂·车间｜0:12–0:24｜12s｜2分镜\n"
        "**上传素材（按顺序）**：@图片1 = `s2_永福日用品厂.jpg`（永福日用品厂车间）；"
        "@图片2 = `08_孙师傅.jpg`（孙师傅）\n\n"
        "```text\n场景参考@图片1，人物形象参考@图片2（孙师傅）。\n"
        "分镜1（0-6s）：中景，永福日用品厂车间，永福握着手机发愁。\n"
        "分镜2（6-12s）：永福日用品厂车间，孙师傅叹气。\n"
        "负向：无字幕\n```\n")
    chars = {"周永福": {"name": "周永福"}, "孙师傅": {"name": "孙师傅"}}
    parsed = product_drama.parse_segment_prompts(doc)
    report = product_drama.segment_mount_report(parsed, chars)
    assert [(x["label"], x["name"]) for x in report["missing_items"]] == [
        ("段2", "周永福")]

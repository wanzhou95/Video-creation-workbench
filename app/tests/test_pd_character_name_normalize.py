"""人物图提示词没用上人物表造型回归（2026-12-16 用户截图）。

根因：③清单括号名带描述后缀（「张佳琳前期人物图，三视图+人脸
同图」「万鑫人物图」），与人物表人名精确匹配失败，提示词只剩
通用三视图句、段线索也因人名对不上捡不到，模型默认生成黑色
西装套装，三人造型一模一样。修复：人名归一化剥序号/人物图/
三视图后缀与造型段；已生成旧图按提示词指纹标过期。
tmp 项目 mock，不计费，不碰真实数据。
"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import media, pd_looks, product_drama, styles
from app.config import settings
from app.project import Project

PROMPTS = (
    "## 段 1｜场 1｜乡村麻将室 · 掀桌\n\n"
    "**上传素材**：图片 1 = `s1_乡村麻将室.jpg`（乡村麻将室场景首帧）、"
    "图片 2 = `01_张佳琳_前期.jpg`（张佳琳前期人物图，三视图+人脸同图）、"
    "图片 3 = `03_万鑫.jpg`（万鑫人物图，三视图+人脸同图）、"
    "图片 4 = `07_林城.jpg`（林城人物图）\n\n"
    "```text\n乡村麻将室。人物形象参考图片2（张佳琳），场景参考图片1。\n"
    "分镜1（0-2s）：中景，张佳琳站在麻将桌旁。\n```\n\n"
    "## 段 2｜场 2｜董事长办公室 · 上任\n\n"
    "**上传素材**：图片 1 = `s7_办公室.jpg`（办公室场景首帧）、"
    "图片 2 = `02_张佳琳_后期.jpg`（张佳琳后期人物图）\n\n"
    "```text\n办公室。人物形象参考图片2（张佳琳），场景参考图片1。\n"
    "分镜1（0-2s）：中景，张佳琳坐在办公桌后。\n```\n")

TABLE = (
    "# 人物表\n\n"
    "| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n|---|---|---|---|---|\n"
    "| 张佳琳 | 30 | 董事长继承人 | 前期（工厂/家里）：素色针织衫+深色工装外套"
    "+直筒长裤+平底鞋，低马尾、几乎素颜；后期（公司）：深灰西装套装+白衬衫，"
    "头发盘起，唇色转正红 | 委屈痛苦、话少刀快 |\n"
    "| 万鑫 | 33 | 张佳琳丈夫 | 起球深色卫衣+旧夹克+松垮运动裤+脏球鞋，"
    "胡子拉碴，粗金链（假金） | 爱赌博 |\n"
    "| 林城 | 45 | 麻将友 | 黑皮夹克+深色T恤+牛仔裤，寸头、金戒指，"
    "左眉旧疤 | 心黑 |\n")


def _proj(tmp_path, monkeypatch, table=TABLE):
    root = tmp_path / "demo"
    ep = root / "剧集" / "EP001"
    ep.mkdir(parents=True)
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
    (ep / "视频提示词.md").write_text(PROMPTS, encoding="utf-8")
    if table:
        (ep / "人物表.md").write_text(table, encoding="utf-8")
    return Project(root)


def test_normalize_character_name():
    n = pd_looks.normalize_character_name
    assert n("张佳琳前期人物图，三视图+人脸同图",
             "01_张佳琳_前期.jpg") == ("张佳琳", "前期")
    assert n("万鑫人物图", "03_万鑫.jpg") == ("万鑫", "")
    assert n("前台职员人物图", "10_前台.jpg") == ("前台职员", "")
    assert n("张佳琳", "C01.jpg") == ("张佳琳", "")
    assert n("张佳琳后期", "C02.jpg") == ("张佳琳", "后期")
    assert n("", "01_苏晚_前期_三视图_v1.jpeg") == ("苏晚", "前期")


def test_table_look_used_despite_descriptor_suffix(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    d = product_drama.assets_status(p, "EP001")
    assert d["character_table"]["missing_characters"] == []
    by = {a["file"]: a for a in d["assets"]}
    early = by["01_张佳琳_前期.jpg"]
    late = by["02_张佳琳_后期.jpg"]
    wan = by["03_万鑫.jpg"]
    lin = by["07_林城.jpg"]
    for a in (early, late, wan, lin):
        assert a["has_character_table"] is True, a
        assert "缺人物表" not in a["prompt_note"], a["prompt_note"]
    for token in ("素色针织衫", "深色工装外套", "低马尾", "几乎素颜"):
        assert token in early["prompt_raw"], early["prompt_raw"]
    assert "深灰西装套装" not in early["prompt_raw"]
    assert "不要西装" in early["prompt_raw"]  # 后期服饰负向排除
    assert "深灰西装套装" in late["prompt_raw"]
    assert "不要针织衫" in late["prompt_raw"]  # 前期服饰只在负向排除出现
    for token in ("起球深色卫衣", "脏球鞋", "粗金链"):
        assert token in wan["prompt_raw"], wan["prompt_raw"]
    for token in ("黑皮夹克", "左眉旧疤"):
        assert token in lin["prompt_raw"], lin["prompt_raw"]
    raws = {early["prompt_raw"], wan["prompt_raw"], lin["prompt_raw"]}
    assert len(raws) == 3  # 三人提示词互不相同，不再统一西装


def test_existing_wrong_images_marked_stale_until_regenerated(
        tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    home = product_drama.asset_home(p.root, "EP001")
    home.mkdir(parents=True, exist_ok=True)
    for f in ("01_张佳琳_前期.jpg", "03_万鑫.jpg", "07_林城.jpg"):
        (home / f).write_bytes(b"old-wrong-suit")
    by = {a["file"]: a
          for a in product_drama.assets_status(p, "EP001")["assets"]}
    for f in ("01_张佳琳_前期.jpg", "03_万鑫.jpg", "07_林城.jpg"):
        assert by[f]["prompt_stale"] is True, by[f]
        assert by[f]["character_table_stale"] is True, by[f]
    # 按当前提示词重新生成并记录指纹后过期标记消掉
    a = by["03_万鑫.jpg"]
    product_drama._record_asset_prompt(
        p, "EP001", a["file"], a["prompt_raw"],
        image_mtime=(home / a["file"]).stat().st_mtime)
    by2 = {x["file"]: x
           for x in product_drama.assets_status(p, "EP001")["assets"]}
    assert by2["03_万鑫.jpg"]["prompt_stale"] is False
    assert by2["03_万鑫.jpg"]["character_table_stale"] is False


def test_missing_table_fallback_no_hardcoded_outfit(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, table=None)
    by = {a["file"]: a
          for a in product_drama.assets_status(p, "EP001")["assets"]}
    wan = by["03_万鑫.jpg"]
    assert "缺人物表：万鑫" in wan["prompt_note"]
    # 兜底不编造统一服装，并明确禁止模型默认西装套装
    assert "不要默认套用黑色西装" in wan["prompt_raw"]
    assert "起球" not in wan["prompt_raw"]
    raw, _ = product_drama.summarize_asset_prompt(
        {"file": "03_万鑫.jpg", "name": "万鑫人物图", "kind": "character"},
        None, {}, None, characters={})
    assert "万鑫" in raw and "万鑫人物图" not in raw
    assert "不要默认套用黑色西装" in raw


def test_segment_refs_mount_pre_split_look_files(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    st = product_drama.segments_status(p, "EP001", model="seedance-2.5")
    files1 = [r["file"] for r in st["segments"][0]["refs"]]
    files2 = [r["file"] for r in st["segments"][1]["refs"]]
    assert "01_张佳琳_前期.jpg" in files1
    assert "02_张佳琳_后期.jpg" in files2
    assert "01_张佳琳_后期.jpg" not in files1 + files2

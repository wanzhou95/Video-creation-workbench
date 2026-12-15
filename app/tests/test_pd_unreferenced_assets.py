"""④未引用旧图回归：换剧本后旧图不混主列表。

根因（2026-12-16 用户截图）：项目换了剧本，④仍混着旧剧本的
01_苏晚/_v1/_v2/_v3、02_陆则、s1_路口救人 等卡。旧扫描把设定图
目录所有图片当「自定义资产」列进主列表，_vN 版本过滤只认当前
清单基名，旧素材基名不在清单里版本文件也单独成卡，缺图统计
被污染。口径：主列表只放当前③引用资产；未引用图按组（正图+
_vN 版本）进 unreferenced 折叠区，不计统计、不参与批量生成；
清理整组移入 历史/未引用清理_<时间>/ 不直接抹除，被引用图
拒绝清理。tmp 项目 mock，不计费，不碰真实数据。
"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import media, product_drama, styles
from app.config import settings
from app.project import Project

NEW_PROMPTS = (
    "## 段 1｜场 1｜麻将室 · 掀桌\n\n"
    "**上传素材**：图 1 = `s1_麻将室.jpg`（场景首帧）、"
    "图 2 = `01_张佳琳_前期.jpg`（张佳琳前期）、"
    "图 3 = `_ref_product.png`（湿巾包装）、"
    "图 4 = `免水洗湿巾_使用.jpg`（产品使用图）\n\n"
    "```text\n分镜1（0-5s）：张佳琳掀桌 图1 图2\n```\n")


def _proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001" / "设定图").mkdir(parents=True)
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
    (root / "剧集" / "EP001" / "视频提示词.md").write_text(
        NEW_PROMPTS, encoding="utf-8")
    home = root / "剧集" / "EP001" / "设定图"
    # 当前剧本已生成图 + 其版本文件
    for name in ("01_张佳琳_前期.jpg", "01_张佳琳_前期_v1.jpeg",
                 "s1_麻将室.jpg"):
        (home / name).write_bytes(b"img-" + name.encode())
    # 旧剧本孤儿图：正图+多版本、带造型后缀、只有版本文件
    for name in ("01_苏晚.jpg", "01_苏晚_v1.jpeg", "01_苏晚_v2.jpeg",
                 "01_苏晚_v3.jpeg", "01_苏晚_前期.jpg",
                 "01_苏晚_前期_v1.jpeg", "01_苏晚_前期_三视图.jpg",
                 "01_苏晚_前期_三视图_v1.jpeg", "02_陆则.jpg",
                 "02_陆则_v1.jpeg", "s1_路口救人.jpg",
                 "s1_路口救人_v1.jpeg", "s1_路口救人_v2.jpeg",
                 "03_沈曼华_v1.jpeg"):
        (home / name).write_bytes(b"old-" + name.encode())
    return Project(root)


def test_orphans_folded_not_in_main_or_stats(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    st = product_drama.assets_status(p, "EP001")
    main_files = [a["file"] for a in st["assets"]]
    assert main_files == ["01_张佳琳_前期.jpg", "s1_麻将室.jpg",
                          "_ref_product.png", "免水洗湿巾_使用.jpg"] or \
        set(main_files) == {"01_张佳琳_前期.jpg", "s1_麻将室.jpg",
                            "_ref_product.png", "免水洗湿巾_使用.jpg"}
    # 缺图只算当前引用（产品图+使用图），旧图不污染统计
    assert {a["file"] for a in st["missing"]} == {
        "_ref_product.png", "免水洗湿巾_使用.jpg"}
    assert st["ready"] is False
    orphans = {a["file"]: a for a in st["unreferenced"]}
    assert set(orphans) == {"01_苏晚.jpg", "01_苏晚_前期.jpg",
                            "01_苏晚_前期_三视图.jpg", "02_陆则.jpg",
                            "s1_路口救人.jpg", "03_沈曼华_v1.jpeg"}
    assert st["unreferenced_count"] == 6
    assert st["unreferenced_file_count"] == 14
    # _vN 不单独成卡，随正图组标版本数
    assert orphans["01_苏晚.jpg"]["versions"] == [
        "01_苏晚_v1.jpeg", "01_苏晚_v2.jpeg", "01_苏晚_v3.jpeg"]
    assert orphans["01_苏晚.jpg"]["file_count"] == 4
    assert orphans["s1_路口救人.jpg"]["file_count"] == 3
    # 当前引用素材的版本文件不进未引用区
    assert all("张佳琳" not in f for f in orphans)
    # 批量生成池（missing）不含旧图
    assert all("苏晚" not in a["file"] for a in st["missing"])


def test_cleanup_single_group_moves_to_history(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    home = p.root / "剧集" / "EP001" / "设定图"
    out = product_drama.cleanup_unreferenced_assets(
        p, "EP001", files=["01_苏晚.jpg"])
    assert out["cleaned_groups"] == 1 and out["cleaned_files"] == 4
    assert out["remaining_unreferenced"] == 5
    for name in ("01_苏晚.jpg", "01_苏晚_v1.jpeg",
                 "01_苏晚_v2.jpeg", "01_苏晚_v3.jpeg"):
        assert not (home / name).exists()
        moved = [m for m in out["moved"] if m.endswith(name)]
        assert moved and (p.root / moved[0]).is_file()
        assert "未引用清理_" in moved[0]
    # 在用图与其它旧图不动
    assert (home / "01_张佳琳_前期.jpg").is_file()
    assert (home / "02_陆则.jpg").is_file()


def test_cleanup_all_and_referenced_rejected(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    home = p.root / "剧集" / "EP001" / "设定图"
    with pytest.raises(ValueError, match="拒绝清理"):
        product_drama.cleanup_unreferenced_assets(
            p, "EP001", files=["01_张佳琳_前期.jpg"])
    assert (home / "01_张佳琳_前期.jpg").is_file()
    out = product_drama.cleanup_unreferenced_assets(
        p, "EP001", cleanup_all=True)
    assert out["cleaned_groups"] == 6 and out["cleaned_files"] == 14
    st = product_drama.assets_status(p, "EP001")
    assert st["unreferenced"] == [] and st["unreferenced_count"] == 0
    # 清理后主列表/在用图与版本文件保留
    assert (home / "01_张佳琳_前期.jpg").is_file()
    assert (home / "01_张佳琳_前期_v1.jpeg").is_file()
    assert (home / "s1_麻将室.jpg").is_file()


def test_upload_preview_counts_orphans_after_import(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    # 预览换一份只引用张佳琳的③：其余现有图都将转未引用
    text = ("## 段 1｜场 1｜麻将室 · 掀桌\n\n"
            "**上传素材**：图 1 = `01_张佳琳_前期.jpg`（张佳琳前期）\n\n"
            "```text\n分镜1（0-5s）：掀桌 图1\n```\n")
    pv = product_drama.preview_segment_prompt_upload(
        p, "EP001", text.encode(), "视频提示词.md")
    assert pv["can_import"]
    # s1_麻将室 也变未引用：原 6 组 + 麻将室 = 7 组，文件 14+1
    assert pv["unreferenced_after_count"] == 7
    assert pv["unreferenced_after_file_count"] == 15
    assert "01_苏晚.jpg" in pv["unreferenced_after_files"]
    assert "01_张佳琳_前期.jpg" not in pv["unreferenced_after_files"]


def test_no_segments_custom_stays_main(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    (p.root / "剧集" / "EP001" / "视频提示词.md").unlink()
    st = product_drama.assets_status(p, "EP001")
    assert st["unreferenced"] == []
    files = [a["file"] for a in st["assets"]]
    assert "01_苏晚.jpg" in files and "01_苏晚_v1.jpeg" not in files


def test_frontend_unreferenced_wiring():
    adapter = (Path(__file__).resolve().parent.parent
               / "web" / "adapter.js").read_text(encoding="utf-8")
    for token in ("pdUnreferencedHtml", "bindPdUnreferenced",
                  "未引用旧图（", "全部清理未引用旧图",
                  "data-pd-orphan-del", "data-pd-orphan-clean-all",
                  "cleanup-unreferenced", "unreferenced_after_count",
                  "将转入④"):
        assert token in adapter, token

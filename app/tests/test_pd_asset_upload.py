"""设定图卡上传图片：工作室④/节点④同名提醒、异名确认后按期望名登记、批量同名匹配。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import media, product_drama
from app.project import Project


def _proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    cfg = {"title": "demo", "generation_suite": "muse",
           "creator_authority": {"production_profile": {"choices": {"form": "商品短剧"}}},
           "product_drama": {"flow": "drama10", "target_model": "wan3",
                             "product": {"name": "湿巾"}}}
    (root / "short-drama.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    (root / "剧集" / "EP001" / "视频提示词.md").write_text(
        "## 段 1｜场 1｜客厅 · 开场\n\n"
        "**上传素材**：图 1 = `01_苏晚.jpg`（苏晚）、图 2 = `s1_客厅.jpg`（客厅）\n\n"
        "```text\n分镜1（0-5s）：苏晚走进客厅 图1 图2\n```\n", encoding="utf-8")
    return Project(root)


def test_upload_same_name_registers_and_clears_missing(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    assert {a["file"] for a in product_drama.assets_status(p, "EP001")["missing"]} == \
        {"01_苏晚.jpg", "s1_客厅.jpg"}
    out = product_drama.upload_custom_asset(
        p, "EP001", b"img", "01_苏晚.jpg", kind="character", name="苏晚",
        file_id="01_苏晚.jpg")
    assert out["file"] == "01_苏晚.jpg"
    st = product_drama.assets_status(p, "EP001")  # 工作室④/节点④同源读同一登记
    assert [a["file"] for a in st["missing"]] == ["s1_客厅.jpg"]
    assert any(a["file"] == "01_苏晚.jpg" and a["exists"] for a in st["assets"])


def test_upload_different_name_saved_under_expected_name(tmp_path, monkeypatch):
    # 前端异名弹确认、用户选「按期望文件名登记」后，picked 名与 file_id 不同也落期望名
    p = _proj(tmp_path, monkeypatch)
    out = product_drama.upload_custom_asset(
        p, "EP001", b"img2", "微信图片_20261216.jpg", kind="scene", name="客厅",
        file_id="s1_客厅.jpg")
    assert out["file"] == "s1_客厅.jpg"
    assert (p.root / "剧集/EP001/设定图/s1_客厅.jpg").read_bytes() == b"img2"
    assert not list((p.root / "剧集/EP001/设定图").glob("微信图片*"))


def test_upload_rejects_bad_format_and_backups_on_replace(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="不支持的图片格式"):
        product_drama.upload_custom_asset(
            p, "EP001", b"x", "01_苏晚.gif", kind="character", name="苏晚",
            file_id="01_苏晚.jpg")
    product_drama.upload_custom_asset(p, "EP001", b"one", "01_苏晚.jpg",
                                      kind="character", name="苏晚", file_id="01_苏晚.jpg")
    product_drama.upload_custom_asset(p, "EP001", b"two", "01_苏晚.JPG",
                                      kind="character", name="苏晚", file_id="01_苏晚.jpg")
    hist = list((p.root / "剧集/EP001/设定图/历史").glob("01_苏晚_v*.jpg"))
    assert len(hist) == 1 and hist[0].read_bytes() == b"one"


def test_upload_endpoint_not_paid_gated():
    # 上传不是付费生成：接口不挂 _require_paid，付费禁用账号也能上传
    main = (Path(__file__).resolve().parent.parent / "app" / "main.py").read_text(encoding="utf-8")
    seg = main.split('"/api/projects/{pid}/product-drama/assets/upload"')[1][:600]
    assert "_require_paid" not in seg


def test_frontend_upload_same_name_wiring():
    adapter = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(encoding="utf-8")
    # 工作室④每卡上传入口（此前只有生成全部缺图）+ 节点④/段卡片同名提醒
    for token in ("data-pd-studio-upload", "data-pd-asset-upload", "data-node-seg-upload",
                  "请上传同名文件：", "confirmUploadName", "sameUploadName",
                  "与期望的「", "按期望文件名「", "重新选同名文件",
                  "已取消上传，请重新选同名文件",
                  "pdBatchUpload", "nodePdBatchUpload", "批量上传（按同名匹配）",
                  "文件名与设定图清单对不上未上传", "上传图片", "上传替换"):
        assert token in adapter, token
    # 同名直传、异名才弹确认（大小写不敏感比较）
    assert "toLowerCase() ===" in adapter
    assert "sameUploadName(picked, expected) ||" in adapter

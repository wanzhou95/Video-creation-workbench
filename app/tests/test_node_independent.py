"""节点工作台独立操作：不靠跳转工作室，页内传提示词生成设定图/改段提示词。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import media, nodes, product_drama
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
    return Project(root)


def test_custom_asset_muse_task_on_empty_project(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    out = product_drama.custom_asset(
        p, "EP001", kind="character", name="阿强", file_id="01_阿强.jpg",
        prompt="阿强人物设定图，黑框眼镜", suite="muse")
    assert out["status"] == "muse_task" and out["file"] == "01_阿强.jpg"
    task = out["task"]
    assert task["target"]["path"] == "剧集/EP001/设定图/01_阿强.jpg"
    assert "阿强人物" in task["prompt"] and "设定图" not in task["prompt"].split("\n")[-1]
    # 预览不建任务不计费
    pv = product_drama.custom_asset(p, "EP001", kind="scene", name="客厅",
                                    prompt="客厅空镜", suite="muse", preview=True)
    assert pv["preview"] and pv["estimated_cost"] == 0


def test_custom_asset_api_needs_confirm_and_product_copies_original(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="confirm"):
        product_drama.custom_asset(p, "EP001", kind="prop", name="锅",
                                   prompt="一口锅", suite="api", confirm=False)
    img_dir = p.root / "输入" / "商品图"
    img_dir.mkdir(parents=True)
    (img_dir / "P00_产品包装_原图.png").write_bytes(b"PNGDATA")
    out = product_drama.custom_asset(p, "EP001", kind="product", name="湿巾包装",
                                     file_id="_ref_product.png", prompt="重画包装",
                                     suite="api")
    assert out["status"] == "copied_original"
    assert (p.root / out["path"]).read_bytes() == b"PNGDATA"


def test_upload_custom_asset_backups_and_status_shows_custom(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    product_drama.upload_custom_asset(p, "EP001", b"one", "x.png",
                                      kind="scene", name="客厅", file_id="s1_客厅.png")
    out = product_drama.upload_custom_asset(p, "EP001", b"two", "y.png",
                                            kind="scene", name="客厅", file_id="s1_客厅.png")
    assert (p.root / out["path"]).read_bytes() == b"two"
    hist = list((p.root / "剧集/EP001/设定图/历史").glob("s1_客厅_v*.png"))
    assert len(hist) == 1 and hist[0].read_bytes() == b"one"
    st = product_drama.assets_status(p, "EP001")
    assert any(a["file"] == "s1_客厅.png" and a.get("custom") for a in st["assets"])


def test_update_segment_prompt_in_place(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    doc = p.ep_dir("EP001") / "视频提示词.md"
    doc.write_text("## 段 1｜场 1｜客厅 · 开场\n\n**上传素材**：图 1 = `s1_客厅.jpg`（客厅）\n\n"
                   "```text\n分镜1（0-5s）：旧提示词 图1\n```\n", encoding="utf-8")
    product_drama.update_segment_prompt(p, "EP001", 1, "分镜1（0-5s）：新提示词 图1")
    text = doc.read_text(encoding="utf-8")
    assert "新提示词" in text and "旧提示词" not in text
    assert "s1_客厅.jpg" in text  # 上传素材清单不动


def test_frontend_node_independent_wiring():
    adapter = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(encoding="utf-8")
    # 空状态不再以跳转工作室为主按钮
    assert 'btn-primary btn-sm" data-goto-studio' not in adapter
    assert "去工作室第3步（段提示词）" not in adapter
    # 页内独立操作入口
    for token in ("nodePdAssetForm", "pdCustomGen", "nodeSegGenPrompts",
                  "data-node-seg-prompt-save", "data-node-seg-upload",
                  "nodeSegGenAll", "nodeSegSplice", "nodeStageInstr",
                  "assets/custom", "segments/", "/prompt"):
        assert token in adapter, token

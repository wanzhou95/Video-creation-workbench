"""工作室④设定图单张生成按钮：确认框含通道/费用/修改意见，产品图不 AI 重画。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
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
        "**上传素材**：图 1 = `01_苏晚.jpg`（苏晚）、图 2 = `_ref_product.png`（湿巾包装）、"
        "图 3 = `s9_湿巾使用.jpg`（湿巾使用）\n\n"
        "```text\n分镜1（0-5s）：苏晚拿湿巾 图1 图2 图3\n```\n", encoding="utf-8")
    return Project(root)


def test_assets_status_carries_prompt_and_product_note(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    by_file = {a["file"]: a for a in product_drama.assets_status(p, "EP001")["assets"]}
    assert "苏晚" in by_file["01_苏晚.jpg"]["prompt"]
    assert "画风硬约束" in by_file["01_苏晚.jpg"]["prompt"]
    assert by_file["_ref_product.png"]["kind"] == "product"
    assert "不 AI 重画" in by_file["_ref_product.png"]["prompt"]


def test_single_gen_muse_task_and_backup_on_regen(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    home = p.root / "剧集/EP001/设定图"
    home.mkdir(parents=True)
    (home / "01_苏晚.jpg").write_bytes(b"old")
    out = product_drama.custom_asset(
        p, "EP001", kind="character", name="苏晚", file_id="01_苏晚.jpg",
        prompt="人物设定图：苏晚\n【修改意见·最高优先级，必须遵守】不要有人物以外的文字")
    assert out["status"] == "muse_task" and out["task_id"]
    assert out["task"]["target"]["path"].endswith("设定图/01_苏晚.jpg")
    hist = list((home / "历史").glob("01_苏晚_v*.jpg"))
    assert len(hist) == 1 and hist[0].read_bytes() == b"old"


def test_single_gen_preview_api_cost_and_product_free(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    pv = product_drama.custom_asset(
        p, "EP001", kind="character", name="苏晚", file_id="01_苏晚.jpg",
        suite="api", preview=True)
    assert pv["preview"] and pv["suite"] == "api"
    assert pv["provider"] and pv["model"] and pv["estimated_cost"] is not None
    pv2 = product_drama.custom_asset(
        p, "EP001", kind="product", name="湿巾包装", file_id="_ref_product.png",
        suite="api", preview=True)
    assert pv2["estimated_cost"] == 0 and "不 AI 重画" in pv2["note"]


def test_single_gen_endpoint_paid_gated():
    main = (Path(__file__).resolve().parent.parent / "app" / "main.py").read_text(encoding="utf-8")
    seg = main.split('"/api/projects/{pid}/product-drama/assets/custom"')[1][:700]
    assert "_require_paid" in seg


def test_frontend_single_gen_button_wiring():
    adapter = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(encoding="utf-8")
    for token in ("data-pd-studio-gen", "生成图片", "重新生成", "产品图用原图",
                  "产品图用上传原图，不 AI 重画", "修改意见（可选，最高优先级）",
                  "确认计费生成", "建 Muse 任务", "预计 ¥", "旧图备份到设定图/历史/",
                  "该账号未开通付费功能", "生成失败：", "（可重试）",
                  "assets/custom?ep=", "preview: true"):
        assert token in adapter, token

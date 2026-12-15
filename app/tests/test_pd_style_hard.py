"""画风硬约束回归：超写实真人/真人剧生成不出动漫风。

根因（2026-12-16 实测）：默认生图通道 MiniMax image-01-live 偏动漫，
画风块只追加在提示词末尾，被「三视图设定图」惯用词压过。
修复：硬约束前置 + 冲突词剔除 + ④默认走已配置的 Seedream +
确认框显示最终提示词 + 版本文件不成卡 + 旧画风过期标记。
tmp 项目 mock，不计费，不碰真实数据。
"""
import json, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import media, product_drama, styles
from app.config import settings
from app.project import Project


def _proj(tmp_path, monkeypatch, style_id="photoreal"):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    preset = styles._PRESET_BY_ID[style_id]
    cfg = {"title": "demo", "generation_suite": "api",
           "creator_authority": {"production_profile": {"choices": {"form": "商品短剧"}}},
           "product_drama": {"flow": "drama10", "target_model": "seedance-2.5",
                             "product": {"name": "湿巾"}},
           "style_id": style_id, "style_name": preset["name"],
           "style_prompt": preset["prompt"], "style_negative": preset["negative"],
           "style_changed_at": time.time()}
    (root / "short-drama.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(settings, "volcengine_image_configured", True)
    (root / "剧集" / "EP001" / "视频提示词.md").write_text(
        "## 段 1｜场 1｜路口 · 开场\n\n"
        "**上传素材**：图 1 = `01_苏晚.jpg`（苏晚）、图 2 = `s1_路口.jpg`（场景首帧）\n\n"
        "```text\n分镜1（0-5s）：苏晚走进画面 图1 图2\n```\n", encoding="utf-8")
    return Project(root)


def test_photoreal_hard_constraint_front_and_conflicts_stripped():
    for sid in ("photoreal", "photoreal_drama"):
        st = styles._public(styles._PRESET_BY_ID[sid], source="preset", locked=True)
        out = styles.apply_style_to_prompt(
            "人物设定图：苏晚，三视图+4表情，动漫风，二次元，卡通，插画，anime", st)
        assert out.startswith("【画风硬约束：")
        assert "真人演员实拍照片" in out and "real human actors" in out
        assert "not anime" in out and "严禁动漫" in out
        body = out.split("\n")[-1]
        for bad in ("动漫风", "二次元", "卡通", "插画", "anime"):
            assert bad not in body, (sid, bad, body)
        # 幂等：确认框回传最终提示词再注入不重复堆叠
        assert styles.apply_style_to_prompt(out, st).count("画风硬约束") == 1


def test_assets_status_final_prompt_version_file_no_card_and_stale(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    home = p.root / "剧集/EP001/设定图"
    home.mkdir(parents=True)
    (home / "01_苏晚.jpg").write_bytes(b"old-anime")
    (home / "01_苏晚_v1.jpeg").write_bytes(b"old-anime")  # 生图版本产物
    old = time.time() - 3600
    os.utime(home / "01_苏晚.jpg", (old, old))
    d = product_drama.assets_status(p, "EP001")
    files = [a["file"] for a in d["assets"]]
    assert files.count("01_苏晚.jpg") == 1
    assert "01_苏晚_v1.jpeg" not in files  # 版本文件不单独成卡
    a = next(x for x in d["assets"] if x["file"] == "01_苏晚.jpg")
    assert a["style_stale"] is True  # 切画风前生成的旧图要标过期
    # 确认框看到的即最终提示词：硬约束在最前
    assert a["prompt"].startswith("【画风硬约束：超写实真人】")
    assert "not anime" in a["prompt"]
    assert d["image_provider"] == "volcengine"  # 默认走 Seedream，不走 MiniMax


def test_generate_assets_api_prompt_and_provider(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, style_id="photoreal_drama")
    seen = {}

    def fake_run_image(prompt, **kw):
        seen["prompt"] = prompt
        seen["provider"] = kw.get("provider")
        out = Path(kw["out_dir"]) / f"{kw['anchor_label']}_v1.jpeg"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"img")
        return {"output_path": str(out), "version": 1}

    monkeypatch.setattr(media, "run_image", fake_run_image)
    out = product_drama.generate_assets(p, "EP001", suite="api", confirm=True,
                                       files=["01_苏晚.jpg"])
    assert out["results"][0]["status"] == "generated"
    assert seen["provider"] == "volcengine"
    assert seen["prompt"].startswith("【画风硬约束：超写实真人剧】")
    assert "真人演员实拍" in seen["prompt"] and "not anime" in seen["prompt"]


def test_custom_asset_preview_and_generate_final_prompt(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    pv = product_drama.custom_asset(
        p, "EP001", kind="character", name="苏晚", file_id="01_苏晚.jpg",
        prompt="人物设定图：苏晚，动漫风三视图", suite="api", preview=True)
    assert pv["provider"] == "volcengine"
    assert pv["final_prompt"].startswith("【画风硬约束：超写实真人】")
    assert "动漫风" not in pv["final_prompt"].split("\n")[-1]

    seen = {}

    def fake_run_image(prompt, **kw):
        seen["prompt"] = prompt
        seen["provider"] = kw.get("provider")
        out = Path(kw["out_dir"]) / f"{kw['anchor_label']}_v1.jpeg"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"img")
        return {"output_path": str(out), "version": 1}

    monkeypatch.setattr(media, "run_image", fake_run_image)
    out = product_drama.custom_asset(
        p, "EP001", kind="character", name="苏晚", file_id="01_苏晚.jpg",
        prompt="人物设定图：苏晚，动漫风三视图", suite="api", confirm=True)
    assert out["status"] == "generated"
    assert seen["provider"] == "volcengine"
    assert seen["prompt"].startswith("【画风硬约束：超写实真人】")


def test_frontend_style_stale_badge():
    adapter = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(
        encoding="utf-8")
    assert adapter.count("旧画风·已过期") >= 2  # 工作室④ + 节点④
    assert "image_provider" in adapter  # 批量确认明示通道


def test_photoreal_character_single_portrait_not_sheet(tmp_path, monkeypatch):
    """2026-12-16 苏晚实测：新链路+Seedream+硬约束都在，但人物模板
    「三视图+4表情」拼图把模型带向动漫设定图。真人画风人物图必须
    单人正面半身定妆照竖幅，最终提示词不含三视图/表情拼图版式词。"""
    from app import nodes
    p = _proj(tmp_path, monkeypatch, style_id="photoreal_drama")
    a = next(x for x in product_drama.assets_status(p, "EP001")["assets"]
             if x["file"] == "01_苏晚.jpg")
    for bad in ("三视图", "4个表情", "表情特写", "设定图", "拼图"):
        assert bad not in a["prompt"], (bad, a["prompt"])
    assert "单人正面半身肖像" in a["prompt"]
    assert "photorealistic portrait of a real Chinese" in a["prompt"]
    assert "只有一个人" in a["prompt"]
    # 用户在确认框回传带三视图的旧提示词，注入时也要剔除版式词
    st = styles.project_style(p, "EP001")
    out = styles.apply_style_to_prompt(
        "人物定妆图：苏晚，一张图含正面/侧面/背面全身照+4个表情特写"
        "（喜/怒/哀/惊），同一人物同一服装", st)
    for bad in ("三视图", "4个表情", "表情特写", "设定图", "拼图"):
        assert bad not in out, (bad, out)
    assert "单人正面半身肖像" in out
    # 画幅：真人人物竖幅 3:4，其它画风保持三视图横版 3:2
    assert product_drama._character_aspect(st) == "3:4"
    assert nodes.anchor_aspect(
        {"category": "character", "slot": "turnaround"}, "9:16", st) == "3:4"
    anime = styles._public(styles._PRESET_BY_ID["anime"],
                           source="preset", locked=True)
    assert product_drama._character_aspect(anime) == "3:2"
    assert nodes.anchor_aspect(
        {"category": "character", "slot": "turnaround"}, "9:16", anime) == "3:2"
    assert "正面/侧面/背面" in product_drama._character_body("苏晚", anime)
    # 单张生成实际发出的提示词与画幅
    seen = {}

    def fake_run_image(prompt, **kw):
        seen["prompt"] = prompt
        seen["aspect"] = kw.get("aspect_ratio")
        out = Path(kw["out_dir"]) / f"{kw['anchor_label']}_v1.jpeg"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"img")
        return {"output_path": str(out), "version": 1}

    monkeypatch.setattr(media, "run_image", fake_run_image)
    product_drama.custom_asset(
        p, "EP001", kind="character", name="苏晚", file_id="01_苏晚.jpg",
        prompt=a["prompt"], suite="api", confirm=True)
    assert "三视图" not in seen["prompt"] and "4个表情" not in seen["prompt"]
    assert "单人正面半身肖像" in seen["prompt"]
    assert seen["aspect"] == "3:4"
    # 重新生成覆盖正图且卡面 URL 带 mtime 防浏览器缓存旧图
    st2 = product_drama.assets_status(p, "EP001")
    a2 = next(x for x in st2["assets"] if x["file"] == "01_苏晚.jpg")
    assert a2["exists"] and a2["mtime"] > 0 and a2["size"] > 0
    adapter = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(
        encoding="utf-8")
    assert adapter.count("&v=${a.mtime") >= 1  # 工作室④
    assert adapter.count("&v=' + (a.mtime") >= 1  # 节点④

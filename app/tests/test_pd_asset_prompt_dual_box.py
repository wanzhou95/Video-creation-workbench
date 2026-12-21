"""④设定图提示词双框回归（2026-12-18 用户定版）。

固定框只读（画风/三视图/空镜/负向系统组装）+ 差异框可编辑
（本图具体内容，改后手动锁定）+ 拼接全文预览=提交逐字一致。
mock 不真扣费，不碰真实数据。
"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import media, product_drama, styles
from app.config import settings
from app.project import Project
from app.tests._adapter_src import adapter_source

PROMPTS = (
    "## 段 1｜场 1｜工厂 · 开场\n\n"
    "**上传素材**：图 1 = `s1_工厂.jpg`（场景首帧）、"
    "图 2 = `01_张佳琳.jpg`（张佳琳）、图 3 = `p1_转让协议.jpg`（转让协议）、"
    "图 4 = `_ref_product.png`（湿巾包装）、图 5 = `s9_湿巾使用.jpg`（湿巾使用）\n\n"
    "```text\n工厂车间，清晨冷灰色调，流水线旁堆着纸箱。人物形象参考图 2（张佳琳）。\n"
    "分镜1（0-5s）：中景，张佳琳站在流水线旁，转让协议放在木案上，旁边有现金和红章。\n"
    "风格：冷灰色调。\n```\n")
TABLE = (
    "# 《测试剧》\n\n## 人物表\n\n"
    "| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n|---|---|---|---|---|\n"
    "| 张佳琳 | 30 | 继承人 | 素色针织衫+工装外套，低马尾、几乎素颜 | 话少 |\n")


def _proj(tmp_path, monkeypatch, suite="api"):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    preset = styles._PRESET_BY_ID["photoreal_drama"]
    cfg = {"title": "demo", "generation_suite": suite,
           "creator_authority": {"production_profile": {"choices": {"form": "商品短剧"}}},
           "product_drama": {"flow": "drama10", "target_model": "seedance-2.5",
                             "product": {"name": "湿巾"}},
           "style_id": "photoreal_drama", "style_name": preset["name"],
           "style_prompt": preset["prompt"], "style_negative": preset["negative"]}
    (root / "short-drama.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(settings, "volcengine_image_configured", True)
    (root / "剧集" / "EP001" / "视频提示词.md").write_text(PROMPTS, encoding="utf-8")
    (root / "剧集" / "EP001" / "剧本.md").write_text(TABLE, encoding="utf-8")
    return Project(root)


def _by_file(p):
    return {a["file"]: a for a in product_drama.assets_status(p, "EP001")["assets"]}


def _fake_run_image(seen):
    def fake(prompt, **kw):
        seen[kw["anchor_label"]] = prompt
        out = Path(kw["out_dir"]) / f"{kw['anchor_label']}_v1.jpeg"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"img")
        return {"output_path": str(out), "version": 1}
    return fake


def test_status_dual_box_parts_all_kinds(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    by = _by_file(p)
    char = by["01_张佳琳.jpg"]
    parts = char["prompt_parts"]
    assert "画风硬约束" in parts["fixed"] and "三视图" in parts["fixed"]
    assert "针织衫" in parts["variable"] and "三视图" not in parts["variable"]
    assert parts["full"] == parts["fixed"] + "\n" + parts["variable"]
    assert char["prompt"] == parts["full"] == char["prompt_full"]
    assert not parts["manual_locked"]
    scene = by["s1_工厂.jpg"]["prompt_parts"]
    assert "严格空镜" in scene["fixed"] and "机位" in scene["fixed"]
    assert "工厂" in scene["variable"]
    assert scene["full"] == scene["fixed"] + "\n" + scene["variable"]
    prop = by["p1_转让协议.jpg"]["prompt_parts"]
    assert "干净背景" in prop["fixed"]
    assert "转让协议" in prop["variable"]
    use = by["s9_湿巾使用.jpg"]["prompt_parts"]
    assert "包装" in use["fixed"] and "湿巾" in use["variable"]
    prod = by["_ref_product.png"]
    assert prod["kind"] == "product" and not prod["prompt_manual_locked"]
    assert "不 AI 重画" in prod["prompt"]


def test_single_api_submit_equals_preview_and_locks(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    seen = {}
    monkeypatch.setattr(media, "run_image", _fake_run_image(seen))
    char = _by_file(p)["01_张佳琳.jpg"]
    edited = "张佳琳，30岁，红色大衣，低马尾，素颜，左眉尾小痣。"
    out = product_drama.custom_asset(
        p, "EP001", kind="character", name="张佳琳",
        file_id="01_张佳琳.jpg", suite="api", confirm=True,
        prompt_variable=edited, instruction="背景更干净")
    expected = (char["prompt_fixed"] + "\n" + edited +
                "\n【修改意见·最高优先级，必须遵守】背景更干净")
    assert seen["01_张佳琳"] == expected
    assert out["submitted_prompt"] == expected
    assert out["prompt_manual_locked"]
    a = _by_file(p)["01_张佳琳.jpg"]
    assert a["prompt_manual_locked"] and a["prompt_variable"] == edited
    assert not a["prompt_stale"]  # 指纹含手动差异，重生后过期消除
    # 人物表变更触发系统重新汇总：锁定差异不被静默覆盖
    (p.root / "剧集" / "EP001" / "剧本.md").write_text(
        TABLE.replace("素色针织衫", "蓝色棉袄"), encoding="utf-8")
    a2 = _by_file(p)["01_张佳琳.jpg"]
    assert a2["prompt_variable"] == edited
    assert "蓝色棉袄" in a2["prompt_system_variable"]
    assert not a2["prompt_stale"]
    # 恢复系统汇总：差异回系统版，旧图随之标过期
    out2 = product_drama.clear_manual_asset_prompt(p, "EP001", "01_张佳琳.jpg")
    assert out2["cleared"] and not out2["asset"]["prompt_manual_locked"]
    a3 = _by_file(p)["01_张佳琳.jpg"]
    assert "蓝色棉袄" in a3["prompt_variable"] and a3["prompt_stale"]


def test_single_muse_task_prompt_equals_full(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, suite="muse")
    char = _by_file(p)["01_张佳琳.jpg"]
    out = product_drama.custom_asset(
        p, "EP001", kind="character", name="张佳琳",
        file_id="01_张佳琳.jpg", suite="muse",
        prompt_variable=char["prompt_variable"])
    task_prompt = out["task"]["prompt"]
    assert task_prompt == char["prompt_full"]
    assert task_prompt.count("画风硬约束") == 1
    assert not out["prompt_manual_locked"]  # 未改差异不锁定


def test_batch_variable_override_and_legacy_full_migration(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    seen = {}
    monkeypatch.setattr(media, "run_image", _fake_run_image(seen))
    by = _by_file(p)
    scene_edited = "场景首帧空镜图：工厂车间夜景。环境：流水线停机，冷蓝月光。"
    legacy_full = (by["01_张佳琳.jpg"]["prompt_fixed"] +
                   "\n张佳琳旧全文改的差异 XYZ，红色大衣。")
    out = product_drama.generate_assets(
        p, "EP001", suite="api", confirm=True,
        files=["s1_工厂.jpg", "01_张佳琳.jpg"],
        prompt_variable_overrides={"s1_工厂.jpg": scene_edited},
        prompt_overrides={"01_张佳琳.jpg": legacy_full})
    assert {r["status"] for r in out["results"]} == {"generated"}
    assert seen["s1_工厂"] == by["s1_工厂.jpg"]["prompt_fixed"] + "\n" + scene_edited
    # 旧全文只抽差异段迁移：固定段不拼两遍
    assert seen["01_张佳琳"].count("画风硬约束") == 1
    assert seen["01_张佳琳"].count("三视图") == \
        by["01_张佳琳.jpg"]["prompt_fixed"].count("三视图")
    assert "旧全文改的差异 XYZ" in seen["01_张佳琳"]
    after = _by_file(p)
    assert after["s1_工厂.jpg"]["prompt_manual_locked"]
    assert after["01_张佳琳.jpg"]["prompt_manual_locked"]
    assert "XYZ" in after["01_张佳琳.jpg"]["prompt_variable"]
    assert "三视图" not in after["01_张佳琳.jpg"]["prompt_variable"]
    assert not after["s1_工厂.jpg"]["prompt_stale"]
    assert not after["01_张佳琳.jpg"]["prompt_stale"]


def test_manual_save_clear_and_validation(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    a = product_drama.save_manual_asset_prompt(
        p, "EP001", "p1_转让协议.jpg", "道具图：转让协议，红章醒目，木案上。")
    assert a["prompt_manual_locked"]
    assert "红章醒目" in a["prompt_variable"]
    try:
        product_drama.save_manual_asset_prompt(p, "EP001", "p1_转让协议.jpg", "  ")
        raise AssertionError("空差异应拦截")
    except ValueError as e:
        assert "差异框不能为空" in str(e)
    try:
        product_drama.save_manual_asset_prompt(
            p, "EP001", "_ref_product.png", "重画包装")
        raise AssertionError("产品图应拦截")
    except ValueError as e:
        assert "不 AI 重画" in str(e)
    out = product_drama.clear_manual_asset_prompt(p, "EP001", "p1_转让协议.jpg")
    assert out["cleared"] and not out["asset"]["prompt_manual_locked"]


def test_legacy_fingerprint_not_stale_after_reorder(tmp_path, monkeypatch):
    """双框重排不让已有图全标过期：旧组装顺序指纹仍认。"""
    p = _proj(tmp_path, monkeypatch)
    home = p.root / "剧集/EP001/设定图"
    home.mkdir(parents=True)
    (home / "01_张佳琳.jpg").write_bytes(b"old")
    parsed = product_drama.load_segments(p.root, "EP001")
    characters = product_drama.load_character_table(p.root, "EP001")["characters"]
    from app import styles as _styles
    asset = next(a for a in product_drama.extract_assets(parsed)
                 if a["file"] == "01_张佳琳.jpg")
    legacy_raw = product_drama._current_asset_raw(
        asset, parsed, p.product_drama() or {},
        _styles.project_style(p, "EP001"), characters,
        product_drama.character_prompt_cache(p, "EP001"))[0]
    product_drama._record_asset_prompt(
        p, "EP001", "01_张佳琳.jpg", legacy_raw,
        image_mtime=(home / "01_张佳琳.jpg").stat().st_mtime)
    a = _by_file(p)["01_张佳琳.jpg"]
    assert a["exists"] and not a["prompt_stale"], a


def test_frontend_dual_box_wiring():
    adapter = adapter_source()
    for token in ("pdDualFields", "① 固定框（系统自动添加，只读）",
                  "② 差异框（本图具体内容，可改）",
                  "拼接后完整提示词预览（只读，提交与此逐字一致）",
                  "prompt_variable_overrides", "prompt_variable:",
                  "data-pd-asset-prompt", "已手动修改", "恢复汇总",
                  "prompt-manual", "bindAssetPromptCards"):
        assert token in adapter, token
    _app = Path(__file__).resolve().parent.parent / "app"
    main = (_app / "main.py").read_text(encoding="utf-8") + \
        (_app / "routes_pd.py").read_text(encoding="utf-8")  # 6b1: prompt-manual 搬 routes_pd
    assert "assets/prompt-manual" in main
    assert "prompt_variable_overrides" in main


def test_split_negative_and_scene_semicolons():
    fixed, variable = product_drama._split_asset_prompt(
        "【人物差异】圆脸；低马尾。负向：不要对方的围裙。、不要网红脸、"
        "不要精修磨皮感、不要与同剧其他人物同脸、不要统一妆容发型、"
        "不要影楼定妆照感。", "character")
    assert "不要网红脸" in fixed and "不要网红脸" not in variable
    assert "不要对方的围裙" in variable
    assert "圆脸；低马尾" in variable  # 差异串不碎片化
    fixed2, variable2 = product_drama._split_asset_prompt(
        "场景首帧空镜图：工厂；环境：流水线；机位：广角全景建立镜头，"
        "交代空间布局与纵深；严格空镜：画面中没有任何人物、无人脸。", "scene")
    assert "机位" in fixed2 and "严格空镜" in fixed2
    assert "工厂" in variable2 and "流水线" in variable2

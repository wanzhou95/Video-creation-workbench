"""④设定图提示词总结回归：场景图不生成人物。

根因（2026-12-16 实测，项目 21212）：旧 _asset_prompt 只用文件名+
类别套模板，「场景首帧图：路口救人，空镜无人物」没带场景描述，
模型按「救人」生成了人物特写。修复：缺图预备时从③段提示词引用
该素材的段落规则总结专属图片提示词（场景=环境空镜、人物=外貌
服装、道具=物件本身），提取不足带 prompt_note 提醒确认框补充。
tmp 项目 mock，不计费，不碰真实数据。
"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import media, product_drama, styles
from app.config import settings
from app.project import Project

PROMPTS = (
    "## 段 1｜场 1｜城市路口 · 路口救人\n\n"
    "**上传素材**：图 1 = `s1_路口救人.jpg`（场景首帧）、"
    "图 2 = `01_苏晚.jpg`（苏晚）、图 3 = `_ref_product.png`（湿巾包装）\n\n"
    "```text\n"
    "写实电影感短剧，城市路口，清晨雨后，阴沉冷灰。11.8 秒，六个分镜，节奏转紧。\n"
    "人物形象参考图 2（苏晚），场景参考图 1。\n"
    "分镜1（0-2s）：超广角航拍缓推，灰色天光压着路口，积水里泡着菜叶和压扁的纸箱，"
    "一辆黑色轿车从画面左侧缓缓驶入，轮胎碾过水洼溅起细碎水花。\n"
    "分镜2（2-4s）：近景，苏晚穿米白羊毛大衣，长发低盘，珍珠耳环，"
    "苏晚说：\"前面怎么躺着个人？\"\n"
    "分镜3（4-6s）：主观视角，透过挡风玻璃，斑马线前一个穿旧棉袄的老人侧倒在积水里。\n"
    "风格：35mm 胶片，灰绿色调，浅景深。\n"
    "```\n")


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
    (root / "剧集" / "EP001" / "视频提示词.md").write_text(PROMPTS, encoding="utf-8")
    return Project(root)


def test_scene_prompt_summarized_empty_street_no_person(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    by_file = {a["file"]: a for a in product_drama.assets_status(p, "EP001")["assets"]}
    a = by_file["s1_路口救人.jpg"]
    raw = a["prompt_raw"]
    for token in ("城市路口", "清晨雨后", "积水", "黑色轿车", "空镜",
                  "没有任何人物", "无人脸"):
        assert token in raw, (token, raw)
    for bad in ("苏晚", "羊毛大衣", "珍珠耳环", "前面怎么躺着个人", "老人侧倒"):
        assert bad not in raw, (bad, raw)
    assert a["prompt_note"] == ""
    assert a["prompt"].startswith("【画风硬约束：超写实真人剧】")
    assert "没有任何人物" in a["prompt"] and "not anime" in a["prompt"]


def test_character_prompt_appearance_no_scene_plot(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    by_file = {a["file"]: a for a in product_drama.assets_status(p, "EP001")["assets"]}
    raw = by_file["01_苏晚.jpg"]["prompt_raw"]
    for token in ("苏晚", "米白羊毛大衣", "长发低盘", "珍珠耳环", "干净浅灰背景"):
        assert token in raw, (token, raw)
    for bad in ("路口", "积水", "前面怎么躺着个人"):
        assert bad not in raw, (bad, raw)
    # 无①②人物表时标注缺人物表（2026-12-16 人物表修复）
    assert "缺人物表" in by_file["01_苏晚.jpg"]["prompt_note"]
    assert "不 AI 重画" in by_file["_ref_product.png"]["prompt"]


def test_incomplete_prompt_note_when_no_description(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    (p.root / "剧集" / "EP001" / "视频提示词.md").write_text(
        "## 段 1｜场 1｜某地 · 开场\n\n"
        "**上传素材**：图 1 = `02_陆则.jpg`（陆则）\n\n"
        "```text\n分镜1（0-5s）：陆则走进画面 图1\n```\n", encoding="utf-8")
    a = product_drama.assets_status(p, "EP001")["assets"][0]
    assert "提示词不完整" in a["prompt_note"] and "外貌" in a["prompt_note"]


def test_batch_and_single_use_summarized_prompt(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    seen = []

    def fake_run_image(prompt, **kw):
        seen.append(prompt)
        out = Path(kw["out_dir"]) / f"{kw['anchor_label']}_v1.jpeg"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"img")
        return {"output_path": str(out), "version": 1}

    monkeypatch.setattr(media, "run_image", fake_run_image)
    product_drama.generate_assets(p, "EP001", suite="api", confirm=True,
                                  files=["s1_路口救人.jpg"])
    assert "城市路口" in seen[-1] and "没有任何人物" in seen[-1]
    assert "苏晚" not in seen[-1].split("】", 1)[-1]
    pv = product_drama.custom_asset(
        p, "EP001", kind="scene", name="路口救人", file_id="s1_路口救人.jpg",
        suite="api", preview=True)
    assert "城市路口" in pv["final_prompt"] and "积水" in pv["final_prompt"]
    assert pv["prompt_note"] == ""


def test_frontend_prompt_note_wiring():
    adapter = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(
        encoding="utf-8")
    assert "prompt_note" in adapter
    assert "提示词已按人物表+③段提示词总结" in adapter
    assert "已填入 ' + file + ' 的总结提示词" in adapter

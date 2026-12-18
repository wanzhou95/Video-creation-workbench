"""人物设定图提示词差异化回归（2026-12-18 用户反馈同风格同脸）。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import media, product_drama, styles
from app.config import settings
from app.project import Project

PROMPTS = (
    "## 段 1｜场 1｜工厂 · 开场\n\n"
    "**上传素材**：图 1 = `s1_工厂.jpg`（场景首帧）、"
    "图 2 = `01_张佳琳.jpg`（张佳琳）、图 3 = `02_万鑫.jpg`（万鑫）\n\n"
    "```text\n工厂车间，清晨。人物形象参考图 2（张佳琳）、图 3（万鑫）。\n"
    "分镜1（0-2s）：中景，张佳琳站在流水线旁。\n风格：冷灰色调。\n```\n")
TABLE = (
    "# 《测试剧》\n\n## 人物表\n\n"
    "| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n|---|---|---|---|---|\n"
    "| 张佳琳 | 30 | 继承人 | 素色针织衫+工装外套，低马尾、几乎素颜 | 话少 |\n"
    "| 万鑫 | 33 | 丈夫 | 起球卫衣+运动裤，胡子拉碴 | 爱赌博 |\n")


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
    (root / "short-drama.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(settings, "volcengine_image_configured", True)
    (root / "剧集" / "EP001" / "视频提示词.md").write_text(PROMPTS, encoding="utf-8")
    (root / "剧集" / "EP001" / "剧本.md").write_text(TABLE, encoding="utf-8")
    return Project(root)


class _Reply:
    def __init__(self, text):
        self.text = text
        self.usage = {"total_tokens": 10}


class _Client:
    used_label = "DeepSeek-V4.1-Flash（火山方舟）"

    def __init__(self, text):
        self._text = text

    def chat(self, messages, tools=None):
        return _Reply(self._text)


def _payload(p):
    files = [a["file"] for a in product_drama._character_asset_files(p, "EP001")]
    return json.dumps({
        "source_hash": "x",
        "style_dna": {"era": "当代", "region": "北方工业城市", "tone": "冷灰", "makeup": "素颜为主"},
        "prompts": {f: {"difference": ("圆脸高瘦、低马尾" if "张佳琳" in f else "长脸壮实、胡子拉碴"),
                        "state": "工厂落魄期，常态疲惫",
                        "negative": "不要对方的标志服饰"} for f in files}}, ensure_ascii=False)


def test_missing_cache_fallback_marked(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    d = product_drama.assets_status(p, "EP001")
    assert d["character_prompts"]["status"] == "missing"
    a = {x["file"]: x for x in d["assets"]}["01_张佳琳.jpg"]
    assert a["prompt_source"] == "template_fallback"
    assert "回落固定模板" in a["prompt_note"]
    assert "生成差异化提示词" in a["prompt_note"]


def test_generate_and_compose_three_layers(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    pv = product_drama.generate_character_prompts(p, "EP001", preview=True)
    assert pv["preview"] and "DeepSeek" in pv["model"]
    try:
        product_drama.generate_character_prompts(p, "EP001")
        raise AssertionError("未 confirm 应拦截")
    except ValueError as e:
        assert "confirm" in str(e)
    out = product_drama.generate_character_prompts(p, "EP001", confirm=True, client=_Client(_payload(p)))
    assert out["status"] == "generated"
    d = product_drama.assets_status(p, "EP001")
    assert d["character_prompts"]["status"] == "fresh"
    by = {x["file"]: x for x in d["assets"]}
    a = by["01_张佳琳.jpg"]
    assert a["prompt_source"] == "differentiated"
    for token in ("【全剧风格】", "北方工业城市", "【人物差异】", "圆脸高瘦", "【剧情状态】", "负向", "不要网红脸", "三视图"):
        assert token in a["prompt_raw"], token
    assert "长脸壮实" in by["02_万鑫.jpg"]["prompt_raw"]
    scene = by["s1_工厂.jpg"]
    assert "全剧风格色调" in scene["prompt_raw"]
    assert "人物差异" not in scene["prompt_raw"]


def test_cache_stale_after_script_change(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    product_drama.generate_character_prompts(p, "EP001", confirm=True, client=_Client(_payload(p)))
    (p.root / "剧集" / "EP001" / "剧本.md").write_text(TABLE + "\n改版\n", encoding="utf-8")
    d = product_drama.assets_status(p, "EP001")
    assert d["character_prompts"]["status"] == "stale"
    a = {x["file"]: x for x in d["assets"]}["01_张佳琳.jpg"]
    assert a["prompt_source"] == "template_fallback"
    assert "已过期" in a["prompt_note"]


def test_generate_failure_no_cache_written(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    try:
        product_drama.generate_character_prompts(p, "EP001", confirm=True, client=_Client("不是JSON"))
        raise AssertionError("解析失败应报错")
    except ValueError as e:
        assert "回落固定模板" in str(e)
    assert product_drama.character_prompt_cache(p, "EP001")["status"] == "missing"


def test_muse_suite_creates_task(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, suite="muse")
    out = product_drama.generate_character_prompts(p, "EP001", suite="muse")
    assert out["status"] == "muse_task"
    tasks = list((p.root / "剧集" / "EP001" / ".muse-tasks").glob("*.json"))
    assert tasks and "互斥" in json.loads(tasks[0].read_text(encoding="utf-8"))["prompt"]


def test_batch_prompt_override_submitted(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, suite="muse")
    out = product_drama.generate_assets(
        p, "EP001", suite="muse", files=["01_张佳琳.jpg"],
        prompt_overrides={"01_张佳琳.jpg": "用户改过的差异化提示词 XYZ"})
    assert out["results"][0]["status"] == "muse_task"
    tasks = [json.loads(f.read_text(encoding="utf-8")) for f in (p.root / "剧集" / "EP001" / ".muse-tasks").glob("*.json")]
    assert any("用户改过的差异化提示词 XYZ" in json.dumps(t, ensure_ascii=False) for t in tasks)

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
    assert "自动生成" in a["prompt_note"]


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


class _CountingClient(_Client):
    def __init__(self, text):
        super().__init__(text)
        self.calls = 0

    def chat(self, messages, tools=None):
        self.calls += 1
        return super().chat(messages, tools)


def test_ensure_auto_paid_confirm_and_cache_hit(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    client = _CountingClient(_payload(p))
    # 未 confirm 不调用不扣费
    out = product_drama.ensure_character_prompts(p, "EP001", client=client)
    assert out["status"] == "needs_confirm" and client.calls == 0
    # confirm 自动生成
    out = product_drama.ensure_character_prompts(
        p, "EP001", confirm=True, client=client)
    assert out["status"] == "generated" and client.calls == 1
    # 缓存命中零调用
    out = product_drama.ensure_character_prompts(
        p, "EP001", confirm=True, client=client)
    assert out["status"] == "fresh" and client.calls == 1


def test_ensure_auto_failure_fallback(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    out = product_drama.ensure_character_prompts(
        p, "EP001", confirm=True, client=_Client("不是JSON"))
    assert out["status"] == "fallback"
    assert "回落固定模板" in out["note"] and "可点刷新重试" in out["note"]
    assert product_drama.character_prompt_cache(p, "EP001")["status"] == "missing"


def test_generate_assets_auto_ensure_muse_dedup(tmp_path, monkeypatch):
    """一键自动化/批量同路径：Muse 套自动建差异化任务且同源去重。"""
    p = _proj(tmp_path, monkeypatch, suite="muse")
    out = product_drama.generate_assets(
        p, "EP001", suite="muse", files=["01_张佳琳.jpg"])
    assert out["character_prompts_auto"]["status"] == "muse_task"
    tasks = [json.loads(f.read_text(encoding="utf-8")) for f in
             (p.root / "剧集" / "EP001" / ".muse-tasks").glob("*.json")]
    cp = [t for t in tasks if t.get("mode") == "character_prompts"]
    assert len(cp) == 1
    out2 = product_drama.generate_assets(
        p, "EP001", suite="muse", files=["02_万鑫.jpg"])
    assert out2["character_prompts_auto"]["task_id"] == cp[0]["task_id"]
    tasks = [json.loads(f.read_text(encoding="utf-8")) for f in
             (p.root / "剧集" / "EP001" / ".muse-tasks").glob("*.json")]
    assert len([t for t in tasks if t.get("mode") == "character_prompts"]) == 1


def test_generate_assets_auto_paid_uses_differentiated(tmp_path, monkeypatch):
    """付费批量 confirm 含文本费：自动生成后人物图任务提示词三层。"""
    p = _proj(tmp_path, monkeypatch, suite="muse")
    # 用 muse 套验证组装刷新路径的等价逻辑：先付费 ensure 落缓存
    product_drama.ensure_character_prompts(
        p, "EP001", suite="api", confirm=True, client=_Client(_payload(p)))
    out = product_drama.generate_assets(
        p, "EP001", suite="muse", files=["01_张佳琳.jpg"])
    assert out["character_prompts_auto"] is None  # 缓存 fresh 不重复生成
    tasks = [json.loads(f.read_text(encoding="utf-8")) for f in
             (p.root / "剧集" / "EP001" / ".muse-tasks").glob("*.json")]
    assert any("【人物差异】" in json.dumps(t, ensure_ascii=False) for t in tasks)


def test_regen_clears_stale_with_differentiation(tmp_path, monkeypatch):
    """2026-12-18：差异化三层下单张/批量重生后不得仍标人物表过期。"""
    p = _proj(tmp_path, monkeypatch)
    product_drama.generate_character_prompts(
        p, "EP001", confirm=True, client=_Client(_payload(p)))

    def fake_run_image(prompt, **kw):
        out = Path(kw["out_dir"]) / f"{kw['anchor_label']}_v1.jpeg"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"img-" + prompt[:8].encode())
        return {"output_path": str(out), "version": 1}

    monkeypatch.setattr(media, "run_image", fake_run_image)
    # 单张重新生成（确认框提示词为三层组装）
    cur = {a["file"]: a for a in
           product_drama.assets_status(p, "EP001")["assets"]}
    product_drama.custom_asset(
        p, "EP001", kind="character", name="张佳琳",
        file_id="01_张佳琳.jpg", suite="api", confirm=True,
        prompt=cur["01_张佳琳.jpg"]["prompt"])
    a = {x["file"]: x for x in
         product_drama.assets_status(p, "EP001")["assets"]}["01_张佳琳.jpg"]
    assert a["exists"] and not a["prompt_stale"], a
    assert not a.get("character_table_stale"), a
    # 批量改词重生：指纹按当前汇总记，不按改词记
    product_drama.generate_assets(
        p, "EP001", suite="api", confirm=True, files=["02_万鑫.jpg"],
        prompt_overrides={"02_万鑫.jpg": "用户改过的提示词 XYZ"})
    b = {x["file"]: x for x in
         product_drama.assets_status(p, "EP001")["assets"]}["02_万鑫.jpg"]
    assert b["exists"] and not b["prompt_stale"], b
    # 真过期：人物表改版后仍准确标过期
    (p.root / "剧集" / "EP001" / "剧本.md").write_text(
        TABLE.replace("素色针织衫", "红色大衣"), encoding="utf-8")
    a2 = {x["file"]: x for x in
          product_drama.assets_status(p, "EP001")["assets"]}["01_张佳琳.jpg"]
    assert a2["prompt_stale"], a2


def test_consent_once_then_auto_no_confirm(tmp_path, monkeypatch):
    """确认一次后长期授权：剧本真变过期也自动刷新不再弹确认；
    preview 明示 auto_approved。"""
    p = _proj(tmp_path, monkeypatch)
    pv = product_drama.generate_character_prompts(p, "EP001", preview=True)
    assert pv["auto_approved"] is False
    client = _CountingClient(_payload(p))
    out = product_drama.ensure_character_prompts(
        p, "EP001", confirm=True, client=client)
    assert out["status"] == "generated" and client.calls == 1
    pv = product_drama.generate_character_prompts(p, "EP001", preview=True)
    assert pv["auto_approved"] is True
    # 剧本真变 -> stale，未 confirm 也自动生成（已授权）
    (p.root / "剧集" / "EP001" / "剧本.md").write_text(
        TABLE + "\n新剧情：张佳琳翻身。\n", encoding="utf-8")
    assert product_drama.character_prompt_cache(p, "EP001")["status"] == "stale"
    out = product_drama.ensure_character_prompts(p, "EP001", client=client)
    assert out["status"] == "generated" and client.calls == 2
    assert product_drama.character_prompt_cache(p, "EP001")["status"] == "fresh"


def test_hash_ignores_upload_timecode_negative_churn(tmp_path, monkeypatch):
    """③挂载/时间码/负向小修不判差异化过期，不反复弹确认。"""
    p = _proj(tmp_path, monkeypatch)
    product_drama.generate_character_prompts(
        p, "EP001", confirm=True, client=_Client(_payload(p)))
    assert product_drama.character_prompt_cache(p, "EP001")["status"] == "fresh"
    doc = p.root / "剧集" / "EP001" / "视频提示词.md"
    doc.write_text(PROMPTS.replace(
        "分镜1（0-2s）", "分镜1（0:00-0:02）").replace(
        "**上传素材**：图 1 = `s1_工厂.jpg`（场景首帧）、",
        "**上传素材**：图 1 = `s1_工厂.jpg`（场景首帧）、图 9 = `x.jpg`（道具）、")
        + "负向：不要字幕。\n", encoding="utf-8")
    assert product_drama.character_prompt_cache(p, "EP001")["status"] == "fresh"


def test_frontend_cancel_session_and_auto_approved_wiring():
    adapter = (Path(__file__).resolve().parent.parent / "web"
               / "adapter.js").read_text(encoding="utf-8")
    assert "cpAutoCancelled" in adapter
    assert "sessionStorage.setItem(cpCancelKey" in adapter
    assert "auto_approved" in adapter
    assert "本会话不再提示" in adapter

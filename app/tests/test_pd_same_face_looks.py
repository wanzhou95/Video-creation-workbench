"""同人多造型同脸+年龄顺向回归（2026-12-18 苏总前期/换装后两张脸、
后期比前期年轻）。mock 不真扣费。"""
import json, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import media, pd_looks, product_drama, styles
from app.config import settings
from app.project import Project

PROMPTS = (
    "## 段 1｜场 1｜工厂 · 开场\n\n"
    "**上传素材**：图 1 = `01_苏总_前期.jpg`（苏总前期）、"
    "图 2 = `01_苏总_换装后.jpg`（苏总换装后）\n\n"
    "```text\n工厂。人物形象参考图 1（苏总）。\n"
    "分镜1（0-2s）：中景，苏总站在门口。\n```\n")
# 人物表造型标签与清单不一致（表：前期/后期，清单：前期/换装后）
TABLE = (
    "# 《测试剧》\n\n## 人物表\n\n"
    "| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n|---|---|---|---|---|\n"
    "| 苏总（苏父） | 约60岁 | 父亲 | 前期：黑色羊毛大衣，花白短发、浓白眉、法令纹深；"
    "后期：旧蓝工装，同一块钢表 | 威严 |\n")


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


def _by(p):
    return {a["file"]: a for a in
            product_drama.assets_status(p, "EP001")["assets"]}


def test_later_look_recognized_and_prompt_constraint(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    by = _by(p)
    later = by["01_苏总_换装后.jpg"]
    assert pd_looks.is_later_look(later)
    assert later["reference"]["file"] == "01_苏总_前期.jpg"
    for token in ("同人同脸", "同一张脸", "约60岁", "不得比前期年轻",
                  "同期间换装前后同龄", "不要变年轻"):
        assert token in later["prompt_raw"], token
    assert pd_looks.tag_order("童年") < pd_looks.tag_order("青年") \
        < pd_looks.tag_order("老年")


def test_batch_muse_order_and_blocked_by(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, suite="muse")
    out = product_drama.generate_assets(
        p, "EP001", suite="muse",
        files=["01_苏总_换装后.jpg", "01_苏总_前期.jpg"])
    files = [r["file"] for r in out["results"]
             if r["status"] == "muse_task"]
    assert files == ["01_苏总_前期.jpg", "01_苏总_换装后.jpg"], out
    tasks = {json.loads(f.read_text(encoding="utf-8"))["task_id"]:
             json.loads(f.read_text(encoding="utf-8"))
             for f in (p.root / "剧集" / "EP001" / ".muse-tasks").glob("*.json")}
    by_file = {r["file"]: r for r in out["results"]}
    later_task = tasks[by_file["01_苏总_换装后.jpg"]["task_id"]]
    assert later_task["blocked_by"] == \
        by_file["01_苏总_前期.jpg"]["task_id"]
    assert any("01_苏总_前期" in json.dumps(r, ensure_ascii=False)
               for r in later_task.get("references") or [])
    assert "同脸参考" in later_task["prompt"]
    assert "不得比前期年轻" in later_task["prompt"]


def test_batch_api_reference_and_waiting(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    seen = []

    def fake_run_image(prompt, **kw):
        seen.append((kw["anchor_label"], kw.get("reference_image"), prompt))
        out = Path(kw["out_dir"]) / f"{kw['anchor_label']}_v1.jpeg"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"img")
        return {"output_path": str(out), "version": 1}

    monkeypatch.setattr(media, "run_image", fake_run_image)
    # 首套缺失只生成后套：等待不硬生成不扣费
    out = product_drama.generate_assets(
        p, "EP001", suite="api", confirm=True,
        files=["01_苏总_换装后.jpg"])
    assert out["results"][0]["status"] == "waiting_reference"
    assert seen == []
    # 整批逆序传入也首套先出、后套挂首套参考
    out = product_drama.generate_assets(
        p, "EP001", suite="api", confirm=True,
        files=["01_苏总_换装后.jpg", "01_苏总_前期.jpg"])
    assert [s[0] for s in seen] == ["01_苏总_前期", "01_苏总_换装后"]
    assert seen[1][1] and "01_苏总_前期" in seen[1][1]
    assert "同脸参考" in seen[1][2]


def test_custom_single_reference_and_block(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, suite="muse")
    try:
        product_drama.custom_asset(
            p, "EP001", kind="character", name="苏总换装后",
            file_id="01_苏总_换装后.jpg", prompt="苏总蓝工装三视图")
        raise AssertionError("首套缺失应拦截后套")
    except ValueError as e:
        assert "保脸参考图" in str(e) and "未计费" in str(e)
    home = product_drama.asset_home(p.root, "EP001")
    home.mkdir(parents=True, exist_ok=True)
    (home / "01_苏总_前期.jpg").write_bytes(b"first")
    out = product_drama.custom_asset(
        p, "EP001", kind="character", name="苏总换装后",
        file_id="01_苏总_换装后.jpg", prompt="苏总蓝工装三视图")
    task = out["task"]
    assert any("01_苏总_前期" in json.dumps(r, ensure_ascii=False)
               for r in task.get("references") or [])
    assert "同脸参考" in task["prompt"]


def test_first_regen_marks_later_reference_stale(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    home = product_drama.asset_home(p.root, "EP001")
    home.mkdir(parents=True, exist_ok=True)
    (home / "01_苏总_换装后.jpg").write_bytes(b"later")
    (home / "01_苏总_前期.jpg").write_bytes(b"first-new")
    now = time.time()
    os.utime(home / "01_苏总_换装后.jpg", (now - 100, now - 100))
    os.utime(home / "01_苏总_前期.jpg", (now, now))
    later = _by(p)["01_苏总_换装后.jpg"]
    assert later["reference_stale"] and later["character_table_stale"]
    assert "按新首套重新生成" in later["prompt_note"]


def test_differentiation_instruction_same_person_age(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, suite="muse")
    product_drama.generate_character_prompts(p, "EP001", suite="muse")
    tasks = [json.loads(f.read_text(encoding="utf-8"))
             for f in (p.root / "剧集" / "EP001" / ".muse-tasks").glob("*.json")]
    prompt = tasks[0]["prompt"]
    for token in ("同一人物多造型", "同一人", "共享同一脸型",
                  "后期不得比前期年轻", "约60岁换装后仍约60岁",
                  "排除换脸"):
        assert token in prompt, token


def test_channel_without_reference_explicit(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    home = product_drama.asset_home(p.root, "EP001")
    home.mkdir(parents=True, exist_ok=True)
    (home / "01_苏总_前期.jpg").write_bytes(b"first")
    monkeypatch.setattr(settings, "minimax_image_configured", True)
    try:
        product_drama.custom_asset(
            p, "EP001", kind="character", name="苏总换装后",
            file_id="01_苏总_换装后.jpg", prompt="苏总蓝工装三视图",
            suite="api", confirm=True, provider="minimax",
            model="image-01-live")
        raise AssertionError("不支持参考图通道应明示拦截")
    except ValueError as e:
        assert "不支持参考图" in str(e) and "Seedream" in str(e)

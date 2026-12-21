"""③段提示词上传兼容场/段层级格式（2026-12-16 用户外部文件被拒）。

场/段层级：## 场 M｜场景名 + ### 段 N｜标题（含段 N 上/下、场号
不连续），上传素材编码写法图1=`S01`（无括号名无扩展名，人物
C01/C02 前后期变体、场景 S01、产品 P00）。mock 样本虚构，
不写用户文件内容；原生成格式回归同测。
"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import media, pd_looks, pd_assets, pd_segments, styles
from app.config import settings
from app.project import Project
from app.tests._adapter_src import adapter_source

SHOTS = (
    "分镜1（0-2s）：中景，小梅站在门口。\n"
    "分镜2（2-3.9s）：近景，小梅说：\"来了。\"\n"
    "分镜3（3.9-5.9s）：近景，表情变化。\n"
    "分镜4（5.9-7.9s）：特写，手部动作。\n"
    "分镜5（7.9-9.8s）：中景，转身。\n"
    "分镜6（9.8-11.8s）：全景，定格。\n")

DOC = f"""# 虚构片 · 分镜提示词

## 通用负向词（每段都带）

```
No subtitles, no watermark
```

## 场 1｜茶馆

### 段 1｜进门

**上传素材**：图 1 = `S01`、图 2 = `C01`、图 3 = `C03`

```
写实电影感短剧，茶馆，夜晚。11.8 秒，六个分镜。
人物形象参考图 2（小梅）、图 3（老周），场景参考图 1。
{SHOTS}音效：茶馆环境声。
```

### 段 2 上｜摊牌（上）

**上传素材**：图 1 = `S01`、图 2 = `C01`

```
写实电影感短剧，茶馆。11.8 秒，六个分镜。
人物形象参考图 2（小梅），场景参考图 1。
{SHOTS}```

### 段 2 下｜摊牌（下）

**上传素材**：图 1 = `S01`、图 2 = `C01`、图 3 = `P00`

```
写实电影感短剧，茶馆。11.8 秒，六个分镜。
人物形象参考图 2（小梅），场景参考图 1，产品包装参考图 3。
{SHOTS}```

## 场 3｜工厂

### 段 3｜上岗

**上传素材**：图 1 = `S02`、图 2 = `C02`、图 3 = `P01`

```
写实电影感短剧，工厂车间，白天。11.8 秒，六个分镜。
人物形象参考图 2（小梅后期），场景参考图 1，围裙参考图 3。
{SHOTS}```
"""


def test_hierarchy_parse_scene_context_and_parts():
    parsed = pd_segments.parse_segment_prompts(DOC)
    segs = parsed["segments"]
    assert parsed["negative"] == "No subtitles, no watermark"
    assert len(segs) == 4 and parsed["total_seconds"] == 47.2
    # 内部序号顺延不撞号，label 保留上/下，场号不连续不报错
    assert [s["index"] for s in segs] == [1, 2, 3, 4]
    assert [s["label"] for s in segs] == ["段1", "段2上", "段2下", "段3"]
    assert [s["scene_no"] for s in segs] == [1, 1, 1, 3]
    assert segs[0]["scene"] == "茶馆" and segs[0]["title"] == "茶馆 · 进门"
    assert segs[3]["scene"] == "工厂"
    assert pd_segments.validate_segments(parsed, "wan3") == []


def test_code_uploads_names_kinds_and_look_variants():
    parsed = pd_segments.parse_segment_prompts(DOC)
    up = parsed["segments"][0]["uploads"]
    assert [(u["file"], u["name"]) for u in up] == [
        ("S01.jpg", "茶馆"), ("C01.jpg", "小梅"), ("C03.jpg", "老周")]
    # C01 无后缀 + C02 小梅后期 → C01 标前期变体
    assert up[1]["character"] == "小梅" and up[1]["look_tag"] == "前期"
    late = parsed["segments"][3]["uploads"][1]
    assert late["character"] == "小梅" and late["look_tag"] == "后期"
    assets = {a["file"]: a for a in pd_assets.extract_assets(parsed)}
    assert assets["S01.jpg"]["kind"] == "scene"
    assert assets["C01.jpg"]["kind"] == "character"
    assert assets["P00.jpg"]["kind"] == "product"
    assert assets["P01.jpg"]["kind"] == "prop"
    assert assets["C01.jpg"]["segments"] == [1, 2, 3]
    assert assets["C02.jpg"]["segments"] == [4]


def test_resolve_refs_variant_file_unchanged(tmp_path):
    parsed = pd_segments.parse_segment_prompts(DOC)
    seg = parsed["segments"][3]
    out = pd_looks.resolve_segment_refs(
        seg, home=tmp_path, project_root=tmp_path,
        characters={"小梅": {"looks": [
            {"label": "前期（茶馆）", "desc": "碎花裙"},
            {"label": "后期（工厂）", "desc": "工装+围裙"}]}},
        asset_kind_fn=pd_segments.asset_kind, max_refs=10)
    files = [r["file"] for r in out["refs"]]
    # 编码变体原样挂载，不换成 C02_后期.jpg 之类不存在的文件
    assert files == ["S02.jpg", "C02.jpg", "P01.jpg"], files
    assert out["refs"][1]["look_tag"] == "后期"


def test_assets_status_no_double_expand(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    ep = root / "剧集" / "EP001"
    ep.mkdir(parents=True)
    preset = styles._PRESET_BY_ID["photoreal_drama"]
    cfg = {"title": "demo", "generation_suite": "api",
           "creator_authority": {"production_profile": {"choices": {"form": "商品短剧"}}},
           "product_drama": {"flow": "drama10", "target_model": "wan3",
                             "product": {"name": "纸巾"}},
           "style_id": "photoreal_drama", "style_name": preset["name"],
           "style_prompt": preset["prompt"], "style_negative": preset["negative"]}
    (root / "short-drama.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(settings, "volcengine_image_configured", True)
    (ep / "视频提示词.md").write_text(DOC, encoding="utf-8")
    (ep / "人物表.md").write_text(
        "| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n|---|---|---|---|---|\n"
        "| 小梅 | 24岁 | 茶馆服务员转工厂工人 | 前期（茶馆）：碎花连衣裙，"
        "麻花辫，素颜；后期（工厂）：蓝色工装+围裙，低马尾，挂工牌 | "
        "倔强；产品使用者 |\n", encoding="utf-8")
    st = pd_assets.assets_status(Project(root), "EP001")
    files = [a["file"] for a in st["assets"]]
    # C01/C02 已是前后期拆图，不再展开 C01_前期/C01_后期
    assert "C01.jpg" in files and "C02.jpg" in files, files
    assert not any(f.startswith("C01_") or f.startswith("C02_")
                   for f in files), files
    by = {a["file"]: a for a in st["assets"]}
    assert "碎花连衣裙" in by["C01.jpg"]["prompt"]
    assert "挂工牌" in by["C02.jpg"]["prompt"]
    assert by["C01.jpg"]["group"] == "小梅·前期"
    assert st["character_table"]["missing_characters"] == ["老周"] or \
        "小梅" not in st["character_table"]["missing_characters"]


def test_old_format_still_parses_and_hint_lists_both():
    from tests.test_product_drama_segments import DOC as OLD
    parsed = pd_segments.parse_segment_prompts(OLD)
    assert len(parsed["segments"]) == 2
    assert parsed["segments"][0]["label"] == "段1"
    assert parsed["segments"][0]["scene"] == "街道"
    assert pd_segments.validate_segments(parsed, "wan3") == []
    errs = pd_segments.validate_segments(pd_segments.parse_segment_prompts("# 无段\n"), "wan3")
    assert errs and "## 段 N｜场 M" in errs[0] and "### 段 N" in errs[0]
    # 跳号仍报错（声明段号校验）
    bad = DOC.replace("### 段 3｜上岗", "### 段 5｜上岗")
    errs = pd_segments.validate_segments(pd_segments.parse_segment_prompts(bad), "wan3")
    assert any("段号不连续" in e for e in errs)


def test_frontend_hint_and_label_wiring():
    js = adapter_source()
    assert "pv.diagnosis" in js and "段 N｜标题" in js
    assert "sg.label" in js and "s.label" in js

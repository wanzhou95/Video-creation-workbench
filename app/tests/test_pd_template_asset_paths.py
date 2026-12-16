"""外部模板③兼容：资产包路径/素材职责/@图片引用/段头秒数。

根因（2026-12-16 用户截图）：③上传素材写外部资产包路径
（资产包/产品参考/产品参考_示例粉.png），旧解析把整条路径当
文件名，④按 basename 上传、⑤按整条路径找图，图已就绪仍全缺；
场景/道具数字前缀被误判人物；正文写图N、目标模型口径图片N
误报未引用。口径：资产名只取 basename，目录判类别，引用词
图/图片/@图片都认，段头秒数是生成时长，上传任意名按资产名
落盘（扩展名按实际图片），④⑤同 stem 对应。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import media, product_drama
from app.project import Project

DOC = """## 段 1｜场1｜开场｜0:00–0:12｜12s｜2分镜

**上传素材**：@图片1=示例资产/场景图/01_老街_小店.jpg（小店）、@图片2=示例资产/人物三视图/01_阿青_三视图.jpg（阿青）、@图片3=示例资产/产品参考/产品参考_示例粉.png（示例粉包装）、@图片4=示例资产/道具图/01_木勺.jpg（木勺）

素材职责：图片1只取场景结构；图片2只取人物外貌；图片3只取包装；图片4只取道具形制。

```text
分镜1（0-6s）：阿青站在小店门口 图 2（阿青） 图 1（小店）
分镜2（6-12s）：拿起木勺和示例粉 @图片4 @图片3
```

## 段 2｜场1｜收尾｜0:12–0:20｜8s｜1分镜

**上传素材**：图 1 = 示例资产/场景图/01_老街_小店.jpg（小店）、图 2 = 示例资产/人物三视图/01_阿青_三视图.jpg（阿青）

```text
分镜1（0-8s）：阿青回望小店 图片1 图片2
```
"""


def _proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    cfg = {"title": "demo", "generation_suite": "muse",
           "product_drama": {"flow": "drama10",
                             "target_model": "seedance-2.5"}}
    (root / "short-drama.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    (root / "剧集" / "EP001" / "视频提示词.md").write_text(
        DOC, encoding="utf-8")
    return Project(root)


def test_template_paths_parse_basename_kinds_duration_refs():
    parsed = product_drama.parse_segment_prompts(DOC)
    assert [s["index"] for s in parsed["segments"]] == [1, 2]
    assert [s["duration"] for s in parsed["segments"]] == [12.0, 8.0]
    files = [u["file"] for u in parsed["segments"][0]["uploads"]]
    assert files == ["01_老街_小店.jpg", "01_阿青_三视图.jpg",
                     "产品参考_示例粉.png", "01_木勺.jpg"]
    assert parsed["segments"][0]["uploads"][2]["source"] == \
        "示例资产/产品参考/产品参考_示例粉.png"
    kinds = {a["file"]: a["kind"]
             for a in product_drama.extract_assets(parsed)}
    assert kinds == {"01_老街_小店.jpg": "scene",
                     "01_阿青_三视图.jpg": "character",
                     "产品参考_示例粉.png": "product",
                     "01_木勺.jpg": "prop"}
    # 图N/@图片N/图片N 都算引用，不误报未引用
    assert product_drama.validate_segments(parsed, "seedance-2.5") == []


def test_assets_and_segments_same_source_by_stem(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    home = p.root / "剧集/EP001/设定图"
    home.mkdir(parents=True)
    for name in ("01_老街_小店.jpg", "01_阿青_三视图.jpg", "01_木勺.jpg"):
        (home / name).write_bytes(b"img")
    # 产品图实际是 jpg（提示词写 .png）：同 stem 对应，不报缺图
    (home / "产品参考_示例粉.jpg").write_bytes(b"img")
    st = product_drama.assets_status(p, "EP001")
    assert st["missing"] == []
    prod = next(a for a in st["assets"] if a["kind"] == "product")
    assert prod["file"] == "产品参考_示例粉.jpg"
    assert prod["prompt_file"] == "产品参考_示例粉.png"
    assert prod["segments"] == [1]
    seg = product_drama.segments_status(p, "EP001")["segments"][0]
    assert all(u["exists"] for u in seg["uploads"])
    assert seg["missing"] == []


def test_upload_any_name_lands_asset_name_actual_ext(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    out = product_drama.upload_custom_asset(
        p, "EP001", b"photo", "微信图片_9999.jpg", kind="product",
        name="示例粉包装", file_id="产品参考_示例粉.png")
    assert out["file"] == "产品参考_示例粉.jpg"
    home = p.root / "剧集/EP001/设定图"
    assert (home / "产品参考_示例粉.jpg").read_bytes() == b"photo"
    assert not list(home.glob("微信图片*"))
    # 再传 png 覆盖：旧 jpg 备份历史且不留双份
    product_drama.upload_custom_asset(
        p, "EP001", b"photo2", "任意名.png", kind="product",
        name="示例粉包装", file_id="产品参考_示例粉.png")
    assert (home / "产品参考_示例粉.png").read_bytes() == b"photo2"
    assert not (home / "产品参考_示例粉.jpg").exists()
    hist = list((home / "历史").glob("产品参考_示例粉_v*.jpg"))
    assert len(hist) == 1 and hist[0].read_bytes() == b"photo"

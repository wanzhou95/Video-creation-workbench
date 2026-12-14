"""3.0 前端接线：创作图片切换/挂项目按钮/无限画布/生成视频页。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
ADAPTER = (ROOT / "app" / "web" / "adapter.js").read_text(encoding="utf-8")
INDEX = (ROOT / "app" / "web" / "index.html").read_text(encoding="utf-8")
CANVAS = (ROOT / "app" / "web" / "canvas3.js").read_text(encoding="utf-8")


def test_creation_image_switch_and_attach():
    assert 'id="cvKind"' in INDEX and "图片生成" in INDEX
    assert "/api/create-image/preview" in ADAPTER
    assert "/api/create-image/records" in ADAPTER
    assert "data-cv-attach" in ADAPTER and "挂到项目" in ADAPTER


def test_canvas3_loaded_and_features():
    assert "canvas3.js" in INDEX
    for kw in ["无限画布", "cv3Mini", "网格吸附", "隐藏连线", "整理画布",
               "框选", "打组", "分镜组", "生成历史", "first_frame",
               "last_frame", "/canvas/layout", "/canvas/generate"]:
        assert kw in CANVAS, kw


def test_assets_nav_is_creation_videos_only():
    assert "生成视频" in INDEX
    assert "kind=video" in CANVAS
    assert "只看创作页生成的无项目视频" in CANVAS
    assert "选剧集" in CANVAS

"""3.0 前端接线：创作图片切换/挂项目按钮/无限画布/我的创作页。"""
from pathlib import Path
from app.tests._adapter_src import adapter_source

ROOT = Path(__file__).resolve().parent.parent.parent
ADAPTER = adapter_source()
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


def test_assets_nav_is_my_creations_with_kind_filter():
    """回归：入口改名「我的创作」，筛选全部/视频/图片，图片不能再被 kind=video 滤掉。"""
    assert '<span class="lbl">我的创作</span>' in INDEX
    assert "assets:'我的创作'" in INDEX
    assert "assets: '我的创作'" in ADAPTER
    assert "assets: ['我的创作', '创作页生成的图片与视频']" in ADAPTER
    # 全量拉取后本地筛选，不再只请求视频
    assert "api3('/api/create-video/records')" in CANVAS
    assert "kind=video" not in CANVAS
    for kw in ["data-mc-filter", "'全部'", "'视频'", "'图片'",
               "还没有图片作品，去创作页生成",
               "还没有视频作品，去创作页生成",
               "window.paintAssets = paintMyCreations"]:
        assert kw in CANVAS, kw
    # 卡片按钮在每个筛选下共用同一渲染：下载/挂项目(带kind)/重试/复用/删除
    for kw in ["data-mc-attach", "data-mc-kind", "data-mc-retry",
               "data-mc-reuse", "data-mc-del", "download=1"]:
        assert kw in CANVAS, kw
    # 图片卡显示图片预览、视频卡显示播放器；图片不显示假时长
    assert "kind === 'image'" in CANVAS and "<img" in CANVAS and "<video" in CANVAS
    assert "选剧集" in CANVAS

"""费用口径：生成缺失预览与提交同一 todo、成本 label/环境标注、前端文案。"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import pd_video
from app.routes_projects import _cost_environment, _cost_scope_label

WEB = Path(__file__).resolve().parent.parent / "web"


def _seg(i, **kw):
    base = {"index": i, "missing": [], "versions": []}
    base.update(kw)
    return base


def test_generate_todo_only_missing_same_as_submit():
    segs = [_seg(1), _seg(2, versions=[{"version": 1}]),
            _seg(3, missing=["a.jpg"]), _seg(4, ref_over_limit=True),
            _seg(5, duplicate_body=True), _seg(6, duplicate_dialogue=True),
            _seg(7, duration_out_of_range=True),
            _seg(8, duration_mismatch={"blocking": True})]
    assert [x["index"] for x in pd_video.segment_generate_todo(segs)] == [1]
    # only_missing=False 仍排除拦截段，只多放行已有版本段
    assert [x["index"] for x in pd_video.segment_generate_todo(
        segs, only_missing=False)] == [1, 2]


def test_cost_label_carries_id_and_env_by_port():
    assert _cost_scope_label("团2", "product_20261217_1") == \
        "本项目成本（团2（product_20261217_1））"
    assert _cost_scope_label("313111", "313111") == "本项目成本（313111）"
    req = lambda port: SimpleNamespace(url=SimpleNamespace(port=port))
    # APP_ENV 未设时按端口识别（测试环境默认空）
    from app.config import settings
    if not settings.app_env:
        assert _cost_environment(req(8001)) == "dev"
        assert _cost_environment(req(8000)) == "online"
        assert _cost_environment(req(None)) == ""


def test_frontend_cost_wording_and_missing_preview():
    cost = (WEB / "adapter-cost.js").read_text(encoding="utf-8")
    assert "付费生成" in cost and "含重生/失败已扣" in cost
    assert "历史累计生成（含已保留/对不上段）" in cost
    assert "合计（估算）" in cost
    assert "测试环境账本，与线上不互通" in cost
    for name in ("adapter-pd-steps.js", "adapter-nodes.js"):
        src = (WEB / name).read_text(encoding="utf-8")
        assert "preview_missing_cost" in src, name
        assert "生成缺失" in src, name
        assert "全部已生成" in src, name

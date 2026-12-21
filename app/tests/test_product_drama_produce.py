"""商品短剧重构④⑤：设定图状态/产品原图复制/段状态预览/payload/mock 生成登记。"""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import pd_assets, pd_common, pd_video
from app.project import Project
from tests.test_product_drama_segments import DOC


def _proj(tmp_path):
    root = tmp_path / "proj"
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "输入" / "商品图").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps({
        "title": "t", "format": {"aspect_ratio": "16:9"},
        "creator_authority": {"production_profile": {"choices": {"form": "商品短剧"}}},
        "product_drama": {"flow": "drama10", "target_seconds": 600,
                          "target_model": "wan3",
                          "product": {"name": "测试产品", "selling_points": "卖点",
                                      "price": "9.9"}}}, ensure_ascii=False),
        encoding="utf-8")
    (root / "剧集" / "EP001" / "视频提示词.md").write_text(DOC, encoding="utf-8")
    (root / "输入" / "商品图" / "P00_产品包装_原图.png").write_bytes(b"\x89PNGfake")
    return Project(root)


def test_assets_status_and_product_copy(tmp_path):
    p = _proj(tmp_path)
    st = pd_assets.assets_status(p)
    # 商品原图已按素材库自动关联落盘就绪，缺图只剩人物/场景
    assert len(st["assets"]) == 3 and len(st["missing"]) == 2
    prod = next(a for a in st["assets"] if a["kind"] == "product")
    assert prod["exists"] and prod["library_auto_linked"]
    out = pd_assets.generate_assets(p, suite="muse")
    by_file = {r["file"]: r["status"] for r in out["results"]}
    assert by_file["01_小林.jpg"] == "muse_task"
    home = pd_common.asset_home(p.root)
    assert (home / "_ref_product.png").read_bytes() == b"\x89PNGfake"
    # muse 任务目标指向设定图文件名
    tasks = list((p.root / "剧集" / "EP001" / ".muse-tasks").glob("*.json"))
    targets = {json.loads(t.read_text(encoding="utf-8"))["target"]["path"]
               for t in tasks}
    assert any(t.endswith("设定图/01_小林.jpg") for t in targets)


def test_segments_status_preview(tmp_path):
    p = _proj(tmp_path)
    st = pd_video.segments_status(p, model="seedance-2.5", resolution="480P")
    assert len(st["segments"]) == 2
    assert st["segments"][0]["missing"]  # 未出设定图
    assert st["preview_total_cost"] == 0  # 缺图段不计入可生成总价
    home = pd_common.asset_home(p.root)
    home.mkdir(parents=True, exist_ok=True)
    for a in pd_assets.assets_status(p)["assets"]:
        (home / a["file"]).write_bytes(b"\xff\xd8fake")
    st = pd_video.segments_status(p, model="seedance-2.5", resolution="480P")
    assert st["preview_total_cost"] == round(12 * 0.17 * 2, 2)  # 11.8→12s×0.17
    # 生成全部只跑缺失：两段都无版本，缺失口径与总价一致
    assert st["missing_count"] == 2
    assert st["preview_missing_cost"] == st["preview_total_cost"]
    assert st["errors"] == []


def test_payloads(tmp_path):
    img = tmp_path / "a.jpg"
    img.write_bytes(b"\xff\xd8fake")
    d = pd_video.dashscope_payload("happywan", "提示词", [img], duration=11.8,
                             ratio="16:9", resolution="720P", negative="No text")
    assert d["model"] == "happywan"
    assert d["input"]["media"][0]["type"] == "reference_image"
    assert d["input"]["media"][0]["url"].startswith("data:image/jpeg;base64,")
    assert "负向清单" in d["input"]["prompt"]
    assert d["parameters"]["return_last_frame"] is True
    s = pd_video.seedance_payload("seedance", "提示词", [img], duration=11.8,
                            ratio="16:9", resolution="720P")
    assert s["model"] == "doubao-seedance-2-0-260128"
    assert s["content"][1]["role"] == "reference_image"
    assert s["duration"] == 12 and s["generate_audio"] is True


class _Resp:
    def __init__(self, data=None, content=b""):
        self._data, self.content = data or {}, content
        self.text = json.dumps(self._data)
    def json(self):
        return self._data
    def raise_for_status(self):
        pass


class _MockClient:
    """百炼 mock：提交→轮询成功→下载 mp4，全程不发真实请求。"""
    def __init__(self):
        self.posts = []
    def post(self, url, headers=None, json=None):
        self.posts.append((url, json))
        return _Resp({"output": {"task_id": "mock-task-1"}})
    def get(self, url, headers=None):
        if url.endswith(".mp4"):
            return _Resp(content=b"\x00\x00\x00\x18ftypmp42fake")
        return _Resp({"output": {"task_status": "SUCCEEDED",
                                 "video_url": "https://mock.invalid/v.mp4"}})


def test_run_segment_api_mock(tmp_path, monkeypatch):
    p = _proj(tmp_path)
    home = pd_common.asset_home(p.root)
    home.mkdir(parents=True, exist_ok=True)
    for a in pd_assets.assets_status(p)["assets"]:
        (home / a["file"]).write_bytes(b"\xff\xd8fake")
    from app import config
    monkeypatch.setattr(config.settings, "ciyuanart_api_key", "mock-key")
    seen = {}
    def fake_ciyuan(client, payload, out_path, progress_cb=None):
        seen["payload"] = payload
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(b"\x00\x00\x00\x18ftypmp42fake")
        return {"task_id": "mock-task-1"}
    monkeypatch.setattr("app.pd_video.run_ciyuan_video", fake_ciyuan)
    client = _MockClient()
    out = pd_video.run_segment_api(p, "EP001", 1, model="seedance-2.5", client=client)
    assert out["version"] == 1 and out["cost"] == 2.04
    assert (p.root / out["path"]).is_file()
    assert seen["payload"]["model"] == "RXMF-seedance2.5-flash"
    assert seen["payload"]["resolution"] == "480p"
    st = pd_video.segments_status(p)
    assert st["segments"][0]["selected"] == 1
    assert len(st["segments"][0]["versions"]) == 1


def test_splice_missing_version(tmp_path):
    p = _proj(tmp_path)
    try:
        pd_video.splice_segments(p)
        assert False
    except ValueError as e:
        assert "选定版" in str(e)

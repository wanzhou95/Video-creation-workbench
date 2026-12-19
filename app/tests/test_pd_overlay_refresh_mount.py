"""遮罩残留/整页刷新/网络报错/缺图口径/移除挂载描述确认回归。"""
from pathlib import Path

from app import media, product_drama
from tests.test_pd_asset_prompt_summary import _proj

JS = (Path(__file__).resolve().parent.parent / "web" / "adapter.js"
      ).read_text(encoding="utf-8")


def test_dialog_queue_serializes_and_cleans_overlay():
    assert "_queueDialog" in JS and "_appConfirmOnce" in JS
    assert "querySelectorAll('#appConfirm,#appForm')" in JS
    # 差异化完成增量更新，不整页 reload
    assert "bindCharPrompts(box, ep, async () => { await refreshAssetCards" in JS


def test_network_error_chinese_no_raw():
    e = Exception("HTTPSConnectionPool(host='ark.cn-beijing.volces.com', "
                  "port=443): Max retries exceeded")
    t = media.image_network_error_text(e, "火山 Seedream")
    assert "网络异常" in t and "状态不明" in t and "重新下载" in t
    assert "HTTPSConnectionPool" not in t and "volces" not in t
    assert not media._image_connect_failed(e)
    e2 = Exception("NewConnectionError: Failed to establish a new connection")
    assert media._image_connect_failed(e2)
    assert "未提交、未扣费" in media.image_network_error_text(e2)
    # 卡面存量英文也中文化
    assert "存量原始英文异常不外露" in JS


def test_missing_breakdown_button_count(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    (p.root / "剧集" / "EP001" / "视频提示词.md").write_text(
        "## 段 5｜场 3｜卫生院 · 缴费\n\n"
        "**上传素材**：图 1 = `s3_卫生院.jpg`（场景首帧）、"
        "图 2 = `缴费单.jpg`（关键道具）\n\n"
        "```text\n分镜1（0-5s）：参考图1卫生院走廊，拿着图2。\n```\n",
        encoding="utf-8")
    st = product_drama.assets_status(p, "EP001")
    assert len(st["missing"]) == len(st["missing_generatable"]) \
        + len(st["missing_incomplete"])
    assert "assetBatchCount" in JS and "可生成" in JS


def test_mount_text_description_present_and_absent(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    (p.root / "剧集" / "EP001" / "视频提示词.md").write_text(
        "## 段 31｜场 11｜岳家老屋 · 结尾\n\n"
        "**上传素材**：图 1 = `s11_场景首帧.jpg`（场景首帧）、"
        "图 2 = `小牛_老金.jpg`（关键道具）\n\n"
        "```text\n分镜1（0-5s）：岳家老屋院子里石桌摆着饭菜，"
        "系红布的小牛站在院门口。\n```\n",
        encoding="utf-8")
    seg = product_drama.segments_status(p, "EP001")["segments"][0]
    refs = {r["file"]: r for r in seg["refs"]}
    # 场景泛称无地点描述；小牛有文字描述原文
    assert refs["s11_场景首帧.jpg"]["has_text_description"] is False
    # 小牛道具缺图自动降级，描述随 missing_optional 带出
    opt = {x["file"]: x for x in seg["missing_optional"]}
    assert opt["小牛_老金.jpg"]["reason"] == "prop_missing"
    assert "小牛" in opt["小牛_老金.jpg"]["text_description"]
    # 前端：移除先确认展示描述/无描述警告；降级文案分原因
    assert "移除挂载确认" in JS and "提示词文字描述" in JS
    assert "模型无依据" in JS and "已手动移除挂载" in JS
    assert "道具缺图自动降级" in JS and "④已标记不生成" in JS
    # ④卡片三行全显示、无更多菜单
    assert "data-asset-btn-row" in JS and "更多 ▾" not in JS
    assert "pdAssetRow(uploadHtml + pdLibraryBtn(a))" in JS
    # 图片变暗根因：模板字面量里不能写字符串拼接（CSS 会解析出 opacity）
    assert "gap:4px${a.skip_generate" in JS
    assert "card.style.opacity = a.skip_generate" in JS
    # 已就绪+不生成=已处理；批量按钮常驻禁用明示
    assert "已处理" in JS and "批量生成缺图（无缺图）" in JS

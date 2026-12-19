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

def test_repair_dedupe_not_readded_by_mount_fix():
    """山珍海味形态：括号名带后缀已挂人物被判漏挂，补挂把同文件
    再挂一次，修复按钮点了跟没点一样。修复后重复清零。"""
    text = (
        "## 段 22｜场 8｜试吃｜0:00–0:22｜22s｜2分镜\n\n"
        "**上传素材**：图片 1 = `s8_院子.jpg`（场景首帧）、"
        "图片 2 = `01_村婶甲.jpg`（村婶甲试吃反应）、"
        "图片 3 = `01_村婶甲.jpg`（村婶甲）\n\n"
        "```text\n分镜1（0-11s）：参考图片1，村婶甲参考图片2试吃。\n"
        "分镜2（11-22s）：村婶甲点头说好吃。\n负向：不要字幕。\n```\n\n"
        "## 段 35｜场 11｜结尾｜0:22–0:44｜22s｜2分镜\n\n"
        "**上传素材**：图片 1 = `s11_场景首帧.jpg`（场景首帧）、"
        "图片 2 = `01_宁母.jpg`（宁母）\n\n"
        "```text\n分镜1（0-11s）：参考图片1，宁母站在院门口。\n"
        "分镜2（11-22s）：宁母笑着点头。\n负向：不要字幕。\n```\n")
    chars = {"村婶甲": {}, "宁母": {}}
    new, plan = product_drama.repair_segment_format_text(
        text, renumber=True, characters=chars)
    assert plan["deduped_uploads"]
    assert plan["remaining_issues"] == []
    parsed = product_drama.parse_segment_prompts(new)
    for s in parsed["segments"]:
        files = [u["file"] for u in s["uploads"]]
        assert len(files) == len(set(files)), files
    errs = product_drama.validate_segments(parsed)
    assert not [e for e in errs if "重复" in e or "未引用" in e], errs
    # 预览明示将修/不修、重复台词删除入口、⑤修复入口
    assert "将修：" in JS and "不修：重复台词" in JS
    assert "data-delete-dup" in JS and "pdRepairFormat5" in JS
    # 参考行堆叠8次去重
    stacked = text.replace(
        "分镜1（0-11s）：参考图片1，村婶甲参考图片2试吃。",
        "人物形象参考图片2（岳小满成年）。\n" * 8 +
        "分镜1（0-11s）：参考图片1，村婶甲参考图片2试吃。")
    fixed2, _ = product_drama.repair_segment_format_text(
        stacked, renumber=True, characters=chars)
    assert fixed2.count("人物形象参考图片2（岳小满成年）。") == 1

def test_auto_repair_and_drop_duplicate_dialogue(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    doc = (
        "## 段 1｜场 1｜院子｜0:00–0:10｜10s｜1分镜\n\n"
        "**上传素材**：图片 1 = `s1_院子.jpg`（场景首帧）、"
        "图片 2 = `01_村婶甲.jpg`（村婶甲试吃）、"
        "图片 3 = `01_村婶甲.jpg`（村婶甲）\n\n"
        "```text\n分镜1（0-10s）：参考图片1，村婶甲参考图片2说。"
        "村婶甲：「这碗还是我煮的，你说谁傻？我爸为两个不认得的人卖了牛，让人笑了二十年」\n负向：不要字幕。\n```\n\n"
        "## 段 2｜场 1｜院子｜0:10–0:20｜10s｜1分镜\n\n"
        "**上传素材**：图片 1 = `s1_院子.jpg`（场景首帧）\n\n"
        "```text\n分镜1（0-10s）：参考图片1。村婶甲：「这碗还是我煮的，你说谁傻？我爸为两个不认得的人卖了牛，让人笑了二十年」\n"
        "负向：不要字幕。\n```\n")
    f = p.root / "剧集" / "EP001" / "视频提示词.md"
    f.write_text(doc, encoding="utf-8")
    # 存量识别即自动修复重复挂载（不删段）
    out = product_drama.auto_repair_deterministic(p, "EP001")
    assert out["changed"] and out["items"]
    assert f.read_text(encoding="utf-8").count("01_村婶甲.jpg") == 1
    # 生成路径：重复台词超出②出现次数当场删超出段
    script = "村婶甲：这碗还是我煮的，你说谁傻？我爸为两个不认得的人卖了牛，让人笑了二十年\n"
    new, plan = product_drama.repair_segment_format_text(
        doc, renumber=True, script_text=script,
        drop_duplicate_dialogue=True)
    assert plan["dropped_duplicate_dialogue"]
    assert len(product_drama.parse_segment_prompts(new)["segments"]) == 1

def test_delete_asset_image_backup_and_frontend(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    home = product_drama.asset_home(p.root, "EP001")
    home.mkdir(parents=True, exist_ok=True)
    (home / "小牛.jpg").write_bytes(b"fake")
    (p.root / "剧集" / "EP001" / "视频提示词.md").write_text(
        "## 段 31｜场 11｜院子｜0:00–0:10｜10s｜1分镜\n\n"
        "**上传素材**：图 1 = `小牛.jpg`（关键道具）\n\n"
        "```text\n分镜1（0-10s）：参考图1小牛。\n负向：不要字幕。\n```\n",
        encoding="utf-8")
    out = product_drama.delete_asset_image(p, "EP001", "小牛.jpg")
    assert out["affected_segments"] == ["段31"]
    assert not (home / "小牛.jpg").exists()
    assert (p.root / out["backup"]).is_file()
    js = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(encoding="utf-8")
    assert "data-pd-asset-delete" in js and "删除/取消选定图片" in js
    assert "回到缺图待选" in js


def test_asset_card_third_row_three_equal_scheme2():
    """方案二：第三行提示词/下载/删除三等分，删除红字不溢出。"""
    assert "提示词/下载/删除三等分" in JS
    assert "flex:1 1 0;min-width:0" in JS
    assert "width:100%;min-width:0;box-sizing:border-box" in JS
    # 第三行三钮标签与方案图一致，删除红色且走既有确认
    assert "'提示词') + '</button>')" in JS
    assert '\">下载</a>' in JS
    assert "color:#f87171" in JS and ">删除</button>" in JS
    assert "data-pd-asset-delete" in JS and "移入备份" in JS
    # 恢复汇总不挤第三行：锁定才单独一行，邻居不消失
    assert "pdAssetRow(pdAssetPromptRestoreBtn(a))" in JS
    # 第一/二行同源入口不变（工作室/节点共用 pdAssetMoreHtml）
    assert JS.count("pdAssetMoreHtml(a,") == 2

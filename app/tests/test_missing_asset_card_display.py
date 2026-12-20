"""设定图缺图卡显示收纳：段号长串不再铺卡面横向溢出跨卡重叠。

覆盖：共享摘要 helper（前 3 个 + 总数、完整列表进 title）、节点工作台④与
工作室④设定图卡、节点③⑤/工作室⑤段卡片小缩略与缺图行、素材库长名/路径
截断、拼接按钮长串收纳；生成/上传按钮接线不变。
"""
from pathlib import Path
from app.tests._adapter_src import adapter_source

ROOT = Path(__file__).resolve().parents[2]
ADAPTER = adapter_source()


def test_summary_helpers_exist():
    assert "const listSummaryText = (items, unit) => {" in ADAPTER
    assert "list.slice(0, 3).join('、') + ' 等 ' + list.length" in ADAPTER
    assert "const segRefText = segments => {" in ADAPTER
    assert "' 等 ' + list.length + ' 段引用'" in ADAPTER
    # 完整段号只进 title 悬停，不铺卡面
    assert "const segRefTitle = segments => {" in ADAPTER
    assert "'被段 ' + list.join(',') + ' 引用（共 '" in ADAPTER


def test_missing_asset_box_contained():
    assert "const missingAssetBox = a =>" in ADAPTER
    assert "title=\"' + esc(segRefTitle(a.segments) || '缺图') + '\"" in ADAPTER
    # 占位区收在卡内：overflow hidden + 摘要单行省略号，红色只标「缺图」
    assert "overflow:hidden;" in ADAPTER
    assert "text-overflow:ellipsis;white-space:nowrap" in ADAPTER
    assert ">缺图</div>" in ADAPTER
    assert "esc(segRefText(a.segments))" in ADAPTER
    # 节点④ + 工作室④ 两处都走同一占位（定义 1 + 调用 2）
    assert ADAPTER.count("missingAssetBox(a)") == 3  # +增量更新器


def test_no_raw_segment_string_on_cards():
    # 旧写法：整串段号直接拼进占位区（截图溢出根源），不许回来
    assert "' · 段' + a.segments.join(',')" not in ADAPTER
    assert "'缺图 · 段' + a.segments.join(',')" not in ADAPTER
    # 来源段全量进卡片 title 悬停（紧凑卡），不裸拼溢出
    assert "'来源：③段' + a.segments.join('、')" in ADAPTER


def test_card_filename_and_kind_truncated():
    assert "const truncLine = (text, extra) =>" in ADAPTER
    # 紧凑卡：文件名单行省略号+title全名（assetCardMeta，工作室/节点共用）
    assert "const assetCardMeta = (a, kindText) => {" in ADAPTER
    assert ADAPTER.count("assetCardMeta(a,") == 3  # +增量更新器
    assert "a.group || a.name" in ADAPTER  # 人物按造型分组展示
    # 生成/上传按钮接线不变
    assert 'data-pd-asset-gen="' in ADAPTER
    assert 'data-pd-asset-upload="' in ADAPTER
    assert "传提示词生成" in ADAPTER and "上传替换" in ADAPTER


def test_segment_thumb_and_missing_line_summarized():
    assert "const missingThumbBox = u =>" in ADAPTER
    # 节点段卡片 + 工作室⑤ 两处小缩略（定义 1 + 调用 2）
    assert ADAPTER.count("missingThumbBox(u)") == 2
    # 段卡片紧凑网格后：缺图行改「缺 N 张」摘要 + 去④按钮（segMissingHtml 共用）
    assert "segMissingHtml(sg," in ADAPTER
    assert "segMissingHtml(s," in ADAPTER
    assert "' 张设定图，先到④补齐</span>'" in ADAPTER
    # 缺图全量进 title
    assert "esc('缺设定图：' + s.missing.join('、'))" in ADAPTER


def test_materials_and_dialog_lists_contained():
    # 素材库卡：长名/长路径单行省略号 + title 全量，卡片 min-width:0 防撑破网格
    assert "min-width:0;overflow:hidden" in ADAPTER
    assert "title=\"' + esc(m.path) + '\"" in ADAPTER
    # 视频树镜头串、引用登记出现处、⑤弹窗长串、拼接按钮都走摘要
    assert "esc(listSummaryText(sg.shots || [], '镜'))" in ADAPTER
    assert "esc(listSummaryText(pv.appears_in || [], '处'))" in ADAPTER
    assert "listSummaryText(missNames, '张')" in ADAPTER
    assert "segRefText(noSel.map(s => s.index))" in ADAPTER
    assert "listSummaryText(concatPreview.missing, '镜')" in ADAPTER


def test_compact_asset_card_no_ready_row():
    # 已就绪不占行；排队/生成中/失败状态保留
    assert "exists ? '✅ 已就绪'" not in ADAPTER
    for token in ("⏳ 排队中", "⏳ 生成中", "❌ 生成失败", "✅ 已生成"):
        assert token in ADAPTER, token
    # 警告合并一行短标签，全文进 title；一致性/上传提示进详情 title
    for token in ("⚠旧画风", "⚠人物表过期", "a.consistency_note || ''",
                  "上传任意图片，自动按此名对应：' + a.file"):
        assert token in ADAPTER, token
    # 按钮三行等宽：flex:1 1 0+min-width:0 防内容撑出卡片（方案二）
    assert "🗂 素材库</button>" in ADAPTER
    assert ADAPTER.count("flex:1 1 0;min-width:0") >= 10

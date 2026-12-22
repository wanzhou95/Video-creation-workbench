"""商品短剧⑤段卡片紧凑网格：68 段不再一字竖排整行高卡。

覆盖：共享 seg-grid/seg-toolbar helper（状态统计、按状态筛选、段号跳转）、
工作室⑤与节点③⑤同口径网格卡、缺图摘要+去④按钮、提示词折叠可编辑、
已有视频小播放器、生成/选版/下载/一键全部/拼接接线保留、旧整行高卡写法不回来。
"""
from pathlib import Path
from app.tests._adapter_src import adapter_source

ROOT = Path(__file__).resolve().parents[2]
ADAPTER = adapter_source()


def test_seg_grid_css_compact_multicolumn():
    assert ".seg-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr))" in ADAPTER
    # 窄屏单列不溢出
    assert "@media (max-width:640px){.seg-grid{grid-template-columns:1fr}}" in ADAPTER
    assert ".seg-card{border:1px solid var(--line);border-radius:12px;padding:10px;min-width:0" in ADAPTER
    # 已有视频小播放器，不再每卡大播放器撑高
    assert ".seg-card video{width:100%;height:120px;object-fit:contain" in ADAPTER
    assert 'style="width:220px;max-width:100%;border-radius:8px;background:#000"' not in ADAPTER


def test_seg_toolbar_stats_filter_jump():
    assert "const segToolbarHtml = (segments, actionsHtml) => {" in ADAPTER
    assert "position:sticky;top:8px" in ADAPTER
    for label in ("已生成 ", "缺图段 ", "已选定 "):
        assert label in ADAPTER
    for v in ("all", "missing", "ungenerated", "generated", "selected"):
        assert f"fbtn('{v}'" in ADAPTER
    assert "data-seg-jump-input" in ADAPTER and "data-seg-jump" in ADAPTER
    assert "const bindSegToolbar = scope => {" in ADAPTER
    assert "card.scrollIntoView({ behavior: 'smooth', block: 'center' })" in ADAPTER
    assert "seg-flash" in ADAPTER
    # 工作室⑤ + 节点③⑤ 两处都挂工具条并绑定
    assert ADAPTER.count("segToolbarHtml(d.segments") == 1
    assert ADAPTER.count("segToolbarHtml(sd.segments)") == 1
    assert "bindSegToolbar(box)" in ADAPTER
    assert "bindSegToolbar(segBox)" in ADAPTER


def test_seg_card_tags_and_status():
    assert "const segTags = s =>" in ADAPTER
    assert "const segStatusText = s =>" in ADAPTER
    # 两处卡片都带筛选标签与段号
    assert ADAPTER.count("data-seg-card") >= 2
    assert 'data-seg-tags="${segTags(s)}"' in ADAPTER
    assert "\" data-seg-tags=\"' + segTags(sg) + '\"" in ADAPTER


def test_missing_summary_and_go_step4():
    assert "const segMissingHtml = (s, btnHtml) =>" in ADAPTER
    assert "' 张设定图，先到④补齐</span>'" in ADAPTER
    # 完整缺图文件名只进 title
    assert "esc('缺设定图：' + s.missing.join('、'))" in ADAPTER
    assert "segMissingHtml(s, '<button class=\"btn btn-ghost btn-sm pdGoStep4Card\">去④补齐</button>')" in ADAPTER
    assert "segMissingHtml(sg, '<button class=\"btn btn-ghost btn-sm\" data-node-go-assets=\"1\">去④补齐</button>')" in ADAPTER
    assert "onGoStep: n => jump('product', n)" in ADAPTER
    assert "NODE.view = 'assets'; renderNodeWorkbench();" in ADAPTER


def test_prompt_collapsed_but_editable_in_node():
    # 节点提示词折叠进 details，textarea + 保存接线保留
    assert "提示词（可编辑）</summary>" in ADAPTER
    assert 'data-node-seg-prompt="' in ADAPTER
    assert "data-node-seg-prompt-save" in ADAPTER
    # 工作室提示词折叠且展开区限高滚动，不撑爆整页
    assert "max-height:180px;overflow:auto" in ADAPTER


def test_actions_preserved():
    for token in ("pdGenSeg", "pdSelVer", "pdGenAll", "pdSplice", "pdSegInstruction",
                  "data-node-seg-gen", "data-node-seg-sel", "nodeSegGenAll", "nodeSegSplice",
                  "生成缺失", "拼接成片", "生成本段", "重新生成本段", "下载"):
        assert token in ADAPTER, token
    # 节点缺图点生成有明确指引（不再只是 disabled 无反馈）
    assert "data-node-seg-missing" in ADAPTER
    assert "还缺设定图：" in ADAPTER


def test_old_full_width_tall_card_gone():
    # 旧写法：工作室每段一个 panel-box 整行、节点每段整行大卡 + 常开大 textarea
    assert '<div class="panel-box" style="margin-top:10px"><h3>段${s.index}' not in ADAPTER
    assert "border-radius:12px;padding:12px;margin-bottom:10px" not in ADAPTER.split("sd.segments.map(sg => {")[1].split("}).join('')")[0]


def test_seg_actions_two_rows_compact():
    # 四按钮压两行：主行生成+下载，次行版本 chip+恢复/解除
    assert ".seg-card .seg-actions{display:flex;flex-direction:column" in ADAPTER
    assert "seg-act-row seg-act-main" in ADAPTER
    assert "seg-act-row seg-act-sub" in ADAPTER
    assert ADAPTER.count("seg-act-main") >= 3  # CSS + 工作室 + 节点
    # 已选定是状态 chip 不是大号可点按钮；其他版本小 chip 点选
    assert "✓ 已选定 v" in ADAPTER
    assert "seg-ver-chip is-selected" in ADAPTER
    assert "'选 v' + v.version" in ADAPTER
    assert "v${v.version}${v.version === s.selected ? ' ✓选定' : ''}" not in ADAPTER


def test_recover_button_only_when_needed():
    # 与后端 recover-provider 对齐：成功下载选定后不显示恢复按钮
    assert "['error', 'cancelled'].includes(s.job.status) || segJobUnknown(s)" in ADAPTER
    assert "s.job.recoverable_task_id" in ADAPTER
    # 无选定版/状态不明醒目，已有选定版弱化小按钮，文案缩短
    assert "const segRecoverUrgent" in ADAPTER
    assert "↩ 恢复下载（不扣费）" in ADAPTER
    assert "seg-recover-btn is-urgent" in ADAPTER
    assert '">按平台任务号恢复下载</button>' not in ADAPTER


def test_select_version_incremental_no_reload():
    # 点选定只更新本卡+计数，不整页 reload/openNodeWorkbench
    assert "const segSelectVersion = async (scope, s, version)" in ADAPTER
    assert "const segSyncCard = (scope, s)" in ADAPTER
    assert "const segRefreshCounts = scope" in ADAPTER
    assert "已是选定版 v" in ADAPTER
    # 旧整页刷新绑定已删除（工作室 reload / 节点 openNodeWorkbench）
    assert "box.querySelectorAll('.pdSelVer')" not in ADAPTER
    assert "body.querySelectorAll('[data-node-seg-sel]')" not in ADAPTER
    assert "box.querySelectorAll('.pdRecoverSeg')" not in ADAPTER
    assert "body.querySelectorAll('[data-node-seg-recover]')" not in ADAPTER
    # 委托接管选版/恢复/解除，生成提交后增量轮询
    assert "scope.dataset.segActBound" in ADAPTER
    assert "segMarkRunning(box, seg)" in ADAPTER
    assert "segMarkRunning(segBox, seg)" in ADAPTER
    assert "选版失败：" in ADAPTER

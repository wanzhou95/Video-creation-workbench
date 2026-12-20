"""全站原生浏览器弹窗已换应用内自定义弹窗（2026-12-16 用户截图反馈）。

原生 confirm/alert/prompt 是浏览器 chrome 样式（「127.0.0.1:8000 显示」），
与深色 UI 不搭。统一走 appConfirm/appPrompt/appAlert：
深色主题、标题+正文、按钮大而明显、Esc/遮罩取消、删除红色危险按钮。
计费/删除/覆盖确认闸门语义不变，取消不执行后续动作。
"""
import re
from pathlib import Path
from app.tests._adapter_src import adapter_source

ROOT = Path(__file__).resolve().parent.parent.parent
WEB = ROOT / "app" / "web"
ADAPTER = adapter_source()
CANVAS = (WEB / "canvas3.js").read_text(encoding="utf-8")
INDEX = (WEB / "index.html").read_text(encoding="utf-8")

# 裸调用（排除 obj.confirm / n.prompt 这类属性访问与同名字段）
NATIVE = re.compile(r"(?<![\w.])(confirm|alert|prompt)\s*\(")


def test_no_native_dialog_calls_anywhere():
    for name, src in [("adapter.js", ADAPTER), ("canvas3.js", CANVAS),
                      ("index.html", INDEX)]:
        hits = NATIVE.findall(src)
        assert not hits, f"{name} 仍有原生弹窗调用: {hits}"
        assert "window.confirm" not in src and "window.alert" not in src
        assert "window.prompt" not in src


def test_dialog_components_exist_and_exported():
    for kw in ["function appConfirm", "window.appConfirm = appConfirm",
               "function appForm", "window.appForm = appForm",
               "async function appPrompt", "window.appPrompt = appPrompt",
               "function appAlert", "window.appAlert = appAlert",
               # Esc / 遮罩取消、危险红色、大按钮
               "e.key === 'Escape'", "e.target === el",
               "cf-danger", "min-height:44px"]:
        assert kw in ADAPTER, kw


def test_key_confirm_flows_use_app_confirm():
    # 用户截图那处：补生成人物表确认框保留模型/费用/覆盖人物/写回信息
    assert "title: '补生成人物表'" in ADAPTER
    assert "label: '覆盖人物'" in ADAPTER and "label: '写回'" in ADAPTER
    # 上传自动对应、仅覆盖已有图确认；造型为空保存确认
    assert "title: '覆盖已有设定图'" in ADAPTER
    assert "await confirmUploadName(" in ADAPTER
    assert "title: '造型为空'" in ADAPTER
    # 计费确认闸门仍在（await 后才继续，取消 return）；④设定图确认框
    # 标题改为生成设定图/生成全部缺图，按钮文案仍是确认计费生成
    assert ADAPTER.count("title: '确认计费生成'") + \
        ADAPTER.count("'确认计费生成'") >= 9
    assert "title: '生成全部缺图'" in ADAPTER
    assert "okText: '确认计费'" in ADAPTER


def test_canvas_prompts_become_select_dialogs():
    for kw in ["title: '连线角色'", "title: '添加节点'", "title: '新建分组'",
               "title: '挂到项目'", "title: '选剧集'", "title: '图片用途类别'",
               "title: '资产名称'", "title: '设为选定版？'",
               "window.appAlert(", "danger: true"]:
        assert kw in CANVAS, kw


def test_confirm_dialog_structured_rows():
    # 生成确认框结构化排版（2026-12-17 用户截图①生成原剧本太杂乱）：
    # 标签-值两列、费用强调、警告色块、长值截断悬停、移动端不溢出
    for kw in ["function _cfRowsHtml", "function _cfMessageHtml",
               "cf-rows", "cf-row", "cf-cost", "cf-warn", "cf-trunc",
               "grid-template-columns:88px", "@media (max-width:560px)",
               "title=\"' + esc(v)"]:
        assert kw in ADAPTER, kw
    # 主要生成确认框显式传 rows（⑤批量/单段/创作/人物表/段重生）
    assert ADAPTER.count("rows: [") + ADAPTER.count("rows: CV.kind") >= 6
    assert "label: '预计费用'" in ADAPTER
    assert "label: '预览总价'" in ADAPTER
    # ①②③阶段确认框靠「标签：值」自动结构化，信息不删
    for kw in ["生成内容：", "输入来源：", "目标时长：", "费用：按文本 token 计费"]:
        assert kw in ADAPTER, kw


def test_pd_auto_button_at_steps_row_end():
    # 一键自动化挪到流程步骤行末尾（2026-12-17 用户要求），窄屏换行
    assert "root.querySelector('.studio-head .steps')" in ADAPTER
    assert "stepsRow.style.flexWrap = 'wrap'" in ADAPTER
    assert "margin-left:auto;flex:0 0 auto" in ADAPTER
    assert "act.appendChild(b)" in ADAPTER


def test_pd_auto_button_at_steps_row_end():
    # 一键自动化挪到流程步骤行末尾（2026-12-17 用户要求），窄屏换行
    assert "root.querySelector('.studio-head .steps')" in ADAPTER
    assert "stepsRow.style.flexWrap = 'wrap'" in ADAPTER
    assert "margin-left:auto;flex:0 0 auto" in ADAPTER
    assert "act.appendChild(b)" in ADAPTER

"""①②③文本模型选择 + 生成按钮下移（2026-12-17 用户要求）。

顶部原生成按钮位置改文本模型下拉（方舟 DeepSeek/智谱/Muse ¥0，硅基流动不显示），
选择落盘 product_drama.text_provider，生成按所选通道排链首；
生成按钮挪到各步输入/上传区同行。
"""
from pathlib import Path
from app.tests._adapter_src import adapter_source

ROOT = Path(__file__).resolve().parent.parent.parent
ADAPTER = adapter_source()
INDEX = (ROOT / "app" / "web" / "index.html").read_text(encoding="utf-8")
CONFIG = (ROOT / "app" / "app" / "config.py").read_text(encoding="utf-8")
MAIN = (ROOT / "app" / "app" / "main.py").read_text(encoding="utf-8") + \
    (ROOT / "app" / "app" / "routes_pd.py").read_text(encoding="utf-8") + \
    (ROOT / "app" / "app" / "routes_projects.py").read_text(encoding="utf-8")  # 6b1 设置模型/6c _run_job
WEB_COMMON = (ROOT / "app" / "app" / "web_common.py").read_text(encoding="utf-8")  # 6a: _meta 搬 web_common


def test_text_channel_prefer_and_options():
    assert "def text_channel_options" in CONFIG
    assert "prefer" in CONFIG and "c.get(\"provider\") == prefer" in CONFIG
    assert "DeepSeek-V4.1-Flash（火山方舟）" in CONFIG


def test_text_provider_persisted_and_used():
    assert "text_provider: str | None" in MAIN
    assert '"text_models": settings.text_channel_options()' in WEB_COMMON
    assert "prefer=_prefer" in MAIN  # _run_job 按所选通道建 client
    assert "未知文本模型通道" in MAIN


def test_gen_button_moved_and_text_select_on_top():
    assert "ensurePdTextModelSelect" in ADAPTER
    assert "id=\"pdTextModel\"" in ADAPTER or "'pdTextModel'" in ADAPTER
    assert "文本模型" in ADAPTER
    # ①上传原剧本行 / ②保存行 / ③上传提示词行
    assert "#pdUploadSourceDoc" in ADAPTER and "#pdSave2" in ADAPTER
    assert "点上传参考视频同行的生成原剧本" not in ADAPTER
    assert "点上方上传参考视频同行的生成原剧本" not in INDEX
    assert "#pdUploadPrompts" in ADAPTER
    assert "点右上角生成原剧本" not in ADAPTER
    assert "点右上角生成原剧本" not in INDEX


def test_gen_button_not_duplicated_after_move():
    # ①②③按钮下移后不在 head 内：必须全 root 找已有按钮并去重，
    # 否则每次 enhance 都新建一个累积刷屏（2026-12-17 ②满屏按钮事故）
    assert "root.querySelectorAll('#genBtn')" in ADAPTER
    assert "head.querySelector('#genBtn')" not in ADAPTER
    assert "root.querySelectorAll('#pdTextModel')" in ADAPTER


def test_transcribe_optional_import():
    # 转写模块未落盘时后端照常启动，功能明示未安装（2026-12-17 启动 ImportError）
    assert "from . import transcribe as transcribe_mod" in MAIN
    assert "_TranscribeStub" in MAIN


def test_siliconflow_hidden_from_text_dropdown():
    # 2026-12-17 用户要求：下拉不显示硅基流动，旧选择回落火山方舟并明示；
    # 后端兜底通道保留（text_channels 仍含 legacy 链）
    assert 'pid == "siliconflow"' in CONFIG
    assert '("siliconflow",' not in CONFIG
    assert 'prefer == "siliconflow"' in CONFIG
    assert "原选硅基流动已下线，已回落火山方舟" in WEB_COMMON
    assert "text_provider_notice" in ADAPTER

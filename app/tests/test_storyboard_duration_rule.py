"""分镜生成规则必须写明每镜 4–15 秒下限。

根因（2026-12-14 shortplay EP001）：巡检生成 10 镜/30 秒、含 2–3 秒短镜，
checker 确认时报 7 条时长 ERROR 拦截。格式块只写了「整数秒」没写下限。
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.skills import STORYBOARD_FORMAT_BLOCK


def test_format_block_states_duration_floor():
    assert "4–15 的整数秒" in STORYBOARD_FORMAT_BLOCK
    assert "禁止 2–3 秒短镜" in STORYBOARD_FORMAT_BLOCK
    assert "合并相邻节拍" in STORYBOARD_FORMAT_BLOCK

"""③超上下文事故回归（2026-12-18 羊年垃圾袋）：商品图 PNG 被
read_file 当文本灌进历史 + 每批重读剧本旧结果不清理 → 超 1M token。
不调模型：mock client 捕获每轮 messages 预估。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.engine import (  # noqa: E402
    _Toolkit, estimate_tokens, prune_history, run_stage)
from app.llm import Reply, ToolCall, _context_limit_error  # noqa: E402
from app.project import Project  # noqa: E402
from app.skills import STAGES  # noqa: E402


def _proj(tmp_path: Path) -> Project:
    p = Project.init(tmp_path / "proj", title="上下文防护", aspect="9:16",
                     target_seconds=600)
    p.scaffold_episode("EP001", title="上下文防护")
    return p


def test_read_file_refuses_binary_image(tmp_path: Path):
    p = _proj(tmp_path)
    img = p.input_dir() / "商品图" / "白底图.png"
    img.parent.mkdir(parents=True, exist_ok=True)
    img.write_bytes(b"\x89PNG" + b"\x00\xff" * 800_000)   # 约 1.6MB
    kit = _Toolkit(p, "EP001", STAGES["segment-prompts"])
    out = kit.read_file("输入/商品图/白底图.png")
    assert out.startswith("[二进制文件]") and len(out) < 500
    assert "勿用 read_file" in kit.input_listing()


def test_read_file_caps_long_text(tmp_path: Path):
    p = _proj(tmp_path)
    f = p.ep_dir("EP001") / "剧本.md"
    f.write_text("剧" * 200_000, encoding="utf-8")
    kit = _Toolkit(p, "EP001", STAGES["segment-prompts"])
    out = kit.read_file("剧集/EP001/剧本.md")
    assert "已截断" in out and len(out) < 121_000


def test_prune_history_keeps_under_soft_limit():
    msgs = [{"role": "system", "content": "系" * 1000},
            {"role": "user", "content": "任" * 1000}]
    for i in range(30):
        msgs.append({"role": "tool", "tool_call_id": str(i),
                     "content": "剧" * 10_000})
    assert estimate_tokens(msgs) > 180_000
    pruned = prune_history(msgs)
    assert pruned > 0 and estimate_tokens(msgs) <= 180_000
    assert msgs[0]["content"].startswith("系")   # system 不动


def test_context_limit_error_detection():
    class E(Exception):
        status_code = 400
    assert _context_limit_error(E(
        "Input exceeds the context limit (1048568 tokens)"))
    assert not _context_limit_error(E("invalid api key"))


class _RereadMock:
    """模拟事故模型：每轮重读剧本+试图读商品图，写一批段，再停。"""

    def __init__(self):
        self.step = 0
        self.peak_est = 0

    def chat(self, messages, tools):
        self.peak_est = max(self.peak_est, estimate_tokens(messages))
        self.step += 1
        n = self.step
        if n <= 12:
            return Reply(tool_calls=[
                ToolCall(id=f"r{n}", name="read_file",
                         arguments={"path": "剧集/EP001/剧本.md"}),
                ToolCall(id=f"i{n}", name="read_file",
                         arguments={"path": "输入/商品图/白底图.png"}),
            ])
        if n == 13:
            seg = ("通用负向词：字幕\n\n## 段1｜开场（0:00-0:12，12秒）\n"
                   "上传素材：\n图1=主角.jpg\n```text\n整体描述：开场。\n"
                   "引用：图1 主角。\n分镜1（0-2秒）：抬头。\n"
                   "分镜2（2-4秒）：走近。\n分镜3（4-6秒）：停步。\n"
                   "分镜4（6-8秒）：开口。\n分镜5（8-10秒）：反应。\n"
                   "分镜6（10-12秒）：收尾。\n音效：环境声。\n"
                   "风格：写实。\n负向：字幕、水印。\n```\n")
            return Reply(tool_calls=[ToolCall(
                id="w1", name="write_file",
                arguments={"path": "视频提示词.md", "content": seg,
                           "mode": "overwrite"})])
        return Reply(text="完成")


def test_reread_and_image_read_do_not_blow_context(tmp_path: Path):
    p = _proj(tmp_path)
    (p.ep_dir("EP001") / "剧本.md").write_text(
        "# 剧本\n" + "场1 主角说台词推进剧情。\n" * 1500, encoding="utf-8")
    img = p.input_dir() / "商品图" / "白底图.png"
    img.parent.mkdir(parents=True, exist_ok=True)
    img.write_bytes(b"\x89PNG" + b"\x00\xff" * 800_000)
    mock = _RereadMock()
    # 完整性会打回续写（只写了 1 段/600s），轮数用尽也不许超上下文
    run_stage(p, "EP001", "segment-prompts", "mock 简报",
              client=mock, max_turns=16)
    assert mock.peak_est < 180_000, mock.peak_est

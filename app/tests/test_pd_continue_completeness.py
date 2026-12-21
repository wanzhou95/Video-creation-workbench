"""①→②/②→③ 30轮截断事故回归（2026-12-19 山珍海味，脱敏夹具）。

根因链：①②轮次写死30、③手动时长留空时不放大；模型重复读同一
文件/模仿 content_omitted 空调用耗轮；②完整性扫全文时间码，
梗概规划到14:20掩盖正文只到场5段落6（310s），误判完成；
顶部时长回落22s。mock 验证，不调模型不扣费。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import pd_auto, pd_common, pd_duration, pd_script, pd_segments  # noqa: E402
from app.engine import _Toolkit, _history_args, _scaled_turns, run_stage  # noqa: E402
from app.llm import Reply, ToolCall  # noqa: E402
from app.project import Project  # noqa: E402
from app.skills import STAGES  # noqa: E402
from app.tests._adapter_src import adapter_source

TABLE = ("## 人物表\n\n| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n"
         "|---|---|---|---|---|\n| 小满 | 30 | 店主 | 米白大衣，低马尾 | 坚定；主角 |\n\n")


def _scene(n: int, start: int, end: int, paras: int = 2) -> str:
    def tc(s):
        return f"{s // 60}:{s % 60:02d}"
    body = "".join(
        f"【段落{i}｜{(end - start) // paras}s｜中景】动作推进。\n"
        f"**小满**：（抬头）第{n}场第{i}句台词。\n"
        for i in range(1, paras + 1))
    return (f"### 第{n}场｜场景{n}｜{tc(start)}–{tc(end)}\n"
            f"**场景**｜外景·地点{n}·白天\n**人物**｜小满\n{body}\n")


def _truncated() -> str:
    # 梗概规划到 14:20，正文只到场5（末时间码356s、段落合计310s）
    head = ("# 《测试剧》· 植入版剧本\n**目标时长**：640 秒\n\n" + TABLE +
            "## 梗概\n场6 5:56–7:16，场7 7:16–8:08，场8 8:08–9:24，"
            "场9 9:24–11:30，场10 11:30–12:58，场11 12:58–14:20。\n\n")
    scenes = "".join(_scene(n, (n - 1) * 62, n * 62) for n in range(1, 6))
    return head + scenes


def _proj(tmp_path: Path, cfg_extra=None) -> Project:
    p = Project.init(tmp_path / "proj", title="续写完整性", aspect="9:16")
    p.scaffold_episode("EP001", title="续写完整性")
    cfg = {"flow": "drama10", "target_seconds_manual": False,
           "instruction": "剧情帮我控制在11分钟左右，对话不能太快",
           "product": {"name": "测试产品", "price": "9.9",
                       "selling_points": "卖点"}}
    cfg.update(cfg_extra or {})
    p.set_product_drama(cfg)
    return p


def test_overview_timecodes_do_not_mask_truncated_body():
    text = _truncated()
    stats = pd_script.script_body_stats(text)
    assert stats["scenes"] == [1, 2, 3, 4, 5]
    assert stats["body_end_seconds"] == 310
    assert stats["paragraph_count"] == 10
    errs = pd_script.script_structure_errors(text, 660)
    assert any("覆盖不足" in e and "场6" in e for e in errs), errs


def test_instruction_minutes_is_effective_target():
    cfg = {"target_seconds_manual": False,
           "instruction": "剧情帮我控制在11分钟左右"}
    dur = pd_duration.effective_target_seconds(cfg, "# 原剧本\n## 16分15秒 AI 短剧 · 完整剧本\n")
    assert dur["seconds"] == 660 and dur["source"] == "instruction"
    cfg["target_seconds"] = 600
    cfg["target_seconds_manual"] = True
    assert pd_duration.effective_target_seconds(cfg)["seconds"] == 600


def test_turns_scaled_for_all_stages_without_manual_seconds(tmp_path):
    p = _proj(tmp_path)
    orig = "".join(_scene(n, (n - 1) * 60, n * 60) for n in range(1, 12))
    (p.ep_dir("EP001") / "原剧本.md").write_text(orig, encoding="utf-8")
    (p.ep_dir("EP001") / "剧本.md").write_text(_truncated(), encoding="utf-8")
    for stage in ("script-source", "product-implant", "segment-prompts"):
        assert _scaled_turns(p, "EP001", stage, 30) > 30, stage


def test_continue_implant_append_only_from_next_scene(tmp_path):
    p = _proj(tmp_path)
    kit = _Toolkit(p, "EP001", STAGES["product-implant"],
                   continue_mode=True)
    kit.target.parent.mkdir(parents=True, exist_ok=True)
    kit.target.write_text(_truncated(), encoding="utf-8")
    out = kit.write_file("剧本.md", _scene(1, 0, 62), mode="overwrite")
    assert out.startswith("[拒绝]") and "续写" in out
    out = kit.write_file("剧本.md", _scene(5, 248, 310), mode="append")
    assert out.startswith("[拒绝]") and "场5" in out  # 第N场重复也拦
    out = kit.write_file("剧本.md", _scene(6, 310, 372), mode="append")
    assert out.startswith("[已写入 append]")
    assert "第5场" in kit.target.read_text(encoding="utf-8")  # 已有保留


class _ReadLoop:
    def __init__(self):
        self.calls = 0

    def chat(self, messages, tools):
        self.calls += 1
        return Reply(tool_calls=[ToolCall(
            id=f"r{self.calls}", name="read_file",
            arguments={"path": "剧集/EP001/原剧本.md"})])


def test_read_loop_early_stop_not_burn_30_turns(tmp_path):
    p = _proj(tmp_path)
    (p.ep_dir("EP001") / "原剧本.md").write_text("# 原剧本\n正文\n",
                                               encoding="utf-8")
    mock = _ReadLoop()
    res = run_stage(p, "EP001", "product-implant", "mock", client=mock)
    # 直调批生成无 read_file 探路：空正文只重跑该批3次即停明示，
    # 不烧满放大轮次
    assert not res.ok and mock.calls <= 3, mock.calls
    assert any("直调批生成" in x for x in res.log), res.log
    assert "续写补齐" in res.incomplete_reason


class _WriteThenStop:
    """每轮 append 一场，写满6场后停（触发到顶自动续跑）。"""
    def __init__(self):
        self.n = 0

    def chat(self, messages, tools):
        self.n += 1
        if self.n <= 6:
            return Reply(tool_calls=[ToolCall(
                id=f"w{self.n}", name="write_file",
                arguments={"path": "剧本.md",
                           "content": _scene(self.n, (self.n - 1) * 62,
                                             self.n * 62),
                           "mode": "overwrite" if self.n == 1 else "append"})])
        return Reply(text="完成")


def test_turn_cap_auto_extends_when_still_progressing(tmp_path):
    p = _proj(tmp_path)
    (p.ep_dir("EP001") / "原剧本.md").write_text("# 原剧本\n正文\n",
                                               encoding="utf-8")
    mock = _WriteThenStop()
    res = run_stage(p, "EP001", "product-implant", "mock",
                    client=mock, max_turns=3)
    assert any("自动续跑" in x for x in res.log), res.log
    text = (p.ep_dir("EP001") / "剧本.md").read_text(encoding="utf-8")
    assert pd_script.script_scene_numbers(text) == [1, 2, 3, 4, 5, 6]
    assert not res.ok  # 6场372s/660s 仍缺失，不得标完成
    assert "未完成" in res.incomplete_reason


class _Fuse:
    def __init__(self):
        self.n = 0

    def chat(self, messages, tools):
        self.n += 1
        return Reply(
            tool_calls=[ToolCall(
                id=f"w{self.n}", name="write_file",
                arguments={"path": "剧本.md", "content": _scene(1, 0, 62),
                           "mode": "overwrite"})],
            usage={"prompt": 6_000_000, "completion": 1000})


def test_cost_fuse_pauses_with_resume_hint(tmp_path):
    p = _proj(tmp_path)
    (p.ep_dir("EP001") / "原剧本.md").write_text("# 原剧本\n正文\n",
                                               encoding="utf-8")
    res = run_stage(p, "EP001", "product-implant", "mock", client=_Fuse())
    assert not res.ok
    assert "费用熔断暂停" in res.incomplete_reason
    assert "续写补齐" in res.incomplete_reason


def test_history_args_no_omitted_marker_to_imitate():
    tc = ToolCall(id="w1", name="write_file",
                  arguments={"path": "剧本.md", "mode": "append",
                             "content": "正文" * 500})
    args = _history_args(tc)
    # 带 content 占位字段防照抄空调用（旧形状只剩 path/mode
    # 正是山珍海味②③连发缺 content 空调用的根因）
    assert args["path"] == "剧本.md" and args["mode"] == "append"
    assert "系统占位" in args["content"]


def test_auto_step_done_rejects_truncated_script(tmp_path):
    p = _proj(tmp_path)
    (p.ep_dir("EP001") / "剧本.md").write_text(_truncated(),
                                              encoding="utf-8")
    assert pd_auto.step_done(p, "EP001", 2) is False
    full = TABLE + "".join(
        _scene(n, (n - 1) * 60, n * 60) for n in range(1, 12))
    (p.ep_dir("EP001") / "剧本.md").write_text(full, encoding="utf-8")
    assert pd_auto.step_done(p, "EP001", 2) is True


def test_frontend_continue_entry_and_header_seconds():
    root = Path(__file__).resolve().parent.parent
    adapter = adapter_source()
    assert "pdContinueStage" in adapter
    assert "续写补齐缺失场次（不重写已有）" in adapter
    assert "manual_seconds" in adapter
    main = (root / "app" / "main.py").read_text(encoding="utf-8") + (root / "app" / "web_common.py").read_text(encoding="utf-8")  # 6a: _meta 搬 web_common
    assert "effective_target_seconds" in main
    assert '"manual_seconds"' in main


def test_auto_step3_doc_fixture_complete(tmp_path):
    from tests.test_pd_autoflow import SCRIPT
    from tests.test_product_drama_segments import DOC
    p = _proj(tmp_path, {"target_seconds": 60,
                         "target_seconds_manual": True,
                         "instruction": ""})
    (p.ep_dir("EP001") / "剧本.md").write_text(SCRIPT, encoding="utf-8")
    (p.ep_dir("EP001") / "视频提示词.md").write_text(DOC, encoding="utf-8")
    comp = pd_segments.segment_completeness(
        pd_common.load_segments(p.root, "EP001"), 60, "seedance-2.5",
        characters=pd_script.load_character_table(p.root, "EP001")["characters"],
        script_text=SCRIPT)
    assert comp["complete"], comp["dialogue_coverage"]
    assert pd_auto.step_done(p, "EP001", 3) is True


def test_autoflow_script_fixture_done(tmp_path):
    from tests.test_pd_autoflow import SCRIPT, _proj as auto_proj
    p = auto_proj(tmp_path)
    (p.ep_dir("EP001") / "原剧本.md").write_text(SCRIPT, encoding="utf-8")
    (p.ep_dir("EP001") / "剧本.md").write_text(SCRIPT, encoding="utf-8")
    cfg = p.product_drama() or {}
    dur = pd_duration.effective_target_seconds(cfg, SCRIPT)
    errs = pd_script.script_structure_errors(SCRIPT, dur["seconds"])
    assert errs == [], f"dur={dur} target={cfg.get('target_seconds')} manual={cfg.get('target_seconds_manual')}"
    assert pd_auto.step_done(p, "EP001", 1) is True

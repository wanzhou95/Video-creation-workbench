"""规划式生成回归（2026-12-19 山珍海味②③半成品，脱敏夹具）。

根因：②③让模型自己决定场次预算/段数/段号/台词分配，完整性
只在模型停下后校验；模型尾段连发缺 content 空调用（历史形状
只剩 path/mode 被照抄）触发无进展早停，21段覆盖56/129句就停，
缺台词/拖延镜/段头跨度/缺负向/群像漏挂全留给横幅事后报。
修复：系统确定性规划（②逐场预算+字数上限+广告铺垫指定，
③逐段台词分配任务卡），批落盘前规划校验，批后进度+下一
任务卡，无进展自动续跑重下发任务；确定性修复只兜底残余。
mock/纯函数验证，不调模型不扣费。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import pd_script, pd_segments  # noqa: E402
from app.engine import _Toolkit, _history_args, run_stage  # noqa: E402
from app.llm import Reply, ToolCall  # noqa: E402
from app.project import Project  # noqa: E402
from app.skills import STAGES  # noqa: E402

TABLE = ("## 人物表\n\n| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n"
         "|---|---|---|---|---|\n"
         "| 小满 | 30 | 店主 | 米白大衣，低马尾 | 坚定；主角 |\n"
         "| 村婶们 | 45 | 作坊婶子 | 花布外套 | 直爽；证言 |\n\n")
CFG = {"flow": "drama10", "target_seconds": 660,
       "target_seconds_manual": True,
       "product": {"name": "测试调味料", "price": "9.9/6包",
                   "selling_points": "一勺提鲜"}}


def _tc(s):
    return f"{s // 60}:{s % 60:02d}"


def _scene(n, start, dur, lines=2, ad=False, setup=False):
    mark = "【广告植入】" if ad else ("【铺垫】" if setup else "")
    body = "".join(
        f"【段落{i}｜{dur // lines}s】{mark if i == 1 else ''}动作。\n"
        f"**小满**：（平静）第{n}场第{i}句台词说清楚。\n"
        for i in range(1, lines + 1))
    return (f"### 第{n}场｜场景{n}｜{_tc(start)}–{_tc(start + dur)}\n"
            f"**场景**｜外景·地点{n}·白天\n**人物**｜小满\n{body}\n")


def _script11():
    out, cur = ["# 《测试剧》\n\n" + TABLE
                + "## 植入说明\n- **广告植入场**：第9场说明行不是台词。\n\n"], 0
    for i, dur in enumerate([47, 54, 27, 47, 64, 68, 37, 88, 98, 64, 66], 1):
        out.append(_scene(i, cur, dur, ad=(i == 9), setup=(i in (5, 7))))
        cur += dur
    return "".join(out)


def _orig11():
    out, cur = ["# 《测试剧》\n\n" + TABLE], 0
    for i, dur in enumerate([70, 80, 40, 70, 95, 100, 55, 130, 145, 95, 95], 1):
        out.append(_scene(i, cur, dur, lines=4))
        cur += dur
    return "".join(out)


def _proj(tmp_path: Path) -> Project:
    p = Project.init(tmp_path / "proj", title="规划生成", aspect="9:16")
    p.scaffold_episode("EP001", title="规划生成")
    p.set_product_drama(CFG)
    return p


# ------------------------------------------------------------ ③规划

def test_segment_plan_allocates_all_dialogue_no_overlap():
    script = _script11()
    plan = pd_segments.plan_segment_dialogues(script, 660)
    src = [x["normalized"] for x in pd_segments.extract_script_dialogues(script)]
    alloc = [ln["normalized"] for s in plan["segments"]
             for ln in s["lines"]]
    # 说明区「广告植入场」不是台词，不进覆盖分母
    assert all("说明行不是台词" not in x for x in src)
    assert alloc == src  # 全覆盖、无重叠、顺序不乱
    assert plan["dialogue_lines"] == len(src)
    for s in plan["segments"]:
        assert 5 <= s["budget_seconds"] <= 28
        assert s["speech_seconds"] <= s["budget_seconds"] + 2
    brief = pd_segments.segment_plan_brief(plan)
    assert "系统分段规划" in brief and "段1" in brief
    assert "台词镜" in brief and "动作/反应" in brief


def test_segment_batch_plan_rejects_missing_and_empty():
    script = _script11()
    plan = pd_segments.plan_segment_dialogues(script, 660)
    card = plan["segments"][0]
    good_lines = "".join(
        f"分镜{j + 1}（{j * 3}-{j * 3 + 3}s）：小满说：\"{ln['text']}\"\n"
        for j, ln in enumerate(card["lines"]))
    good = (f"## 段{card['index']}｜场{card['scene']}｜标题｜0:00–0:00"
            f"｜{len(card['lines']) * 3}s｜{len(card['lines'])}分镜\n"
            "**上传素材**：图片 1 = `s1_场景.jpg`（场景首帧）\n"
            f"```\n整体描述。\n{good_lines}负向：不要字幕。\n```\n")
    assert pd_segments.validate_segment_batch_plan(good, plan) == []
    missing = good.replace(card["lines"][0]["text"], "改掉的台词")
    errs = pd_segments.validate_segment_batch_plan(missing, plan)
    assert any("缺规划台词" in e for e in errs), errs
    empty = (f"## 段{card['index']}｜场{card['scene']}｜标题｜0:00–0:00"
             "｜9s｜2分镜\n**上传素材**：图片 1 = `s1_场景.jpg`\n"
             "```sh\n```\n")
    errs = pd_segments.validate_segment_batch_plan(empty, plan)
    assert any("正文为空" in e for e in errs), errs


def test_continue_plan_and_banner_same_count():
    script = _script11()
    plan = pd_segments.plan_segment_dialogues(script, 660)
    # 只写前2段规划台词，其余缺失
    first = plan["segments"][:2]
    doc = ""
    for s in first:
        shots = "".join(
            f"分镜{j + 1}（{j * 3}-{j * 3 + 3}s）：小满说：\"{ln['text']}\"\n"
            for j, ln in enumerate(s["lines"]))
        doc += (f"## 段{s['index']}｜场{s['scene']}｜标题｜0:00–0:06"
                "｜6s｜2分镜\n**上传素材**：图片 1 = `s1_场景.jpg`\n"
                f"```\n{shots}负向：不要字幕。\n```\n")
    comp = pd_segments.segment_completeness(
        pd_segments.parse_segment_prompts(doc), 660, "seedance-2.5",
        script_text=script)
    cont = pd_segments.plan_segment_dialogues(
        script, 660, start_index=3,
        only_lines=comp["dialogue_coverage"]["missing"])
    assert comp["missing_segments"] == [
        s["index"] for s in cont["segments"]]


# ------------------------------------------------------------ ②规划

def test_implant_scene_plan_caps_ad_setup_product():
    plan = pd_script.implant_scene_plan(CFG, _orig11(), 660)
    assert plan["ad_scene"] == 9
    assert plan["setup_scenes"] == [5, 7]
    assert sum(s["budget_seconds"] for s in plan["scenes"]) == 660
    assert all(s["dialogue_char_cap"] > 0 for s in plan["scenes"])
    brief = pd_script.implant_plan_brief(plan)
    assert "逐场规划" in brief and "台词上限" in brief
    assert "测试调味料" in brief and "9.9/6包" in brief
    assert "村婶们" in brief  # 人物名册系统汇总


def test_implant_batch_rejects_over_cap_and_missing_marks():
    plan = pd_script.implant_scene_plan(CFG, _orig11(), 660)
    over = _scene(9, 432, 98, lines=40)  # 广告场无标记+台词超上限
    errs = pd_script.validate_implant_batch_plan(over, plan)
    assert any("超规划上限" in e for e in errs), errs
    assert any("广告植入" in e for e in errs), errs
    setup_missing = _scene(5, 175, 64, lines=2)
    errs = pd_script.validate_implant_batch_plan(setup_missing, plan)
    assert any("铺垫" in e for e in errs), errs


def test_paragraph_seconds_system_normalized():
    # 段落合计710 vs 场跨度660：字数在上限内时系统标注到预算
    script = _script11().replace("【段落1｜23s】", "【段落1｜73s】", 1)
    plan = pd_script.implant_scene_plan(CFG, _orig11(), 660)
    new, info = pd_script.normalize_script_paragraph_seconds(script, plan)
    assert info["normalized_scenes"]
    rep = pd_script.script_duration_report(new, 660, _orig11())
    assert rep["paragraph_seconds"] == 660
    assert rep["span_seconds"] == 660


# ------------------------------------------------------------ 兜底修复

def test_repair_negative_dragged_header_group_mount():
    doc = (
        "## 段1｜场1｜院里｜0:00–0:00｜9s｜2分镜\n"
        "**上传素材**：图片 1 = `s1_院里.jpg`（场景首帧）、"
        "图片 2 = `01_村婶甲.jpg`（村婶甲）、"
        "图片 3 = `01_村婶乙.jpg`（村婶乙）\n"
        "```\n整体描述。村婶们齐刷刷看向小满。\n"
        "分镜1（0-6s）：近景，村婶甲说：\"八个字台词说清楚。\"\n"
        "分镜2（6-9s）：反应镜头，村婶们低头。\n"
        "音效：环境声。\n风格：写实。\n```\n")
    chars = {"村婶们": {}, "村婶甲": {}, "村婶乙": {}}
    # 群像被成员挂载覆盖，不误报漏挂
    report = pd_segments.segment_mount_report(
        pd_segments.parse_segment_prompts(doc), chars, "seedance-2.5")
    assert report["missing_count"] == 0, report["missing_items"]
    new, plan = pd_segments.repair_segment_format_text(
        doc, renumber=False, characters=chars)
    assert plan["negatives_filled"] == ["段1"]
    assert plan["speech_timing_fixed"]
    assert plan["header_synced"]
    parsed = pd_segments.parse_segment_prompts(new)
    seg = parsed["segments"][0]
    assert seg["negative_missing"] is False
    assert seg["duration_mismatch"] is None
    speech = pd_segments.speech_rate_report(parsed)
    assert speech["dragged"] == [] and speech["compressed"] == []


def test_history_args_carry_content_field():
    tc = ToolCall(id="w1", name="write_file",
                  arguments={"path": "剧本.md", "mode": "append",
                             "content": "正文" * 500})
    args = _history_args(tc)
    assert set(args) == {"path", "mode", "content"}
    assert "系统占位" in args["content"]
    # 模型抄回占位串会被剔除成空正文拒绝，不落盘
    cleaned, n = pd_segments.strip_placeholder_lines(args["content"])
    assert n == 1 and not cleaned.strip()


# ------------------------------------------------------------ 自动续跑

class _StallThenWrite:
    """先写1段，再连发6轮空调用，自动续跑后写完剩余段。"""

    def __init__(self, plan):
        self.plan = plan
        self.step = 0
        self.saw_recovery = False

    def _seg_text(self, card):
        shots = "".join(
            f"分镜{j + 1}（{j * 6}-{j * 6 + 6}s）：小满说：\"{ln['text']}\"\n"
            for j, ln in enumerate(card["lines"])) or \
            "分镜1（0-5s）：动作建立。\n"
        dur = max(6, len(card["lines"]) * 6)
        return (f"## 段{card['index']}｜场{card['scene']}｜标题"
                f"｜0:00–0:00｜{dur}s｜{max(1, len(card['lines']))}分镜\n"
                "**上传素材**：图片 1 = `s1_场景.jpg`（场景首帧）、图片 2 = `01_小满.jpg`（小满）\n"
                f"```\n整体描述，场景参考图片1，人物参考图片2。\n{shots}负向：不要字幕。\n```\n")

    def chat(self, messages, tools):
        self.step += 1
        if any("自动续跑" in str(m.get("content") or "")
               or "连续多轮没有写入" in str(m.get("content") or "")
               for m in messages if m.get("role") == "user"):
            self.saw_recovery = True
        segs = self.plan["segments"]
        if self.step == 1:
            return Reply(tool_calls=[ToolCall(
                id="w1", name="write_file",
                arguments={"path": "视频提示词.md",
                           "content": self._seg_text(segs[0]),
                           "mode": "overwrite"})])
        if self.step <= 7:
            return Reply(tool_calls=[ToolCall(
                id=f"bad{self.step}", name="write_file",
                arguments={"path": "视频提示词.md", "mode": "append"})])
        # 恢复后逐批写剩余段
        idx = self.step - 8
        batches = [segs[i:i + 6] for i in range(1, len(segs), 6)]
        if idx < len(batches):
            content = "".join(self._seg_text(c) for c in batches[idx])
            return Reply(tool_calls=[ToolCall(
                id=f"w{self.step}", name="write_file",
                arguments={"path": "视频提示词.md", "content": content,
                           "mode": "append"})])
        return Reply(text="完成")


def test_no_progress_auto_recovers_with_task_card(tmp_path: Path):
    p = _proj(tmp_path)
    script = _script11()
    (p.ep_dir("EP001") / "剧本.md").write_text(script, encoding="utf-8")
    plan = pd_segments.plan_segment_dialogues(script, 660)
    mock = _StallThenWrite(plan)
    res = run_stage(p, "EP001", "segment-prompts", "mock 简报",
                    client=mock)
    # 直调批生成后无工具循环：空调用/无正文只重跑该批3次，
    # 不再连发空 write_file 烧轮次，未完成明示续写补齐
    assert not res.ok
    assert mock.step <= (-(-plan["segment_count"] // 6)) * 3
    assert any("直调批生成" in x for x in res.log), res.log
    assert "续写补齐" in res.incomplete_reason


def test_toolkit_rejects_batch_missing_planned_dialogue(tmp_path: Path):
    p = _proj(tmp_path)
    script = _script11()
    (p.ep_dir("EP001") / "剧本.md").write_text(script, encoding="utf-8")
    plan = pd_segments.plan_segment_dialogues(script, 660)
    kit = _Toolkit(p, "EP001", STAGES["segment-prompts"],
                   require_overwrite_first=True, segment_plan=plan)
    card = plan["segments"][0]
    bad = (f"## 段{card['index']}｜场{card['scene']}｜标题｜0:00–0:00"
           "｜6s｜1分镜\n**上传素材**：图片 1 = `s1_场景.jpg`\n"
           "```\n分镜1（0-6s）：小满说：\"完全改掉的台词。\"\n"
           "负向：不要字幕。\n```\n")
    out = kit.write_file("视频提示词.md", bad, mode="overwrite")
    assert out.startswith("[拒绝]") and "规划" in out
    assert not kit.target.is_file() or \
        "完全改掉" not in kit.target.read_text(encoding="utf-8")


def test_plan_uploads_and_cumulative_timecodes_system_generated():
    plan = pd_segments.plan_segment_dialogues(_script11(), 660)
    cursor = 0.0
    for seg in plan["segments"]:
        # 累计起止系统生成、连续无占位
        assert seg["start_seconds"] == cursor
        assert seg["end_seconds"] == cursor + seg["budget_seconds"]
        cursor = seg["end_seconds"]
        # 上传清单系统定：图1场景首帧、说话人各一张、文件名不重复
        files = [u["file"] for u in seg["uploads"]]
        assert len(files) == len(set(files))
        assert seg["uploads"][0]["name"] == "场景首帧"
        assert [u["name"] for u in seg["uploads"][1:]] == seg["speakers"]
    brief = pd_segments.segment_plan_brief(plan)
    assert "上传清单（系统定，逐字抄）" in brief
    assert "起止0:00–" in brief
    assert "禁止写 11:xx" in brief
    assert "同一文件只挂一次" in brief


def test_batch_unparsed_heading_rejected():
    plan = pd_segments.plan_segment_dialogues(_script11(), 660)
    card = plan["segments"][0]
    bad = (f"## 段{card['index']}备注没有分隔符场{card['scene']}\n"
           "```\n分镜1（0-3s）：小满说：\"x\"\n```\n")
    errs = pd_segments.validate_segment_batch_plan(bad, plan)
    assert any("未被解析识别" in e for e in errs), errs

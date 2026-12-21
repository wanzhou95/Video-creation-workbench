"""②时长预算回归（2026-12-19 山珍海味，脱敏夹具）。

根因链：①原剧本975s、手动目标660s，②指令只有「目标时长660秒」
一行+修改意见原话，无原时长对照/每场预算/压缩改写要求；模型保留
888s正文、页眉自报660/合计660，植入说明自认同比例压缩交付；旧
校验只查覆盖不足<80%，不查超支/页眉/台词估算，888s标完成进③
膨胀920s。修复：生成前逐场预算+压缩指令，正文实测偏差>10%打回
只改超支场，页眉系统实测生成，关键剧情点替代逐句覆盖①。
mock/纯函数验证，不调模型不扣费。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import pd_auto, pd_duration, pd_script  # noqa: E402
from app.engine import _STAGE_TASKS, _Toolkit  # noqa: E402
from app.project import Project  # noqa: E402
from app.skills import STAGES  # noqa: E402
from app.tests._adapter_src import adapter_source

TABLE = ("## 人物表\n\n| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n"
         "|---|---|---|---|---|\n| 小满 | 30 | 店主 | 米白大衣，低马尾 | 坚定；主角 |\n\n")
TITLES = ["山道救人", "医院押金", "姐姐饭盒", "母子回村", "老屋一顿饭",
          "老板逼签", "先看货", "白水挂面", "一勺提鲜", "二十年前",
          "她傻不傻"]
ORIG_SPANS = [70, 80, 40, 70, 95, 100, 55, 130, 145, 95, 95]  # 合计975
CFG = {"flow": "drama10", "target_seconds": 660,
       "target_seconds_manual": True,
       "instruction": "剧情控制在11分钟左右，对话不能太快",
       "product": {"name": "测试调味料", "price": "9.9/6包",
                   "selling_points": "一勺提鲜"}}


def _tc(s):
    return f"{s // 60}:{s % 60:02d}"


def _scene(n, start, dur, title=None, ad=False, setup=False):
    mark = "【广告植入】" if ad else ("【铺垫】" if setup else "")
    return (f"### 第{n}场｜{title or TITLES[n - 1]}｜"
            f"{_tc(start)}–{_tc(start + dur)}\n"
            f"**场景**｜外景·地点{n}·白天\n**人物**｜小满\n"
            f"【段落1｜{dur}s｜中景】{mark}动作推进。\n"
            f"**小满**：（平静）第{n}场台词，慢慢说清楚。\n\n")


def _orig():
    out, cur = ["# 《测试剧》\n\n## 16分15秒 AI 短剧 · 完整剧本\n\n"], 0
    for i, dur in enumerate(ORIG_SPANS, 1):
        out.append(_scene(i, cur, dur))
        cur += dur
    return "".join(out)


def _script(durs, header_claim=660):
    out = [f"# 《测试剧》· 植入版剧本\n**目标时长**：{header_claim} 秒"
           f"｜全片时间码 0:00 连续至 11:00，全场合计 {header_claim}s\n\n",
           TABLE, "## 植入说明\n"
           + "；".join(f"原场{i}保留" for i in range(1, 12)) + "\n\n"]
    cur = 0
    for i, dur in enumerate(durs, 1):
        out.append(_scene(i, cur, dur, ad=(i == 9), setup=(i in (2, 5))))
        cur += dur
    return "".join(out)


# ②实测888s（页眉自报660）：山珍海味正文形态
OVER_DURS = [56, 108, 62, 76, 120, 100, 60, 70, 82, 70, 84]


def test_budget_allocation_sums_to_target_and_ad_window():
    budget = pd_duration.allocate_scene_budgets(_orig(), 660)
    assert budget["total_budget"] == 660
    assert sum(s["budget_seconds"] for s in budget["scenes"]) == 660
    assert budget["ad_scene"] == 9
    ad = budget["scenes"][8]
    assert budget["ad_window_seconds"] == [396.0, 462.0]
    assert 396 <= ad["budget_start"] <= 462  # 广告场落60%–70%


def test_brief_injects_original_target_budget_and_compression():
    brief = pd_script.product_brief(CFG, "product-implant", _script(OVER_DURS),
                             orig_text=_orig())
    assert "①原剧本时长约975秒" in brief
    assert "②目标时长660秒" in brief and "手动设定" in brief
    assert "压缩改写约32%" in brief
    assert "每场时长预算（合计660s=目标660s" in brief
    assert "场9" in brief and "60%–70%" in brief
    assert "禁止加速语速" in brief and "同比例压缩" in brief
    assert "关键剧情点清单" in brief
    assert "页眉" in brief and "replace_scene" in brief
    assert "时长预算" in _STAGE_TASKS["product-implant"]


def test_over_budget_header_claim_rejected_not_complete():
    text = _script(OVER_DURS)
    report = pd_script.script_duration_report(text, 660, _orig())
    assert report["estimated_seconds"] == 888
    assert report["span_seconds"] == 888
    assert report["paragraph_seconds"] == 888
    assert report["header_claimed_seconds"] == 660
    assert report["header_mismatch"] is True
    assert report["complete"] is False
    assert report["ad_start_ratio"] > 0.70
    errs = pd_script.script_structure_errors(text, 660, orig_text=_orig(),
                                      enforce_duration=True)
    assert any("页眉时长与正文实测不一致" in e for e in errs), errs
    over = [e for e in errs if "时长预算超支" in e]
    assert over and "预算" in over[0] and "实际" in over[0]
    assert "replace_scene" in over[0] and "场2" in over[0]
    # ①不启用时长闸门：原剧本975s不因目标660被判超支
    errs1 = pd_script.script_structure_errors(_orig(), 660)
    assert not any("时长预算超支" in e for e in errs1)


def test_within_budget_passes_and_system_header():
    budget = pd_duration.allocate_scene_budgets(_orig(), 660)
    durs = [int(s["budget_seconds"]) for s in budget["scenes"]]
    text = _script(durs)
    errs = pd_script.script_structure_errors(text, 660, orig_text=_orig(),
                                      enforce_duration=True)
    assert errs == [], errs
    new, report = pd_script.apply_system_duration_header(text, 660, _orig())
    assert report["complete"] is True
    assert "系统实测" in new and "非模型自报" in new
    assert "全场合计 660s" not in new.splitlines()[1]


def test_dialogue_estimate_catches_shrunk_labels():
    # 段落/场标题都标小、台词却很长：语速估算兜底不放行
    long_line = "这句台词很长" * 40
    text = ("# 剧\n\n" + TABLE
            + "### 第1场｜山道救人｜0:00–0:10\n**场景**｜山道\n"
              "**人物**｜小满\n【段落1｜10s】动作。\n"
            + f"**小满**：（悲伤哽咽）{long_line}\n")
    report = pd_script.script_duration_report(text, 50)
    assert report["dialogue_chars"] >= 240
    assert report["estimated_seconds"] > 55
    assert report["complete"] is False


def test_key_plot_points_replace_verbatim_coverage():
    # 台词全改写但剧情点标题保留/标注去向 → 覆盖通过
    budget = pd_duration.allocate_scene_budgets(_orig(), 660)
    text = _script([int(s["budget_seconds"]) for s in budget["scenes"]])
    cov = pd_script.key_plot_coverage(_orig(), text)
    assert cov["covered"] == cov["total"] == 11
    # 删掉一个剧情点且无去向标注 → 缺失明示
    broken = text.replace("先看货", "讲粉").replace("原场7保留", "原场7")
    cov2 = pd_script.key_plot_coverage(_orig(), broken)
    assert cov2["missing"] and cov2["missing"][0]["scene"] == 7
    errs = pd_script.script_structure_errors(broken, 660, orig_text=_orig(),
                                      enforce_duration=True)
    assert any("关键剧情点缺失" in e for e in errs), errs


def test_compression_over_30_needs_confirm_and_source_label():
    plan = pd_script.implant_duration_plan(CFG, _orig(), _script(OVER_DURS))
    assert plan["original_seconds"] == 975
    assert plan["target_seconds"] == 660
    assert abs(plan["compression_ratio"] - 0.3231) < 0.001
    assert plan["needs_confirm"] is True
    assert plan["duration_source"]["source"] == "manual"
    assert "975" in plan["duration_source"]["warning"]
    assert plan["current"]["estimated_seconds"] == 888
    # 目标接近原时长时不触发确认
    cfg2 = {**CFG, "target_seconds": 900}
    assert pd_script.implant_duration_plan(cfg2, _orig())["needs_confirm"] is False


def test_replace_scene_only_touches_over_scene(tmp_path):
    p = Project.init(tmp_path / "proj", title="时长预算", aspect="9:16")
    p.scaffold_episode("EP001", title="时长预算")
    p.set_product_drama(CFG)
    kit = _Toolkit(p, "EP001", STAGES["product-implant"],
                   continue_mode=True)
    kit.target.parent.mkdir(parents=True, exist_ok=True)
    kit.target.write_text(_script(OVER_DURS), encoding="utf-8")
    out = kit.write_file("剧本.md", _scene(2, 56, 54), mode="replace_scene")
    assert out.startswith("[已写入 replace_scene]"), out
    text = kit.target.read_text(encoding="utf-8")
    assert "第1场" in text and "第11场" in text  # 达标/其余场保留
    blocks = {b["scene"]: b for b in pd_duration.script_scene_blocks(text)}
    assert blocks[2]["estimated_seconds"] == 54
    assert blocks[5]["estimated_seconds"] == 120  # 未动场原样
    # 多场内容拒绝，一次只改一场
    out = kit.write_file("剧本.md", _scene(3, 0, 27) + _scene(4, 27, 47),
                         mode="replace_scene")
    assert out.startswith("[拒绝]")


def test_auto_step_done_and_preview_same_gate(tmp_path):
    p = Project.init(tmp_path / "proj", title="时长预算", aspect="9:16")
    p.scaffold_episode("EP001", title="时长预算")
    p.set_product_drama(CFG)
    (p.ep_dir("EP001") / "原剧本.md").write_text(_orig(), encoding="utf-8")
    (p.ep_dir("EP001") / "剧本.md").write_text(
        _script(OVER_DURS), encoding="utf-8")
    assert pd_auto.step_done(p, "EP001", 2) is False  # 888s不算完成
    pv = pd_auto.preview(p, "EP001", 2)
    assert 2 in pv["will_run"]
    assert any("压缩改写约32%" in n and "实测约888" in n
               for n in pv["notes"]), pv["notes"]
    budget = pd_duration.allocate_scene_budgets(_orig(), 660)
    (p.ep_dir("EP001") / "剧本.md").write_text(
        _script([int(s["budget_seconds"]) for s in budget["scenes"]]),
        encoding="utf-8")
    assert pd_auto.step_done(p, "EP001", 2) is True


def test_frontend_confirm_shows_compression_risk():
    root = Path(__file__).resolve().parent.parent
    adapter = adapter_source()
    assert "implant_duration_plan" in adapter
    assert "压缩超过30%" in adapter
    assert "页眉是模型自报不是系统校验" in adapter
    main = (root / "app" / "main.py").read_text(encoding="utf-8") + \
        (root / "app" / "routes_pd.py").read_text(encoding="utf-8")  # 6b1: 设置路由搬 routes_pd
    assert '"implant_duration_plan"' in main

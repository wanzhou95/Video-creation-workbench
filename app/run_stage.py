"""M0 命令行入口（不依赖任何 Agent）。

  python run_stage.py health
  python run_stage.py init  --project minsu_test --title "厦门海景民宿" --aspect 9:16 --seconds 22
  python run_stage.py run   --project minsu_test --ep EP001 --stage all --marketing --brief 输入/卖点.md
  python run_stage.py mock  --project minsu_test --ep EP001   # 用假 LLM 验证引擎管线，不调模型、不花钱
  python run_stage.py shot  --project minsu_test --shot SHOT-EP001-01          # 生产预览（不花钱）
  python run_stage.py shot  --project minsu_test --shot SHOT-EP001-01 --confirm # 确认后生产单镜（计费）
  python run_stage.py jobs  [--project minsu_test]                              # 媒体任务 / 成本流水
  python run_stage.py collect --job <run_id>                                    # 断电续跑，不重投
  python run_stage.py edit  --project minsu_test [--ep EP001]                   # 拼接预览（只读）
  python run_stage.py edit  --project minsu_test --confirm                      # ffmpeg 拼接成片（免费）

每阶段结束打印：是否通过、轮数、token、校验原文。日志写到 剧集/<EP>/.engine-<stage>.log。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.config import settings  # noqa: E402
from app.edit import edit_preview, edit_render  # noqa: E402
from app.engine import ORDER, run_stage  # noqa: E402
from app.media import (MediaError, collect_shot, get_job, list_jobs,  # noqa: E402
                       parse_shots, price_for, run_shot)
from app.project import Project  # noqa: E402


def _brief(project: Project, brief_file: str | None, extra: str | None) -> str:
    parts = []
    if brief_file:
        parts.append(project.resolve(brief_file).read_text(encoding="utf-8"))
    if extra:
        parts.append(extra)
    if not parts:
        parts.append("（无简报）")
    return "\n\n".join(parts)


def cmd_health(_: argparse.Namespace):
    print(json.dumps({
        "llm_configured": bool(settings.llm_api_key), "llm_model": settings.llm_model,
        "llm_fallback_model": settings.llm_fallback_model or None,
        "llm_base_url": settings.llm_base_url, "skills_root": str(settings.skills_root),
        "skills_root_exists": settings.skills_root.exists(), "projects_root": str(settings.projects_root),
        "video": {
            "minimax_model": settings.minimax_video_model or None,
            "minimax_resolutions": settings.minimax_video_resolutions or None,
            "minimax_key": settings.minimax_configured,
            "seedance_model": settings.seedance_model or None,
            "seedance_key": settings.seedance_configured,
            "wan3_adapter": None,
        },
    }, ensure_ascii=False, indent=2))


def cmd_init(a: argparse.Namespace):
    p = Project.init(settings.projects_root / a.project, title=a.title, aspect=a.aspect, target_seconds=a.seconds)
    p.scaffold_episode("EP001", title=a.title)
    (p.input_dir() / "实景").mkdir(exist_ok=True)
    print(f"项目已创建: {p.root}\n剧集/EP001 已建骨架；请把材料放进 输入/（卖点.md、场景登记.md、实景/）")


def cmd_run(a: argparse.Namespace):
    project = Project(settings.projects_root / a.project)
    brief = _brief(project, a.brief, a.extra)
    stages = ORDER if a.stage == "all" else (a.stage,)
    for sid in stages:
        print(f"\n===== 阶段 {sid} =====")
        dur = (settings.video_duration_min, settings.video_duration_max) if sid == "storyboard" else None
        r = run_stage(project, a.ep, sid, brief, marketing=a.marketing, max_turns=a.max_turns, duration_range=dur)
        log = project.ep_dir(a.ep) / f".engine-{sid}.log"
        log.write_text("\n".join(r.log), encoding="utf-8")
        print(f"结果: {'通过' if r.ok else '未通过（待人工）'}  轮数={r.turns}  tokens={r.usage}")
        print(f"目标: 剧集/{a.ep}/{r.target}  日志: {log.name}")
        if r.check_output:
            print("--- 校验原文 ---\n" + r.check_output)
        if not r.ok:
            sys.exit(1)


def cmd_mock(a: argparse.Namespace):
    """用假 LLM 跑一遍引擎：证明工具循环/白名单/校验/落盘都通，不调模型。"""
    from tests.mock_llm import MockLLM
    from app.engine import run_stage as _run

    project = Project(settings.projects_root / a.project)
    mock = MockLLM(project)
    for sid in ORDER:
        r = _run(project, a.ep, sid, "（mock 简报）", client=mock, marketing=False, max_turns=6)
        print(f"[mock] {sid}: ok={r.ok} turns={r.turns} check={'OK' if r.ok else r.check_output[:200]}")
        if not r.ok:
            sys.exit(1)


def cmd_shot(a: argparse.Namespace):
    """生产单镜：无 --confirm 只打印任务单与费用预览（不花钱）；--confirm 才真正提交计费。"""
    project = Project(settings.projects_root / a.project)
    plan = next((p for p in parse_shots(project.ep_dir(a.ep)) if p.shot == a.shot), None)
    if plan is None:
        sys.exit(f"分镜里没有 {a.shot}")
    model = (settings.minimax_video_model or "").strip()
    price = price_for(model)
    print(f"镜头: {plan.shot} · {plan.title}")
    print(f"时长: {plan.duration}s   画幅: {json.loads(project.config_path.read_text(encoding='utf-8'))['format']['aspect_ratio']}")
    print(f"参考图: {plan.ref_path or '（无，文生视频）'}{'   ⚠ 待补参考图' if plan.ref_pending else ''}")
    print(f"模型: {model or '未配置'} @ {a.resolution or settings.produce_resolution}   单价: {price} 元/秒")
    print(f"预估: {round(price * plan.duration, 2)} 元（重抽另计）")
    print(f"视频提示词: {plan.video_prompt[:120]}{'…' if len(plan.video_prompt) > 120 else ''}")
    if not a.confirm:
        print("\n[预览模式] 未发起任何计费调用；确认无误后加 --confirm 生产。")
        return
    try:
        r = run_shot(project, ep=a.ep, shot=a.shot, resolution=a.resolution)
    except MediaError as e:
        print(f"\n[失败] {e}" + ("（远端任务已提交，钱已花：python run_stage.py collect --job <run_id> 找回）"
                                if e.submitted else ""))
        sys.exit(1)
    print(f"\n[完成] {r['status']}  输出: {r['output_path']}  远端任务号: {r.get('provider_job_id') or '—'}")


def cmd_jobs(a: argparse.Namespace):
    """媒体任务列表（= 成本流水）。"""
    rows = list_jobs(a.project)
    if not rows:
        print("（无任务）")
        return
    for r in rows:
        print(f"{r['id']}  {r['shot']}  {r['model']} {r['resolution']} {r['seconds']}s"
              f"  {r['cost']} 元  [{r['status']}]  job={r.get('provider_job_id') or '—'}")


def cmd_batch(a: argparse.Namespace):
    """批量生产未出片的镜头（CLI 版）：顺序跑整集 only-missing 镜头，--confirm 才真提交计费。"""
    project = Project(settings.projects_root / a.project)
    model = (settings.minimax_video_model or "").strip()
    price = price_for(model)
    plans = parse_shots(project.ep_dir(a.ep))
    existing = {j["shot"]: j for j in list_jobs(a.project)
                if j["ep"] == a.ep and j["status"] in ("succeeded", "collected")}
    to_run = []
    for p in plans:
        if p.ref_pending:
            continue
        if not a.all and p.shot in existing:
            continue
        to_run.append(p)
    if not to_run:
        print("没有待生产的镜头。")
        return
    total_cost = round(sum(price * p.duration for p in to_run), 2)
    print(f"批量生产 {len(to_run)} 镜 · 预估 {total_cost} 元（¥{price}/s × 各镜秒数）")
    print(f"  模型: {model} @ {settings.produce_resolution}")
    for p in to_run:
        print(f"  - {p.shot}  {p.duration}s  ¥{round(price * p.duration, 2)}"
              f"  ref={p.ref_path or '（文生）'}")
    if not a.confirm:
        print("\n[预览模式] 未发起任何计费调用；加 --confirm 执行。")
        return
    lock = threading.Lock()    # CLI 单进程无所谓锁
    ok = fail = 0
    for p in to_run:
        try:
            r = run_shot(project, ep=a.ep, shot=p.shot, resolution=a.resolution)
            ok += 1
            print(f"  ✓ {p.shot}  [{r['status']}]  {r.get('output_path') or ''}")
        except MediaError as e:
            fail += 1
            print(f"  ✗ {p.shot}  {e}")
    print(f"\n[批量完成] {ok} 成功 / {fail} 失败 · 总费 {total_cost} 元")


def cmd_collect(a: argparse.Namespace):
    """断电续跑：凭远端任务号查询/下载，不重新提交。"""
    try:
        r = collect_shot(a.job)
    except MediaError as e:
        sys.exit(f"[失败] {e}")
    print(f"[完成] {r['status']}  输出: {r['output_path']}")


def cmd_edit(a: argparse.Namespace):
    """拼接成片（M0-0.6）：无 --confirm 只打印镜头清单与缺口；--confirm 执行 ffmpeg 拼接（免费）。"""
    project = Project(settings.projects_root / a.project)
    try:
        pv = edit_preview(project, a.ep)
        if not a.confirm:
            print(f"输出: {pv['output']}   ffmpeg: {'可用' if pv['ffmpeg_available'] else '未找到'}")
            for c in pv["clips"]:
                if c["exists"]:
                    print(f"  ✓ {c['shot']}  计划 {c['seconds']}s / 实际 {c['actual_seconds']}s  "
                          f"{c['size'] / 1024 / 1024:.1f} MB")
                else:
                    print(f"  ✗ {c['shot']}  缺失{'（' + c['broken'] + '）' if c.get('broken') else ''}")
            print(f"\n已出片 {pv['clip_count']}/{len(pv['clips'])} 镜，合计 {pv['total_seconds']}s"
                  + ("   [预览模式] 加 --confirm 拼接。" if pv["ready"] else "   生产齐后再拼。"))
            return
        if not pv["ready"]:
            sys.exit(f"缺 {len(pv['missing'])} 镜未出片: {'、'.join(pv['missing'])}")
        r = edit_render(project, a.ep)
        print(f"[完成] {r['output']}   {r['seconds']}s   {r['size'] / 1024 / 1024:.1f} MB   "
              f"({len(r['clips'])} 镜)")
    except MediaError as e:
        sys.exit(f"[失败] {e}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("health").set_defaults(fn=cmd_health)

    p = sub.add_parser("init"); p.set_defaults(fn=cmd_init)
    p.add_argument("--project", required=True); p.add_argument("--title", required=True)
    p.add_argument("--aspect", default="9:16"); p.add_argument("--seconds", type=int, default=22)

    p = sub.add_parser("run"); p.set_defaults(fn=cmd_run)
    p.add_argument("--project", required=True); p.add_argument("--ep", default="EP001")
    p.add_argument("--stage", default="all", choices=(*ORDER, "all"))
    p.add_argument("--brief", help="相对项目根目录的简报文件，如 输入/卖点.md")
    p.add_argument("--extra", help="直接追加的简报文字")
    p.add_argument("--marketing", action="store_true", help="民宿/商业宣传片模式")
    p.add_argument("--max-turns", type=int, default=None, help="单阶段最多对话轮数（默认 30）")

    p = sub.add_parser("mock"); p.set_defaults(fn=cmd_mock)
    p.add_argument("--project", required=True); p.add_argument("--ep", default="EP001")

    p = sub.add_parser("shot"); p.set_defaults(fn=cmd_shot)
    p.add_argument("--project", required=True); p.add_argument("--ep", default="EP001")
    p.add_argument("--shot", required=True, help="镜头号，如 SHOT-EP001-01")
    p.add_argument("--resolution", help="480P 试片 / 768P 定稿（默认取 PRODUCE_RESOLUTION）")
    p.add_argument("--confirm", action="store_true", help="确认计费并提交（缺省仅预览）")

    p = sub.add_parser("jobs"); p.set_defaults(fn=cmd_jobs)
    p.add_argument("--project", help="只看某项目（缺省全部）")

    p = sub.add_parser("batch"); p.set_defaults(fn=cmd_batch)
    p.add_argument("--project", required=True); p.add_argument("--ep", default="EP001")
    p.add_argument("--resolution", help="480P 试片 / 768P 定稿（默认取 PRODUCE_RESOLUTION）")
    p.add_argument("--all", action="store_true", help="强制重抽全部镜头（缺省只跑未出片的）")
    p.add_argument("--confirm", action="store_true", help="确认计费并提交（缺省仅预览）")

    p = sub.add_parser("collect"); p.set_defaults(fn=cmd_collect)
    p.add_argument("--job", required=True, help="run_id（jobs 列表里的第一列）")

    p = sub.add_parser("edit"); p.set_defaults(fn=cmd_edit)
    p.add_argument("--project", required=True); p.add_argument("--ep", default="EP001")
    p.add_argument("--confirm", action="store_true", help="执行 ffmpeg 拼接（缺省仅预览清单）")

    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()

"""M0 命令行入口（不依赖任何 Agent）。

  python run_stage.py health
  python run_stage.py init  --project minsu_test --title "厦门海景民宿" --aspect 9:16 --seconds 22
  python run_stage.py run   --project minsu_test --ep EP001 --stage all --marketing --brief 输入/卖点.md
  python run_stage.py mock  --project minsu_test --ep EP001   # 用假 LLM 验证引擎管线，不调模型、不花钱

每阶段结束打印：是否通过、轮数、token、校验原文。日志写到 剧集/<EP>/.engine-<stage>.log。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.config import settings  # noqa: E402
from app.engine import ORDER, run_stage  # noqa: E402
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

    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()

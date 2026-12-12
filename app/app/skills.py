"""技能注册表：把 vendor/drama-skills 的 SKILL.md 与 references 变成阶段引擎可用的系统提示。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .config import settings

_FRONTMATTER = re.compile(r"^---\n.*?\n---\n", re.S)


@dataclass(frozen=True)
class Skill:
    name: str
    refs: tuple[str, ...] = ()          # 额外拼进系统提示的 references 文件名（相对 references/）

    @property
    def dir(self) -> Path:
        """优先 app/skills/<name>（应用自建），找不到回 vendor/<name>。"""
        app_dir = settings.app_skills_root / self.name
        if app_dir.exists():
            return app_dir
        return settings.skills_root / self.name

    @property
    def references_dir(self) -> Path:
        return self.dir / "references"

    def _read(self, path: Path) -> str:
        return path.read_text(encoding="utf-8")

    @lru_cache(maxsize=16)
    def system_prompt(self) -> str:
        """SKILL.md（去掉 frontmatter）+ 指定 references 全文；其余 references 由 read_file 工具按需读。"""
        body = _FRONTMATTER.sub("", self._read(self.dir / "SKILL.md")).strip()
        parts = [f"# 技能说明：{self.name}\n\n{body}"]
        for ref in self.refs:
            if ref.startswith("collection:"):
                # 2.0 提示词全集第一批：按阶段选注小文件；与 vendor 规则冲突时以
                # stage-contract / checker 硬规则为准，全集仅作质量增强层。
                rel = ref.removeprefix("collection:")
                p = settings.prompt_collection_root / rel
                if p.exists():
                    parts.append(f"\n\n# 参考资料（提示词全集·质量增强，冲突时以硬规则为准）：{rel}\n\n{self._read(p)}")
                continue
            p = self.references_dir / ref
            if p.exists():
                parts.append(f"\n\n# 参考资料：references/{ref}\n\n{self._read(p)}")
        parts.append(
            "\n\n# 运行环境说明（由应用注入）\n"
            "你在无人值守的自动流程里工作：用户不会回复你。请直接用工具完成任务，不要提问、不要只给建议。\n"
            "可用工具：read_file（读项目文件或本技能 references/ 下的参考文档）、"
            "write_file（写本阶段目标文档，长文档可用 mode=append 分多次写）、"
            "run_check（运行跨文档校验脚本，ERROR 必须修到 0）。"
            "文档里的相对路径均相对于项目根目录。完成后用一句话说明产出即可。"
        )
        return "".join(parts)


@dataclass(frozen=True)
class Stage:
    """一个阶段 = 一个技能 + 一个目标文档 + 一组输入文档（白名单）。"""
    id: str
    skill: Skill
    target: str                       # 相对 剧集/<EP>/ 或 项目根（由 target_scope 决定）
    inputs: tuple[str, ...] = field(default_factory=tuple)   # 相对项目根目录，可含通配
    partial_check: bool = True        # 目标文档之后的阶段还没产出时用 --partial 校验
    target_scope: str = "ep"           # "ep" = 相对剧集/<EP>/；"root" = 相对项目根（novel/develop 用）


# ========== 民宿已有（M1） ==========
WRITE = Skill("short-drama-write", ("stage-contract.md", "screenplay-format.md", "collection:03_条漫技能（webtoon）/02_Skill与题材库/templates__script-template.md", "collection:03_条漫技能（webtoon）/02_Skill与题材库/manju-friendly-writing.md", "collection:03_条漫技能（webtoon）/02_Skill与题材库/advance-techniques.md"))
ASSETS = Skill("short-drama-assets", ("stage-contract.md", "continuity-and-locks.md", "collection:02_影视分镜技能（film_storyboard）/02_Skills与模板/art-design-skill__SKILL.md", "collection:03_条漫技能（webtoon）/02_Skill与题材库/adapt-ops__characters.md", "collection:02_影视分镜技能（film_storyboard）/02_Skills与模板/film-storyboard-skill__asset-registry-template.md", "collection:03_条漫技能（webtoon）/03_参考规则/reference-rules.md"))
STORYBOARD = Skill("short-drama-storyboard", ("collection:02_影视分镜技能（film_storyboard）/01_Agents角色/director.md", "collection:02_影视分镜技能（film_storyboard）/03_规则与契约文档/segment-plan-outline-rules.md", "collection:02_影视分镜技能（film_storyboard）/03_规则与契约文档/quality-gates.md", "collection:02_影视分镜技能（film_storyboard）/01_Agents角色/storyboard-artist.md", "collection:02_影视分镜技能（film_storyboard）/03_规则与契约文档/motion-transition.md"))

# ========== 漫剧前置（M2 新增） ==========
NOVEL_ANALYZE = Skill("short-drama-novel-analyze", ("stage-contract.md", "adaptation-triage.md", "collection:03_条漫技能（webtoon）/02_Skill与题材库/manju-feasibility.md"))
DEVELOP = Skill("short-drama-develop", ("stage-contract.md", "episode-architecture.md", "collection:02_影视分镜技能（film_storyboard）/03_规则与契约文档/market-story-amplification.md"))

# ========== 商品短剧前置（M2.5 新增 · 自建） ==========
PRODUCT_ANALYZE = Skill("product-analyze")

# ========== M1 补漏 / M2 共用 ==========
IMAGE_PROMPTS = Skill("short-drama-image-prompts", ("stage-contract.md", "format-spec.md", "collection:02_影视分镜技能（film_storyboard）/01_Agents角色/art-designer.md", "collection:02_影视分镜技能（film_storyboard）/03_规则与契约文档/director-aesthetic-bible.md", "collection:02_影视分镜技能（film_storyboard）/03_规则与契约文档/prompt-genre-enhancement.md"))
VIDEO_PROMPTS = Skill("short-drama-video-prompts", ("stage-contract.md", "format-spec.md", "collection:02_影视分镜技能（film_storyboard）/04_Seedance2.5官方指南/06-camera-and-emotion.md", "collection:02_影视分镜技能（film_storyboard）/02_Skills与模板/animator-skill__motion-prompt-template.md", "collection:02_影视分镜技能（film_storyboard）/01_Agents角色/animator.md", "collection:02_影视分镜技能（film_storyboard）/03_规则与契约文档/motion-transition.md"))


STAGES: dict[str, Stage] = {
    # --- 商品短剧前置阶段（民宿跳过 / 漫剧跳过） ---
    "product-analyze": Stage(
        "product-analyze", PRODUCT_ANALYZE, "项目开发/product-brief.md",
        inputs=("short-drama.json", "输入/商品图/*", "输入/卖点*", "项目文档/*"),
        target_scope="root",
    ),
    # --- 漫剧前置阶段（民宿跳过 / 商品短剧可跳过或复用 develop）---
    "novel-analyze": Stage(
        "novel-analyze", NOVEL_ANALYZE, "项目开发/source-analysis/triage.md",
        inputs=("short-drama.json", "输入/*.txt", "输入/*.md", "项目文档/*"),
        target_scope="root",
    ),
    "develop": Stage(
        "develop", DEVELOP, "项目开发/creative-brief.md",
        inputs=("short-drama.json", "输入/*", "项目开发/source-analysis/*", "项目文档/*"),
        target_scope="root",
    ),
    # --- M1 民宿已有 / M2 漫剧共用 ---
    "write": Stage(
        "write", WRITE, "剧本.md",
        inputs=("short-drama.json", "输入/*", "项目文档/*", "项目开发/*"),
    ),
    "assets": Stage(
        "assets", ASSETS, "视觉设定.md",
        inputs=("short-drama.json", "输入/*", "项目文档/*", "项目开发/*", "剧集/*/剧本.md"),
    ),
    "storyboard": Stage(
        "storyboard", STORYBOARD, "分镜.md",
        inputs=("short-drama.json", "输入/*", "剧集/*/剧本.md", "剧集/*/视觉设定.md", "剧集/*/图片提示词.md"),
    ),
    # --- M2 新增 / M1 可选用 ---
    "image-prompts": Stage(
        "image-prompts", IMAGE_PROMPTS, "图片提示词.md",
        inputs=("short-drama.json", "剧集/*/视觉设定.md", "剧集/*/分镜.md", "输入/*"),
    ),
    "video-prompts": Stage(
        "video-prompts", VIDEO_PROMPTS, "视频提示词.md",
        inputs=("short-drama.json", "剧集/*/分镜.md", "剧集/*/图片提示词.md", "剧集/*/剧本.md"),
    ),
}

# 所有可用阶段集合（调度顺序由前端/CLI 控制，不是硬编码顺序）
ORDER = tuple(STAGES.keys())


# 节点生成可勾选的提示词模板片段（2.0 §五）：A/B 两套共用拼装，片段文本直接拼进 prompt
NODE_TEMPLATE_FRAGMENTS: dict[str, str] = {
    "push_closeup": "镜头缓慢推近至人物特写，落点锁定面部表情变化",
    "action_lock": "动作起点与落点明确，中间过程连贯，不跳帧、不瞬移",
    "continuity": "与上一镜人物造型、场景光线、道具位置保持一致",
    "no_dialogue_voice": "人物张嘴说话但不生成台词声音，保留环境音、背景音与音效",
    "stable_hands": "手部结构正常，五指清晰，不多指、不融合",
    # 第四期扩充：一致性 / 运镜 / 表演 / 画面
    "character_lock": "人物脸型、标志痣、发型发色与造型服装全程不变，不换脸、不变装",
    "prop_lock": "道具外形、颜色、尺寸与持握方式前后一致，不消失、不变形",
    "scene_lock": "场景布局、光线方向与色调保持一致，不跳景",
    "tail_relay": "首帧与上一镜尾帧画面无缝衔接，人物位置与动作连续",
    "orbit_shot": "镜头环绕主体缓慢移动，保持主体居中、背景视差自然",
    "dolly_zoom": "推轨变焦，主体大小不变、背景透视拉伸，突出情绪冲击",
    "handheld_real": "轻微手持呼吸感晃动，纪实感，不剧烈抖动",
    "emotion_arc": "表情由克制到爆发渐进变化，眼神先行、嘴角跟随，不夸张跳变",
    "lip_sync": "口型与台词节奏对齐，停顿处自然闭口呼吸",
    "cinematic_light": "电影感布光，主体有轮廓光，阴影层次分明，不过曝",
    "clean_bg": "背景干净无杂物无文字无水印，主体突出",
    "negative_guard": "无多余人物、无畸形肢体、无文字水印、无画面闪烁",
}

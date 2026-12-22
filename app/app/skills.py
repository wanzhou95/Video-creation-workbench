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
            if ref == "manju-rules":
                # 小说改漫剧规则（用户定稿，app/rules/小说改漫剧分镜生成规则与复用模板.md）：
                # 项目自有规则层注入，不改 vendor；与 stage-contract/checker 硬规则冲突时以硬规则为准。
                rule = MANJU_STAGE_RULES.get(self.name)
                if rule:
                    parts.append("\n\n# 小说改漫剧规则（漫剧项目必须遵守；非漫剧项目忽略本节）\n\n" + rule)
                continue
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
        if self.name == "short-drama-storyboard":
            parts.append("\n\n" + STORYBOARD_FORMAT_BLOCK)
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



# 分镜完整格式示例（两套共用硬格式；2026-12-12 三沙分镜 29 条 checker ERROR 后固化）：
# Muse 套经 skill_rules、原配置套经 system_prompt 注入，巡检/引擎生成后必须自检到本阶段 ERROR=0。
STORYBOARD_FORMAT_BLOCK = """# 【硬格式·分镜 checker】每镜逐字套用以下完整语法，写完自检本阶段 ERROR 必须为 0 再回写/结束
## SHOT-EP001-01 · <地点名与视觉设定条目完全一致>
- 来源：EP001-SC001
- 时长：9 秒
- 景别：全景，<机位与朝向>
- 运镜：<动法与起止落点；固定镜写固定>
- 起点：<开场画面事实>
- 终点：<收尾落定状态>
- 声音：[OS] 旁白：「<台词>」[SFX] <环境声>
- 出场设定：《视觉设定.md》·地点「<地点名>」（控制：<本镜可见的空间/陈设/朝向>）；画外：人物「旁白」
- continuous_with_prev: false
- 输入参考图：REF-SCENE-01（顺序：1）· 输入/实景/<真实文件名>.jpg《<地点名>》（用途：起始帧；控制：<锚点>；不得控制：人物）

### 首帧提示词

> <首帧提示词正文，整段每行都必须以 > 开头，小节内禁止出现不以 > 开头的行>

硬规则：
1. 输入参考图有真实图时必须完整 REF 语法：REF-<槽位>（顺序：<n>）· <项目相对路径>《<名称>》（用途：<十项用途之一>；控制：<范围>；不得控制：<范围>），多槽位只用全角分号；连接、顺序从 1 连续。禁止 REF-XXX《名称》（用途：场景锚点，控制：…）照片：<路径> 这种自创写法（用途只能是 外貌/主体/造型状态/空间布局/构图/尺度/效果/起始帧/结束帧/风格）。
2. 出场设定必须以《视觉设定.md》·<人物|造型|地点|道具>「<名称>」（控制：<范围>）开头，名称与视觉设定条目标题完全一致，多项用；连接；画外项只在行尾写 ；画外：<类别>「<名称>」，禁止只写 地点「<名称>」。
3. 首帧提示词小节内只放顶格 > 引用块：正文不加 > 会整块不算引用块并报缺少首帧提示词；小节内禁止列表、分隔线、说明文字。
4. 每镜时长必须是 4–15 的整数秒（视频模型单镜下限 4 秒，checker 硬门禁）：禁止 2–3 秒短镜，总时长短时宁可合并相邻节拍成一镜（如 30 秒约 6–7 镜、每镜 4–5 秒），也不许拆出低于 4 秒的镜头；时长与剧本场次对应；分镜改时长后旧视频提示词属下游过期，由视频提示词阶段重生对齐（SHOT 与 MOTION 一一对应、每镜时长一致），不要为迁就旧视频提示词改分镜。
5. 生成后必须自检：跑 checker 且只看本阶段（分镜）相关 ERROR，逐条修正后复检，ERROR=0 才可回写 written_back/结束；禁止把格式报错留给用户确认时。
"""

# ========== 民宿已有（M1） ==========
WRITE = Skill("short-drama-write", ("manju-rules", "stage-contract.md", "screenplay-format.md", "collection:03_条漫技能（webtoon）/02_Skill与题材库/templates__script-template.md", "collection:03_条漫技能（webtoon）/02_Skill与题材库/manju-friendly-writing.md", "collection:03_条漫技能（webtoon）/02_Skill与题材库/advance-techniques.md"))
ASSETS = Skill("short-drama-assets", ("manju-rules", "stage-contract.md", "continuity-and-locks.md", "collection:02_影视分镜技能（film_storyboard）/02_Skills与模板/art-design-skill__SKILL.md", "collection:03_条漫技能（webtoon）/02_Skill与题材库/adapt-ops__characters.md", "collection:02_影视分镜技能（film_storyboard）/02_Skills与模板/film-storyboard-skill__asset-registry-template.md", "collection:03_条漫技能（webtoon）/03_参考规则/reference-rules.md"))
STORYBOARD = Skill("short-drama-storyboard", ("manju-rules", "stage-contract.md", "format-spec.md", "collection:02_影视分镜技能（film_storyboard）/01_Agents角色/director.md", "collection:02_影视分镜技能（film_storyboard）/03_规则与契约文档/segment-plan-outline-rules.md", "collection:02_影视分镜技能（film_storyboard）/03_规则与契约文档/quality-gates.md", "collection:02_影视分镜技能（film_storyboard）/01_Agents角色/storyboard-artist.md", "collection:02_影视分镜技能（film_storyboard）/03_规则与契约文档/motion-transition.md"))

# ========== 漫剧前置（M2 新增） ==========
NOVEL_ANALYZE = Skill("short-drama-novel-analyze", ("manju-rules", "stage-contract.md", "adaptation-triage.md", "collection:03_条漫技能（webtoon）/02_Skill与题材库/manju-feasibility.md"))
DEVELOP = Skill("short-drama-develop", ("manju-rules", "stage-contract.md", "episode-architecture.md", "collection:02_影视分镜技能（film_storyboard）/03_规则与契约文档/market-story-amplification.md"))

# ========== 商品短剧前置（M2.5 新增 · 自建） ==========
PRODUCT_ANALYZE = Skill("product-analyze")
# 商品短剧重构（2026-12-14）：10 分钟故事短剧 + 广告植入五步流程前三步
PRODUCT_SCRIPT_SOURCE = Skill("product-script-source")
PRODUCT_IMPLANT = Skill("product-implant")
PRODUCT_SEGMENT_PROMPTS = Skill("product-segment-prompts")
# 漫剧新流程（manju10）②改编剧本：自建技能，复用 engine 工具循环/校验/队列
MANJU_ADAPT = Skill("manju-adapt")
# 漫剧新流程③段提示词：自建技能，与商品③同文档格式、无产品/广告段
MANJU_SEGMENTS = Skill("manju-segments")

# ========== M1 补漏 / M2 共用 ==========
IMAGE_PROMPTS = Skill("short-drama-image-prompts", ("manju-rules", "stage-contract.md", "format-spec.md", "collection:02_影视分镜技能（film_storyboard）/01_Agents角色/art-designer.md", "collection:02_影视分镜技能（film_storyboard）/03_规则与契约文档/director-aesthetic-bible.md", "collection:02_影视分镜技能（film_storyboard）/03_规则与契约文档/prompt-genre-enhancement.md"))
VIDEO_PROMPTS = Skill("short-drama-video-prompts", ("manju-rules", "stage-contract.md", "format-spec.md", "collection:02_影视分镜技能（film_storyboard）/04_Seedance2.5官方指南/06-camera-and-emotion.md", "collection:02_影视分镜技能（film_storyboard）/02_Skills与模板/animator-skill__motion-prompt-template.md", "collection:02_影视分镜技能（film_storyboard）/01_Agents角色/animator.md", "collection:02_影视分镜技能（film_storyboard）/03_规则与契约文档/motion-transition.md"))


STAGES: dict[str, Stage] = {
    # --- 商品短剧前置阶段（民宿跳过 / 漫剧跳过） ---
    "product-analyze": Stage(
        "product-analyze", PRODUCT_ANALYZE, "项目开发/product-brief.md",
        inputs=("short-drama.json", "输入/商品图/*", "输入/卖点*", "项目文档/*"),
        target_scope="root",
    ),
    # --- 商品短剧重构阶段（新流程项目；旧 shortplay 走 product-analyze 链不变）---
    "script-source": Stage(
        "script-source", PRODUCT_SCRIPT_SOURCE, "原剧本.md",
        inputs=("short-drama.json", "输入/参考视频/*", "输入/灵感*", "输入/商品图/*",
                "输入/卖点*", "项目文档/*", "素材库/*"),
    ),
    "product-implant": Stage(
        "product-implant", PRODUCT_IMPLANT, "剧本.md",
        inputs=("short-drama.json", "剧集/*/原剧本.md", "输入/商品图/*", "输入/卖点*",
                "输入/产品信息*", "项目文档/*", "素材库/*"),
    ),
    "segment-prompts": Stage(
        "segment-prompts", PRODUCT_SEGMENT_PROMPTS, "视频提示词.md",
        inputs=("short-drama.json", "剧集/*/剧本.md", "剧集/*/原剧本.md", "输入/商品图/*",
                "素材库/*"),
    ),
    # --- 漫剧新流程阶段（manju10；④⑤后续步接入）---
    "manju-adapt": Stage(
        "manju-adapt", MANJU_ADAPT, "改编剧本.md",
        inputs=("short-drama.json", "人物表.md", "输入/分集规划.json"),
    ),
    "manju-segments": Stage(
        "manju-segments", MANJU_SEGMENTS, "视频提示词.md",
        inputs=("short-drama.json", "人物表.md", "剧集/*/改编剧本.md",
                "素材库/*"),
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
        inputs=("short-drama.json", "输入/场景登记.md", "输入/*", "项目文档/*", "项目开发/*"),
    ),
    "assets": Stage(
        "assets", ASSETS, "视觉设定.md",
        inputs=("short-drama.json", "输入/场景登记.md", "输入/*", "项目文档/*", "项目开发/*", "剧集/*/剧本.md"),
    ),
    "storyboard": Stage(
        "storyboard", STORYBOARD, "分镜.md",
        inputs=("short-drama.json", "输入/场景登记.md", "输入/*", "剧集/*/剧本.md", "剧集/*/视觉设定.md", "剧集/*/图片提示词.md"),
    ),
    # --- M2 新增 / M1 可选用 ---
    "image-prompts": Stage(
        "image-prompts", IMAGE_PROMPTS, "图片提示词.md",
        inputs=("short-drama.json", "输入/场景登记.md", "剧集/*/视觉设定.md", "剧集/*/分镜.md", "输入/*"),
    ),
    "video-prompts": Stage(
        "video-prompts", VIDEO_PROMPTS, "视频提示词.md",
        inputs=("short-drama.json", "输入/场景登记.md", "剧集/*/分镜.md", "剧集/*/图片提示词.md", "剧集/*/剧本.md"),
    ),
}

# 所有可用阶段集合（调度顺序由前端/CLI 控制，不是硬编码顺序）
ORDER = tuple(STAGES.keys())


# 小说改漫剧分镜生成规则（用户 2026-12-12 定稿；全文存 app/rules/小说改漫剧分镜生成规则与复用模板.md）
MANJU_CHECKLIST = (
    "每集固定检查清单：①资产设定图已确认（人物识别标记、载具颜色车型）"
    "②前4镜测试图人物一致性通过 ③系统文字全部后期叠加、画面无乱码字 "
    "④台词短句化、固定音色逐句配 ⑤结尾钩子明确。"
)
MANJU_STAGE_RULES: dict[str, str] = {
    "short-drama-novel-analyze": "先提炼梗概不逐字搬原文：主角、背景、关键道具、核心抉择、结尾钩子；"
        "判断一集一个完整小闭环的切分点。" + MANJU_CHECKLIST,
    "short-drama-develop": "一集只讲一个完整小闭环；时长先定再拆镜（竖屏9:16约85-90秒、14镜左右）；"
        "开头3秒钩子、结尾留悬念。" + MANJU_CHECKLIST,
    "short-drama-write": "一集一个小闭环；台词改编成短句/旁白（单句尽量≤30字），固定音色逐句配音，"
        "不用视频自带人声；系统面板/规则/称号文字标注「后期叠加」，不写成画面内文字。开头3秒钩子、结尾悬念。" + MANJU_CHECKLIST,
    "short-drama-assets": "先锁资产再生成画面：人物主设定图统一一张图含正面/侧面/背面三视图+4个表情（喜/怒/哀/惊或按角色等价替换），同一人物同一服装同一画风、干净背景、固定识别标记每格一致，另加固定音色；特写可选单独出，不再单独出表情组图；"
        "载具/道具设定图、场景清单；人物设定保存到 设定集/人物/<角色>/（人物.md 人物圣经 + 身份/造型图），"
        "登记 REF-CHAR 并锁定选定版，后续每镜引用。" + MANJU_CHECKLIST,
    "short-drama-storyboard": "时长先定再拆镜：竖屏9:16约85-90秒、14镜左右、每镜5-8秒只承载一个动作或一个信息点；"
        "开头3秒钩子、结尾定格留悬念；每镜标注场景绑定与连贯性：只有脚本涉及已登记场景的镜头才绑 REF-SCENE 场景登记图，未涉及不要强行套图；与上一镜连贯写 continuous_with_prev: true（首帧用上一段选定版尾帧接力，优先于场景图），换场景/非连贯写 continuous_with_prev: false；每镜输入参考图引用已锁定的人物/载具/道具设定图；"
        "系统面板/规则/称号标注「后期叠加」不靠画面生成文字；小批量验证：先设定图确认、再测前4镜一致性、后批量。""【硬格式·checker】设定图未到位时输入参考图整行只写：- **输入参考图**：无（待补参考图：《戚许设定图》（用途：人物一致性，控制：面部标记，不得控制：姿态）、《出租屋锚点图》（用途：场景锚点））——缺口之间只用、分隔，缺口内禁用；且禁用 REF- 槽位编号（写了会被当完整 REF 语法校验）；已有真实槽位时才在最后槽位后追加 ；待补参考图：<缺项、缺项>。出场设定画外清单只写行尾 ；画外：<人物|造型|地点|道具>「<名称>」，多项用；连接（如 ；画外：人物「系统音」；道具「矿泉水箱」），画外项后禁止加括号备注/[VO]，且已在出场设定入画的条目不得再列画外。" + MANJU_CHECKLIST,
    "short-drama-image-prompts": "人物图先出主设定图：每人只写一条 IMG-CHAR-*-SHEET，标题含「三视图+4表情设定图」，prompt 写明一张图含正面/侧面/背面三视图（全身）+4个表情特写（喜/怒/哀/惊或按角色等价替换），同一人物同一服装同一发型同一画风、识别标记每格一致、干净背景无文字无水印；画幅按类别：主设定图横版宽幅 3:2（上排三视图、下排4表情），表情补充 1:1、面部特写 4:5、道具 1:1，场景锚点才跟视频画幅，不要统一写视频画幅。不要再单独写 IMG-*-EXPRESSIONS 表情组条目（旧条目会被系统合并进主设定图），面部特写 IMG-*-CLOSEUP 可选单独保留。保存 设定集/人物/<角色>/ 并锁定；"
        "画面不生成系统面板/规则/称号文字（后期叠加防乱码），无文字无水印。" + MANJU_CHECKLIST,
    "short-drama-video-prompts": "每镜5-8秒一动作一信息点；引用锁定的人物设定图保一致；台词短句固定音色逐句配、"
        "不用视频自带人声（关台词声音保留环境音）；系统文字后期叠加，画面无乱码字。" + MANJU_CHECKLIST,
}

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
    # 小说改漫剧规则片段（2026-12-12 定稿）
    "system_overlay": "画面中不生成系统面板、规则、称号等文字，相关文字后期字幕叠加，避免乱码",
    "short_dialogue_fixed_voice": "台词短句化，固定音色逐句配音，不使用视频自带人声，避免声音漂移",
    "asset_first": "先引用已锁定的人物/载具/道具设定图再生成，识别标记、颜色车型与设定图一致",
    "character_sheet": "人物设定图横版宽幅3:2，一张图上排正面/侧面/背面三视图、下排4个表情特写（喜/怒/哀/惊），同一人物同一服装同一画风，识别标记每格一致，干净背景无文字无水印",
    "hook_ending": "开头3秒给钩子，结尾定格留悬念",
    "one_action_shot": "本镜只承载一个动作或一个信息点，时长5-8秒",
}

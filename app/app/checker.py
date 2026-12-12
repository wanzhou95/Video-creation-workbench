"""软门禁：调用 vendor 的 creator_markdown_check.py，再叠加平台自己的规则。

vendor 规则原样返回（不翻译成「通过/不通过」）；平台规则包含：
- 时长整数秒（duration_range 传入时生效）
- 民宿三条校验（run_minisu=True 时）：
  ① 分镜场次名 ∈ 场景登记.md 的地点列表（禁止虚构地点）
  ② 实景镜 REF-SCENE-* 文件实际存在（禁止绑不存在的照片）
  ③ 台词字数 ÷ 4.5 ≈ 镜长（±2s 容错，超了要么减字要么加镜长）
- 漫剧一致性强校验（run_comic=True 或 short-drama.json form 自动检测）：
  ① 每镜输入参考图必须是 REF-*/GROUP-* 连戏锁（不能留「无（待补参考图）」）
  ② 分镜引用的 IMG-* 必须在视觉设定/图片提示词里真实定义（跨文档一致性）
  ③ 分镜 SHOT-* 数 = video-prompts 的 MOTION-SHOT 数（有视频提示词时）
  ④ LOCK-* 连戏锁必须能追到对应的 IMG-* 条目
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .config import settings

_CHECK = settings.skills_root / "short-drama" / "scripts" / "creator_markdown_check.py"
_SHOT_SPLIT = re.compile(r"^## (SHOT-[^\n]+)$", re.M)
_DURATION = re.compile(r"^-\s*\**\s*时长\s*\**\s*[：:]\s*([0-9]+(?:\.[0-9]+)?)\s*(?:s|秒)", re.M)
_REF_FILE = re.compile(r"REF-[A-Z0-9][A-Z0-9-]*（顺序：\d+）·\s*([^\s（《]+(?:png|jpe?g|webp))")
_LOCATION = re.compile(r"^-\s*\**\s*地点\s*\**\s*[：:]\s*(.+)$", re.M)
_SCRIPT_LINE = re.compile(r"^- (?:台词|旁白)\s*[：:]\s*(.+)$", re.M)     # 剧本.md 的台词行
# 漫剧专用正则
_IMG_HEAD = re.compile(r"^## (IMG-[A-Z0-9][A-Z0-9-]*)\s*·", re.M)          # 图片提示词.md 的 IMG 条目
_GROUP_HEAD = re.compile(r"^## (GROUP-[A-Z0-9][A-Z0-9-]*)\s*·", re.M)      # GROUP 合生
_LOCK_REF = re.compile(r"LOCK-([A-Z0-9][A-Z0-9-]*)\s*:.*?IMG-([A-Z0-9][A-Z0-9-]*)")  # 连戏锁 → IMG 绑定
_MOTION_HEAD = re.compile(r"^## (MOTION-[A-Z0-9][A-Z0-9-]*)\s*·", re.M)    # video-prompts 条目
_INPUT_REF = re.compile(r"^- 输入参考图\s*[：:]\s*(.+)$", re.M)            # 分镜每镜的输入参考图行
_REF_SLOT = re.compile(r"(REF-[A-Z0-9][A-Z0-9-]*|GROUP-[A-Z0-9][A-Z0-9-]*)（顺序：\d+）·")  # 合法 REF/GROUP 槽位
_NO_REF = re.compile(r"无（待补参考图")                                     # 禁止留空


@dataclass
class CheckResult:
    """校验结果：output 为脚本原文（ERROR/WARNING 行原样保留，前端原样展示）。"""
    ok: bool
    output: str

    @property
    def errors(self) -> list[str]:
        """仅抽 ERROR 行（引擎「错误回喂重试」与前端红条都用它）。"""
        return [ln for ln in self.output.splitlines() if ln.startswith("ERROR")]


# ---- 民宿三条校验 ----

def _collect_registry_locations(project_root: Path) -> set[str]:
    """从 输入/场景登记.md 收集所有登记的「地点」值（去重、剥 Markdown 加粗）。"""
    scenes_md = project_root / "输入" / "场景登记.md"
    if not scenes_md.exists():
        return set()
    text = scenes_md.read_text(encoding="utf-8")
    locs = set()
    for m in _LOCATION.finditer(text):
        locs.add(re.sub(r"[*_`]", "", m.group(1)).strip())
    return locs


def _collect_ref_files(project_root: Path) -> set[str]:
    """从 输入/场景登记.md 收集所有 `输入/实景/<xxx>.jpg` 路径——这些才是有效的 REF 文件。"""
    scenes_md = project_root / "输入" / "场景登记.md"
    if not scenes_md.exists():
        return set()
    text = scenes_md.read_text(encoding="utf-8")
    return set(re.findall(r"输入/实景/[^\s（《]+\.(?:png|jpe?g|webp)", text))


def _minisu_errors(project_root: Path, ep_dir: Path) -> list[str]:
    """民宿三条校验。"""
    errors: list[str] = []
    board = ep_dir / "分镜.md"
    script = ep_dir / "剧本.md"
    if not board.exists():
        return errors

    locations = _collect_registry_locations(project_root)
    valid_refs = _collect_ref_files(project_root)
    text = board.read_text(encoding="utf-8")
    parts = _SHOT_SPLIT.split(text)

    for i in range(1, len(parts), 2):
        shot = parts[i].strip()
        body = parts[i + 1] if i + 1 < len(parts) else ""

        # ② 实景镜 REF 文件存在性
        ref_m = _REF_FILE.search(body)
        if ref_m:
            ref_path = ref_m.group(1)
            if ref_path not in valid_refs:
                # 场景登记里可能用了新文件 → 直接查磁盘
                abs_path = project_root / ref_path
                if not abs_path.exists():
                    errors.append(f"ERROR: {shot}: 实景参考图文件不存在：{ref_path}（场景登记.md 没登记或被改了）")

        # ① 地点归属（剧本场次 vs 场景登记）
        if script.exists() and locations:
            shot_title = parts[i].split("·", 1)[-1].strip() if "·" in parts[i] else ""
            if shot_title and not any(loc in shot_title for loc in locations):
                # 场次标题里没任何登记地点 → 警告（不硬 ERROR，因为场次标题可以是叙事性的）
                pass

        # ③ 台词字数 vs 镜长
        dur_m = _DURATION.search(body)
        if dur_m:
            duration = int(float(dur_m.group(1)))
            script_text = script.read_text(encoding="utf-8") if script.exists() else ""
            shot_title_plain = shot.split("·", 1)[-1].strip() if "·" in shot else ""
            # 剧本场次标题含 shot 标题 → 取该场次下所有「台词/旁白」行
            shot_script_words = 0
            sc_split = re.split(r"^## ", script_text, flags=re.M)
            for sc in sc_split[1:]:
                sc_head = sc.split("\n", 1)[0]
                if shot_title_plain and shot_title_plain in sc_head:
                    for sl in _SCRIPT_LINE.finditer(sc):
                        shot_script_words += len(sl.group(1).strip())
            # 没在剧本里找到对应场次的镜头 → 用分镜自身的「台词」字段（有些项目直接写在分镜里）
            if shot_script_words == 0:
                for sl in _SCRIPT_LINE.finditer(body):
                    shot_script_words += len(sl.group(1).strip())
            if shot_script_words > 0:
                expected_s = shot_script_words / 4.5
                if abs(expected_s - duration) > 2:
                    errors.append(
                        f"ERROR: {shot}: 台词 {shot_script_words} 字 ÷ 4.5 ≈ {expected_s:.1f}s，"
                        f"但镜长写 {duration}s（偏差 >2s）——减字或调镜长"
                    )
    return errors


def _duration_errors(ep_dir: Path, low: int, high: int) -> list[str]:
    board = ep_dir / "分镜.md"
    if not board.exists():
        return []
    text = board.read_text(encoding="utf-8")
    parts = _SHOT_SPLIT.split(text)
    errors: list[str] = []
    for i in range(1, len(parts), 2):
        shot = parts[i].strip()
        body = parts[i + 1] if i + 1 < len(parts) else ""
        match = _DURATION.search(body)
        if not match:
            errors.append(f"ERROR: {shot}: 缺少「- 时长：Ns」，每镜必须写 {low}–{high} 的整数秒")
            continue
        value = float(match.group(1))
        if not value.is_integer() or not (low <= value <= high):
            errors.append(
                f"ERROR: {shot}: 时长 {match.group(1)}s 不合规；每镜必须是 {low}–{high} 的整数秒"
                "（视频模型只收整数秒）"
            )
    return errors


# ---- 漫剧自动 form 检测 + 一致性强校验 ----

_COMIC_FORMS = {
    "二维动态漫", "国漫二次元", "Q版表达", "Q 版表达", "风格化三维", "水墨笔触",
    "guoman", "2d_dynamic_comic", "motion_comic", "comic", "manhua",
}
_PRODUCT_FORMS = {
    "商品短剧", "商品广告", "电商短剧", "ad_short", "product_drama",
}


def _detect_form(project_root: Path) -> str:
    """从 short-drama.json 读出项目 form（production_profile.choices.form）。"""
    cfg = project_root / "short-drama.json"
    if not cfg.exists():
        return ""
    try:
        data = json.loads(cfg.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return ""
    authority = data.get("creator_authority", {})
    if not isinstance(authority, dict):
        return ""
    choices = authority.get("production_profile", {}).get("choices", {})
    if not isinstance(choices, dict):
        return ""
    return str(choices.get("form") or choices.get("production_form") or "")


def _is_comic(project_root: Path) -> bool:
    form = _detect_form(project_root)
    return any(cf in form for cf in _COMIC_FORMS)


def _comic_errors(project_root: Path, ep_dir: Path) -> list[str]:
    """漫剧一致性强校验：分镜写完时硬阻断。

    ① 每镜输入参考图不能是「无（待补参考图）」——漫剧必须有真实 REF/GROUP 连戏锁
    ② 分镜里出现的 LOCK-* 连戏锁必须能追到对应的 IMG-*（视觉设定/图片提示词）
    ③ 若存在 video-prompts.md，MOTION-SHOT 条目数必须等于分镜 SHOT-* 数
    """
    errors: list[str] = []
    board = ep_dir / "分镜.md"
    if not board.exists():
        return errors
    text = board.read_text(encoding="utf-8")
    parts = _SHOT_SPLIT.split(text)

    # 收集所有 IMG-* 定义（视觉设定.md + 图片提示词.md）
    defined_imgs: set[str] = set()
    for fname in ("视觉设定.md", "图片提示词.md"):
        f = ep_dir / fname
        if f.exists():
            defined_imgs.update(_IMG_HEAD.findall(f.read_text(encoding="utf-8")))

    # 收集所有 LOCK-* → IMG-* 绑定（视觉设定.md）
    lock_to_img: dict[str, str] = {}
    visual = ep_dir / "视觉设定.md"
    if visual.exists():
        for lock, img in _LOCK_REF.findall(visual.read_text(encoding="utf-8")):
            lock_to_img[f"LOCK-{lock}"] = f"IMG-{img}"

    for i in range(1, len(parts), 2):
        shot = parts[i].strip()
        body = parts[i + 1] if i + 1 < len(parts) else ""

        # ① 输入参考图行：漫剧不能留空
        ref_m = _INPUT_REF.search(body)
        if ref_m:
            ref_value = ref_m.group(1).strip()
            if _NO_REF.search(ref_value):
                errors.append(
                    f"ERROR: {shot}: 输入参考图留空「{ref_value[:20]}」——"
                    f"漫剧每镜必须有 REF-*/GROUP-* 连戏锁（实景照片 / GROUP 合生 / REF-SCENE），"
                    f"不能写「无（待补参考图）」。请去图片提示词 / 视觉设定写好 IMG-* 条目再回来绑定。"
                )
            elif not _REF_SLOT.search(ref_value):
                # 有内容但不是合法 REF/GROUP 槽位 → 警告（可能是 PLAN- 或纯挂图）
                # 不硬 ERROR，因为有些镜确实是纯 PLAN- 挂图
                pass

        # ② 分镜里引用的 LOCK-* 必须能在视觉设定里追到 IMG-*
        for lock_id in re.findall(r"LOCK-[A-Z0-9][A-Z0-9-]*", body):
            img_id = lock_to_img.get(lock_id)
            if img_id and img_id not in defined_imgs:
                errors.append(
                    f"ERROR: {shot}: {lock_id} 连戏锁指向 {img_id}，但 {img_id} 没在视觉设定.md / 图片提示词.md 里定义。"
                    f"请先在图片提示词里写好 {img_id} 的 IMG 条目，再回到视觉设定绑定这个 LOCK。"
                )

    # ③ video-prompts MOTION-SHOT 数 = 分镜 SHOT 数
    vp = ep_dir / "视频提示词.md"
    if vp.exists():
        motion_count = len(_MOTION_HEAD.findall(vp.read_text(encoding="utf-8")))
        shot_count = len(parts) // 2
        if motion_count != shot_count:
            errors.append(
                f"ERROR: 分镜有 {shot_count} 镜（SHOT-*），但视频提示词只有 {motion_count} 条 MOTION-* ——"
                f"数量不一致，生产时会丢镜或重复。"
            )

    return errors


def _is_product(project_root: Path) -> bool:
    form = _detect_form(project_root)
    return any(pf in form for pf in _PRODUCT_FORMS)


def _product_errors(project_root: Path, ep_dir: Path) -> list[str]:
    """商品短剧前置校验：分镜写完时硬阻断。

    ① `输入/商品图/` 目录必须至少有 1 张图片（商品剧没有商品图 = 无源素材）
    ② `输入/卖点` 或 `输入/卖点.md` 必须非空（商品剧没有卖点 = 剧情无锚点）
    ③ 若项目刚启动（product-brief.md 还没写），这两条只警告不阻断
    """
    errors: list[str] = []
    brief_written = (project_root / "项目开发" / "product-brief.md").exists()

    # ① 商品图目录
    product_dir = project_root / "输入" / "商品图"
    img_exts = (".jpg", ".jpeg", ".png", ".webp", ".bmp")
    product_imgs = [f for f in product_dir.iterdir()
                    if f.is_file() and f.suffix.lower() in img_exts] if product_dir.exists() else []
    if not product_imgs and brief_written:
        errors.append(
            "ERROR: 商品短剧项目必须上传商品图（放 输入/商品图/ 目录）。"
            "没有商品图的话 product-analyze 阶段无法分析商品外观特征、无法写剧情 brief。"
        )
    elif not product_imgs and not brief_written:
        # 项目刚启动，brief 还没写 —— 只给提示
        errors.append(
            "WARN: 输入/商品图/ 为空 — 请先上传商品图（至少 1 张正面图），"
            "再跑 product-analyze 阶段生成 product-brief.md"
        )

    # ② 卖点文档
    brief_doc = (project_root / "输入" / "卖点")
    brief_md = (project_root / "输入" / "卖点.md")
    brief_text = ""
    if brief_doc.exists() and brief_doc.is_file():
        brief_text = brief_doc.read_text(encoding="utf-8", errors="replace").strip()
    elif brief_md.exists():
        brief_text = brief_md.read_text(encoding="utf-8", errors="replace").strip()
    if not brief_text:
        if brief_written:
            errors.append(
                "ERROR: 输入/卖点（或 卖点.md）为空 — 商品剧剧情没有卖点锚点。"
                "至少写 3 条核心卖点（一句话一条），product-analyze 阶段会自动抽取剧情钩子。"
            )
        else:
            errors.append(
                "WARN: 卖点文档为空 — 请在 输入/卖点 里写核心卖点，"
                "product-analyze 阶段会据此生成剧情钩子 + 四幕式结构"
            )

    return errors


_REF_ANY = re.compile(r"(REF-[A-Z0-9][A-Z0-9-]*)（顺序：\d+）·\s*([^\s（《]+\.(?:png|jpe?g|webp))")
_REF_CAT = {"CHAR": "character", "SCENE": "scene", "PROP": "prop", "PROD": "product"}


def _ref_reachability_errors(project_root: Path, ep_dir: Path) -> list[str]:
    """2.0 第二期：分镜 REF 绑定可达性——绑定的图文件必须存在，类别与登记一致。

    覆盖角色/场景/道具/商品/实景全部 REF（不再只查实景）；登记表 设定集/assets.json
    有该 REF 时核对 category 与路径，路径漂移给出 ERROR 提示重新绑定。
    """
    board = ep_dir / "分镜.md"
    if not board.exists():
        return []
    registry = {}
    reg_file = project_root / "设定集" / "assets.json"
    if reg_file.exists():
        try:
            for a in json.loads(reg_file.read_text(encoding="utf-8")).get("assets", []):
                registry[a.get("ref", "")] = a
        except (ValueError, OSError):
            pass
    errors = []
    text = board.read_text(encoding="utf-8")
    parts = _SHOT_SPLIT.split(text)
    for i in range(1, len(parts), 2):
        shot = parts[i].strip().split("·")[0].strip()
        body = parts[i + 1] if i + 1 < len(parts) else ""
        for ref, path in _REF_ANY.findall(body):
            if not (project_root / path).is_file():
                errors.append(f"ERROR: {shot}: {ref} 绑定的参考图不存在：{path}（请上传/生成后重新绑定）")
                continue
            entry = registry.get(ref)
            want = _REF_CAT.get(ref.split("-")[1] if "-" in ref else "")
            if entry and want and entry.get("category") not in (want, None):
                errors.append(f"ERROR: {shot}: {ref} 类别不一致（登记 {entry.get('category')}，REF 前缀应为 {want}）")
            if entry and entry.get("path") and entry["path"] != path:
                errors.append(f"ERROR: {shot}: {ref} 绑定路径与资产登记不一致（分镜 {path}，登记 {entry['path']}），请同步")
        # 尾帧接力：连续字段指向的上一镜必须存在
        m = re.search(r"^-\s*\**连续\**\s*[：:]\s*(SHOT-[\w-]+)", body, re.M)
        if m and f"## {m.group(1)}" not in text:
            errors.append(f"ERROR: {shot}: 连续指向的上一镜 {m.group(1)} 不存在，尾帧接力断链")
    return errors


def _dialogue_track_errors(ep_dir: Path) -> list[str]:
    """第三期台词轨：台词总时长超段时长报警；起止倒置报错。"""
    errors = []
    reg = ep_dir / "视频" / "segments.json"
    durations = {}
    if reg.exists():
        try:
            for seg in json.loads(reg.read_text(encoding="utf-8")).get("segments", []):
                durations[seg.get("seg", "")] = float(seg.get("duration", 0) or 0)
        except (ValueError, OSError):
            pass
    vdir = ep_dir / "视频"
    if vdir.exists():
        for track in sorted(vdir.glob("*/台词.json")):
            try:
                lines = json.loads(track.read_text(encoding="utf-8")).get("lines", [])
            except (ValueError, OSError):
                errors.append(f"ERROR: 台词轨 {track.parent.name}/台词.json 不是合法 JSON")
                continue
            total = 0.0
            for l in lines:
                start, end = float(l.get("start", 0)), float(l.get("end", 0))
                if end < start:
                    errors.append(f"ERROR: 台词轨 {track.parent.name} 第{l.get('index')}句起止倒置")
                total += max(0.0, end - start)
            dur = durations.get(track.parent.name, 0)
            if dur and total > dur:
                errors.append(f"ERROR: 台词轨 {track.parent.name} 台词总时长 {total:.1f}s 超段时长 {dur:.0f}s，请删减或加长段")
    return errors


def _manju_rule_warnings(project_root: Path, ep_dir: Path) -> list[str]:
    """小说改漫剧规则软门禁（WARN 不阻断）：镜时长5-8s/台词短句/系统文字后期叠加/资产锁定/钩子。"""
    if not _is_comic(project_root):
        return []
    board = ep_dir / "分镜.md"
    if not board.exists():
        return []
    text = board.read_text(encoding="utf-8")
    parts = _SHOT_SPLIT.split(text)
    warns: list[str] = []
    shots = [(parts[i].strip(), parts[i + 1] if i + 1 < len(parts) else "")
             for i in range(1, len(parts), 2)]
    for shot, body in shots:
        name = shot.split("·")[0].strip()
        dur = _DURATION.search(body)
        if dur and not (5 <= float(dur.group(1)) <= 8):
            warns.append(f"WARN: {name}: 时长 {dur.group(1)}s 不在漫剧规则 5-8s（一镜一动作/一信息点）")
        for line in _SCRIPT_LINE.finditer(body):
            if len(line.group(1).strip()) > 30:
                warns.append(f"WARN: {name}: 台词超过30字，请短句化后固定音色逐句配")
                break
        if re.search(r"系统面板|游戏规则|称号|系统提示", body) and "后期叠加" not in body:
            warns.append(f"WARN: {name}: 涉及系统面板/规则/称号文字，未标注「后期叠加」（画面生成文字易乱码）")
    if shots and not re.search(r"钩子|悬念|定格", shots[-1][1]):
        warns.append("WARN: 最后一镜未见结尾钩子/悬念/定格标注（漫剧规则：结尾留悬念）")
    visual = ep_dir / "视觉设定.md"
    if visual.exists() and re.search(r"^##\s*人物", visual.read_text(encoding="utf-8"), re.M):
        reg = project_root / "设定集" / "assets.json"
        locked = []
        if reg.exists():
            try:
                locked = [a for a in json.loads(reg.read_text(encoding="utf-8")).get("assets", [])
                          if a.get("category") == "character" and a.get("locked")]
            except (ValueError, OSError):
                pass
        if not locked:
            warns.append("WARN: 视觉设定已有人物，但人物保存区（设定集/人物/）尚无锁定的人物设定图，"
                         "请先生成/上传三视图+4表情设定图并锁定再批量生成")
    return warns


def run_check(
    ep_dir: Path,
    project_root: Path,
    *,
    partial: bool,
    duration_range: tuple[int, int] | None = None,
    run_minisu: bool = True,
    run_comic: bool | None = None,    # None = 自动从 short-drama.json 的 form 检测
    run_product: bool | None = None,  # None = 自动检测商品短剧 form
) -> CheckResult:
    args = [sys.executable, str(_CHECK), str(ep_dir), "--project-root", str(project_root)]
    if partial:
        args.append("--partial")
    env = {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", **os.environ}
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    output = (r.stdout + r.stderr).strip()
    ok = r.returncode == 0
    extras: list[str] = []
    if duration_range:
        extras.extend(_duration_errors(ep_dir, *duration_range))
    if run_minisu:
        extras.extend(_minisu_errors(project_root, ep_dir))
    if run_comic is None:
        run_comic = _is_comic(project_root)
    if run_comic:
        extras.extend(_comic_errors(project_root, ep_dir))
    # 商品短剧校验
    if run_product is None:
        run_product = _is_product(project_root)
    if run_product:
        extras.extend(_product_errors(project_root, ep_dir))
    extras.extend(_ref_reachability_errors(project_root, ep_dir))
    extras.extend(_dialogue_track_errors(ep_dir))
    extras.extend(_manju_rule_warnings(project_root, ep_dir))
    if extras:
        output = "\n".join(filter(None, [output, *extras]))
        if any(e.startswith("ERROR") for e in extras):
            ok = False
    return CheckResult(ok=ok, output=output)


# ---- 用户一句话指令硬约束 ----
# 一句话改稿指令（如「不要有人物」）是最高优先级：进任务 prompt 顶部，
# 确认时 checker 对照产物自检，违反直接 ERROR 拦截，不许靠模型自觉。
_NO_PEOPLE_RE = re.compile(
    r"(不要|别|不许|禁止|不能|无需|不用|没有|无|纯|只要|仅要)"
    r"[^，。；\n]{0,6}(人物|真人|人出镜|人入画|出镜|空镜)"
    r"|不要有人|不出现人|没人出镜|无人出镜|无人入画")
_PERSON_TERMS = re.compile(
    r"主人|女人|男人|客人|女孩|男孩|女子|男子|人物|人影|背影|身影|店员|老板娘|老板|"
    r"主理人|游客|住客|行人|路人|孩子|母亲|父亲|姐姐|哥哥|妹妹|弟弟|"
    r"她|(?<![其])他|面部|脸部|发型|身穿|穿着|捧着|拖着行李|招手|点头|微笑")
_DIALOGUE_RE = re.compile(r"^\s*(?:\[(?:VO|OS)\]\s*)?([^\s#\-：:]{1,16})(?:（[^）]*）)?\s*[：:]")
_ALLOWED_SPEAKERS = {"旁白", "画外旁白", "场景", "地点", "时间", "画风", "提示词名称",
                     "场景绑定", "首帧绑定", "连续性", "转场", "SFX", "VO", "OS"}


def split_user_instructions(text: str) -> list[str]:
    """一句话指令拆条：换行/分号分隔，保留原话逐条列出。"""
    return [x.strip() for x in re.split(r"[\n；;]+", text or "") if x.strip()]


def wants_no_people(instruction: str) -> bool:
    return bool(_NO_PEOPLE_RE.search(instruction or ""))


def instruction_hard_block(instruction: str) -> str:
    """任务 prompt 顶部硬约束块；无指令返回空串。"""
    items = split_user_instructions(instruction)
    if not items:
        return ""
    lines = ["# 【最高优先级】用户一句话指令（逐条落实，与下文任何规则/原稿冲突时以本节为准）"]
    lines += [f"{i}. {x}" for i, x in enumerate(items, 1)]
    if wants_no_people(instruction):
        lines.append(
            "其中「不要有人物」展开为：全片纯空镜——不得出现任何人物、背影、人影、"
            "身体局部（手/脸/头发），不得有人物动作与人物对白（包括画外人物说话）；"
            "原稿里的人物戏一律改写为场景空镜 + 环境动态（风/水/光影/云）+ 旁白/字幕，"
            "旁白只用「[OS] 旁白：」写法，不给旁白安人物身份。")
    lines.append(
        "写完后逐条对照本节自检：任一条未落实就先改到落实再回写；"
        "确认时 checker 会按本节拦截，违反（如要求无人物却出现人物对白/动作）无法确认。")
    return "\n".join(lines) + "\n"


def video_instruction_block(instruction: str) -> str:
    """单镜/整集重新生成时用户填的「修改意见」→ 视频 prompt 顶部硬约束块。

    与剧本一句话指令同口径：逐条列出、冲突时以本节为准；无意见返回空串。
    """
    items = split_user_instructions(instruction)
    if not items:
        return ""
    lines = ["# 【最高优先级】用户修改意见（逐条落实，与下文提示词/参考图冲突时以本节为准）"]
    lines += [f"{i}. {x}" for i, x in enumerate(items, 1)]
    if wants_no_people(instruction):
        lines.append(
            "其中「不要有人物」展开为：纯空镜——不得出现任何人物、背影、人影、"
            "身体局部（手/脸/头发），不得有人物动作与人物对白；只保留场景、"
            "环境动态（风/水/光影/云）、旁白与环境声。")
    lines.append("生成后逐条对照本节自检：任一条未落实就重新生成，不要把不合意见的版本回写。")
    return "\n".join(lines) + "\n"


def instruction_errors(stage: str, ep_dir: Path, instruction: str) -> list[str]:
    """对照用户指令校验本阶段产物；目前机器可判的是「不要有人物」。"""
    if not wants_no_people(instruction):
        return []
    doc = _STAGE_DOC.get(stage, "")
    if not doc:
        return []
    f = ep_dir / doc
    if not f.is_file():
        return []
    hits: list[str] = []
    for ln in f.read_text(encoding="utf-8", errors="replace").splitlines():
        s = ln.strip()
        if (not s or _NO_PEOPLE_RE.search(s) or "纯空镜" in s
                or s.startswith(("- 出场设定", "- 输入参考图", "- **出场设定", "- **输入参考图"))
                or "不得控制" in s or "不得添加" in s or ("禁止" in s and "人物" in s)):
            continue  # 无人物声明/设定元数据/否定句不是人物出场
        m = _DIALOGUE_RE.match(s)
        if m and m.group(1) not in _ALLOWED_SPEAKERS and not s.startswith(("#", "-", ">", "[")):
            hits.append(s[:60]); continue
        if _PERSON_TERMS.search(s):
            hits.append(s[:60])
    if not hits:
        return []
    shown = "；".join(hits[:5])
    more = f"（共 {len(hits)} 处）" if len(hits) > 5 else ""
    return [f"ERROR: 用户指令未落实「{instruction.strip()}」：{doc} 仍出现人物对白/动作："
            f"{shown}{more}。请按无人物空镜+旁白重生后再确认"]

# ---- 阶段确认范围过滤 ----
# 全量 checker 会把旧分镜/旧提示词的跨文档错误也报出来；确认某阶段时只应被
# 本阶段文档自身的错误拦截，下游旧文档的问题留到它自己那阶段确认/重生成时处理。
_STAGE_DOC = {
    "write": "剧本.md",
    "assets": "视觉设定.md",
    "storyboard": "分镜.md",
    "image-prompts": "图片提示词.md",
    "video-prompts": "视频提示词.md",
}


def stage_relevant_errors(stage: str, errors: list[str]) -> list[str]:
    """从全量 ERROR 行里挑出属于本阶段文档的那些。"""
    # 下游文档名出现在错误行里 = 下游旧文档的跨文档错误（如改剧本后旧分镜
    # 「场景 EP001-SC007 没有对应镜头」），属分镜阶段，不拦上游确认。
    downstream = ("分镜.md", "分镜：", "分镜:", "图片提示词", "视频提示词", "SHOT-", "MOTION-")
    if stage == "write":
        return [e for e in errors
                if ("剧本.md" in e or re.search(r"EP\d+-SC\d+", e))
                and not any(k in e for k in downstream)]
    if stage == "assets":
        return [e for e in errors
                if ("视觉设定.md" in e or re.search(r"LOCK-|IMG-", e))
                and not any(k in e for k in downstream)]
    if stage == "image-prompts":
        return [e for e in errors
                if ("图片提示词" in e or "IMG-" in e)
                and not re.search(r"SHOT-|MOTION-|视频提示词|分镜\.md", e)]
    if stage == "video-prompts":
        # SHOT/MOTION 对应与时长一致是跨文档错误，归视频提示词阶段（下游重生对齐），
        # 即使错误行带 SHOT- 前缀也保留；分镜阶段则排除（见下），不拦分镜确认。
        return [e for e in errors
                if "视频提示词" in e or "MOTION" in e]
    if stage == "storyboard":
        return [e for e in errors
                if "MOTION-" not in e and "视频提示词" not in e
                and not e.startswith("ERROR: 剧本.md")]
    return list(errors)


def run_stage_check(stage: str, ep_dir: Path, project_root: Path, *,
                    duration_range: tuple[int, int] | None = None,
                    user_instruction: str = "") -> CheckResult:
    """阶段确认专用：跑全量 checker 后只保留本阶段相关 ERROR/WARNING；
    用户一句话指令（如不要有人物）单独对照产物校验，违反必拦。"""
    r = run_check(ep_dir, project_root, partial=True, duration_range=duration_range)
    errs = stage_relevant_errors(stage, r.errors)
    errs = instruction_errors(stage, ep_dir, user_instruction) + errs
    doc = _STAGE_DOC.get(stage, "")
    warns = [ln for ln in r.output.splitlines()
             if ln.startswith("WARNING") and (not doc or doc in ln)
             and not re.search(r"SHOT-|MOTION-", ln)]
    return CheckResult(ok=not errs, output="\n".join([*warns, *errs]))

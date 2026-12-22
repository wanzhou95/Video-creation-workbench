"""漫剧新流程③段提示词：系统规划/简报/校验/状态（复用 pd_segments）。

文档与商品③同格式（剧集/EP00X/视频提示词.md，上传清单图N=文件名
+ 代码块），供④设定图/⑤逐段生成复用同一解析。漫剧资产只有
人物/场景/道具：无产品图、无广告段，简报与技能明示排除商品专属。
系统规划 plan_segment_dialogues 按②台词量+情绪语速确定性分配
（单段 5–28s、总时长是台词自然结果不是配额），模型只填分镜；
完整性闸门与商品③同口径（台词逐句覆盖/重复/语速/段头分镜一致/
出镜必挂对应造型/图≤10·视频≤5·音频≤5），确定性问题落盘前由
pd_segments 现成修复函数处理，修复说明进 warnings 横幅可报告。
"""
from __future__ import annotations

import re

from . import manju_adapt as _ma
from . import pd_script, pd_segments, styles
from .pd_common import _backup_doc_version

STAGE = "manju-segments"
DOC_NAME = "视频提示词.md"
MODEL = "seedance-2.5"   # 与商品③同目标模型口径（引用词/上限/段长）


def ep_id(episode: int) -> str:
    return _ma.ep_id(episode)


def adapt_text(p, ep: str) -> str:
    f = p.ep_dir(ep) / _ma.ADAPT_NAME
    return f.read_text(encoding="utf-8", errors="replace") \
        if f.is_file() else ""


def doc_text(p, ep: str) -> str:
    f = p.ep_dir(ep) / DOC_NAME
    return f.read_text(encoding="utf-8", errors="replace") \
        if f.is_file() else ""


def adapt_status(p, episode: int) -> tuple[str, list[str]]:
    """②状态（missing/done/incomplete，与②页面同口径）+ 校验错误。"""
    ep = ep_id(episode)
    text = adapt_text(p, ep)
    if not text.strip():
        return "missing", [f"{ep} 还没有②改编剧本"]
    try:
        source = _ma.episode_slice(p, episode)["slice_text"]
    except ValueError:
        source = ""
    val = _ma.validate_adapted(source, text)
    # 原文版本标记：本集原文在②之后被修改 → ②过期，③生成闸门拦截
    from . import manju_source as _msrc
    changed_at, changed_version = _msrc.source_changed_at(p, episode)
    adapt_f = p.ep_dir(ep) / _ma.ADAPT_NAME
    if changed_at and adapt_f.is_file() \
            and changed_at > adapt_f.stat().st_mtime + 1:
        return "stale", [f"原文 v{changed_version} 修改了本集，"
                         "②改编稿是旧原文版本，先回②重新改编"] \
            + val["errors"]
    return ("done" if val["ok"] else "incomplete"), val["errors"]


def adapt_gate_error(p, episode: int) -> str | None:
    """③生成前置：该集②未完成明确报错引导回②，不建任务不计费。"""
    cfg = p.manju_drama() or {}
    if cfg.get("flow") != "manju10":
        return "该项目不是漫剧新流程项目，③段提示词只对漫剧新流程开放"
    selected = cfg.get("selected_episodes") or []
    if episode not in selected:
        return (f"{ep_id(episode)} 未在①勾选（已勾选 {selected or '无'}）："
                "先回①分集清单勾选 1–2 集，再生成③")
    status, errors = adapt_status(p, episode)
    if status == "missing":
        return (f"还缺{ep_id(episode)}②改编剧本：先去②生成/保存改编剧本"
                "（台词逐句覆盖校验通过），再生成③段提示词")
    if status == "stale":
        return (f"{ep_id(episode)}②改编剧本已过期（原文已修改）："
                + "；".join(errors[:3])
                + "。先回②按新原文重新改编，再生成③")
    if status != "done":
        return (f"{ep_id(episode)}②改编剧本未完成（校验未过）："
                + "；".join(errors[:3])
                + "。先回②续写补齐/手动修正到校验通过，再生成③"
                  "（③台词对账以②为准，②缺句③必然缺句）")
    return None


def characters(p, ep: str) -> dict:
    """人物名册：本集②人物表 + 项目级共享人物表（共享手动定版优先）。"""
    merged = dict(pd_script.parse_character_table(adapt_text(p, ep)))
    shared = p.resolve(_ma.CHARACTER_REL)
    if shared.is_file():
        for name, info in pd_script.parse_character_table(
                shared.read_text(encoding="utf-8",
                                 errors="replace")).items():
            merged[name] = info
    return merged


def segment_plan(p, ep: str) -> dict:
    """系统分段规划：②台词量+情绪语速分配，总时长为结果非配额。"""
    text = adapt_text(p, ep)
    if not text.strip():
        return {"segments": [], "segment_count": 0,
                "total_budget_seconds": 0, "dialogue_lines": 0,
                "dialogue_chars": 0, "mode": "full"}
    return pd_segments.plan_segment_dialogues(text, 0)


def instruction(p, ep: str) -> str:
    cfg = p.manju_drama() or {}
    return (cfg.get("segment_instructions") or {}).get(ep, "") or ""


def _missing_strings(cov: dict, cap: int = 100) -> list[str]:
    return [(f"{m['speaker']}：{m['text']}" if m.get("speaker")
             else m["text"]) for m in (cov.get("missing") or [])[:cap]]


def _dialogue_payload(cov: dict) -> dict:
    return {"covered": cov.get("covered_lines") or 0,
            "total": cov.get("total_lines") or 0,
            "missing": _missing_strings(cov)}


def validate_doc(adapt: str, text: str, chars: dict | None = None,
                 *, strict: bool = True) -> dict:
    """③文档校验（与商品③同闸门，资产口径人物/场景/道具）。

    errors 非空即未完成：台词缺句/重复/段号缺口乱序/单段超
    5–28s/段头分镜不一致/出镜漏挂错造型/参考超上限/语速压缩。
    warnings 可人工放行：语速拖延/高相似/负向缺失/上限取舍/
    可确定性修复项。strict=False（续写旧文档）漏挂只警告，
    与商品③续写口径一致；超上限恒 error。
    """
    parsed = pd_segments.parse_segment_prompts(text or "")
    segs = parsed.get("segments") or []
    plan = pd_segments.plan_segment_dialogues(adapt or "", 0) \
        if (adapt or "").strip() else {"total_budget_seconds": 0}
    comp = pd_segments.segment_completeness(
        parsed, float(plan.get("total_budget_seconds") or 0) or 1,
        MODEL, characters=chars, script_text=adapt or "")
    cov = comp["dialogue_coverage"]
    errors: list[str] = []
    warnings: list[str] = []
    if segs:
        errors.extend(pd_segments.validate_segments(
            parsed, MODEL, strict_duration_range=True,
            require_mounts=strict, characters=chars,
            script_text=adapt or ""))
        declared = sorted({s.get("declared_index") or s["index"]
                           for s in segs})
        if declared and declared[0] != 1:
            errors.append(
                f"段号从段{declared[0]}起、缺段1–{declared[0] - 1}："
                "③段号须从段1连续，续写只补缺失段号")
        if comp["missing_scenes"]:
            errors.append(
                "场次未覆盖：②场"
                + "、".join(str(n) for n in comp["missing_scenes"])
                + "在③没有对应段，续写只补缺失场次/台词")
        if comp["duplicate_segments"]:
            errors.append(
                "段号重复条目：" + "、".join(comp["duplicate_segments"])
                + "（每段号只保留一版，清理重复段后再确认）")
        # 语速压缩（讲太快）判未完成；拖延只警告（镜内含动作反应）
        speech = pd_segments.speech_rate_report(parsed)
        for x in speech["compressed"]:
            errors.append(x["message"])
        for x in speech["dragged"][:10]:
            warnings.append(x["message"])
        if speech["anchor_warning"]:
            warnings.append(speech["anchor_warning"]["message"])
        if speech["unverifiable_segments"]:
            warnings.append(
                "语速无法校验（无分镜时间戳）："
                + "、".join(speech["unverifiable_segments"][:10]))
        for g in comp["duplicate_bodies"]["similar_pairs"][:5]:
            warnings.append(
                "段正文高度相似（可人工放行）："
                + "=".join(g["segments"])
                + f" 相似度{g['similarity']:.0%}")
        for g in comp["duplicate_dialogues"]["similar_pairs"][:5]:
            warnings.append(
                "段台词高度相似（可人工放行）："
                + "=".join(g["segments"])
                + f" 相似度{g['similarity']:.0%}")
        if comp["negative_missing_segments"]:
            warnings.append(
                "缺每段负向行（系统生成/⑤提交会自动补齐）："
                + "、".join(comp["negative_missing_segments"][:10]))
        for x in comp["mount_tradeoff_items"][:10]:
            warnings.append(
                f"{x['label']} 出镜「{x['name']}」因参考图上限取舍未挂"
                "（已达10张，优先主出镜人物+场景；拆段可补挂）")
        if not strict and comp["mount_missing_items"]:
            warnings.append(
                "出镜漏挂（续写旧文档只提示，生成新段须补挂）："
                + "；".join(f"{x['label']}「{x['name']}」"
                            for x in comp["mount_missing_items"][:10]))
        for m in comp["duration_mismatches"]:
            if not m["blocking"]:
                warnings.append(m["message"])
    # 去重保序（validate 与 completeness 可能重复报同一问题）
    errors = list(dict.fromkeys(errors))
    warnings = [w for w in dict.fromkeys(warnings) if w not in errors]
    return {"ok": bool(segs) and not errors, "errors": errors,
            "warnings": warnings, "parsed": parsed,
            "completeness": comp, "coverage": cov,
            "dialogue": _dialogue_payload(cov),
            "segment_count": len(segs),
            "total_seconds": float(parsed.get("total_seconds") or 0),
            "diagnosis": parsed.get("diagnosis") or ""}


def repair_notes(plan: dict) -> list[str]:
    """确定性修复说明（横幅可报告：修了什么逐项明示）。"""
    bits = []
    for sp in plan.get("splits") or []:
        bits.append(f"{sp['label']} {sp['from_seconds']:g}s 已按分镜边界拆为"
                    + "+".join(f"{x:g}s" for x in sp["to_seconds"]))
    if plan.get("order_sorted"):
        bits.append("段块已按段号排序")
    if plan.get("deduped_uploads"):
        bits.append("上传素材重复文件名已去重："
                    + "、".join(x["label"]
                                for x in plan["deduped_uploads"]))
    if plan.get("negatives_filled"):
        bits.append("缺负向已系统补齐："
                    + "、".join(plan["negatives_filled"]))
    if plan.get("speech_timing_fixed"):
        bits.append("拖延/压缩镜已缩扩镜重排："
                    + "、".join(x["label"]
                                for x in plan["speech_timing_fixed"]))
    if plan.get("header_synced"):
        bits.append("段头起止已按分镜累计同步："
                    + "、".join(x["label"]
                                for x in plan["header_synced"]))
    if plan.get("mounts_fixed"):
        bits.append("出镜漏挂已补挂："
                    + "、".join(f"{x['label']}{x['name']}"
                                for x in plan["mounts_fixed"]))
    if plan.get("renumbered"):
        bits.append("段号已顺序重排")
    if plan.get("dropped_duplicate_dialogue"):
        bits.append("台词完全重复的超出段已去重：段"
                    + "、段".join(str(n) for n in
                                  plan["dropped_duplicate_dialogue"]))
    return bits


def repair_text(text: str, adapt: str, chars: dict | None = None,
                only_labels: set | None = None) -> tuple[str, dict]:
    """落盘前确定性修复（dedupe/repair/fix mounts 现成函数组合）。

    先 dedupe 重复段号/占位行，再 repair（超限拆分/排序/去重
    上传/补负向/语速重排/段头同步/补挂/重复台词去重）。
    """
    deduped, dinfo = pd_segments.dedupe_segment_text(text or "")
    fixed, plan = pd_segments.repair_segment_format_text(
        deduped, renumber=False, script_text=adapt or "",
        drop_duplicate_dialogue=True, characters=chars,
        only_labels=only_labels)
    plan = dict(plan)
    plan["deduped_entries"] = dinfo["removed_entries"]
    plan["placeholder_removed"] = dinfo["placeholder_removed"]
    if dinfo["removed_entries"] or dinfo["placeholder_removed"]:
        plan["changed"] = True
    return fixed, plan


def completeness_errors(p, ep: str, *, strict: bool = True) -> list[str]:
    """引擎/Muse 确认同闸门：先确定性修复落盘，再校验。

    修复只在无 blocked 且台词字数不减少时写回（旧版备份历史/）；
    取消不回滚语义由调用方保证（已落盘内容保留）。
    """
    f = p.ep_dir(ep) / DOC_NAME
    if not f.is_file() or not f.read_text(
            encoding="utf-8", errors="replace").strip():
        return [f"目标文档 {DOC_NAME} 不存在或为空"]
    adapt = adapt_text(p, ep)
    chars = characters(p, ep)
    text = f.read_text(encoding="utf-8", errors="replace")
    fixed, plan = repair_text(text, adapt, chars)
    if plan["changed"] and not plan["blocked"] and fixed != text:
        _backup_doc_version(p, f)
        f.write_text(fixed, encoding="utf-8")
        text = fixed
    return validate_doc(adapt, text, chars, strict=strict)["errors"]


def format_block(plan: dict) -> str:
    """③硬格式（与商品③同结构，排除产品图/广告段）。"""
    from .pd_video import UNIVERSAL_NEGATIVE, ref_limits
    limits = ref_limits(MODEL)
    return f"""# 【硬格式·段提示词】目标模型 Seedance 2.5，逐段套用以下结构，写完自检
系统规划共 {plan.get('segment_count') or 0} 段、总时长约 {float(plan.get('total_budget_seconds') or 0):g} 秒（台词量+情绪语速的自然结果，不是配额）；单段严格 5–28 秒内自由拉长/缩短（台词密集段拉长到 18–28 秒，稀疏段缩短到 5–8 秒，禁止默认12s锚定）。
{pd_segments.DIALOGUE_RULE_BLOCK}
漫剧无商品植入：没有产品图、没有广告段、没有铺垫段；资产只有人物/场景/道具，禁止写产品包装图、_ref_product.png、广告植入标记。

文件头先写英文通用负向词（每段生成都带入）：
## 通用负向词（每段都带）
```
{UNIVERSAL_NEGATIVE}
```

每段格式（段号从 1 连续；段头秒数=本段生成时长=分镜最大结束秒、起止跨度与段头秒数一致，起止时间码按任务卡累计写）：
## 段 1｜场 1｜<场景名> · <本段标题>｜0:00–0:18｜18s｜6分镜
**上传素材**：图片 1 = `s1_<场景名>.jpg`（场景首帧）、图片 2 = `01_<人物名>.jpg`（<人物名>人物图，三视图+人脸同图）
（参考素材每段硬上限：图片最多 {limits['image']} 张、视频 {limits['video']} 条、音频 {limits['audio']} 条，生成时就数清；图片1 固定场景首帧，其后按出场顺序排人物/道具；同一素材全片同一文件名：人物 `01_<名>.jpg`（多造型 `01_<名>_<造型>.jpg`）、场景 `s<场号>_<场景名>.jpg`、道具 `<道具名>.jpg`）

```
<整体描述：按画风定版写场景、时间光线、色调。本段秒数按台词量定，分镜数按节拍定，节奏…>
人物形象参考图片2（<人物名>三视图+人脸锁脸锁服装），场景参考图片1。<人物名>造型：<本段当前造型阶段，与人物图文件名造型段一致>。
分镜1（0-3s）：<景别，机位，画面动作，情绪：平静叙事，人物说："台词原文">
分镜2（3-6s）：<情绪标注+台词原文，镜时长=字数/情绪语速+停顿+动作>
音效：<环境声/音效；BGM 说明>
风格：<按画风定版：胶片/色调/景深/情绪，全片统一>
负向：{pd_segments.SEGMENT_NEGATIVE_CN}；再按本段时代/画风补充
```

硬规则：
1. 出镜必挂：每段分镜里每个出镜具名人物（含反应镜头、背景、段尾新入场）必须挂对应造型阶段的人物设定图（童年/前期/后期/伪装/十年前/现在等按剧情选，错阶段算漏挂）；台词仅提及不出镜不挂，无名群演不挂；场景首帧每段必挂，关键道具实物出镜（尤其特写）必挂。写每段前先列出镜名单逐镜对清单。
2. 上传素材清单照任务卡系统清单逐字抄（场景+说话人已由系统挂好），反应人物/道具确需新增时接续图号、文件名全片一致且不与清单重复；清单每张图必须在代码块中被引用（图片N）。
3. 人物按造型拆图：每套造型一张人物图（三视图全身+人脸近景同图），每段引用本段当前造型图一张并在代码块标注造型阶段；换场景换穿着切对应造型图，不拿前期服装图生成后期段。
4. 画面内不生成字幕、水印、品牌字样；每段代码块末尾带中文「负向：」行（系统落盘会自动补齐通用负向，模型可只写本段补充）。
5. 长文档分批写：每次 write_file 最多 6 段，第一批 overwrite、后续 append；段号唯一连续紧接上一批（跳号/重号/乱序会被系统拒绝落盘）；续写只 append 缺失段号，已有段禁止重写/重复追加。"""


def build_brief(p, ep: str) -> str:
    """③生成简报（付费引擎与 Muse 队列同源注入）。"""
    cfg = p.manju_drama() or {}
    if cfg.get("flow") != "manju10":
        return ""
    try:
        episode = int(re.sub(r"\D", "", ep) or 0)
    except ValueError:
        episode = 0
    gate = adapt_gate_error(p, episode) if episode else "集号无法识别"
    plan = segment_plan(p, ep)
    shared = _ma.shared_character_table(p)
    shared_note = ""
    if shared["rows"]:
        rows = "；".join(
            f"{r['name']}（{r['age']}，{r['identity']}，造型：{r['look']}）"
            for r in shared["rows"])
        shared_note = (f"\n全剧共享人物表（{_ma.CHARACTER_REL}，"
                       f"{len(shared['rows'])} 人，造型/身份以此为准、"
                       f"跨集复用不得改写）：{rows}")
    style = styles.project_style(p, ep)
    style_note = (f"\n画风定版「{style['name']}」：风格行与整体描述"
                  "按定版画风写，全片统一不得漂移（画风硬约束见简报"
                  "上方注入）。" if style else
                  "\n画风尚未定版：先按②画风推荐口径写，风格行全片统一。")
    instr = instruction(p, ep)
    instr_note = (f"\n【修改意见·最高优先级硬约束】{instr}\n"
                  "与系统规划/台词逐句保留冲突时以修改意见为准，"
                  "并在文件头注明落实方式。" if instr else "")
    return (
        f"【漫剧③段提示词 · {ep}】\n"
        + (f"⚠ 前置未就绪：{gate}\n" if gate else "")
        + f"输入：只读本集②改编剧本 `剧集/{ep}/{_ma.ADAPT_NAME}` 与"
          f"项目级共享人物表 `{_ma.CHARACTER_REL}`（若有）；"
          "不要读其它集改编剧本，不要写其它集文档。\n"
        "任务：把本集②改编剧本拆成逐段视频提示词，写入本集"
        f"《{DOC_NAME}》（与商品③同格式：文件头通用负向 + 逐段段头/"
        "上传素材清单图片N=文件名 + 代码块分镜）。\n"
        "·系统已按②台词量+情绪语速确定性规划段号/秒数/起止时间码/"
        "台词分配/上传清单（见下方任务卡），模型只填画面与分镜："
        "不增删段、不调换台词顺序、不跨段挪句；总时长是台词自然"
        "结果不是配额，禁止为凑时长拖慢/压缩语速、禁止复制已有段。\n"
        "·台词逐句全覆盖②全部对白（含旁白），原文不删不改不合并，"
        "长句只在自然停顿处拆相邻分镜、拼接逐字一致；缺一句即未完成。\n"
        "·漫剧资产=人物/场景/道具：无产品图、无广告段、无铺垫段，"
        "禁止写产品包装/卖点/价格。\n"
        + format_block(plan)
        + "\n" + pd_segments.segment_plan_brief(plan)
        + shared_note + style_note + instr_note)


def episode_state(p, episode: int) -> dict:
    """③单集状态（API 契约字段，过期双向判定）。"""
    ep = ep_id(episode)
    adapt_st, _errs = adapt_status(p, episode)
    adapt = adapt_text(p, ep)
    plan = segment_plan(p, ep)
    f = p.ep_dir(ep) / DOC_NAME
    doc = doc_text(p, ep)
    mtime = int(f.stat().st_mtime) if f.is_file() else None
    warnings: list[str] = []
    if adapt_st != "done":
        warnings.append(
            f"②改编剧本未完成（{adapt_st}）：先回②生成/补齐到校验"
            "通过，再生成③（③台词对账以②为准）")
    base = {"episode": episode, "ep": ep, "adapt_status": adapt_st,
            "instruction": instruction(p, ep), "doc": doc,
            "mtime": mtime,
            "plan": {"segment_count": plan["segment_count"],
                     "total_seconds": float(
                         plan["total_budget_seconds"] or 0),
                     "dialogue_count": plan["dialogue_lines"]}}
    if not doc.strip():
        cov = pd_segments.dialogue_coverage(
            adapt, {"segments": []}) if adapt.strip() else {
            "covered_lines": 0, "total_lines": 0, "missing": []}
        return {**base, "status": "not_started", "stale_reason": "",
                "segment_count": 0, "total_seconds": 0.0,
                "dialogue": _dialogue_payload(cov),
                "warnings": warnings}
    val = validate_doc(adapt, doc, characters(p, ep))
    warnings.extend(val["errors"])
    warnings.extend(val["warnings"])
    # 可确定性修复项进横幅（不静默改手动文档，生成/确认时自动修）
    _fixed, rplan = repair_text(doc, adapt, characters(p, ep))
    notes = repair_notes(rplan)
    if rplan["changed"] and notes:
        warnings.append("系统可确定性修复（生成落盘/Muse确认时自动"
                        "执行，旧版备份历史/）：" + "；".join(notes))
    if rplan["blocked"]:
        warnings.append("确定性修复不了（须重写对应段）："
                        + "；".join(rplan["blocked"][:5]))
    # 过期双向：②或画风晚于③（>1s 防同秒误标）→ stale；
    # ③新于②且校验全过 → complete，不假过期
    stale_reasons = []
    adapt_f = p.ep_dir(ep) / _ma.ADAPT_NAME
    if adapt_f.is_file() and mtime is not None \
            and adapt_f.stat().st_mtime > mtime + 1:
        stale_reasons.append(
            "②改编剧本在③之后更新，③可能与②台词/场次对不上，"
            "请重新生成③或续写补齐")
    style_at = styles.style_changed_at(p)
    if mtime is not None and style_at > mtime + 1:
        stale_reasons.append(
            "画风在③之后切换，③风格描述是旧画风，请重新生成③")
    from . import manju_source as _msrc
    changed_at, changed_version = _msrc.source_changed_at(p, episode)
    if mtime is not None and changed_at > mtime + 1:
        stale_reasons.append(
            f"原文 v{changed_version} 修改了本集，③是旧原文版本，"
            "请先回②重新改编再重新生成③（已有段与视频登记保留）")
    if stale_reasons:
        status = "stale"
    elif val["ok"] and adapt_st == "done":
        status = "complete"
    else:
        status = "incomplete"
    return {**base, "status": status,
            "stale_reason": "；".join(stale_reasons),
            "segment_count": val["segment_count"],
            "total_seconds": val["total_seconds"],
            "dialogue": val["dialogue"],
            "warnings": list(dict.fromkeys(warnings))}


def preview(p, episode: int, text: str) -> dict:
    """手动保存前解析预览（不落盘）：计数/覆盖/可保存判定/诊断。"""
    ep = ep_id(episode)
    adapt = adapt_text(p, ep)
    val = validate_doc(adapt, text or "", characters(p, ep))
    errors = list(val["errors"])
    warnings = list(val["warnings"])
    adapt_st, _ = adapt_status(p, episode)
    if adapt_st != "done":
        warnings.append(
            f"②改编剧本未完成（{adapt_st}）：台词覆盖以现有②对账，"
            "②补齐后③须重新核对")
    existing = len(pd_segments.parse_segment_prompts(
        doc_text(p, ep))["segments"])
    can_save = val["segment_count"] > 0
    if not can_save:
        errors.insert(0, "解析不到段落，未保存："
                      + (val["diagnosis"] or pd_segments.SEGMENT_FORMAT_HINT))
    elif existing and val["segment_count"] * 2 < existing:
        can_save = False
        errors.insert(
            0, f"新文档只有 {val['segment_count']} 段、不足现有 "
               f"{existing} 段半数，疑似粘贴不全/串集，未保存"
               "（确认整集重写请先在③重新生成，或分批补齐）")
    return {"segment_count": val["segment_count"],
            "total_seconds": val["total_seconds"],
            "dialogue": val["dialogue"],
            "warnings": list(dict.fromkeys(warnings)),
            "errors": list(dict.fromkeys(errors)),
            "can_save": can_save,
            "diagnosis": val["diagnosis"] if not val["segment_count"]
            else ""}

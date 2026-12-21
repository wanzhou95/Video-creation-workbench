"""商品短剧工作室（2026-12-14 重构）：约 10 分钟故事性短剧 + 产品广告植入。

五步流程：①剧本来源（参考视频解析/灵感）→ ②商品植入改剧本 →
③按目标模型生成段提示词 → ④设定图 → ⑤逐段视频生成。

本模块是纯逻辑层：模型注册表、段提示词解析/校验、素材提取、段数规划、
参考视频解析（ffprobe/ffmpeg）、段生产 payload 与价格预览。
计费纪律与全站一致：预览不扣费，真实调用必须 confirm=true；
密钥只从 settings（.env）读，绝不落盘/进日志。
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import re
import shutil
import subprocess
import threading
import tempfile
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from . import provider_errors, video_concurrency

from .pd_duration import (  # noqa: F401  转发层：拆分期间六方调用零改动，最后一步删
    AD_WINDOW, COMPRESSION_CONFIRM_RATIO, DEFAULT_TARGET_SECONDS,
    DURATION_MISMATCH_TOLERANCE, SCRIPT_DURATION_TOLERANCE,
    SEGMENT_DEFAULT_SECONDS, SEGMENT_DURATION_MAX, SEGMENT_DURATION_MIN,
    SPEECH_RATES, _CLOCK_RANGE, _EMOTION_KEYWORDS, _HEADER_DUR_TOKEN,
    _HEADER_PLACEHOLDER_RANGE, _HEADER_RANGE_TOKEN, _SCENE_HEAD_FULL,
    _clock_seconds, _duration_block_reason, _duration_range_block_reason,
    _fmt_clock, _fmt_header_clock, _header_clock_parts,
    _line_speech_seconds, _script_annotated_seconds, _seg_mismatch_of,
    allocate_scene_budgets, dialogue_emotion, duration_mismatch_report,
    effective_target_seconds, original_script_seconds, plan_segments,
    platform_seconds, script_header_claimed_seconds, script_scene_blocks,
    segment_duration_mismatch, segment_duration_range,
)

from .pd_segments import (  # noqa: F401  转发层：第2a/2b步搬出，拆分期间调用零改动，最后一步删
    DIALOGUE_DUP_MIN_CHARS, DIALOGUE_RULE_BLOCK, LOOK_TAGS, PLACEHOLDER_RE,
    SEGMENT_FORMAT_HINT, SEGMENT_NEGATIVE_CN, _CODE_BLOCK, _DIALOGUE_SKIP_SPEAKERS,
    _FILE_DOC_WORDS, _GENERIC_ASSET_NAMES, _IMG_EXTS, _LOOK_SUFFIX,
    _MIRROR_SHOT, _PD_SCENE_HEAD, _PRICE_PITCH_RE, _REF_GROUP,
    _REF_LINE, _SEG_HEAD, _SEG_HEAD_BARE, _SEG_HEAD_XIAOJIE,
    _SHOT_LINE, _UPLOAD_ITEM, _UPLOAD_LINE, _alias_visible,
    _asset_display_name, _canonicalize_price_scenes, _clean_dialogue_line, _clean_upload_name,
    _dedupe_reference_lines, _dedupe_uploads_in_block, _fill_segment_negative, _is_file_doc,
    _is_price_pitch_scene, _partition_shots, _plan_segment_uploads, _prompt_template_only,
    _reference_unreferenced_uploads_in_block, _repair_shot_speech_timing, _rewrite_head_tokens, _rewrite_segment_head,
    _scene_name_from_block, _segment_body_normalized, _segment_dialogue_concat, _segment_parse_diagnosis,
    _stem_descriptive, _upload_name_from_prompt, _visible_shot_text, asset_kind,
    cleanup_duplicate_segments, cleanup_placeholder_doc, dedupe_segment_text, dialogue_coverage,
    duplicate_body_report, duplicate_dialogue_report, extract_script_dialogues, extract_segment_dialogues,
    fix_segment_mounts, fix_segment_mounts_text, load_script_text, normalize_dialogue,
    parse_segment_prompts, plan_segment_dialogues, repair_segment_format, repair_segment_format_text,
    segment_completeness, segment_format_issues, segment_mount_report, segment_plan_brief,
    speech_rate_report, strip_placeholder_lines, sync_segment_duration_text, sync_segment_durations,
    validate_segment_batch_plan, validate_segments,
)

from .pd_script import (  # noqa: F401  转发层：第4a步搬出，拆分期间调用零改动，最后一步删
    analyze_reference_video, apply_system_duration_header, character_table_gaps,
    character_table_prompt_part, CHARACTER_TABLE_RULE, character_table_view, FRAME_EST_TOKENS_EACH,
    FRAME_MAX, FRAME_TOTAL_BYTES_MAX, generate_character_table, implant_duration_plan,
    implant_plan_brief, implant_scene_plan, key_plot_coverage, key_plot_points,
    load_character_table, normalize_script_paragraph_seconds, parse_character_table, probe_video,
    product_brief, reference_frame_content, reference_frame_plan, reference_transcript_text,
    render_character_table, replace_script_scene, save_character_table, script_body_stats,
    script_duration_report, SCRIPT_FORMAT_RULE, script_scene_numbers, script_structure_errors,
    system_duration_header, transcribe_reference, validate_implant_batch_plan, _APPEAR_WORDS,
    _CHARACTER_DOCS, _character_section_span, _CHARACTER_SOURCE_LABEL, _CHARACTER_SOURCE_ORDER,
    _character_stale_state_path, _clauses, _clean_cell, _clean_desc, _ffmpeg_bin, _frame_data_url,
    _FUNCTION_WORDS, _HIDDEN_IDENTITY_WORDS, _identity_visual, _IDENTITY_VISUAL_WORDS,
    _NEUTRAL_EXPRESSION, _pending_character_table_task, _personality_expression,
    _register_character, _run, _split_looks, _strip_transient_state, _TRAIT_EXPRESSIONS,
    _transcribe, _TRANSIENT_STATE_WORDS, _TRANSIENT_STRIP, _validate_character_rows,
    _write_reference_outputs,
)

from .pd_assets import (  # noqa: F401  转发层：第4b/4c步搬出，拆分期间调用零改动，最后一步删
    asset_skip_files, assets_status, auto_repair_deterministic, character_prompt_cache,
    cleanup_unreferenced_assets, clear_manual_asset_prompt, custom_asset, delete_asset_image,
    ensure_character_prompts, generate_assets, generate_character_prompts, optional_mounts,
    pick_asset_from_library, redownload_asset, save_character_prompts, save_manual_asset_prompt,
    set_asset_skip, set_segment_mount_optional, summarize_asset_prompt, upload_custom_asset,
    _ANTI_SAMENESS, _assemble_asset_prompt, _asset_image_provider, _ASSET_IMG_EXTS, _ASSET_KINDS,
    _asset_match_keys, _asset_prompt, _asset_prompt_stale, _asset_prompt_state_path,
    _ASSET_SKIP_FILE, _auto_link_library_assets, _backup_asset_file, _character_aspect,
    _character_asset_files, _character_body, _character_prompt_consent,
    _CHARACTER_PROMPT_CONSENT_FILE, _CHARACTER_PROMPT_FILE, _character_prompt_path,
    _character_prompt_source_hash, _clear_manual_prompt, _compose_character_prompt,
    _current_asset_raw, _dedupe_assets_by_file, _ENV_WORDS, _ep_state_json, _final_asset_prompt,
    _FIXED_CLAUSE_MARKERS, _FIXED_SEG_PREFIXES, _garment_consistent, _GARMENT_WORDS, _garments_in,
    _heal_missing_asset, _image_channel_supports_reference, _is_fixed_segment, _KIND_CATEGORY,
    _legacy_full_variable, _library_image_candidates, _library_link_state_path,
    _load_library_links, _load_manual_prompts, _manual_prompt_path, _match_library_image,
    _next_asset_version, _norm_match_key, _OPTIONAL_MOUNTS_FILE, _other_garments, _own_look_desc,
    _pending_character_prompt_task, _PERSON_WORDS, _prompt_hash, _prompt_parts, _PROP_ACTION_WORDS,
    _prop_body_clause, _PROP_BODY_WORDS, _record_asset_prompt, _record_character_prompt_consent,
    _safe_asset_file, _same_face_ref_instruction, _scan_unreferenced_assets, _SCENE_NOUNS,
    _seg_env_line, _seg_style_line, _set_manual_prompt, _split_asset_prompt, _style_dna_text,
    _VERSION_STEM, _write_ep_state_json, _write_manual_prompts,
)

from .pd_video import (  # noqa: F401  转发层：第5a/5b步搬出，拆分期间调用零改动，最后一步删
    CIYUAN_ASPECTS, CiyuanPollUnknownError, CiyuanTransientError,
    REF_AUDIO_HARD_MAX, REF_IMAGE_HARD_MAX, REF_VIDEO_HARD_MAX,
    UNIVERSAL_NEGATIVE, VIDEO_MODELS, build_assets_zip, build_selected_zip,
    ciyuan_payload, create_segment_muse_task, dashscope_host,
    dashscope_payload, default_resolution, model_spec, mount_text_description,
    poll_ciyuan_video, prompt_with_negatives, ref_limits,
    register_segment_version, resume_segment_api, run_ciyuan_video,
    run_segment_api, seedance_payload, segment_download_name, segment_price,
    segments_selected_done, segments_status, select_segment_version,
    selected_download_plan, splice_download_name, splice_segments,
    _ACTUAL_SEC_CACHE, _SEG_REGISTRY_LOCK, _actual_seconds, _ciyuan_image_uri,
    _data_uri, _duplicate_block_reason, _load_seg_registry,
    _poll_and_download, _project_title, _register_segment_version_locked,
    _run_segment_provider, _safe_name_part, _save_seg_registry,
    _seg_registry_path, _select_segment_version_locked,
)


def extract_assets(parsed: dict) -> list[dict]:
    """从全部段的上传素材提取唯一设定图清单（文件名=素材ID），记录出现段。"""
    by_file: dict[str, dict] = {}
    for s in parsed.get("segments") or []:
        for u in s["uploads"]:
            a = by_file.setdefault(u["file"], {
                "file": u["file"],
                "name": _asset_display_name(u["file"], u["name"]),
                "kind": asset_kind(u.get("source") or u["file"],
                                   u["name"]),
                "source": u.get("source") or "", "segments": [],
                "character": u.get("character") or "",
                "look_tag": u.get("look_tag") or ""})
            # 首现名字是编码/通用名、后段给了真名时以后者为准
            if a["name"] in ("", Path(u["file"]).stem,
                             _stem_descriptive(u["file"])) and u["name"] \
                    and u["name"] not in _GENERIC_ASSET_NAMES:
                a["name"] = u["name"]
            if u.get("character") and not a.get("character"):
                a["character"] = u["character"]
                a["look_tag"] = u.get("look_tag") or ""
            if a["kind"] == "character":
                from . import pd_looks as _looks
                base, tag = _looks.normalize_character_name(
                    a.get("character") or a["name"], a["file"])
                if base:
                    a["character"] = base
                    a["look_tag"] = a.get("look_tag") or tag
                    a["name"] = base + (tag or "")
            if s["index"] not in a["segments"]:
                a["segments"].append(s["index"])
    order = {"character": 0, "scene": 1, "prop": 2, "product": 3, "product_use": 4}
    return sorted(by_file.values(), key=lambda a: (order.get(a["kind"], 9), a["file"]))


def segment_format_block(model: str, target_seconds: float = DEFAULT_TARGET_SECONDS) -> str:
    """③段提示词生成硬格式（两套共用注入；按目标模型渲染引用词/上限/段长）。"""
    spec = model_spec(model)
    plan = plan_segments(target_seconds, model)
    limits = ref_limits(model)
    word = spec["ref_word"]
    upload_example = (
        f"**上传素材**：{word} 1 = `s1_<场景名>.jpg`（场景首帧；H3 只支持首帧驱动，"
        "每段只挂这一张，人物/产品靠提示词文字描述一致性）"
        if model == "h3" else
        f"**上传素材**：{word} 1 = `s1_<场景名>.jpg`（场景首帧）、"
        f"{word} 2 = `01_<人物名>_前期.jpg`（<人物名>前期人物图，三视图+人脸同图）")
    return f"""# 【硬格式·段提示词】目标模型 {spec['label']}，逐段套用以下结构，写完自检
全片目标总时长约 {plan['total_seconds']} 秒仅作参考，段数是台词量的
自然结果（规划估算区间 {plan['count_range'][0]}–{plan['count_range'][1]} 段，不是生成指标）；
单段时长由台词量+情绪语速+动作反应决定，严格 {plan['duration_min']:g}–{plan['duration_max']:g} 秒内
自由拉长/缩短（台词密集段拉长到 18–28 秒，稀疏段缩短到 5–8 秒，
禁止默认12s锚定；API 上限 4–30 秒，留余量不贴边）。
段头必须标本段秒数与全片起止时间码。
{DIALOGUE_RULE_BLOCK}
广告/产品段落在全片 60%–70% 时长处（约第 {plan['ad_segment_range'][0]}–{plan['ad_segment_range'][1]} 段），
前面至少 2 处铺垫（人物职业/困境/道具伏笔与产品相关），广告段是剧情解法，之后剧情收尾。

文件头先写英文通用负向词（每段生成都带入，模型无独立负向字段）：
## 通用负向词（每段都带）
```
{UNIVERSAL_NEGATIVE}
```

每段格式（段号从 1 连续；段头秒数=本段生成时长=分镜最大结束秒、起止跨度与段头秒数一致，起止时间码按各段时长累加；三者不一致⑤拦截）：
## 段 1｜场 1｜<场景名> · <本段标题>｜0:00–0:18｜18s｜6分镜（秒数按本段台词量定，示例非固定12s）
{upload_example}
（参考素材每段硬上限：图片最多 {limits['image']} 张、视频 {limits['video']} 条、音频 {limits['audio']} 条，生成时就数清、绝不写需要超限的段；{word}1 固定场景首帧，其后按出场顺序排人物/道具/产品；
产品段把产品图排入清单，文件名 `_ref_product.png`（<产品名>包装），包装以用户上传原图为准不重画）

```
<整体描述：写实电影感短剧，场景，时间光线，色调。本段秒数按台词量定，六个分镜，节奏…>
{"人物形象靠文字描述锁定（外貌/服装/发型逐段一致），场景参考" + word + "1。" if model == "h3" else f"人物形象参考{word}2（<人物名>三视图+人脸锁脸锁服装），场景参考{word}1。<人物名>造型：前期（本段当前造型，与人物图文件名造型段一致）。"}
分镜1（0-3s）：<景别，机位，画面动作，情绪：平静叙事，人物说："台词原文">
分镜2（3-6s）：<情绪标注+台词原文，镜时长=字数/情绪语速+停顿+动作>
分镜3（6-9s）：…
分镜4（9-12s）：…
分镜5（12-15s）：…
分镜6（15-18s）：…（以上仅示例排版，每镜时长逐镜按台词算，不均分、不套12s）
音效：<环境声/音效；BGM 说明>
风格：<胶片/色调/景深/情绪>
负向：{SEGMENT_NEGATIVE_CN}；再按本段时代/画风补充（如二十年前场景加「不要现代物件、不要错误年代道具」，
古装加「不要现代服饰」）
```
（分镜时长逐镜按台词字数/情绪语速+停顿+动作反应算，禁止均分段时长；
段时长=各镜之和。长段多承载台词/动作，短段只承载一个节拍，不硬塞台词。
每段代码块末尾必须带上面这行中文「负向：」，复制单段生成也自带约束。）

硬规则：
1. 单段时长严格 {plan['duration_min']:g}–{plan['duration_max']:g} 秒，由台词量+情绪语速决定，
   禁止默认12s锚定，段头标秒数+起止时间码；分镜时间戳首尾相接不重叠、
   覆盖整段，每镜时长逐镜计算不均分；每镜标注情绪，台词写法
   人物说："台词原文"，说话人必须与画面人物一致；长句拆相邻分镜不改字。
2. 出镜必挂：每段分镜里每个出镜具名人物（含反应镜头、背景、段尾新入场）
   必须挂对应造型阶段的人物设定图（童年/前期/后期/伪装等按剧情阶段选，
   错阶段算漏挂）；台词里仅提及不出镜的人不挂，无名群演不挂。场景首帧
   每段必挂，关键道具/产品实物出镜（尤其特写）必挂。写每段前先列本段
   出镜名单逐个对清单，反应镜头里的人最容易漏、逐镜核对。
   参考素材硬上限图片 {limits['image']} 张/视频 {limits['video']} 条/音频 {limits['audio']} 条：
   出镜必挂与上限冲突时优先主出镜人物+场景+产品，反应/背景人物与小道具
   取舍（或拆段），不得生成需要 {limits['image'] + 1} 张图的段。
   上传素材清单里每张图必须在代码块中被引用（{word}N），引用顺序与清单一致；
   同一素材全片文件名不变（场景 s<场号>_<场景名>.jpg、道具 <名>.jpg）。
   人物按造型拆图：每套造型一张人物图，图内三视图全身（锁服装）+人脸近景（锁脸），
   文件名 01_<名>_<造型>.jpg（单造型 01_<名>.jpg）；
   每段清单引用本段当前造型的人物图一张，代码块标注「<人物名>造型：前期/后期」，
   人物换场景换穿着时切到对应造型图，不要拿前期服装图生成后期段落。
3. 首帧/尾帧接力与参考图互斥：本格式一律用参考图模式，不要写首尾帧要求；
   连贯性靠场景首帧图 + 人物图（三视图+人脸同图）+ 提示词写清承接状态与当前造型服装。
4. 产品信息（名称/卖点/价格）逐字来自用户输入，不编造功效与价格；
   画面内不生成字幕/水印/品牌字样（包装文字以原图为准）。
5. 段号唯一连续且由系统校验分配：每批段号必须紧接上一批
   （跳号/重号/乱序批次会被系统拒绝落盘并明示应写段号，不要
   先写结局段再补中间段）；单段超 {plan['duration_max']:g}s 的批次
   系统会按分镜边界确定性拆成上/下两段（台词逐字保留），
   但不要依赖拆分，写时就把台词分到两段；每段上传素材清单
   同一文件名只能出现一次（重复项系统去重并顺延图号）。
   写完自检：段号连续、每段上传素材图号连续、参考图不超 {limits['image']} 张
   （视频≤{limits['video']} 条/音频≤{limits['audio']} 条）、逐段出镜名单与挂载清单
   一一对应无漏挂无错造型、
   分镜时间戳相接、每段时长在 {plan['duration_min']:g}–{plan['duration_max']:g} 秒内、每段代码块末尾有「负向：」行、
   ②台词逐句全覆盖无缺句、无段正文重复、逐镜语速与情绪档匹配；
   总时长与目标偏差如实呈现不凑数；不合格逐段修正后再回写。
6. 长文档分批写：每次 write_file 最多写 6 段，第一批 overwrite、后续 append，
   直到②台词逐句全覆盖、全部场次覆盖才结束（段数/总时长是自然结果）；
   禁止把历史里的省略/占位说明当正文写入，禁止复制已有段凑时长；
   台词缺失/正文重复时系统会打回续写补缺失台词，不会标完成。
"""


# ------------------------------------------------------------ ④ 设定图
def asset_home(project_root: Path, ep: str = "EP001") -> Path:
    """设定图目录：文件名即素材 ID，与段提示词上传素材清单一一对应。"""
    return project_root / "剧集" / ep / "设定图"


def resolve_asset_path(home: Path, fname: str) -> Path:
    """按资产名找已落盘图：精确名优先，同名不同扩展名也算同一张。

    上传任意文件名图片时按③资产名落盘、扩展名按实际图片
    （提示词写 .png、选的是 .jpg 就存 .jpg），④⑤按 stem 对应，
    不要求用户先改名/转格式。找不到返回精确名路径（缺图口径）。
    """
    exact = home / Path(str(fname)).name
    if exact.is_file():
        return exact
    if home.is_dir():
        for ext in _IMG_EXTS:
            cand = home / (exact.stem + ext)
            if cand.is_file():
                return cand
    return exact


def _prompts_path(project_root: Path, ep: str) -> Path:
    return project_root / "剧集" / ep / "视频提示词.md"


def load_segments(project_root: Path, ep: str = "EP001") -> dict:
    f = _prompts_path(project_root, ep)
    if not f.is_file():
        return {"negative": "", "segments": [], "total_seconds": 0.0}
    return parse_segment_prompts(f.read_text(encoding="utf-8", errors="replace"))


def _record_segment_prompt_history(p, ep: str, index: int, prompt: str,
                                   instruction: str = "",
                                   source: str = "regen") -> list:
    """段提示词版本记录进段版本.json：每次改提示词/带修改意见重生留痕，
    旧提示词可查不丢失（文档旧版另备份 历史/视频提示词_vN.md）。"""
    with _SEG_REGISTRY_LOCK:
        reg = _load_seg_registry(p.root, ep)
        entry = reg.setdefault(str(index), {"versions": [], "selected": 0})
        hist = entry.setdefault("prompt_history", [])
        item = {"prompt": prompt, "instruction": (instruction or "").strip(),
                "source": source,
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S")}
        if hist and hist[-1].get("prompt") == item["prompt"] \
                and hist[-1].get("instruction") == item["instruction"]:
            return hist
        hist.append(item)
        del hist[:-50]
        _save_seg_registry(p.root, ep, reg)
        return hist


def update_segment_prompt(p, ep: str, index: int, prompt: str, *,
                          instruction: str = "",
                          source: str = "edit") -> dict:
    """改单段提示词：只替换该段代码块写回 视频提示词.md（上传素材清单不动）；
    改动前旧文档备份 历史/，新旧提示词进段版本.json 历史。未改动不备份。"""
    f = _prompts_path(p.root, ep)
    if not f.is_file():
        raise ValueError("还没有视频提示词.md，先在节点页生成段提示词")
    prompt = str(prompt or "").strip()
    if not prompt:
        raise ValueError("段提示词不能为空")
    if "```" in prompt:
        raise ValueError("段提示词不能包含 ``` 代码块标记")
    text = f.read_text(encoding="utf-8", errors="replace")
    heads = list(_SEG_HEAD.finditer(text))
    for i, h in enumerate(heads):
        if int(h.group(1)) != index:
            continue
        start, end = h.end(), (heads[i + 1].start() if i + 1 < len(heads) else len(text))
        body = text[start:end]
        m = _CODE_BLOCK.search(body)
        old_prompt = m.group(1).strip() if m else ""
        if old_prompt == prompt:
            _record_segment_prompt_history(p, ep, index, prompt,
                                           instruction, source)
            segs = segments_status(p, ep)["segments"]
            return {"index": index, "prompt": prompt, "changed": False,
                    "backup": "", "segments": segs,
                    "duration_mismatch": _seg_mismatch_of(segs, index)}
        if m:
            body = _CODE_BLOCK.sub(lambda mm: "```text\n" + prompt + "\n```", body, count=1)
        else:
            body = body.rstrip() + "\n\n```text\n" + prompt + "\n```\n"
        backup = _backup_doc_version(p, f)
        f.write_text(text[:start] + body + text[end:], encoding="utf-8")
        if old_prompt:
            _record_segment_prompt_history(p, ep, index, old_prompt, "",
                                           "previous")
        _record_segment_prompt_history(p, ep, index, prompt,
                                       instruction, source)
        segs = segments_status(p, ep)["segments"]
        return {"index": index, "prompt": prompt, "changed": True,
                "backup": backup, "segments": segs,
                "duration_mismatch": _seg_mismatch_of(segs, index)}
    raise ValueError(f"段{index} 不存在")


def _apply_segment_prompt_override(p, ep: str, index: int,
                                   prompt_override, instruction: str = "",
                                   current_prompt: str = "") -> bool:
    """重生确认框改的提示词落盘为该段当前提示词；None=不改（旧调用兼容），
    空串明确报错不静默按旧提示词生成。只填修改意见也留历史。"""
    if prompt_override is None:
        if (instruction or "").strip() and current_prompt:
            _record_segment_prompt_history(p, ep, index, current_prompt,
                                           instruction, "regen")
        return False
    prompt = str(prompt_override or "").strip()
    if not prompt:
        raise ValueError("段提示词不能为空（取消重生则原提示词不变）")
    if current_prompt and prompt == current_prompt.strip():
        _record_segment_prompt_history(p, ep, index, prompt,
                                       instruction, "regen")
        return False
    out = update_segment_prompt(p, ep, index, prompt,
                                instruction=instruction, source="regen")
    return bool(out.get("changed"))


# ------------------------------------------------------------ 重写指定段
# 2026-12-18：尾部段复制凑时长事故后补最小能力——选段范围→按②
# 对应场次+新规则生成候选（付费确认框/Muse¥0队列）→预览台词
# 覆盖/逐段时长/语速/新资产→确认后只替换指定段写回并备份旧版，
# 其余段逐字不动；失败/取消不破坏原文档。
REWRITE_CANDIDATE_FILE = "重写指定段候选.md"


def parse_segment_spec(spec, action: str = "重写") -> list[int]:
    """段范围解析：「37,41-54」/「37、41–54」/列表 → 去重排序段号。"""
    if isinstance(spec, (list, tuple)):
        vals = [int(x) for x in spec]
    else:
        vals = []
        for part in re.split(r"[,，、\s]+", str(spec or "").strip()):
            if not part:
                continue
            m = re.fullmatch(r"(\d+)\s*[-–~]\s*(\d+)", part)
            if m:
                a, b = int(m.group(1)), int(m.group(2))
                if b < a:
                    a, b = b, a
                vals += list(range(a, b + 1))
            elif part.isdigit():
                vals.append(int(part))
            else:
                raise ValueError(f"段范围无法解析：{part}（示例 37,41-54）")
    vals = sorted(set(vals))
    if not vals or vals[0] < 1 or len(vals) > 60:
        raise ValueError(f"请填写要{action}的段范围（示例 37,41-54，"
                         "单次最多60段）")
    return vals


def _segment_block_bounds(text: str) -> list[dict]:
    """段块边界：段标题到下一段/场标题（场标题不吞进上一段）。"""
    events = [(h.start(), "scene", h)
              for h in _PD_SCENE_HEAD.finditer(text)]
    events += [(h.start(), "seg", h) for h in _SEG_HEAD.finditer(text)]
    events += [(h.start(), "seg", h)
               for h in _SEG_HEAD_BARE.finditer(text)]
    events += [(h.start(), "seg", h)
               for h in _SEG_HEAD_XIAOJIE.finditer(text)]
    events.sort(key=lambda x: x[0])
    bounds = [pos for pos, _, _ in events]
    out = []
    for pos, kind, h in events:
        if kind != "seg":
            continue
        end = next((b for b in bounds if b > pos), len(text))
        out.append({"index": int(h.group(1)), "part": h.group(2) or "",
                    "start": pos, "end": end,
                    "block": text[pos:end]})
    return out


def replace_segment_blocks(text: str, candidate_text: str,
                           indices: list[int]) -> str:
    """只替换指定段块，其余段逐字不动。候选段号必须与指定一致。"""
    cand = {b["index"]: b["block"].rstrip() + "\n\n"
            for b in _segment_block_bounds(candidate_text)}
    if sorted(cand) != sorted(indices):
        raise ValueError(
            f"候选段号{sorted(cand)}与指定重写段{sorted(indices)}不一致，"
            "未写回；请重新生成候选（只写指定段、段号不变）")
    blocks = _segment_block_bounds(text)
    have = {b["index"] for b in blocks}
    missing = [i for i in indices if i not in have]
    if missing:
        raise ValueError(f"③里没有段{missing}，无法重写；先核对段范围")
    out = text
    for b in sorted(blocks, key=lambda x: x["start"], reverse=True):
        if b["index"] in cand:
            out = out[:b["start"]] + cand[b["index"]] + out[b["end"]:]
    return out


def _rewrite_report(p, ep: str, indices: list[int],
                    candidate_text: str) -> dict:
    """候选合并后报告：覆盖率/逐段时长语速/重复/新资产（不写盘）。"""
    f = _prompts_path(p.root, ep)
    text = f.read_text(encoding="utf-8", errors="replace") \
        if f.is_file() else ""
    merged = replace_segment_blocks(text, candidate_text, indices)
    parsed = parse_segment_prompts(merged)
    cfg = p.product_drama() or {}
    script = load_script_text(p.root, ep)
    _dur = effective_target_seconds(cfg, script)
    comp = segment_completeness(
        parsed, _dur["seconds"], "seedance-2.5",
        characters=load_character_table(p.root, ep)["characters"],
        script_text=script, duration_source=_dur)
    old_assets = {a["file"] for a in
                  extract_assets(parse_segment_prompts(text))}
    new_assets = [a for a in extract_assets(parsed)
                  if a["file"] not in old_assets]
    speech = speech_rate_report(parsed)
    rows = []
    for s in parsed["segments"]:
        if s["index"] in indices:
            sp = speech["per_segment"].get(s["index"]) or {}
            rows.append({"index": s["index"], "label": s["label"],
                         "duration": s["duration"],
                         "dialogue_chars": sp.get("chars", 0),
                         "implied_rate": sp.get("implied_rate"),
                         "suggested_seconds":
                             sp.get("suggested_seconds")})
    return {"indices": indices, "merged_text": merged,
            "completeness": comp, "segments": rows,
            "total_seconds": parsed["total_seconds"],
            "new_assets": new_assets,
            "new_asset_cost_note": (
                f"新增{len(new_assets)}个资产需④生图，Seedream约"
                f"¥{len(new_assets) * 0.12:.2f}（估算）/Muse ¥0"
                if new_assets else "复用现有资产，不新增生图费用"),
            "existing_mtime": int(f.stat().st_mtime) if f.is_file() else 0}


def _rewrite_instruction(p, ep: str, indices: list[int],
                         instruction: str = "") -> str:
    f = _prompts_path(p.root, ep)
    text = f.read_text(encoding="utf-8", errors="replace") \
        if f.is_file() else ""
    parsed = parse_segment_prompts(text)
    assets = extract_assets(parsed)
    script = load_script_text(p.root, ep)
    _dur = effective_target_seconds(p.product_drama() or {}, script)
    comp = segment_completeness(
        parsed, _dur["seconds"], "seedance-2.5",
        script_text=script, duration_source=_dur)
    missing = comp["dialogue_coverage"]["missing"]
    return (
        f"重写指定段：只重写段{indices}，段号不变，只输出这些段的"
        "完整段块（段标题+上传素材清单+代码块），不要输出其它段、"
        "不要文件头。依据②《剧本.md》对应场次（缺失台词/场次优先"
        "覆盖），与保留段资产引用口径一致：复用现有资产 "
        + "、".join(a["file"] for a in assets)
        + "；不新增无图资产，如确需新资产在段块后单独明示。\n"
        + segment_format_block(
            "seedance-2.5",
            float((p.product_drama() or {}).get("target_seconds")
                  or DEFAULT_TARGET_SECONDS))
        + "\n当前缺失台词（必须逐句覆盖）：\n"
        + ("\n".join(f"- 场{x['scene'] or '?'} {x['speaker']}：{x['text']}"
                     for x in missing) or "（无缺失，按指定段对应场次重写）")
        + (f"\n修改意见（最高优先级）：{instruction.strip()}"
           if instruction.strip() else "")
        + "\n\n# ②剧本.md\n" + script[:60000]
        + "\n\n# 现有③（保留段口径参考，只输出指定段）\n"
        + text[:60000])


def rewrite_segments_preview(p, ep: str, spec, *, suite: str | None = None,
                             confirm: bool = False,
                             instruction: str = "",
                             client=None) -> dict:
    """重写指定段·生成候选：Muse建¥0任务写候选文件；付费文本
    confirm 后调用并返回候选+校验报告（不写回③）。"""
    indices = parse_segment_spec(spec)
    f = _prompts_path(p.root, ep)
    if not f.is_file():
        raise ValueError("还没有③段提示词，先生成段提示词再重写指定段")
    blocks = {b["index"] for b in _segment_block_bounds(
        f.read_text(encoding="utf-8", errors="replace"))}
    if [i for i in indices if i not in blocks]:
        raise ValueError(f"③里没有段{[i for i in indices if i not in blocks]}，"
                         "先核对段范围")
    prompt = _rewrite_instruction(p, ep, indices, instruction)
    if suite == "muse":
        task_id = f"MT-{datetime.now():%Y%m%d}-{uuid.uuid4().hex[:6]}"
        manifest = {
            "task_id": task_id, "suite": "muse", "kind": "text",
            "mode": "rewrite_segments", "project": p.root.name,
            "episode": ep,
            "node": {"type": "rewrite_segments",
                     "id": "重写指定段", "label": "重写指定段"},
            "asset": None, "prompt": prompt
            + f"\n\n把候选段块写到 剧集/{ep}/{REWRITE_CANDIDATE_FILE}"
              "（只写指定段），不要改视频提示词.md，"
              "不要自行确认；用户在③预览校验后确认写回。",
            "negative_prompt": "",
            "params": {"rewrite_segments": True, "indices": indices},
            "inputs": [{"path": f"剧集/{ep}/剧本.md", "role": "script",
                        "label": "剧本.md"},
                       {"path": f"剧集/{ep}/视频提示词.md",
                        "role": "script", "label": "视频提示词.md"}],
            "references": [], "dialogue_voice": True, "chain_prev": "",
            "blocked_by": "", "stale": False, "history": [],
            "target": {"path": f"剧集/{ep}/{REWRITE_CANDIDATE_FILE}",
                       "version": 1},
            "status": "pending",
            "created_at": datetime.now(timezone.utc).astimezone()
            .isoformat(timespec="seconds"),
            "result": None}
        task_dir = p.ep_dir(ep) / ".muse-tasks"
        task_dir.mkdir(parents=True, exist_ok=True)
        (task_dir / f"{task_id}.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        return {"suite": "muse", "status": "muse_task",
                "task_id": task_id, "indices": indices,
                "target": f"剧集/{ep}/{REWRITE_CANDIDATE_FILE}",
                "note": "Muse ¥0 队列生成候选，巡检回写后回③点"
                        "「查看重写候选」预览校验再确认写回"}
    if not confirm:
        raise ValueError("付费文本重写指定段需 confirm=true（计费闸门）；"
                         "确认框显示模型与费用口径后才调用")
    if client is None:
        from .config import settings
        from .llm import LLMClient
        prefer = (p.product_drama() or {}).get("text_provider") or None
        client = LLMClient.from_settings(settings, prefer=prefer)
    try:
        client.cost_context = (p.root.name, ep, "rewrite-segments")
    except Exception:  # noqa: BLE001
        pass
    reply = client.chat(
        [{"role": "system",
          "content": "你是短剧段提示词编剧，只输出指定段的完整段块。"},
         {"role": "user", "content": prompt}], tools=[])
    candidate = (reply.text or "").strip()
    candidate = re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "",
                       candidate).strip()
    if not candidate:
        raise ValueError("文本模型未返回候选段，未写回③，可重试")
    report = _rewrite_report(p, ep, indices, candidate)
    cand_path = p.ep_dir(ep) / REWRITE_CANDIDATE_FILE
    cand_path.write_text(candidate + "\n", encoding="utf-8")
    return {"suite": "api", "status": "candidate", "indices": indices,
            "candidate_text": candidate,
            "model": getattr(client, "used_label", "") or "api_text",
            "usage": getattr(reply, "usage", {}),
            "report": {k: v for k, v in report.items()
                       if k != "merged_text"},
            "existing_mtime": report["existing_mtime"]}


def rewrite_segments_candidate(p, ep: str, spec) -> dict:
    """查看已回写候选（Muse/付费共用）：只预览校验，不写回。"""
    indices = parse_segment_spec(spec)
    cand_path = p.ep_dir(ep) / REWRITE_CANDIDATE_FILE
    if not cand_path.is_file():
        raise ValueError("还没有重写候选：先点「重写指定段」生成候选"
                         "（Muse 巡检回写后刷新）")
    candidate = cand_path.read_text(encoding="utf-8", errors="replace")
    report = _rewrite_report(p, ep, indices, candidate)
    return {"status": "candidate", "indices": indices,
            "candidate_text": candidate,
            "report": {k: v for k, v in report.items()
                       if k != "merged_text"},
            "existing_mtime": report["existing_mtime"]}


def apply_rewrite_segments(p, ep: str, spec, candidate_text: str,
                           expected_mtime: int | None = None) -> dict:
    """确认写回：只替换指定段、备份旧版、逐段记提示词历史。"""
    indices = parse_segment_spec(spec)
    f = _prompts_path(p.root, ep)
    if not f.is_file():
        raise ValueError("还没有③段提示词，无法写回")
    _check_doc_mtime(f, expected_mtime, "视频提示词.md")
    report = _rewrite_report(p, ep, indices, candidate_text)
    backup = _backup_doc_version(p, f)
    f.write_text(report["merged_text"], encoding="utf-8")
    parsed = parse_segment_prompts(report["merged_text"])
    for s in parsed["segments"]:
        if s["index"] in indices:
            _record_segment_prompt_history(
                p, ep, s["index"], s["prompt"],
                f"重写指定段{indices}", "rewrite_segments")
    return {"ok": True, "indices": indices, "backup": backup,
            "completeness": report["completeness"],
            "total_seconds": report["total_seconds"],
            "new_assets": report["new_assets"]}

# ------------------------------------------------------------ 安全删段
# 2026-12-18：原有能力只有「清理同段号重复条目」与整文档手动编辑，
# 手动删段不同步段版本登记/选定版/段号（登记按内部段序键控，
# 删中间段后后续段登记整体错位、拼接按错位选定版拼）。补最小
# 安全删段：预览（段数/时长/台词覆盖/受影响选定版）→确认→备份
# 旧③+旧段版本.json→删段块+段号重排+登记映射迁移。视频文件
# 本身不删（保留可恢复），只解除被删段的登记/选定；拼接/下载
# 清单都实时读③+登记，迁移后口径自动一致，旧成片不删需重拼。

def _renumber_segment_block(block: str, old: int, new: int) -> str:
    """只改段块标题行的段号（段N/小节N，含上/下），正文逐字不动。"""
    if old == new:
        return block
    head, sep, rest = block.partition("\n")
    head2 = re.sub(
        r"(段|小节)(\s*)" + str(old) + r"(?=\s*(?:上|下)?\s*(?:[｜|:：]|$))",
        lambda m: f"{m.group(1)}{m.group(2)}{new}", head, count=1)
    return head2 + sep + rest


def _delete_segments_plan(p, ep: str, spec) -> dict:
    indices = parse_segment_spec(spec, "删除")
    f = _prompts_path(p.root, ep)
    if not f.is_file():
        raise ValueError("还没有③段提示词，无段可删")
    text = f.read_text(encoding="utf-8", errors="replace")
    blocks = _segment_block_bounds(text)
    if not blocks:
        raise ValueError("③里未解析到任何段，无段可删")
    declared = [b["index"] for b in blocks]
    if len(set(declared)) != len(declared) and not all(
            part for _n, part in
            [(b["index"], b["part"]) for b in blocks
             if declared.count(b["index"]) > 1]):
        raise ValueError(
            "③存在同段号重复条目（非上/下拆分），先点「清理重复段」"
            "保留最新版，再删段，避免登记映射错位")
    missing = [i for i in indices if i not in declared]
    if missing:
        raise ValueError(f"③里没有段{missing}，先核对段范围"
                         f"（现有段{min(declared)}–{max(declared)}）")
    if len(indices) >= len(set(declared)):
        raise ValueError("不能删掉全部段：至少保留一段"
                         "（整集重做请重新生成③）")
    parsed = parse_segment_prompts(text)
    segs = parsed["segments"]
    if len(segs) != len(blocks):
        raise ValueError("③段块与解析段数不一致，先清理重复段再删段")
    # 内部段序（登记键）→ 声明段号；删后内部段序按保留顺序重排，
    # 声明段号减去其前被删段数（保起始号与既有缺口，不凭空补号）
    deleted_internal = [i + 1 for i, b in enumerate(blocks)
                        if b["index"] in indices]
    mapping: dict[int, int] = {}          # 旧内部段序 → 新内部段序
    declared_mapping: dict[int, int] = {}  # 旧声明段号 → 新声明段号
    new_internal = 0
    for i, b in enumerate(blocks):
        if b["index"] in indices:
            continue
        new_internal += 1
        mapping[i + 1] = new_internal
        declared_mapping[b["index"]] = b["index"] - sum(
            1 for d in indices if d < b["index"])
    # 新文本：删块 + 保留块标题重排，其余（场标题/文件头）逐字保留
    out = text
    for i, b in sorted(enumerate(blocks), key=lambda x: x[1]["start"],
                       reverse=True):
        if b["index"] in indices:
            out = out[:b["start"]] + out[b["end"]:]
        else:
            out = (out[:b["start"]]
                   + _renumber_segment_block(
                       b["block"], b["index"],
                       declared_mapping[b["index"]])
                   + out[b["end"]:])
    new_parsed = parse_segment_prompts(out)
    script = load_script_text(p.root, ep)
    cfg = p.product_drama() or {}
    _dur = effective_target_seconds(cfg, script)
    target = _dur["seconds"]
    chars = load_character_table(p.root, ep)["characters"]
    comp_before = segment_completeness(
        parsed, target, "seedance-2.5", characters=chars,
        script_text=script, duration_source=_dur)
    comp_after = segment_completeness(
        new_parsed, target, "seedance-2.5", characters=chars,
        script_text=script, duration_source=_dur)
    reg = _load_seg_registry(p.root, ep)
    stale_keys = [k for k in reg if str(k).isdigit()
                  and int(k) > len(segs)]
    blockers = []
    if stale_keys:
        blockers.append(
            f"段版本登记含③之外的段号{sorted(stale_keys, key=int)}，"
            "登记与③不一致，先核对段版本.json 再删段，避免迁移错位")
    # 在途 Muse 段视频任务按旧段号回写登记，删段移位后会落错段
    try:
        from . import nodes as _nodes
        active = []
        for t in _nodes.list_muse_tasks(p, ep):
            nid = str((t.get("node") or {}).get("id") or "")
            m = re.match(r"SEG-(\d+)$", nid)
            if (m and t.get("kind") == "video"
                    and t.get("status") in ("pending", "claimed",
                                            "generating",
                                            "written_back",
                                            "awaiting_confirm")
                    and int(m.group(1)) >= min(deleted_internal)):
                active.append(f"段{int(m.group(1))}任务{t.get('task_id')}"
                              f"（{t.get('status')}）")
        if active:
            blockers.append(
                "有在途 Muse 段视频任务按旧段号回写：" + "、".join(active)
                + "；等其回写确认/取消后再删段，避免版本落错段")
    except Exception:  # noqa: BLE001 任务表读不到不阻断预览
        pass
    deleted_detail = []
    for i in deleted_internal:
        seg = segs[i - 1]
        entry = reg.get(str(i)) or {}
        sel = next((v for v in entry.get("versions") or []
                    if v.get("version") == entry.get("selected")), None)
        _norm, preview = _segment_dialogue_concat(seg)
        deleted_detail.append({
            "index": seg["index"], "label": seg.get("label"),
            "duration": seg.get("duration"),
            "dialogue_preview": preview[:60],
            "versions": len(entry.get("versions") or []),
            "selected": entry.get("selected") or 0,
            "selected_path": (sel or {}).get("path") or ""})
    affected_selected = []
    for old_i, new_i in sorted(mapping.items()):
        if old_i == new_i:
            continue
        entry = reg.get(str(old_i)) or {}
        if entry.get("selected"):
            affected_selected.append(
                {"from": old_i, "to": new_i,
                 "selected": entry["selected"],
                 "versions": len(entry.get("versions") or [])})
    cov_b = comp_before["dialogue_coverage"]
    cov_a = comp_after["dialogue_coverage"]
    warnings = [
        "视频文件本身不删除：被删段已生成视频保留在制作成果/视频，"
        "只解除其版本登记/选定（旧登记备份到历史/，可恢复）",
        "旧成片不删除但已过期，删段后需在⑤重新拼接；"
        "文档头若写了总段数/总时长请人工核对",
    ]
    if cov_a["missing_count"] > cov_b["missing_count"]:
        warnings.append(
            f"⚠ 删后新缺台词{cov_a['missing_count'] - cov_b['missing_count']}"
            "句（被删段台词在保留段里没有副本），确认不是误删")
    return {
        "indices": indices,
        "before_count": len(segs),
        "after_count": len(new_parsed["segments"]),
        "before_seconds": parsed["total_seconds"],
        "after_seconds": new_parsed["total_seconds"],
        "coverage_before": cov_b, "coverage_after": cov_a,
        "duplicate_dialogues_before":
            comp_before["duplicate_dialogues"],
        "duplicate_dialogues_after": comp_after["duplicate_dialogues"],
        "completeness_after": comp_after,
        "deleted": deleted_detail,
        "mapping": {str(k): v for k, v in mapping.items() if k != v},
        "declared_mapping": {str(k): v for k, v in
                             declared_mapping.items() if k != v},
        "affected_selected": affected_selected,
        "blockers": blockers, "warnings": warnings,
        "existing_mtime": int(f.stat().st_mtime),
        "_new_text": out, "_mapping": mapping,
        "_deleted_internal": deleted_internal}


def delete_segments_preview(p, ep: str, spec) -> dict:
    """安全删段·预览（不写盘）：删后段数/总时长/台词覆盖变化/
    受影响选定版/段号映射/拦截项。"""
    plan = _delete_segments_plan(p, ep, spec)
    return {k: v for k, v in plan.items() if not k.startswith("_")}


def delete_segments(p, ep: str, spec,
                    expected_mtime: int | None = None) -> dict:
    """安全删段·确认执行：冲突拦截（预览后文档被改拒绝）→备份旧③
    与旧段版本.json到历史/→删段+段号重排+版本登记映射迁移。
    不删视频文件、不触发任何生成、不计费。"""
    f = _prompts_path(p.root, ep)
    if not f.is_file():
        raise ValueError("还没有③段提示词，无段可删")
    _check_doc_mtime(f, expected_mtime, "视频提示词.md")
    plan = _delete_segments_plan(p, ep, spec)
    if plan["blockers"]:
        raise ValueError("删段已拦截：" + "；".join(plan["blockers"]))
    backup = _backup_doc_version(p, f)
    reg_backup = ""
    reg_file = _seg_registry_path(p.root, ep)
    if reg_file.is_file():
        hist = reg_file.parent / "历史"
        hist.mkdir(parents=True, exist_ok=True)
        n = len(list(hist.glob("段版本_v*.json"))) + 1
        dst = hist / f"段版本_v{n}.json"
        while dst.exists():
            n += 1
            dst = hist / f"段版本_v{n}.json"
        shutil.copyfile(reg_file, dst)
        reg_backup = dst.relative_to(p.root).as_posix()
    with _SEG_REGISTRY_LOCK:
        reg = _load_seg_registry(p.root, ep)
        new_reg = {k: v for k, v in reg.items()
                   if not str(k).isdigit()}
        for old_i, new_i in plan["_mapping"].items():
            if str(old_i) in reg:
                new_reg[str(new_i)] = reg[str(old_i)]
        f.write_text(plan["_new_text"], encoding="utf-8")
        _save_seg_registry(p.root, ep, new_reg)
    result = {k: v for k, v in plan.items() if not k.startswith("_")}
    result.update({"ok": True, "backup": backup,
                   "registry_backup": reg_backup,
                   "mtime": int(f.stat().st_mtime)})
    return result


# ------------------------------------------------------------ ③ 上传视频提示词
SEGMENT_PROMPT_UPLOAD_MAX_BYTES = 5 * 1024 * 1024
SEGMENT_PROMPT_UPLOAD_EXTS = (".md", ".txt")


def decode_doc_upload(data: bytes, filename: str = "", label: str = "文档",
                      save_as: str = "") -> tuple[str, str]:
    """上传文档解码（①原剧本/②剧本/③视频提示词共用）：只收 .md/.txt，
    UTF-8（含 BOM）优先，GBK 兜底；都解不开明确报错，不写乱码进文档。
    返回 (文本, 编码名)。"""
    name = Path(str(filename or "")).name
    if Path(name).suffix.lower() not in SEGMENT_PROMPT_UPLOAD_EXTS:
        raise ValueError(f"{label}只支持上传 .md / .txt 文本文件"
                         f"（收到：{name or '无文件名'}；建议文件名「{save_as}」）")
    if not data:
        raise ValueError(f"上传文件是空的，没有可导入的{label}")
    if len(data) > SEGMENT_PROMPT_UPLOAD_MAX_BYTES:
        raise ValueError(
            f"{label}文件过大（{len(data) / 1024 / 1024:.1f}MB，"
            f"上限 {SEGMENT_PROMPT_UPLOAD_MAX_BYTES // 1024 // 1024}MB）")
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(enc), ("UTF-8" if enc == "utf-8-sig" else "GBK")
        except UnicodeDecodeError:
            continue
    raise ValueError("文件编码无法识别：请另存为 UTF-8 或 GBK 编码的 .md/.txt 再上传")


def decode_segment_prompt_upload(data: bytes, filename: str = "") -> tuple[str, str]:
    return decode_doc_upload(data, filename, "视频提示词", "视频提示词.md")


def _backup_doc_version(p, f: Path) -> str:
    """覆盖文档前把旧版备份到同目录 历史/<名>_vN.md，返回项目相对路径。"""
    if not (f.is_file()
            and f.read_text(encoding="utf-8", errors="replace").strip()):
        return ""
    hist = f.parent / "历史"
    hist.mkdir(parents=True, exist_ok=True)
    stem = f.stem
    n = len(list(hist.glob(f"{stem}_v*.md"))) + 1
    dst = hist / f"{stem}_v{n}.md"
    while dst.exists():
        n += 1
        dst = hist / f"{stem}_v{n}.md"
    shutil.copyfile(f, dst)
    return dst.relative_to(p.root).as_posix()


def _check_doc_mtime(f: Path, expected_mtime: int | None, save_as: str) -> None:
    if f.is_file() and expected_mtime is not None \
            and int(f.stat().st_mtime) != int(expected_mtime):
        raise ValueError(f"{save_as} 已被修改（预览后又有新版本），"
                         "请刷新页面重新上传确认，避免覆盖他人改动")


def _segment_prompt_upload_summary(p, ep: str, text: str, filename: str,
                                   encoding: str, model: str | None) -> dict:
    cfg = p.product_drama() or {}
    model = "seedance-2.5"  # 商品短剧固定，旧 target 回退

    parsed = parse_segment_prompts(text)
    assets = extract_assets(parsed)
    f = _prompts_path(p.root, ep)
    _chars0 = load_character_table(p.root, ep)["characters"]
    _script = load_script_text(p.root, ep)
    # 上传/保存同生成口径硬查单段 5–28s（旧口径只查 API 4–30，
    # 29/30s 段导入后⑤才报）；格式问题明示+完整性不标完成，
    # 导入后③横幅「拆分超限段」确定性修复
    errors = validate_segments(parsed, model, characters=_chars0,
                               script_text=_script,
                               strict_duration_range=True)
    _mount = segment_mount_report(parsed, _chars0, model)
    _cfg = p.product_drama() or {}
    _dur = effective_target_seconds(_cfg, _script)
    _comp = segment_completeness(
        parsed, _dur["seconds"], model,
        characters=_chars0, script_text=_script, duration_source=_dur)
    # 导入后旧图去向预览：未被新③引用的设定图转入④未引用折叠区
    from . import pd_looks as _looks2
    _chars = load_character_table(p.root, ep)["characters"]
    _known = set()
    for _a in assets:
        _known.add(_a["file"])
        if _a["kind"] == "character" and not _a.get("look_tag") \
                and not _looks2.parse_look_asset_file(_a["file"]):
            for _e in _looks2.expand_character_asset(_a, _chars):
                _known.add(_e["file"])
                if _e.get("base_file"):
                    _known.add(_e["base_file"])
    _orphans_after = (_scan_unreferenced_assets(
        asset_home(p.root, ep), _known, p.root)
        if parsed["segments"] else [])
    # 硬警告：有段但素材清单一张没识别时不再静默导入——④将为空、
    # ⑤挂载为空（2026-12-18 丝瓜抹布：预览只看段数，用户导入后
    # 才发现④没有清单）。仍可由用户确认导入，但后果必须明示。
    warnings = []
    _cov = _comp["dialogue_coverage"]
    if _cov["missing_count"]:
        warnings.append(
            f"台词未全覆盖：②共{_cov['total_lines']}句，缺"
            f"{_cov['missing_count']}句（覆盖率{_cov['coverage']:.0%}），"
            "缺失：" + "；".join(
                f"场{x['scene'] or '?'} {x['speaker']}「{x['text'][:30]}」"
                for x in _cov["missing"][:5])
            + "；导入后③横幅会明示，可续写补台词或重写指定段")
    for _g in _comp["duplicate_bodies"]["exact_groups"]:
        warnings.append("段正文完全重复：" + "、".join(_g["segments"])
                        + "（疑似复制凑时长），⑤生成这些段会被拦截，"
                        "导入后请重写指定段")
    for _g in _comp["duplicate_dialogues"]["exact_groups"]:
        warnings.append(
            "段台词完全重复：" + "=".join(_g["segments"])
            + f"（整段台词{_g['chars']}字逐字相同，②只出现"
            f"{_g['script_allowance']}次，台词「{_g['preview']}…」），"
            "③判未完成、⑤拦截超出段"
            + "、".join(_g["excess_segments"])
            + "不提交不扣费；导入后请删段或重写指定段")
    for _g in _comp["duplicate_dialogues"]["similar_pairs"]:
        warnings.append(
            "段台词高度相似：" + "≈".join(_g["segments"])
            + f"（相似度{_g['similarity']}，台词「{_g['preview']}…」），"
            "仅警告可人工放行，不判未完成、不拦生成")
    if _comp["speech_compressed_count"]:
        warnings.append(
            f"语速异常：{_comp['speech_compressed_count']}镜疑似压缩台词"
            "（讲太快），" + "；".join(
                x["message"] for x in _comp["speech_issues"]
                if x["kind"] == "compressed")[:300])
    if _comp["anchor_warning"]:
        warnings.append(_comp["anchor_warning"]["message"])
    if _comp["duration_warning"]:
        warnings.append(_comp["duration_warning"])
    for _fi in _comp.get("format_issue_messages") or []:
        warnings.append("⛔ " + _fi
                        + "；导入后③横幅点「拆分超限段/重排段号」修复，"
                        "修复前③不标完成、⑤拦截超限段不扣费")
    for _mm in _comp["duration_mismatches"]:
        warnings.append(_mm["message"]
                        + ("（导入后回③一键同步段头再去⑤生成）"
                           if _mm["blocking"] else ""))
    if parsed["segments"] and not assets:
        warnings.append(
            "素材清单未识别，④将为空：共 %d 段但引用素材 0 张，"
            "每段需有「上传素材：图 N = 文件名（名字）」清单行；"
            "照常导入后④没有设定图清单、⑤每段挂载为空，"
            "请核对清单行写法或改好文件再上传"
            % len(parsed["segments"]))
    return {
        "filename": Path(str(filename or "")).name,
        "save_as": "视频提示词.md",
        "encoding": encoding,
        "model": model,
        "model_label": VIDEO_MODELS[model]["label"],
        "segment_count": len(parsed["segments"]),
        "total_seconds": parsed["total_seconds"],
        "asset_count": len(assets),
        "asset_files": [a["file"] for a in assets],
        "unreferenced_after_count": len(_orphans_after),
        "unreferenced_after_file_count": sum(
            a.get("file_count", 1) for a in _orphans_after),
        "unreferenced_after_files": [a["file"] for a in _orphans_after],
        "errors": errors,
        "warnings": warnings,
        "duration_mismatches": _comp["duration_mismatches"],
        "mount_missing_count": _mount["missing_count"],
        "mount_missing_items": _mount["missing_items"],
        "ref_over_limit_segments": _mount["over_limit_segments"],
        "completeness": _comp,
        "dialogue_coverage": _cov,
        "diagnosis": parsed.get("diagnosis") or "",
        "can_import": bool(parsed["segments"]),
        "existing": f.is_file(),
        "existing_mtime": int(f.stat().st_mtime) if f.is_file() else 0,
    }


def preview_segment_prompt_upload(p, ep: str, data: bytes, filename: str,
                                  model: str | None = None) -> dict:
    """上传前预览校验：只解析不落盘。0 段 can_import=False，前端拒绝导入。"""
    text, encoding = decode_segment_prompt_upload(data, filename)
    return _segment_prompt_upload_summary(p, ep, text, filename, encoding, model)


def import_segment_prompt_upload(p, ep: str, data: bytes, filename: str,
                                 model: str | None = None,
                                 expected_mtime: int | None = None) -> dict:
    """确认导入：写入 剧集/<ep>/视频提示词.md（与生成写回同源），
    旧版先备份到 剧集/<ep>/历史/视频提示词_vN.md。0 段拒绝且不覆盖。
    ④设定图清单/⑤段卡片都实时读本文档，导入后自动按新提示词重建；
    已有④⑤产物不删，靠 mtime 过期口径（pd_auto.step_stale）标过期。"""
    text, encoding = decode_segment_prompt_upload(data, filename)
    summary = _segment_prompt_upload_summary(p, ep, text, filename, encoding, model)
    if not summary["can_import"]:
        diag = summary.get("diagnosis") or ""
        raise ValueError(f"未解析到任何段。{diag}（{SEGMENT_FORMAT_HINT}），"
                         "已拒绝导入，现有视频提示词.md 未改动")
    f = _prompts_path(p.root, ep)
    _check_doc_mtime(f, expected_mtime, "视频提示词.md")
    f.parent.mkdir(parents=True, exist_ok=True)
    backup = _backup_doc_version(p, f)
    f.write_text(text, encoding="utf-8")
    summary.update({"ok": True, "backup": backup,
                    "path": f.relative_to(p.root).as_posix(),
                    "mtime": int(f.stat().st_mtime),
                    "assets": assets_status(p, ep),
                    "segments_total": len(load_segments(p.root, ep)["segments"])})
    return summary


# ------------------------------------------------------------ ①② 上传剧本文档
DOC_UPLOAD_STAGES = {
    "script-source": ("原剧本.md", "原剧本"),
    "product-implant": ("剧本.md", "植入版剧本"),
}
_SCENE_HEAD = re.compile(
    r"(?m)^(?:#{1,4}\s*.*(?:第\s*[0-9一二三四五六七八九十百]+\s*[场幕]|场\s*[0-9]+)"
    r"|\s*第\s*[0-9一二三四五六七八九十百]+\s*[场幕][\s：:·｜|])")


def _doc_upload_spec(stage: str) -> tuple[str, str]:
    spec = DOC_UPLOAD_STAGES.get(str(stage or ""))
    if not spec:
        raise ValueError("不支持上传的文档阶段：" + str(stage or ""))
    return spec


def _doc_upload_summary(p, ep: str, stage: str, text: str, filename: str,
                        encoding: str) -> dict:
    save_as, label = _doc_upload_spec(stage)
    f = p.root / "剧集" / ep / save_as
    body = text.strip()
    duration = {}
    if stage == "product-implant":
        # 上传②同口径明示实测（不拦截用户自带文档导入，但页眉
        # 自报与正文不一致/超预算在预览里说清，不冒充已达标）
        cfg = p.product_drama() or {}
        orig_f = p.root / "剧集" / ep / "原剧本.md"
        orig = (orig_f.read_text(encoding="utf-8", errors="replace")
                if orig_f.is_file() else "")
        plan = implant_duration_plan(cfg, orig, text)
        cur = plan.get("current") or {}
        duration = {
            "original_seconds": plan["original_seconds"],
            "target_seconds": plan["target_seconds"],
            "compression_ratio": plan["compression_ratio"],
            "estimated_seconds": cur.get("estimated_seconds"),
            "header_claimed_seconds": cur.get("header_claimed_seconds"),
            "header_mismatch": cur.get("header_mismatch"),
            "complete": cur.get("complete"),
            "warning": ("" if cur.get("complete") else
                        f"②正文实测约{cur.get('estimated_seconds')}s/"
                        f"目标{plan['target_seconds']:.0f}s，未达时长预算"
                        + (f"，页眉自报{cur.get('header_claimed_seconds')}s"
                           "与正文不一致（页眉非系统校验）"
                           if cur.get("header_mismatch") else "")
                        + "；导入后重新生成②或手动改到预算内再进③"),
        }
    return {
        "stage": stage,
        "label": label,
        "filename": Path(str(filename or "")).name,
        "save_as": save_as,
        "encoding": encoding,
        "char_count": len(re.sub(r"\s+", "", body)),
        "scene_count": len(_SCENE_HEAD.findall(text)),
        "paragraph_count": len([x for x in re.split(r"\n\s*\n", body) if x.strip()]),
        "line_count": len(text.splitlines()),
        "can_import": bool(body),
        "existing": f.is_file(),
        "existing_mtime": int(f.stat().st_mtime) if f.is_file() else 0,
        "duration": duration,
    }


def preview_doc_upload(p, ep: str, stage: str, data: bytes,
                       filename: str) -> dict:
    """①②上传剧本文档·预览：只统计不落盘（字数/场次/段落）。
    空文件/纯空白明确报错，不覆盖现有文档。"""
    save_as, label = _doc_upload_spec(stage)
    text, encoding = decode_doc_upload(data, filename, label, save_as)
    if not text.strip():
        raise ValueError(f"上传文件没有正文内容（空文件），已拒绝导入，现有{save_as} 未改动")
    return _doc_upload_summary(p, ep, stage, text, filename, encoding)


def import_doc_upload(p, ep: str, stage: str, data: bytes, filename: str,
                      expected_mtime: int | None = None) -> dict:
    """①②确认导入：写入 剧集/<ep>/原剧本.md 或 剧本.md（与生成写回同源），
    旧版备份到 历史/。下游已有产物不删，靠 mtime 过期口径
    （nodes.stage_stale_map / pd_auto.step_stale）标过期。"""
    save_as, label = _doc_upload_spec(stage)
    text, encoding = decode_doc_upload(data, filename, label, save_as)
    if not text.strip():
        raise ValueError(f"上传文件没有正文内容（空文件），已拒绝导入，现有{save_as} 未改动")
    summary = _doc_upload_summary(p, ep, stage, text, filename, encoding)
    f = p.root / "剧集" / ep / save_as
    _check_doc_mtime(f, expected_mtime, save_as)
    f.parent.mkdir(parents=True, exist_ok=True)
    backup = _backup_doc_version(p, f)
    f.write_text(text, encoding="utf-8")
    summary.update({"ok": True, "backup": backup,
                    "path": f.relative_to(p.root).as_posix(),
                    "mtime": int(f.stat().st_mtime)})
    return summary



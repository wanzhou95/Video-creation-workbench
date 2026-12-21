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

from .pd_segments import (  # noqa: F401  转发层：第2a/2b步搬出，7b segment_format_block 并入，7c 删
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
    segment_completeness, segment_format_block, segment_format_issues, segment_mount_report, segment_plan_brief,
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

from .pd_assets import (  # noqa: F401  转发层：第4b/4c步搬出，7b extract_assets 并入，7c 删
    asset_skip_files, assets_status, auto_repair_deterministic, character_prompt_cache,
    cleanup_unreferenced_assets, clear_manual_asset_prompt, custom_asset, delete_asset_image,
    ensure_character_prompts, extract_assets, generate_assets, generate_character_prompts, optional_mounts,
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

from .pd_common import (  # noqa: F401  转发层：第7b步 IO 助手搬出，7c 删
    _backup_doc_version, _check_doc_mtime, _prompts_path, asset_home,
    load_segments, resolve_asset_path,
)

from .pd_doc_edit import (  # noqa: F401  转发层：第7b步③编辑/上传簇搬出，7c 删
    DOC_UPLOAD_STAGES, REWRITE_CANDIDATE_FILE,
    SEGMENT_PROMPT_UPLOAD_EXTS, SEGMENT_PROMPT_UPLOAD_MAX_BYTES,
    _SCENE_HEAD, _apply_segment_prompt_override, _delete_segments_plan,
    _doc_upload_spec, _doc_upload_summary, _record_segment_prompt_history,
    _renumber_segment_block, _rewrite_instruction, _rewrite_report,
    _segment_block_bounds, _segment_prompt_upload_summary,
    apply_rewrite_segments, decode_doc_upload,
    decode_segment_prompt_upload, delete_segments, delete_segments_preview,
    import_doc_upload, import_segment_prompt_upload, parse_segment_spec,
    preview_doc_upload, preview_segment_prompt_upload,
    replace_segment_blocks, rewrite_segments_candidate,
    rewrite_segments_preview, update_segment_prompt,
)

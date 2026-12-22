"""项目画风定版：预设风格库 + short-drama.json 持久化 + 提示词注入。

画风是项目级硬约束：定版后文本阶段（视觉设定/分镜/图片·视频提示词）与
图片/视频生成提示词自动带风格块；Muse 任务清单带 style 字段。
未定版但视觉设定.md 已写明风格时兼容识别显示（不覆盖项目数据）。
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

STYLE_PRESETS: list[dict] = [
    {"id": "photoreal_drama", "name": "超写实真人剧",
     "prompt": "photorealistic live-action Chinese vertical short drama, real actors with natural skin texture and visible pores, cinematic lighting, shallow depth of field, 9:16 vertical composition, shot on ARRI Alexa, true-to-life color grading, realistic costumes and sets",
     "negative": "cartoon, anime, CGI look, plastic skin, airbrushed, illustration, painting, 3D animation",
     "desc": "商品短剧默认：真人实拍质感、电影布光、浅景深、自然皮肤纹理、竖屏短剧构图。",
     "keywords": ("超写实真人剧", "真人短剧")},
    {"id": "photoreal", "name": "超写实真人",
     "prompt": "photorealistic live-action, ultra-detailed skin texture with visible pores, natural facial asymmetry, cinematic lighting, shallow depth of field, shot on ARRI Alexa, 35mm film grain, true-to-life color grading",
     "negative": "cartoon, anime, CGI look, plastic skin, airbrushed, illustration, painting",
     "desc": "真人短剧/民宿实拍感/商品实拍；人物一致性最难，先锁设定图再批量。",
     "keywords": ("超写实", "真人实拍", "photorealistic", "live-action")},
    {"id": "guoman3d", "name": "国漫3D半写实仿真人",
     "prompt": "3D Chinese animation (guoman) semi-realistic style, UE5 game CG rendering, idol-like facial features, subsurface scattering skin, individual hair strands, realistic fabric materials, cinematic depth of field, warm rim light",
     "negative": "2D flat anime, chibi, western cartoon, low-poly, plastic toy look, over-saturated game screenshot",
     "desc": "漫剧主力：仿真人但比真人好锁脸，适合小说改编/玄幻都市。",
     "keywords": ("3D国漫", "国漫3D", "半写实仿真人", "仿真人", "UE5")},
    {"id": "dongman2d", "name": "二维动态漫",
     "prompt": "2D dynamic comic (dongman) style, clean line art, cel shading, limited animation key poses, webtoon coloring, crisp outlines",
     "negative": "3D render, photorealistic, painterly, blurry lines, realistic skin",
     "desc": "成本最低、产能最高；靠分镜和配音撑节奏，适合快速日更。",
     "keywords": ("二维动态漫", "动态漫", "2D动态")},
    {"id": "anime", "name": "二次元日漫",
     "prompt": "Japanese anime style, vibrant cel shading, large expressive eyes, detailed background art, studio-quality key animation, clean color palette",
     "negative": "photorealistic, 3D CGI, western cartoon, dull colors, sketchy lines",
     "desc": "青春/校园/轻小说题材；表情夸张、色彩明快。",
     "keywords": ("二次元", "日漫", "anime")},
    {"id": "pixar3d", "name": "皮克斯3D动画",
     "prompt": "Pixar-style 3D animation, soft rounded character design, expressive big eyes, subsurface scattering, warm family-film lighting, polished CGI render",
     "negative": "photorealistic, horror, gritty, flat 2D, low-poly, uncanny valley",
     "desc": "合家欢/萌宠/儿童向；亲和力强，不适合严肃题材。",
     "keywords": ("皮克斯", "Pixar", "3D动画电影")},
    {"id": "ink", "name": "水墨国风",
     "prompt": "Chinese ink wash painting style, flowing brush strokes, rice paper texture, misty mountains, negative space composition, muted ink gradients with subtle mineral color accents",
     "negative": "photorealistic, neon colors, 3D render, sharp digital edges, cluttered",
     "desc": "武侠/仙侠/诗意短片；留白与意境优先，动作戏需简化。",
     "keywords": ("水墨", "国风", "ink wash")},
    {"id": "cyberpunk", "name": "赛博朋克",
     "prompt": "cyberpunk style, neon-lit rainy streets, holographic signage, high-tech low-life atmosphere, teal and magenta color grading, cinematic anamorphic lens flare",
     "negative": "pastoral, bright daylight cheerful, medieval, flat illustration, pastel",
     "desc": "科幻/都市夜景/游戏感题材；霓虹光影是核心识别。",
     "keywords": ("赛博朋克", "cyberpunk", "霓虹")},
    {"id": "pixel", "name": "像素风",
     "prompt": "pixel art style, 16-bit retro game sprites, limited color palette, crisp square pixels, dithering shading, side-scroller composition",
     "negative": "photorealistic, smooth gradients, 3D render, painterly, blurry",
     "desc": "复古游戏/怀旧喜剧；动作靠逐帧感，适合短平快段子。",
     "keywords": ("像素", "pixel art", "16-bit")},
    {"id": "watercolor", "name": "水彩绘本",
     "prompt": "watercolor storybook illustration, soft bleeding pigments, paper grain texture, gentle pastel palette, hand-painted edges, dreamy soft light",
     "negative": "photorealistic, harsh contrast, neon, 3D render, sharp digital lines",
     "desc": "治愈/童话/情感向；柔和梦幻，冲突戏张力弱。",
     "keywords": ("水彩", "绘本", "watercolor")},
    {"id": "clay", "name": "黏土定格",
     "prompt": "claymation stop-motion style, handmade clay figures with fingerprint texture, miniature set design, warm practical lighting, slight frame-by-frame jitter",
     "negative": "photorealistic, smooth CGI, anime, flat illustration, glossy plastic",
     "desc": "手工感喜剧/儿童内容；质感独特但人物表情受限。",
     "keywords": ("黏土", "定格", "claymation")},
]
_PRESET_BY_ID = {s["id"]: s for s in STYLE_PRESETS}
STYLE_STAGES = ("assets", "storyboard", "image-prompts", "video-prompts",
                # 商品短剧五步：①②剧本视觉描写口径 + ③段提示词风格/画质描述
                "script-source", "product-implant", "segment-prompts",
                # 漫剧新流程②改编+③段提示词（画风贯穿③④⑤）
                "manju-adapt", "manju-segments")
# 商品短剧（drama10）默认画风：未定版时生效显示，不改写存量项目文档
DEFAULT_PRODUCT_DRAMA_STYLE_ID = "photoreal_drama"


class StyleError(ValueError):
    pass


def _cfg(p) -> dict:
    try:
        return json.loads(Path(p.config_path).read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}


def _public(s: dict, *, source: str, locked: bool, ref: str = "") -> dict:
    return {"style_id": s.get("id") or s.get("style_id") or "",
            "name": s.get("name") or "",
            "prompt": s.get("prompt") or s.get("style_prompt") or "",
            "negative": s.get("negative") or s.get("style_negative") or "",
            "desc": s.get("desc") or "",
            "color_light": s.get("color_light") or "",
            "line_texture": s.get("line_texture") or "",
            "ref": ref or s.get("ref") or s.get("style_ref") or "",
            "source": source, "locked": locked}


def detect_style_from_visual_doc(p, ep: str = "EP001") -> dict | None:
    """兼容存量：视觉设定.md 已写风格（如 3D国漫半写实）→ 识别显示，不写数据。"""
    f = Path(p.root) / "剧集" / ep / "视觉设定.md"
    if not f.is_file():
        cands = sorted(Path(p.root).glob("剧集/*/视觉设定.md"))
        f = cands[0] if cands else f
    if not f.is_file():
        return None
    text = f.read_text(encoding="utf-8", errors="ignore")[:8000]
    if not text.strip():
        return None
    for preset in STYLE_PRESETS:
        if any(k in text for k in preset["keywords"]):
            return _public(preset, source="visual_doc", locked=False)
    m = re.search(r"(?:制作形态|画风|风格)[：:]\s*([^\n，。；]{2,40})", text)
    if m:
        return {"style_id": "custom", "name": m.group(1).strip(),
                "prompt": "", "negative": "", "desc": "视觉设定.md 已写明的风格（未定版）",
                "color_light": "", "line_texture": "", "ref": "",
                "source": "visual_doc", "locked": False}
    return None


def _is_drama10(cfg: dict) -> bool:
    pd = cfg.get("product_drama") if isinstance(cfg.get("product_drama"), dict) else {}
    return pd.get("flow") == "drama10"


def style_changed_at(p) -> float:
    """最近一次切换画风的时间戳（epoch 秒）；从未切换返回 0。"""
    try:
        return float(_cfg(p).get("style_changed_at") or 0)
    except (TypeError, ValueError):
        return 0.0


def project_style(p, ep: str = "EP001") -> dict | None:
    """当前生效画风：已定版（short-drama.json）优先；商品短剧未定版默认
    超写实真人剧（只读生效，不写文档）；否则兼容识别视觉设定。"""
    cfg = _cfg(p)
    if cfg.get("style_id") or cfg.get("style_prompt"):
        return {"style_id": cfg.get("style_id") or "custom",
                "name": cfg.get("style_name") or cfg.get("style_id") or "自定义画风",
                "prompt": cfg.get("style_prompt") or "",
                "negative": cfg.get("style_negative") or "",
                "desc": cfg.get("style_desc") or "",
                "color_light": cfg.get("style_color_light") or "",
                "line_texture": cfg.get("style_line_texture") or "",
                "ref": cfg.get("style_ref") or "",
                "source": cfg.get("style_source") or "preset", "locked": True}
    if _is_drama10(cfg):
        return _public(_PRESET_BY_ID[DEFAULT_PRODUCT_DRAMA_STYLE_ID],
                       source="default", locked=False)
    return detect_style_from_visual_doc(p, ep)


def set_project_style(p, *, style_id: str = "", name: str = "", prompt: str = "",
                      negative: str = "", ref: str = "", desc: str = "",
                      color_light: str = "", line_texture: str = "",
                      source: str = "") -> dict:
    """定版画风存 short-drama.json（style_id/style_prompt/style_negative/style_ref）。"""
    if style_id and style_id != "custom":
        preset = _PRESET_BY_ID.get(style_id)
        if not preset:
            raise StyleError(f"未知画风预设: {style_id}（可用: {', '.join(_PRESET_BY_ID)}）")
        name = name or preset["name"]
        prompt = prompt or preset["prompt"]
        negative = negative or preset["negative"]
        desc = desc or preset["desc"]
        source = source or "preset"
    else:
        style_id = "custom"
        if not name.strip() or not prompt.strip():
            raise StyleError("自定义画风需风格名 + 英文提示词块")
        source = source or "custom"
    cfg = _cfg(p)
    prev = project_style(p)
    changed = bool(prev) and (prev.get("style_id") != style_id
                              or (prev.get("prompt") or "") != prompt.strip())
    cfg.update({"style_id": style_id, "style_name": name.strip(),
                "style_prompt": prompt.strip(), "style_negative": negative.strip(),
                "style_ref": ref.strip(), "style_desc": desc.strip(),
                "style_color_light": color_light.strip(),
                "style_line_texture": line_texture.strip(),
                "style_source": source,
                # 切换画风留痕：③④⑤已有产物据此标记过期（同画风重选不误标）
                "style_changed_at": time.time() if changed
                else cfg.get("style_changed_at") or 0})
    Path(p.config_path).write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return project_style(p)


def style_brief(style: dict | None) -> str:
    """注入文本阶段/Muse 清单的画风硬约束简报；未定版返回提示先定版。"""
    if not style:
        return ("【画风未定版】本项目尚未定版画风：视觉设定阶段先在页面顶部「🎨 画风」"
                "选预设或上传参考图识别定版，再生成人物/场景设定，避免全片画风漂移。")
    lines = [f"【画风定版：{style['name']}】全片统一此画风，不得漂移/混搭其它风格。"]
    if style.get("prompt"):
        lines.append(f"风格提示词块（图片/视频提示词原样带入）：{style['prompt']}")
    if style.get("negative"):
        lines.append(f"负面词（避免）：{style['negative']}")
    if style.get("color_light"):
        lines.append(f"色彩光影：{style['color_light']}")
    if style.get("line_texture"):
        lines.append(f"线条质感：{style['line_texture']}")
    if style.get("ref"):
        lines.append(f"画风参考图：{style['ref']}（生成时作风格参考，勿照搬图中人物/构图）")
    if style.get("source") == "default":
        lines.append("（商品短剧默认画风，用户可在工作室右上角切换；按此执行。）")
    elif not style.get("locked"):
        lines.append("（此画风由现有视觉设定识别，尚未在页面定版；按此执行并提示用户一键定版。）")
    return "\n".join(lines)


# 与选定画风冲突的风格词：生成前从提示词原文剔除，不与画风块并列堆叠
# （实测：画风块只追加末尾时，MiniMax 等模型会被「三视图设定图」等
# 惯用词带向动漫风；硬约束必须前置 + 冲突词覆盖。）
_ANIME_TERMS = ("动漫风", "动漫", "二次元", "卡通", "插画风", "插画", "国漫",
                "日漫", "漫画", "anime", "cartoon", "illustration",
                "cel shading", "3D渲染", "3D 渲染", "CGI", "游戏CG", "游戏 CG")
_PHOTOREAL_TERMS = ("真人实拍", "真人演员", "照片级写实", "超写实真人",
                    "photorealistic", "live-action", "live action",
                    "real actors", "shot on ARRI")


def is_photoreal(style: dict | None) -> bool:
    """真人实拍画风判定（超写实真人/真人剧，或负面词明确排动漫）。"""
    if not style:
        return False
    return style.get("style_id") in ("photoreal", "photoreal_drama") \
        or "anime" in (style.get("negative") or "").lower()


# 真人画风人物图规格（2026-12-16 用户定版）：三视图（正面/侧面/背面
# 全身）+ 人脸近景两张。动漫带偏来自「设定图/character sheet/表情
# 拼图」版式词而非三视图本身：保留三视图全身，剔除动漫版式词，
# 旧「三视图+4表情」模板改写成真人全身三视图口径。
_SHEET_LAYOUT_RES = (
    (r"一张图含正面/侧面/背面全身照\+4个表情特写（[^）]*）",
     "同一真人演员正面/侧面/背面全身三视图并排，服装与鞋完整可见"),
    (r"上排正面/侧面/背面三视图（[^）]*），下排\s*4个表情特写（[^）]*）",
     "同一真人演员正面/侧面/背面全身三视图并排，服装与鞋完整可见"),
    (r"三视图\+4个?表情(?:特写)?", "全身三视图"),
)
_SHEET_TERMS = ("4个表情特写", "表情特写", "表情包", "设定图", "拼图",
                "character sheet", "turnaround sheet")


def _strip_sheet_layout(body: str) -> str:
    """真人画风：保留三视图全身，剔除动漫设定图版式词防带偏。"""
    body = body.replace("人物定妆图", "真人演员定妆照")
    for pat, repl in _SHEET_LAYOUT_RES:
        body = re.sub(pat, repl, body)
    for t in _SHEET_TERMS:
        body = re.sub(re.escape(t), "", body, flags=re.IGNORECASE)
    return re.sub(r"[ \t]{2,}", " ", body).strip(" ，,；;、+")


def _strip_conflicting_terms(prompt: str, style: dict) -> str:
    neg = (style.get("negative") or "").lower()
    terms: tuple = ()
    if style.get("style_id") in ("photoreal", "photoreal_drama") or "anime" in neg:
        terms += _ANIME_TERMS
    if "photorealistic" in neg:
        terms += _PHOTOREAL_TERMS
    body = prompt
    for t in terms:
        body = re.sub(re.escape(t), "", body, flags=re.IGNORECASE)
    return re.sub(r"[ \t]{2,}", " ", body).strip(" ，,；;")


def strip_style_conflicts(text: str, style: dict | None) -> str:
    """只剥与画风冲突的词/动漫版式词（不加硬约束头）。

    ④双框组装用：固定框/系统差异段先剥干净再拼，拼接全文与
    apply_style_to_prompt(原文) 的正文一致，不重复堆叠。"""
    if not style:
        return (text or "").strip()
    body = _strip_conflicting_terms((text or "").strip(), style)
    if is_photoreal(style):
        body = _strip_sheet_layout(body)
    return body


def style_head(style: dict | None) -> str:
    """画风硬约束头（apply_style_to_prompt 的前置块），无画风返回空。"""
    if not style or not (style.get("prompt") or style.get("name")):
        return ""
    return apply_style_to_prompt("", style)


def apply_style_to_prompt(prompt: str, style: dict | None) -> str:
    """图片/视频生成提示词带画风硬约束：前置强约束句 + 冲突风格词剔除。

    幂等：已带本函数生成的硬约束块时先剥掉旧块再重建，用户在确认框里
    改过提示词也不会重复堆叠；选定画风永远压过提示词原文的风格词。
    """
    if not style or not (style.get("prompt") or style.get("name")):
        return prompt
    block = style.get("prompt") or style["name"]
    body = re.sub(r"【画风硬约束：[^】]*】[^\n]*(\n避免：[^\n]*)?\n?",
                  "", prompt or "")
    body = re.sub(r"\n?【画风定版：[^】]*】[^\n]*(\n避免：[^\n]*)?",
                  "", body)
    body = _strip_conflicting_terms(body.strip(), style)
    if is_photoreal(style):
        body = _strip_sheet_layout(body)
    if style.get("style_id") in ("photoreal", "photoreal_drama"):
        head = (f"【画风硬约束：{style['name']}】必须生成真人演员实拍照片，"
                "照片级写实：photorealistic live-action photograph of real "
                "human actors, shot on ARRI Alexa, natural skin texture with "
                "visible pores, realistic anatomy and proportions. "
                f"{block}。严禁动漫、二次元、卡通、插画、国漫、3D渲染、"
                "CGI 风格：not anime, not cartoon, not illustration, "
                "not 3D render, not CGI, not game art.")
    else:
        head = (f"【画风硬约束：{style['name']}】全片统一此画风，"
                f"不得漂移或混搭其它风格：{block}。")
    if style.get("color_light"):
        head += f"色彩光影：{style['color_light']}。"
    if style.get("line_texture"):
        head += f"线条质感：{style['line_texture']}。"
    if style.get("negative"):
        head += f"\n避免：{style['negative']}"
    return head + ("\n" + body if body else "")


def style_payload(p, ep: str = "EP001") -> dict:
    """页面画风入口数据源：预设库 + 当前定版/识别状态。"""
    cur = project_style(p, ep)
    return {"presets": [{k: s[k] for k in ("id", "name", "prompt", "negative", "desc")}
                         for s in STYLE_PRESETS],
            "current": cur, "locked": bool(cur and cur.get("locked")),
            "default_style_id": DEFAULT_PRODUCT_DRAMA_STYLE_ID}

"""商品短剧③段解析/挂载/台词/规划层（架构拆分第 2a 步自 product_drama.py 搬出，只搬不改）。

段提示词解析、资产类别判定、出镜必挂核对与一键补挂、占位清理、
台词提取/覆盖、段规划与批次计划校验。语速/重复/完整性/格式修复
（第 2b 步）暂留 product_drama.py。顶层 import re/Path 与
pd_duration 8 名（无循环）；ref_limits 与文件 IO 助手 3 处回引
保留函数内延迟 import 防循环，待第 4/5 步归位后改直引。
product_drama.py 保留转发层 re-export 全部名字，调用方零改动。
"""
from __future__ import annotations

import re
from pathlib import Path

from .pd_duration import (
    SEGMENT_DEFAULT_SECONDS, _HEADER_PLACEHOLDER_RANGE, _fmt_header_clock,
    _header_clock_parts, _line_speech_seconds, dialogue_emotion,
    script_scene_blocks, segment_duration_mismatch,
)


SEGMENT_NEGATIVE_CN = (
    "不要字幕、水印、logo、品牌字样、变脸、多指、肢体扭曲、"
    "人物换装、场景跳变、慢动作、多余文字"
)


LOOK_TAGS = ("童年", "少年", "青年", "中年", "老年", "伪装",
             "前期", "后期", "初期", "中期", "末期",
             "十年前", "多年后", "长大后", "现在", "过去", "当年")


# ------------------------------------------------------------ 段提示词格式
# 两种标题格式都兼容：
# ① 生成格式：## 段 1｜场 1｜场景名 · 本段标题
# ② 场/段层级格式（用户外部文件，如《掀桌》订婚宴规格版）：
#    ## 场 1｜麻将室（场标题=场景上下文，场号可不连续）
#    ### 段 1｜掀桌 / ### 段 16 上｜唯一继承人 / ### 段 16 下｜…
# ③ 纯文本粘贴格式（2026-12-16 用户实测）：无 Markdown 井号，
# 「场 1｜麻将室」+「段 1｜掀桌」/「段 6：护母」，上传素材无星号
# 无反引号「上传素材：图 1 = S01、图 2 = C01」，正文无代码块，
# 带网页复制残留的 TEXT/复制 标记行。井号与分隔符都可选，
# 但段号后必须跟分隔符+标题，避免误认正文里的「段 18、26…」。
# 段号后可带括号备注（续写模型常写「段31（补写场11结尾·…）｜
# 场11｜…｜11:xx–11:xx｜22s」）：旧正则要求段号后紧跟分隔符，
# 整行不认、段被静默并入上一段，横幅只报未解析标题
# （2026-12-19 山珍海味段31/32）。括号备注可选，组号不变。
_SEG_HEAD = re.compile(
    r"^(?:#{2,3}\s*)?段\s*(\d+)\s*(上|下)?"
    r"(?:\s*[（(][^）)]*[）)])?\s*[｜|:：]\s*"
    r"(?:场\s*(\d+)\s*[｜|:：]\s*)?(.+?)\s*$", re.M)
_PD_SCENE_HEAD = re.compile(
    r"^(?:##\s*)?场\s*(\d+)\s*[｜|:：]\s*(.+?)\s*$", re.M)
# 上传行兼容外部文件写法「**上传素材（按顺序）**：@图片1 = …」
# （2026-12-18 丝瓜抹布上传③：括号限定语让整行匹配失败，56 段
# uploads 全空、④清单为零、165 处假漏挂）。括号限定语可选，
# 「上传素材清单」同认；冒号仍必需，防正文提及误认。
_UPLOAD_LINE = re.compile(
    r"^\**上传素材(?:清单)?(?:\s*[（(][^）)]*[）)])?\**\s*[:：]\s*(.+)$",
    re.M)
# 上传素材两种写法：图1=`01_小林.jpg`（小林）/ 图 1 = `S01`（编码素材，
# 无括号名无扩展名，名字从代码块「图2（张佳琳）」引用里取）
_UPLOAD_ITEM = re.compile(
    r"(?:图|图片)\s*(\d+)\s*=\s*`?([^\s`、，,（(]+)`?"
    r"\s*(?:[（(]([^）)]*)[）)])?")
_SHOT_LINE = re.compile(r"分镜\s*(\d+)\s*[（(]\s*([\d.]+)\s*[-–~]\s*([\d.]+)\s*(?:s|秒)\s*[）)]\s*[:：]\s*(.*)")
# ④ 裸段标题格式（2026-12-16 用户实测）：单独一行「段1」，随后
# 「场景：…」「人物：…」「站位：…」「参考图：场景【04_店堂】｜
# 角色【林挽清_果坊、林父】」「镜号1（2.5s）：…」共 N 镜。
# 整行仅段号±上/下才算标题，防正文「段1里他说…」误匹配。
_SEG_HEAD_BARE = re.compile(r"^段\s*(\d+)\s*(上|下)?\s*$", re.M)
# ⑤ 小节标题格式（2026-12-16 用户实测）：「小节32　（约13.5s ·
# 4:53–7:29）」全角空格+约时长+时间范围，随后同裸段的场景/人物/
# 站位/参考图/镜号行；小节号可从任意号起（节选文档 32–52）。
_SEG_HEAD_XIAOJIE = re.compile(
    r"^(?:#{2,3}\s*)?小节\s*(\d+)\s*(上|下)?"
    r"(?:\s*[｜|:：]\s*([^（(\n]+?))?"
    r"(?:\s*[（(]\s*约?\s*([\d.]+)\s*s[^）)]*[）)])?\s*$", re.M)
_MIRROR_SHOT = re.compile(
    r"镜号\s*(\d+)\s*[（(]\s*([\d.]+)\s*s\s*[）)]\s*[:：]\s*(.*)")
_REF_LINE = re.compile(r"^参考图\s*[:：]\s*(.+)$", re.M)
_REF_GROUP = re.compile(r"(场景|角色|人物|道具|产品)\s*【([^】]+)】")
_CODE_BLOCK = re.compile(r"```[^\n]*\n(.*?)```", re.S)
_IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")
_LOOK_SUFFIX = LOOK_TAGS
SEGMENT_FORMAT_HINT = (
    "支持段标题格式：「## 段 N｜场 M｜场景 · 标题」、"
    "「## 场 M｜场景名」+「### 段 N｜标题」，或纯文本粘贴格式"
    "「场 M｜场景名」+「段 N｜标题」（段 N 上/下亦可），或单独一行"
    "「段N」+场景/人物/参考图/镜号行，或「小节N（约Xs）」+"
    "场景/人物/参考图/镜号行")


def _segment_parse_diagnosis(text: str) -> str:
    """0 段时指出最接近的段标记行与缺什么，不只列格式模板。"""
    near = []
    for no, line in enumerate((text or "").splitlines(), 1):
        t = line.strip()
        if t and re.search(r"段\s*\d+|第\s*\d+\s*段|小节\s*\d+|场\s*\d+|"
                           r"上传素材|分镜\s*\d+|镜号\s*\d+", t):
            near.append(f"第{no}行「{t[:50]}」")
        if len(near) >= 3:
            break
    if not near:
        return ("全文没找到段/场/上传素材/分镜标记，缺段标题行，"
                "如单独一行「段 1｜本段标题」")
    return ("最接近的标记：" + "；".join(near) +
            "。段标题需单独一行且段号后跟分隔符与标题，"
            "如「段 1｜掀桌」「## 段 1｜场 1｜场景 · 标题」，"
            "或单独一行「段N」「小节N（约Xs）」后跟场景/镜号行")


def _clean_upload_name(name: str) -> str:
    """上传清单括号名清洗：外部文件常写嵌套括号描述
    「（沈知夏（十年前：…））」「（周记面馆（十年前，雨夜））」，
    括号正则只能截到第一个右括号，名字会带一串描述、匹配不到
    人物表。取第一个括号/分号/逗号/冒号前的本体名。"""
    t = re.split(r"[（(；;，,：:]", str(name or ""), maxsplit=1)[0]
    return t.strip(" *、")


def _upload_name_from_prompt(prompt: str, n: int) -> str:
    """编码素材无括号名时，从代码块「图N（名字）」引用取素材名。"""
    m = re.search(r"(?:图|图片)\s*" + str(n) + r"\s*[（(]([^）)]+)[）)]",
                  prompt or "")
    return _clean_upload_name(m.group(1)) if m else ""


# ------------------------------------------------------------ 段头/分镜时长一致性


_PRICE_PITCH_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:元|块钱|块|包|袋|盒|瓶|斤)"
    r"|\d+\.\d+|包邮|下单|链接|六包|整整十|到手价|原价")


def _is_price_pitch_scene(file: str, name: str = "") -> bool:
    """场景文件名/名把产品价格话术当场景名（s9_山珍海味_9.9六包）。

    广告场场景图应是环境空镜，产品包装关联上传原图
    _ref_product.png，不 AI 生成带价格文字的场景图。"""
    stem = Path(str(file or "")).stem
    if not re.match(r"[sS]\d+[a-zA-Z]?_", stem):
        return False
    return bool(_PRICE_PITCH_RE.search(stem)
                or _PRICE_PITCH_RE.search(str(name or "")))


def _canonicalize_price_scenes(segments: list) -> None:
    """存量③价格话术场景归一：同场合并为 s<场>_场景首帧 一张
    环境空镜，段挂载同步改名去重；广告段补挂产品原图
    _ref_product.png（包装不 AI 重绘）。④清单/批量/⑤同口径，
    刷新即合并，批量不再生成价格场景图。"""
    for s in segments:
        scene_no = s.get("scene_no")
        changed = False
        uploads = []
        seen = set()
        for u in s.get("uploads") or []:
            _was_price = _is_price_pitch_scene(u.get("file") or "",
                                              u.get("name") or "")
            if _was_price:
                m = re.match(r"[sS](\d+)", Path(u["file"]).stem)
                num = scene_no or (int(m.group(1)) if m else 0)
                u = {**u, "file": f"s{num}_场景首帧.jpg",
                     "name": "场景首帧", "code": f"s{num}_场景首帧.jpg"}
                changed = True
            if u["file"] in seen and _was_price:
                # 只合并价格场景重复；普通重复挂载保留给格式校验/
                # 一键修复明示，不在解析层静默吞掉
                changed = True
                continue
            seen.add(u["file"])
            uploads.append(u)
        # 只在价格场景归一/明确广告标记时补挂产品原图：普通段台词
        # 提到价格不等于产品出镜，避免误挂+提示词未引用图号报错
        is_ad = changed or "【广告植入】" in (s.get("prompt") or "")
        if is_ad and "_ref_product.png" not in seen:
            uploads.append({"n": len(uploads) + 1,
                            "file": "_ref_product.png",
                            "code": "_ref_product.png",
                            "source": "", "name": "产品包装原图"})
            changed = True
        if changed:
            for i, u in enumerate(uploads, 1):
                u["n"] = i
            s["uploads"] = uploads
            s["ref_counts"] = {**(s.get("ref_counts") or {}),
                               "image": len(uploads)}
            # 补挂的产品原图要在提示词里有图号引用（校验/模型同口径）
            _pn = next((u["n"] for u in uploads
                        if u["file"] == "_ref_product.png"), None)
            if _pn and f"图{_pn}" not in (s.get("prompt") or "") \
                    and f"图 {_pn}" not in (s.get("prompt") or ""):
                s["prompt"] = (s.get("prompt") or "").rstrip() + \
                    f"\n产品包装参考图{_pn}（产品包装原图），" \
                    "包装外观与文字以原图为准，不重绘价格文字。"


def parse_segment_prompts(text: str) -> dict:
    """解析《视频提示词.md》：通用负向词 + 逐段（上传素材/代码块/分镜时间戳）。

    兼容生成格式（## 段 N｜场 M｜场景 · 标题）与场/段层级格式
    （## 场 M｜场景名 + ### 段 N｜标题，含段 N 上/下拆段）。
    内部 index 按文档顺序顺延（上/下不撞号），label 保留「段16上」
    显示；场号/场景名取所属场标题，场号不连续不报错。
    """
    text = text or ""
    negative = ""
    m = re.search(r"通用负向词.*?\n\s*```[^\n]*\n(.*?)```", text, re.S)
    if m:
        negative = " ".join(m.group(1).split())
    else:
        # 纯文本格式：通用负向词后是 TEXT/复制 标记 + 裸文本，
        # 截到第一个场/段标题为止
        nm = re.search(
            r"通用负向词[^\n]*\n(.*?)(?=^(?:##\s*)?场\s*\d+\s*[｜|:：]"
            r"|^(?:#{2,3}\s*)?段\s*\d+\s*(?:上|下)?\s*[｜|:：]|\Z)",
            text, re.S | re.M)
        if nm:
            keep = [ln.strip() for ln in nm.group(1).splitlines()
                    if ln.strip() and ln.strip() not in ("TEXT", "复制")
                    and not ln.strip().startswith("```")]
            negative = " ".join(" ".join(keep).split())
    # 场标题与段标题按出现顺序扫描：场标题给后续段提供场景上下文，
    # 段正文截到下一个场/段标题为止（场标题不混进上一段正文）
    events = [(h.start(), "scene", h) for h in _PD_SCENE_HEAD.finditer(text)]
    events += [(h.start(), "seg", h) for h in _SEG_HEAD.finditer(text)]
    events += [(h.start(), "seg_bare", h)
               for h in _SEG_HEAD_BARE.finditer(text)]
    events += [(h.start(), "seg_xiaojie", h)
               for h in _SEG_HEAD_XIAOJIE.finditer(text)]
    events.sort(key=lambda x: x[0])
    segments = []
    _ref_files: dict[str, dict] = {}   # 参考图行资产名→文件/编码（跨段稳定）
    _ref_counters = {"scene": 0, "character": 0, "prop": 0}
    cur_scene_no: int | None = None
    cur_scene = ""
    for i, (pos, kind, h) in enumerate(events):
        if kind == "scene":
            cur_scene_no = int(h.group(1))
            cur_scene = h.group(2).strip()
            continue
        body = text[h.end(): events[i + 1][0]
                    if i + 1 < len(events) else len(text)]
        cm = _CODE_BLOCK.search(body)
        if cm:
            prompt = cm.group(1).strip()
        else:
            # 纯文本格式无代码块：正文即提示词，去上传素材行与
            # 网页复制残留的 TEXT/复制 标记行
            keep = []
            for ln in body.splitlines():
                t = ln.strip()
                if not t or t in ("TEXT", "复制", "Copy", "copy"):
                    continue
                if _UPLOAD_LINE.match(t):
                    continue
                keep.append(ln.rstrip())
            prompt = "\n".join(keep).strip()
        declared = int(h.group(1))
        part = h.group(2) or ""
        if kind in ("seg_bare", "seg_xiaojie"):
            seg_scene_no = cur_scene_no
            sm = re.search(r"^场景\s*[:：]\s*(.+)$", body, re.M)
            scene_line = sm.group(1).strip() if sm else ""
            # 场景行「白天｜小店·店堂（试吃）｜小店：木格窗…」取中段
            # 作标题/场景名，不把整行描述塞进段卡标题
            parts = [x.strip() for x in scene_line.split("｜") if x.strip()]
            scene_title = parts[1] if len(parts) >= 2 else scene_line
            head_title = (h.group(3) or "").strip() \
                if kind == "seg_xiaojie" else ""
            raw_title = head_title or scene_title or \
                f"{'小节' if kind == 'seg_xiaojie' else '段'}{declared}{part}"
        else:
            seg_scene_no = int(h.group(3)) if h.group(3) else cur_scene_no
            raw_title = h.group(4).strip()
        if kind in ("seg_bare", "seg_xiaojie"):
            scene = raw_title
            title = raw_title
        elif cur_scene:
            # 场/段层级：场景取场标题，段标题里的「·」是标题本身
            scene = cur_scene
            title = f"{cur_scene} · {raw_title}"
        elif "·" in raw_title:
            scene = raw_title.split("·")[0].strip()
            title = raw_title
        else:
            scene = raw_title
            title = raw_title
        uploads = []
        um = _UPLOAD_LINE.search(body)
        if um:
            for n, fn, name in _UPLOAD_ITEM.findall(um.group(1)):
                code = fn.strip()
                # 外部资产包写法带目录（慢火_蛋糕粉版_资产/产品参考/
                # 产品参考_….png）：资产文件名只取最后一段，目录只作
                # 来源/类别线索。旧口径把整条路径当文件名，④上传按
                # basename 落盘、⑤按整条路径找图，永远对不上缺图。
                # 编码素材（C01/S01/P00）无扩展名：落盘文件名补 .jpg。
                fname = Path(code).name if Path(code).suffix.lower() \
                    in _IMG_EXTS else f"{Path(code).stem}.jpg"
                uname = _clean_upload_name(name) \
                    or _upload_name_from_prompt(prompt, int(n))
                if not uname:
                    if re.match(r"S\d+$", code):
                        uname = scene
                    elif code == "P00":
                        uname = "产品包装"
                    else:
                        uname = code
                uploads.append({"n": int(n), "file": fname, "code": code,
                                "source": code if "/" in code else "",
                                "name": uname})
        ref_declared = False
        if not uploads:
            rm = _REF_LINE.search(body)
            groups = _REF_GROUP.findall(rm.group(1)) if rm else []
            if not groups:
                pm = re.search(r"^人物\s*[:：]\s*(.+)$", body, re.M)
                if pm:
                    groups = [("角色", pm.group(1))]
            kind_map = {"场景": "scene", "角色": "character",
                        "人物": "character", "道具": "prop",
                        "产品": "product"}
            for gname, names in groups:
                for raw_name in re.split(r"[、，,]", names):
                    nm = raw_name.strip().strip("【】")
                    if not nm:
                        continue
                    ref_declared = True
                    if nm in _ref_files:
                        ent = dict(_ref_files[nm])
                    else:
                        k = kind_map[gname]
                        dm = re.match(r"^(\d+)[_-](.+)$", nm)
                        if k == "scene":
                            num = int(dm.group(1)) if dm else \
                                _ref_counters["scene"] + 1
                            _ref_counters["scene"] = max(
                                _ref_counters["scene"], num)
                            base = dm.group(2) if dm else nm
                            ent = {"file": f"s{num:02d}_{base}.jpg",
                                   "code": f"S{num:02d}", "name": base}
                        elif k == "product":
                            ent = {"file": "P00.jpg", "code": "P00",
                                   "name": nm}
                        elif k == "character":
                            _ref_counters["character"] += 1
                            code = f"C{_ref_counters['character']:02d}"
                            ent = {"file": f"{code}_{nm}.jpg",
                                   "code": code, "name": nm}
                        else:
                            _ref_counters["prop"] += 1
                            code = f"P{_ref_counters['prop']:02d}"
                            ent = {"file": f"{code}_{nm}.jpg",
                                   "code": code, "name": nm}
                        _ref_files[nm] = ent
                    uploads.append({"n": len(uploads) + 1, **ent})
        shots = [{"n": int(n), "start": float(a), "end": float(b),
                  "text": t.strip()}
                 for n, a, b, t in _SHOT_LINE.findall(prompt)]
        if not shots:
            # 镜号N（Xs）：单镜时长，累加成起止时间轴
            acc = 0.0
            for n, dur, t in _MIRROR_SHOT.findall(prompt):
                d = float(dur)
                shots.append({"n": int(n), "start": round(acc, 1),
                              "end": round(acc + d, 1), "text": t.strip()})
                acc += d
        shot_max_end = round(max((s["end"] for s in shots), default=0.0), 1)
        duration = shot_max_end
        # DeepSeek 模板段头带生成秒数（段1｜场1｜标题｜0:00–0:12｜
        # 12s｜6分镜）：段头秒数是生成参数，优先于分镜时间预算求和；
        # 但必须与分镜最大结束秒比对（duration_mismatch），用户改
        # 正文分镜后段头没跟上时⑤硬拦+一键同步，不静默按段头提交
        header_start = header_end = header_duration = None
        if kind == "seg":
            header_start, header_end, header_duration = \
                _header_clock_parts(raw_title)
        if header_duration is not None:
            duration = header_duration
        if not duration and kind in ("seg_bare", "seg_xiaojie"):
            # 无镜号时长：小节标题「约Xs」优先，否则回退默认段长
            duration = float(h.group(4)) if kind == "seg_xiaojie" \
                and h.group(4) else SEGMENT_DEFAULT_SECONDS
        _up_text = um.group(1) if um else ""
        _ref_counts = {
            "image": len(uploads),
            "video": len(re.findall(r"(?:视频|Video)\s*\d+\s*=", _up_text))
                     + len(re.findall(r"\.(?:mp4|mov|webm)\b", _up_text, re.I)),
            "audio": len(re.findall(r"(?:音频|Audio)\s*\d+\s*=", _up_text))
                     + len(re.findall(r"\.(?:wav|mp3|m4a)\b", _up_text, re.I)),
        }
        _neg_m = re.search(r"(?m)^\s*负向(?:清单)?\s*[:：]\s*(.+)$", prompt)
        seg_negative = _neg_m.group(1).strip() if _neg_m else ""
        segments.append({
            "index": len(segments) + 1, "declared_index": declared,
            "part": part,
            "label": f"{'小节' if kind == 'seg_xiaojie' else '段'}"
                     f"{declared}{part}",
            "scene_no": seg_scene_no,
            "title": title, "scene": scene, "uploads": uploads,
            "prompt": prompt, "shots": shots, "duration": duration,
            "head_kind": kind, "shot_max_end": shot_max_end,
            "header_duration": header_duration,
            "header_start": header_start, "header_end": header_end,
            # 11:xx–11:xx 类占位起止：模型不知道全片累计秒数时
            # 自创占位，系统修复按累计时长回填（见 repair）
            "header_placeholder": bool(
                _HEADER_PLACEHOLDER_RANGE.search(raw_title or "")
                and re.search(r"[xX]", raw_title or "")),
            "header_span": (round(header_end - header_start, 1)
                            if header_start is not None
                            and header_end is not None else None),
            # 每段负向：文档写了用文档的；缺失（旧文档）标记出来，
            # ⑤提交时 prompt_with_negatives 自动补齐，不阻断生成
            "negative": seg_negative or SEGMENT_NEGATIVE_CN,
            "negative_missing": not seg_negative,
            "ref_declared": ref_declared, "ref_counts": _ref_counts,
        })
        segments[-1]["duration_mismatch"] = \
            segment_duration_mismatch(segments[-1])
    # 人物名归一化 + 造型变体：清单括号名常带描述后缀（「张佳琳
    # 前期人物图，三视图+人脸同图」「万鑫人物图」），不剥掉就匹配
    # 不到人物表、造型一个没用上（2026-12-16 用户截图：三人全生成
    # 黑色西装）。统一剥序号/人物图/三视图后缀与造型段，标注
    # character/look_tag；同文档有「张佳琳后期」时无后缀的
    # 「张佳琳」(C01) 即前期造型，④不二次展开、⑤不挂错造型图。
    from . import pd_looks as _looks
    variant_bases = {}
    for s in segments:
        for u in s["uploads"]:
            if asset_kind(u.get("source") or u["file"], u["name"]) != "character":
                continue
            base, tag = _looks.normalize_character_name(u["name"], u["file"])
            u["character"] = base
            u["_explicit_look_tag"] = tag
            if tag:
                u["look_tag"] = tag
                variant_bases[base] = tag
    for s in segments:
        for u in s["uploads"]:
            if asset_kind(u.get("source") or u["file"], u["name"]) != "character":
                continue
            base = u.get("character") or ""
            if not u.get("look_tag") and base in variant_bases:
                u["look_tag"] = "前期" if variant_bases[base] == "后期" \
                    else "造型1"
            if base:
                # 显示名只带显式造型段；推断的前期（C01）不改名
                u["name"] = base + (u.pop("_explicit_look_tag", "") or "")
    # 未识别标题明示（不得静默合并进上一段）：代码块外的段/场/
    # 小节/【段落N】标题行若没被任一标题正则认出，逐行报出，
    # ③横幅与⑤格式问题同口径提示改标题格式（2026-12-19 用户
    # 疑解析漏认标题——本例山珍海味原始标题与解析序列一致，
    # 乱序在文档本身；此警告防未来变体被静默吞段）
    _canonicalize_price_scenes(segments)
    _event_starts = {pos for pos, _k, _h in events}
    unparsed_headings = []
    _in_code = False
    _off = 0
    for _ln, _line in enumerate(text.splitlines(keepends=True), 1):
        _s = _line.strip()
        if _s.startswith("```"):
            _in_code = not _in_code
        elif not _in_code and re.match(
                r"(?:#{1,4}\s*)?(?:段|场|小节)\s*\d+"
                r"|【段落\s*\d+[^】]*】", _s):
            _line_start = _off + (len(_line) - len(_line.lstrip()))
            if not any(abs(_line_start - _p) <= 4
                       for _p in _event_starts):
                unparsed_headings.append(
                    {"line": _ln, "text": _s[:120]})
        _off += len(_line)
    return {"negative": negative, "segments": segments,
            "unparsed_headings": unparsed_headings,
            "diagnosis": "" if segments else _segment_parse_diagnosis(text),
            "placeholder_count": len(PLACEHOLDER_RE.findall(text or "")),
            "total_seconds": round(sum(s["duration"] for s in segments), 1)}


# ------------------------------------------------------------ 出镜必挂校验
# 根因（2026-12-17 用户核查）：③规则从未写死「分镜出镜人物必须挂
# 设定图」，也无自动核对——铜鱼旧版 54 段漏挂 5 段（段52 许助理
# 主出镜、段2 童年小满、段28/42 宋屿反应镜头、段3 秀英背景），
# 反应镜头/段尾入场人物最容易漏，生成时脸靠模型猜必换脸。
# 口径：分镜里每个出镜具名人物（含反应/背景/段尾入场）必须挂对应
# 造型阶段设定图；台词引文里仅提及不出镜不挂；无名群演不在人物
# 表/资产名册里天然不挂；错造型阶段算漏挂。场景/关键道具实物
# 出镜同理。单段参考图≤10（视频/音频≤5）与必挂冲突时优先主出镜
# 人物+场景+产品，反应/背景/小道具取舍并在报告明示。
_GENERIC_ASSET_NAMES = {"产品", "产品包装", "包装", "场景首帧", "场景",
                        "人物", "角色", "道具", "产品图", "使用图",
                        "关键道具", "主要道具", "核心道具", "关键人物",
                        "道具图", "场景图", "人物图", "设定图", "参考图"}
_FILE_DOC_WORDS = ("协议", "合同", "报告", "通知书", "证明", "证书",
                   "账本", "收据", "发票", "单据", "文件", "文书")


def _stem_descriptive(file: str) -> str:
    """文件名词干里的描述部分：s4b_医院缴费窗口→医院缴费窗口。"""
    stem = Path(str(file or "")).stem
    stem = re.sub(r"^[sS]\d+[a-zA-Z]?[_-]", "", stem)
    stem = re.sub(r"^\d+[_-]", "", stem)
    stem = re.sub(r"^[CP]\d+[_-]?", "", stem)
    return stem.strip("_- ")


def _asset_display_name(file: str, name: str = "") -> str:
    """资产显示名：③给的是通用名（场景首帧/道具等）或编码本身时，
    改用文件名词干描述，防多张卡同名、提示词主体丢失。"""
    name = str(name or "").strip()
    stem = Path(str(file or "")).stem
    if name and name not in _GENERIC_ASSET_NAMES and name != stem:
        return name
    return _stem_descriptive(file) or name or stem


def _is_file_doc(name: str, file: str = "") -> bool:
    text = f"{name} {_stem_descriptive(file)}"
    return any(w in text for w in _FILE_DOC_WORDS)


def _prompt_template_only(raw: str) -> bool:
    """提示词是否只剩模板空句（无主体描述），生成必然自由发挥。"""
    body = str(raw or "")
    body = re.sub(r"【画风硬约束[^】]*】.*?避免：[^\n]*", "", body, flags=re.S)
    body = re.sub(r"【修改意见[^】]*】.*", "", body, flags=re.S)
    body = body.strip(" \n。")
    if not body:
        return True
    m = re.match(r"^(?:道具图|场景首帧空镜图|场景首帧图|场景图)"
                 r"[:：]\s*([^，。；;]+)[，。]?(.*)$", body, re.S)
    if not m:
        return False
    subject, rest = m.group(1).strip(), m.group(2)
    if subject in _GENERIC_ASSET_NAMES:
        return True
    rest_clean = re.sub(
        r"干净(浅灰)?背景|主体完整(居中)?|无人物|无人脸|无人影|"
        r"无文字无水印|无文字|无水印|严格空镜|画面中没有任何人物|"
        r"不要出现任何角色|光线色调与剧本一致|"
        r"机位[:：]广角全景建立镜头，交代空间布局与纵深|"
        r"[，。；;、\s]", "", rest)
    return len(rest_clean) < 4


def _visible_shot_text(seg: dict) -> list[str]:
    """每镜可见画面文本：去台词引文（仅提及不算出镜）。"""
    texts = [s.get("text") or "" for s in seg.get("shots") or []]
    if not texts:
        keep = []
        for ln in (seg.get("prompt") or "").splitlines():
            t = ln.strip()
            if not t or re.match(r"(负向|音效|风格|上传素材|参考图|素材职责)",
                                 t):
                continue
            keep.append(t)
        texts = keep
    out = []
    for t in texts:
        t = re.sub(r"[“「『{][^”」』}]*[”」』}]", "", t)
        t = re.sub(r'"[^"]*"', "", t)
        out.append(t)
    return out


def _alias_visible(text: str, alias: str) -> bool:
    """别名在画面文本里真出镜（排除提到/想起/名字/档案等提及）。"""
    if not alias or alias not in text:
        return False
    t = re.sub(r"(?:提到|想起|听说|念起|关于|提起)\s*" + re.escape(alias),
               "", text)
    t = re.sub(re.escape(alias) + r"\s*的(?:名字|档案|招牌|传闻|故事|照片)",
               "", t)
    return alias in t


def segment_mount_report(parsed: dict, characters: dict | None = None,
                         model: str = "wan3") -> dict:
    """逐段核对出镜必挂 + 参考素材上限。纯逻辑不改文档。

    characters=人物表 {名: info}（可空，名册再并入全片人物资产）；
    返回逐段 missing/over_limit 与汇总清单。旧文档只报告不阻断，
    是否拦截由调用方按新生成/⑤提交口径决定。
    """
    from .product_drama import ref_limits  # 延迟import防循环：模型注册表留 product_drama
    from . import pd_looks as _looks
    limits = ref_limits(model)
    segs = parsed.get("segments") or []
    # 人物名册：人物表 + 全片人物资产（别名=全名+末两字简称，唯一才用）
    roster: dict[str, dict] = {}
    for name in (characters or {}):
        if name:
            roster[name] = {"name": name, "looks": set(), "assets": {}}
    asset_by_key: dict[tuple, dict] = {}
    prop_assets: dict[str, dict] = {}
    for s in segs:
        for u in s.get("uploads") or []:
            kind = asset_kind(u.get("source") or u["file"], u["name"])
            if kind == "character":
                base = u.get("character") or _looks.normalize_character_name(
                    u["name"], u["file"])[0]
                if not base:
                    continue
                ent = roster.setdefault(
                    base, {"name": base, "looks": set(), "assets": {}})
                tag = u.get("look_tag") or ""
                if tag:
                    ent["looks"].add(tag)
                ent["assets"].setdefault(tag, u)
                asset_by_key[(base, tag)] = u
            elif kind in ("prop", "product", "product_use"):
                nm = re.sub(r"(使用图|设定图|参考图|图)$", "",
                            (u.get("name") or "").strip())
                if len(nm) >= 2 and nm not in _GENERIC_ASSET_NAMES:
                    prop_assets.setdefault(nm, {**u, "kind": kind})
    for name, info in (characters or {}).items():
        if name in roster:
            for lk in (info or {}).get("looks") or []:
                tag = _looks.look_tag(lk.get("label") or "")
                if tag:
                    roster[name]["looks"].add(tag)
    alias_owner: dict[str, str] = {}
    _title_words = {"助理", "老师", "医生", "护士", "经理", "老板",
                    "师傅", "先生", "小姐", "阿姨", "叔叔", "哥哥",
                    "姐姐", "弟弟", "妹妹", "妈妈", "爸爸"}
    for name in roster:
        cands = [name] + ([name[-2:]] if len(name) >= 3
                          and name[-2:] not in _title_words else [])
        for a in cands:
            if a in alias_owner and alias_owner[a] != name:
                alias_owner[a] = ""      # 简称撞名不用，防误报
            else:
                alias_owner.setdefault(a, name)
    per_seg: dict[int, dict] = {}
    flat: list[dict] = []
    over_segs: list[dict] = []
    for s in segs:
        label = s.get("label") or f"段{s['index']}"
        uploads = s.get("uploads") or []
        counts = dict(s.get("ref_counts") or {"image": len(uploads),
                                              "video": 0, "audio": 0})
        counts["image"] = len(uploads)
        over = {k: {"count": counts.get(k, 0), "limit": limits[k]}
                for k in limits if counts.get(k, 0) > limits[k]}
        mounted_chars: dict[str, list[str]] = {}
        mounted_files = set()
        has_scene = False
        scene_names: list[str] = []
        for u in uploads:
            mounted_files.add(u["file"])
            kind = asset_kind(u.get("source") or u["file"], u["name"])
            if kind == "scene":
                has_scene = True
                scene_names += [u.get("name") or "",
                                _stem_descriptive(u["file"])]
            elif kind == "character":
                # 文件名是资产ID：01_村婶甲.jpg 即村婶甲，括号名带
                # 「试吃反应/成年主」后缀不能让已挂人物被判漏挂，
                # 否则补挂把同一文件再挂一次（段22/38/39重复根因）
                _stem = re.sub(r"^\d+_", "", Path(u["file"]).stem)
                base = _stem if _stem in roster else (
                    u.get("character") or _looks.normalize_character_name(
                        u["name"], u["file"])[0])
                mounted_chars.setdefault(base, []).append(
                    u.get("look_tag") or "")
        texts = _visible_shot_text(s)
        # 场景名里含人物简称时不算出镜（永福日用品厂≠周永福出镜，
        # 2026-12-18 丝瓜抹布 19 处假漏挂源于此）：校验前剔除
        # 本段场景名，人物真被叫简称出镜仍能命中
        for _sn in sorted(set(scene_names + [s.get("scene") or ""]),
                          key=len, reverse=True):
            if len(_sn) >= 3:
                texts = [t.replace(_sn, "") for t in texts]
        joined = "\n".join(texts)
        missing: list[dict] = []
        for name, ent in roster.items():
            aliases = [a for a, o in alias_owner.items()
                       if o == name and a]
            hit_shots = [i for i, t in enumerate(texts)
                         if any(_alias_visible(t, a) for a in aliases)]
            if not hit_shots:
                continue
            # 造型阶段：别名+阶段词 / 阶段词+别名 / 「名造型：阶段」
            required = ""
            for tag in LOOK_TAGS:
                if any(re.search(re.escape(a) + r"\s*" + tag, joined)
                       or re.search(tag + r"\s*" + re.escape(a), joined)
                       or re.search(re.escape(a) + r"造型\s*[:：]\s*" + tag,
                                    joined) for a in aliases):
                    required = tag
                    break
            mounted_tags = mounted_chars.get(name)
            if mounted_tags is None and name.endswith("们") \
                    and len(name) >= 3:
                # 群像名（村婶们）由成员（村婶甲/村婶乙）挂载覆盖：
                # ①人物表写群像、②拆成甲/乙时，段里挂了甲/乙却报
                # 「村婶们漏挂」是误报（2026-12-19 山珍海味段15-17）
                _base = name[:-1]
                if any(mn.startswith(_base) and mn != name
                       for mn in mounted_chars):
                    continue
            if mounted_tags is not None and (
                    not required or required in mounted_tags
                    or (not any(mounted_tags) and len(ent["looks"]) <= 1)):
                continue
            speaking = any(re.search(re.escape(a) + r"\s*(?:说|喊|问|答|道)",
                                     joined) for a in aliases)
            main = (speaking or len(hit_shots) >= 2 or hit_shots[0] <= 1
                    or "特写" in joined)
            known = (asset_by_key.get((name, required))
                     or next(iter(ent["assets"].values()), None))
            missing.append({
                "segment": s["index"], "label": label, "kind": "character",
                "name": name, "look": required,
                "priority": "main" if main else "reaction",
                "reason": ("错造型阶段：出镜需「%s」造型，挂的是「%s」"
                           % (required, "、".join(t or "无阶段"
                                                  for t in mounted_tags))
                           if mounted_tags is not None
                           else "出镜未挂设定图"
                           + ("（反应/背景镜头）" if not main else "")),
                "wrong_look": mounted_tags is not None,
                "asset_file": (known or {}).get("file", ""),
                "asset_name": (known or {}).get("name", name + required),
                "tradeoff": len(uploads) >= limits["image"] and not main,
            })
        if not has_scene and uploads:
            missing.append({
                "segment": s["index"], "label": label, "kind": "scene",
                "name": s.get("scene") or "场景", "look": "",
                "priority": "main", "reason": "未挂场景首帧图",
                "wrong_look": False, "asset_file": "",
                "asset_name": s.get("scene") or "场景",
                "tradeoff": False})
        for nm, u in prop_assets.items():
            if u["file"] in mounted_files or nm not in joined:
                continue
            if not _alias_visible(joined, nm):
                continue
            is_product = u["kind"] in ("product", "product_use")
            missing.append({
                "segment": s["index"], "label": label,
                "kind": u["kind"], "name": nm, "look": "",
                "priority": "main" if is_product else "prop",
                "reason": "实物出镜未挂图" + ("（小物）" if not is_product
                                             else ""),
                "wrong_look": False, "asset_file": u["file"],
                "asset_name": u.get("name") or nm,
                "tradeoff": len(uploads) >= limits["image"]
                            and not is_product})
        order = {"main": 0, "reaction": 1, "prop": 2}
        missing.sort(key=lambda x: order.get(x["priority"], 9))
        per_seg[s["index"]] = {"missing": missing,
                               "over_limit": over or None,
                               "ref_counts": counts,
                               "ref_limits": limits}
        flat += missing
        if over:
            over_segs.append({"segment": s["index"], "label": label,
                              "over_limit": over, "ref_counts": counts})
    return {"segments": per_seg, "missing_items": flat,
            "missing_count": len({x["segment"] for x in flat}),
            "missing_item_count": len(flat),
            "over_limit_segments": over_segs,
            "tradeoff_items": [x for x in flat if x.get("tradeoff")],
            "ref_limits": limits}


def fix_segment_mounts(p, ep: str = "EP001",
                       model: str | None = None) -> dict:
    """一键补挂（用户点击才执行）：把漏挂的已知资产追加进对应段
    上传素材清单并补引用句；错造型换成正确造型资产。旧版先备份
    历史/；超 10 张上限的低优先级项不补、列入取舍清单明示；
    资产全片无先例（不知文件名）的不编造、列入 skipped。"""
    from .product_drama import _backup_doc_version, _prompts_path, load_character_table  # 延迟import防循环：IO助手待第4/5步归位
    cfg = p.product_drama() or {}
    model = "seedance-2.5"  # 商品短剧固定，旧 target 回退

    f = _prompts_path(p.root, ep)
    if not f.is_file():
        raise ValueError("还没有视频提示词.md，无可补挂")
    text = f.read_text(encoding="utf-8", errors="replace")
    parsed = parse_segment_prompts(text)
    characters = load_character_table(p.root, ep)["characters"]
    report = segment_mount_report(parsed, characters, model)
    if not report["missing_items"]:
        return {"fixed": [], "skipped": [], "tradeoff": [],
                "backup": "", "report": report}
    limits = report["ref_limits"]
    events = [(h.start(), "scene", h) for h in _PD_SCENE_HEAD.finditer(text)]
    events += [(h.start(), "seg", h) for h in _SEG_HEAD.finditer(text)]
    events += [(h.start(), "seg", h) for h in _SEG_HEAD_BARE.finditer(text)]
    events += [(h.start(), "seg", h)
               for h in _SEG_HEAD_XIAOJIE.finditer(text)]
    events.sort(key=lambda x: x[0])
    seg_events = [(i, pos, h) for i, (pos, kind, h) in enumerate(events)
                  if kind == "seg"]
    fixed, skipped, tradeoff = [], [], []
    # 倒序改段块，前面段的偏移不受影响
    for order_idx in range(len(seg_events) - 1, -1, -1):
        i, pos, h = seg_events[order_idx]
        seg = parsed["segments"][order_idx] \
            if order_idx < len(parsed["segments"]) else None
        if not seg:
            continue
        items = report["segments"].get(seg["index"], {}).get("missing") or []
        if not items:
            continue
        end = events[i + 1][0] if i + 1 < len(events) else len(text)
        block = text[pos:end]
        um = _UPLOAD_LINE.search(block)
        if not um:
            skipped += [{**x, "skip_reason": "本段无上传素材清单行，"
                         "请在③编辑里手动补挂"} for x in items]
            continue
        word = "图片" if "图片" in um.group(1) else "图"
        cur = len(seg.get("uploads") or [])
        adds, refs = [], []
        for x in items:
            if not x.get("asset_file"):
                skipped.append({**x, "skip_reason":
                                "全片无此资产先例，不知文件名，"
                                "请在③编辑里手动补挂"})
                continue
            if x.get("wrong_look"):
                wrong = next((u for u in seg["uploads"]
                              if (u.get("character") or "") == x["name"]),
                             None)
                if wrong and wrong["file"] != x["asset_file"]:
                    block = block.replace(f"`{wrong['file']}`",
                                          f"`{x['asset_file']}`", 1)
                    block = block.replace(f"（{wrong['name']}）",
                                          f"（{x['asset_name']}）", 1)
                    fixed.append(x)
                else:
                    skipped.append({**x, "skip_reason":
                                    "正确造型资产与已挂相同，"
                                    "请核对造型阶段"})
                continue
            if cur + len(adds) >= limits["image"]:
                tradeoff.append({**x, "skip_reason":
                                 f"本段已挂 {cur + len(adds)} 张达上限 "
                                 f"{limits['image']}，优先主出镜人物+场景"
                                 "+产品，此项取舍不补（拆段或减挂后可补）"})
                continue
            if x.get("asset_file") in {u["file"] for u in seg.get("uploads") or []}:
                continue  # 已挂同文件不重复补挂/堆参考行
            n = cur + len(adds) + 1
            adds.append(f"{word} {n} = `{x['asset_file']}`"
                        f"（{x['asset_name']}）")
            kind_txt = {"character": "人物形象", "scene": "场景"}.get(
                x["kind"], "道具")
            refs.append(f"{kind_txt}参考{word}{n}（{x['asset_name']}）。")
            fixed.append(x)
        if adds:
            line = um.group(0).rstrip()
            block = block.replace(um.group(0),
                                  line + "、" + "、".join(adds), 1)
            ref_txt = "".join(refs)
            shot_m = re.search(r"(?m)^分镜\s*1\s*[（(]|^镜号\s*1\s*[（(]",
                               block)
            if shot_m:
                block = (block[:shot_m.start()] + ref_txt + "\n"
                         + block[shot_m.start():])
            else:
                um2 = _UPLOAD_LINE.search(block)
                at = um2.end() if um2 else 0
                block = block[:at] + "\n" + ref_txt + block[at:]
        text = text[:pos] + block + text[end:]
    backup = ""
    if fixed:
        backup = _backup_doc_version(p, f)
        f.write_text(text, encoding="utf-8")
    after = segment_mount_report(parse_segment_prompts(text),
                                 characters, model)
    return {"fixed": fixed, "skipped": skipped, "tradeoff": tradeoff,
            "backup": backup, "report": after}


# 生成占位行两种措辞都认：旧「[N 字符已写入…不要重复重写]」与
# 引擎历史压缩的「（历史参数已省略 N 字符…禁止抄入文件）」。
# 2026-12-16 实测后者不在旧正则里，模型整批抄回 14 行且清理/校验全漏。
PLACEHOLDER_RE = re.compile(
    r"(?:\[\d+\s*字符已写入[^\]]*不要重复重写\]"
    r"|[（(]历史参数已省略\s*\d+\s*字符[^\n）)]*[）)]"
    r"|〈系统占位·本批\d+字正文已落盘[^〉]*〉)")


def strip_placeholder_lines(text: str) -> tuple[str, int]:
    """剔除占位行（整行删除），其余正文逐字保留。
    返回 (新文本, 剔除行数)。已有段正文绝不改动——续写补齐只靠它
    清占位、只 append 缺失段。"""
    out, removed = [], 0
    for ln in (text or "").splitlines(keepends=True):
        cleaned, n = PLACEHOLDER_RE.subn("", ln)
        removed += n
        if n and not cleaned.strip():
            continue
        out.append(cleaned)
    return "".join(out), removed


def cleanup_placeholder_doc(p, ep: str, filename: str) -> dict:
    """①②文档占位行自动清理：旧版备份到 历史/，只删占位行、
    正文原样保留。无占位时不写文件。"""
    from .product_drama import _backup_doc_version  # 延迟import防循环：IO助手待后续归位
    f = p.ep_dir(ep) / filename
    if not f.is_file():
        return {"placeholder_removed": 0, "backup": ""}
    text = f.read_text(encoding="utf-8", errors="replace")
    cleaned, removed = strip_placeholder_lines(text)
    if not removed:
        return {"placeholder_removed": 0, "backup": ""}
    backup = _backup_doc_version(p, f)
    f.write_text(cleaned, encoding="utf-8")
    return {"placeholder_removed": removed, "backup": backup}


_DIALOGUE_SKIP_SPEAKERS = {
    "场景", "人物", "画面", "台词", "音效", "风格", "负向", "时间",
    "地点", "镜头", "分镜", "旁白说明", "备注", "说明", "目标",
    "产品", "卖点", "价格", "人物表", "场景表", "梗概", "植入说明",
    # 页眉字段行不是台词（山珍海味②页眉目标时长/画风/③拆段口径
    # 曾被误提716字台词，污染覆盖与时长估算）
    "剧名", "目标时长", "画风", "③拆段口径", "拆段口径",
    "原产品整体替换", "广告植入段所在场次与时间点",
    # 植入说明/规划区标签（2026-12-19 山珍海味：- **广告植入场**：
    # 说明行被当成一句115字台词，③永远覆盖不了、完整性永不通过）
    "广告植入场", "铺垫点清单", "产品卖点/价格落点", "产品卖点",
    "价格落点", "压缩口径", "核心台词", "剧本修改意见落实",
    "①关键剧情点去向", "关键剧情点去向",
}


def normalize_dialogue(text: str) -> str:
    """台词归一化：只留文字/字母/数字，去标点空白引号，供逐字覆盖匹配。"""
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "", str(text or ""))


def _clean_dialogue_line(text: str) -> str:
    t = str(text or "").strip().strip("*_`> ")
    t = re.sub(r"^【(?:广告植入|铺垫)】\s*", "", t)
    t = re.sub(r"^[“「『\"']|[”」』\"']$", "", t.strip())
    return t.strip()


def extract_script_dialogues(script_text: str) -> list[dict]:
    """从②剧本提取对白行（宁可少报，不把舞台指示当台词）。

    认：- **人物**（动作/语气）：台词 / **人物**：台词 /
    人物：（语气）台词 / 旁白：… / 口播：…（旁白口播计入覆盖）。
    不认：表格行、场标题、**场景**/**人物**/**画面**/**台词** 行、
    【…】舞台指示行、无说话人的散文段落。
    """
    out: list[dict] = []
    scene_no = None
    in_table = False
    # 有场标题的剧本：台词只在正文场内。文件头/植入说明/人物表/
    # 场景表区的「**标签**：说明」不是台词（广告植入场说明行曾被
    # 当台词计入覆盖分母，③逐字覆盖永远差这一句）。无场标题的
    # 纯对白稿保持旧口径全文提取。
    _has_scenes = bool(re.search(
        r"(?m)^#{1,4}\s*(?:第\s*\d+\s*场|场\s*\d+)\b",
        script_text or ""))
    for raw in (script_text or "").splitlines():
        line = raw.strip()
        sm = re.match(r"^#{1,4}\s*(?:第\s*(\d+)\s*场|场\s*(\d+))\b", line)
        if sm:
            scene_no = int(sm.group(1) or sm.group(2))
            continue
        if _has_scenes and scene_no is None:
            continue
        if line.startswith("|"):
            continue
        if not line or line.startswith("#") or line.startswith(">"):
            continue
        if re.match(r"^\*\*(场景|人物|画面|台词|音效|风格)\*\*", line):
            continue
        if re.match(r"^【[^】]+】\s*$", line):
            continue
        body = re.sub(r"^[-*+]\s+", "", line)
        body = re.sub(r"^【(?:广告植入|铺垫)】\s*", "", body)
        m = re.match(
            r"^\*\*([^*：:（）()]{1,12})\*\*\s*"
            r"(?:[（(]([^）)]*)[）)])?\s*[:：]\s*(.+)$", body)
        if not m:
            m = re.match(
                r"^([\u4e00-\u9fffA-Za-z]{2,8})\s*"
                r"(?:[（(]([^）)]*)[）)])?\s*[:：]\s*(.+)$", body)
            # 无星号写法只认已知说话人形态：旁白/口播/画外音或
            # 括号语气存在，避免把「时间：夜」等字段当台词
            if m and not (m.group(2) or m.group(1) in
                          ("旁白", "口播", "画外音", "内心独白")):
                m = None
        if not m:
            continue
        speaker = m.group(1).strip()
        if speaker in _DIALOGUE_SKIP_SPEAKERS:
            continue
        tone = (m.group(2) or "").strip()
        raw_text = m.group(3)
        if not tone:
            # ②标准格式「**人物**：（语气/动作）台词」语气在冒号后：
            # 不剥离则语气混进台词归一化（覆盖对账错位）且情绪语速
            # 恒按平静档（悲伤/急促台词估算偏短）
            tm = re.match(r"^[（(]([^）)]{1,30})[）)]\s*(.+)$", raw_text)
            if tm:
                tone, raw_text = tm.group(1).strip(), tm.group(2)
        text = _clean_dialogue_line(raw_text)
        # 纯省略号/舞台指示不是台词（如「周永福：……」）
        if len(normalize_dialogue(text)) < 2:
            continue
        if re.match(r"^\[[^\]]+\]$", text):
            continue
        out.append({"scene": scene_no, "speaker": speaker,
                    "text": text, "normalized": normalize_dialogue(text),
                    "emotion": dialogue_emotion(f"{tone} {speaker}"),
                    "tone": tone})
    return out


def extract_segment_dialogues(seg: dict) -> list[dict]:
    """③单段台词：分镜引文（人物说："…"）优先，无引文认台词行。"""
    out = []
    shots = seg.get("shots") or []
    texts = [(s.get("n"), s.get("text") or "") for s in shots]
    if not texts:
        texts = [(None, ln) for ln in (seg.get("prompt") or "").splitlines()]
    for shot_no, text in texts:
        quotes = re.findall(r"[“「『\"]([^”」』\"]{2,})[”」』\"]", text)
        if not quotes:
            # 无引文的明确台词行也认（旁白：…/口播：…/画外音：…/
            # 台词：…/人物说：…），否则整段台词拼接会漏掉旁白口播；
            # 只在该镜无引文时兜底，避免与引文重复计数。
            m = re.search(
                r"(?:旁白|口播|画外音|内心独白|台词|"
                r"[\u4e00-\u9fffA-Za-z]{1,8}(?:说|喊|问|答|道))"
                r"\s*[:：]\s*(.+)$", text)
            if m:
                q = re.split(r"[；;]\s*(?:音效|风格|负向)\s*[:：]",
                             m.group(1).strip())[0].strip()
                if len(normalize_dialogue(q)) >= 2:
                    out.append({"shot": shot_no, "text": q,
                                "normalized": normalize_dialogue(q),
                                "emotion": dialogue_emotion(text),
                                "emotion_labeled": bool(re.search(
                                    r"情绪\s*[:：]|悲伤|哽咽|怒|喊|笑着|迟疑|"
                                    r"轻声|低语|口播|对镜头", text))})
            continue
        for q in quotes:
            q = q.strip()
            if len(normalize_dialogue(q)) < 2:
                continue
            out.append({"shot": shot_no, "text": q,
                        "normalized": normalize_dialogue(q),
                        "emotion": dialogue_emotion(text),
                        "emotion_labeled": bool(re.search(
                            r"情绪\s*[:：]|悲伤|哽咽|怒|喊|笑着|迟疑|"
                            r"轻声|低语|口播|对镜头", text))})
    return out


def dialogue_coverage(script_text: str, parsed: dict) -> dict:
    """②台词 → ③逐句覆盖：按顺序在③台词拼接串里逐句匹配。

    长句拆到相邻分镜时拼接后仍可匹配；重复台词按出现次数消费；
    缺失清单定位到场/说话人/原句。无②或提取不到台词时
    known=False，不误判缺失。
    """
    script_lines = extract_script_dialogues(script_text or "")
    if not script_lines:
        return {"known": False, "total_lines": 0, "covered_lines": 0,
                "coverage": None, "missing": [], "missing_count": 0,
                "script_chars": 0, "covered_chars": 0,
                "note": "②无可提取对白行（格式未认或无剧本），"
                        "台词覆盖无法校验，不误判缺失"}
    joined = "".join(d["normalized"]
                     for s in parsed.get("segments") or []
                     for d in extract_segment_dialogues(s))
    pos = 0
    missing, covered_chars = [], 0
    for ln in script_lines:
        idx = joined.find(ln["normalized"], pos)
        if idx >= 0:
            pos = idx + len(ln["normalized"])
            covered_chars += len(ln["normalized"])
        else:
            missing.append({"scene": ln["scene"],
                            "speaker": ln["speaker"],
                            "text": ln["text"],
                            "emotion": ln["emotion"]})
    total_chars = sum(len(x["normalized"]) for x in script_lines)
    return {"known": True, "total_lines": len(script_lines),
            "covered_lines": len(script_lines) - len(missing),
            "coverage": round((len(script_lines) - len(missing))
                              / len(script_lines), 4),
            "missing": missing, "missing_count": len(missing),
            "script_chars": total_chars, "covered_chars": covered_chars,
            "note": "旁白/口播计入覆盖；舞台指示/画面描写不计"}


# -------------------------------------------------- ②→③ 确定性分段规划
# 2026-12-19 山珍海味：③让模型自己决定段数/段号/台词分配，结果
# 跳过场3、段8空正文、21段只覆盖56/130句后空调用早停，完整性
# 校验在生成结束后才发现缺74句。规划式生成：系统先按②场次与
# 台词清单确定性分配每段（段号/场次/台词原文/秒数预算/出镜
# 说话人），模型只按任务卡逐段填充画面与分镜；每批落盘前按
# 规划校验（本段台词逐字齐全、不串段），不合格当场打回只重写
# 本批，不等整篇写完。规划分配保证台词全覆盖、无重叠、顺序不乱。


def _plan_segment_uploads(scene, speakers, scene_name: str = "") -> list:
    """规划段上传清单（系统确定性生成，模型只逐字抄+引用图N）。

    旧口径清单由模型手写：同一人物在分镜里多次出场就重复挂
    （山珍海味段21 村婶甲/乙各重复一次）。系统按规划出镜
    说话人去重生成：图1=场景首帧，其后说话人各一张。反应
    人物/道具模型确需新增时接续图号，文件名不得与清单重复，
    落盘重复自动去重同步引用（repair_segment_format_text）。
    """
    uploads = []
    seen = set()
    scene_file = (f"s{scene}_{scene_name}.jpg" if scene and scene_name
                  else f"s{scene}_场景首帧.jpg" if scene
                  else "s0_场景首帧.jpg")
    uploads.append({"n": 1, "file": scene_file, "name": "场景首帧"})
    seen.add(scene_file)
    for name in speakers or []:
        f = f"01_{name}.jpg"
        if f in seen:
            continue
        seen.add(f)
        uploads.append({"n": len(uploads) + 1, "file": f, "name": name})
    return uploads


def _scene_name_from_block(block: dict) -> str:
    title = str((block or {}).get("title") or "")
    title = re.sub(r"\d+:\d{1,2}\s*[-–~]\s*\d+:\d{1,2}", "", title)
    parts = [x.strip(" #") for x in re.split(r"[｜|]", title) if x.strip()]
    for part in reversed(parts):
        if re.fullmatch(r"(?:第?\s*\d+\s*场|场\s*\d+)", part):
            continue
        subs = [x.strip() for x in re.split(r"[·・]", part) if x.strip()]
        # 地点优先：末段是价格话术（山珍海味9.9六包）时取地点段，
        # 不把台词价格当场景名
        subs.sort(key=lambda x: bool(_PRICE_PITCH_RE.search(x)))
        for sub in subs:
            name = re.sub(r"[\s/\\:：*?\"<>|]+", "", sub)
            name = _PRICE_PITCH_RE.sub("", name).strip("_-")
            if name and not _PRICE_PITCH_RE.search(name):
                return name[:20]
    return ""


def plan_segment_dialogues(script_text: str,
                           target_seconds: float = 0,
                           *, start_index: int = 1,
                           only_lines: list | None = None) -> dict:
    """②台词 → ③分段规划（纯确定性，不调模型）。

    全量模式（only_lines=None）：按②逐场分配，场时长取场标题
    跨度（无跨度取台词说话×1.75动作反应），每场段数=
    ceil(场时长/26) 与台词量下限取大，台词按说话时长均衡顺序
    切分到各段（不跨场、不重叠、不遗漏）；无台词场按动作段规划。
    续写模式（only_lines=缺失台词清单）：只规划缺失台词，段号从
    start_index 起，每段预算=说话×1.5 封顶26s 顺序装箱。
    每段预算秒数=场时长/段数（5–28s），台词镜秒数逐句标注
    （字数÷情绪语速+0.3停顿），剩余预算是无台词动作/反应镜，
    不许拉长台词镜凑预算（拖延镜源头）。
    """
    import math as _math
    if only_lines is not None:
        lines = [dict(x, normalized=normalize_dialogue(x["text"]),
                      emotion=x.get("emotion") or "平静叙事")
                 for x in only_lines]
        bins: list[list[dict]] = []
        cur, cur_speech = [], 0.0
        for ln in lines:
            sp = _line_speech_seconds(ln)
            if cur and (cur_speech + sp) * 1.5 > 26:
                bins.append(cur)
                cur, cur_speech = [], 0.0
            cur.append(ln)
            cur_speech += sp
        if cur:
            bins.append(cur)
        segments = []
        for i, blines in enumerate(bins):
            speech = round(sum(_line_speech_seconds(x) for x in blines), 1)
            budget = float(min(28, max(5, round(speech * 1.5))))
            segments.append({
                "index": start_index + i,
                "scene": blines[0].get("scene"),
                "budget_seconds": budget,
                "speech_seconds": speech,
                "action_seconds": round(max(0.0, budget - speech), 1),
                "lines": blines,
                "speakers": list(dict.fromkeys(
                    x["speaker"] for x in blines)),
                "uploads": _plan_segment_uploads(
                    blines[0].get("scene"),
                    list(dict.fromkeys(x["speaker"] for x in blines)))})
        return {"segments": segments, "segment_count": len(segments),
                "total_budget_seconds": round(
                    sum(s["budget_seconds"] for s in segments), 1),
                "dialogue_lines": len(lines),
                "dialogue_chars": sum(len(x["normalized"])
                                       for x in lines),
                "mode": "continue"}
    blocks = script_scene_blocks(script_text or "")
    all_lines = extract_script_dialogues(script_text or "")
    by_scene: dict = {}
    for ln in all_lines:
        by_scene.setdefault(ln.get("scene"), []).append(ln)
    segments = []
    idx = start_index
    scene_keys = [b["scene"] for b in blocks] or sorted(
        k for k in by_scene if k is not None)
    for scene in scene_keys:
        block = next((b for b in blocks if b["scene"] == scene), {})
        lines = by_scene.get(scene) or []
        speech_total = sum(_line_speech_seconds(x) for x in lines)
        scene_seconds = float(block.get("span_seconds") or 0) or \
            round(speech_total * 1.75, 1) or 12.0
        # 台词密场：说话×1.35 动作反应下限优先于场跨度（场7跨度
        # 37s 但说话32.8s，2段预算18.5s 才装得下不压缩语速）
        scene_seconds = max(scene_seconds, speech_total * 1.35)
        n_seg = max(1, _math.ceil(scene_seconds / 26))
        # 台词按说话时长均衡顺序切 n_seg 份（贪心：累计达到均分点切）
        bins = [[] for _ in range(n_seg)]
        if lines:
            per = speech_total / n_seg
            bi, acc = 0, 0.0
            for ln in lines:
                if bi < n_seg - 1 and bins[bi] and acc >= per:
                    bi += 1
                    acc = 0.0
                bins[bi].append(ln)
                acc += _line_speech_seconds(ln)
        budget_each = float(min(28, max(5, round(scene_seconds / n_seg))))
        for blines in bins:
            speech = round(sum(_line_speech_seconds(x) for x in blines), 1)
            segments.append({
                "index": idx, "scene": scene,
                "budget_seconds": budget_each,
                "speech_seconds": speech,
                "action_seconds": round(
                    max(0.0, budget_each - speech), 1),
                "lines": blines,
                "speakers": list(dict.fromkeys(
                    x["speaker"] for x in blines)),
                "uploads": _plan_segment_uploads(
                    scene,
                    list(dict.fromkeys(x["speaker"] for x in blines)),
                    _scene_name_from_block(block))})
            idx += 1
    # 无场号台词（纯对白稿）兜底装箱，不静默丢句
    orphan = by_scene.get(None) or []
    if orphan and not blocks:
        sub = plan_segment_dialogues("", target_seconds,
                                     start_index=idx,
                                     only_lines=orphan)
        segments += sub["segments"]
    # 累计起止由系统按预算确定性生成，任务卡明示确切时间码，
    # 模型不自算全片累计（自算必写 11:xx 占位）
    _cursor = 0.0
    for _seg in segments:
        _seg["start_seconds"] = round(_cursor, 1)
        _cursor += float(_seg["budget_seconds"])
        _seg["end_seconds"] = round(_cursor, 1)
    return {"segments": segments, "segment_count": len(segments),
            "total_budget_seconds": round(
                sum(s["budget_seconds"] for s in segments), 1),
            "dialogue_lines": len(all_lines),
            "dialogue_chars": sum(len(x["normalized"])
                                   for x in all_lines),
            "mode": "full"}


def segment_plan_brief(plan: dict, *, max_segments: int = 60) -> str:
    """分段规划任务卡（注入③简报/续写指令，模型照卡填充）。

    每段明示：段号/场次/预算秒数（台词镜+动作镜拆分）/出镜
    说话人/台词原文逐句（字数÷情绪语速=镜秒数）。负向行由系统
    落盘自动补齐、段头起止由系统按分镜累计同步，模型不用默写
    负向模板、不用自己算全片累计时间码——只写段头秒数=分镜
    最大结束秒，起止写本段预算占位即可系统会重排。
    """
    segs = (plan or {}).get("segments") or []
    if not segs:
        return ""
    mode = plan.get("mode")
    head = (
        f"# 【系统分段规划·硬约束】共 {len(segs)} 段、台词 "
        f"{plan.get('dialogue_lines')} 句已由系统逐段分配完毕"
        + ("（续写规划：只补以下缺失台词段，已有段禁止重写）"
           if mode == "continue" else
           "（段数/段号/台词分配由系统定，模型不增删段、不调换"
           "台词顺序、不跨段挪句）")
        + "。逐段照任务卡填充画面/分镜：本段台词逐字写进分镜引文"
          "（人物说：\"原文\"），台词镜时长=字数÷情绪语速+0.3s停顿"
          "（任务卡已逐句算好），预算剩余秒数用无台词动作/反应/"
          "空镜补，禁止拉长台词镜凑预算、禁止均分镜时长；段头"
          "秒数=分镜最大结束秒，段头起止照任务卡累计时间码写"
          "（续写段写 0:00–0:00 由系统按已有累计回填）；"
          "禁止写 11:xx–11:xx 类占位时间码，禁止段号后加括号"
          "备注；上传素材清单照任务卡系统清单逐字抄、只引用图N，"
          "同一文件只挂一次，反应人物/道具确需新增时接续图号且"
          "文件名不得与清单重复；每段负向行系统落盘自动补齐"
          "通用负向，模型可只写本段时代/画风补充负向或不写；"
          "出镜人物按任务卡说话人+画面反应人物逐个挂设定图"
          "（场景首帧图1必挂）。每批最多6段，落盘前系统按规划"
          "校验本批台词，缺句/串段当场打回只重写本批。\n"
          "分镜时间戳写法示例（台词镜紧凑、动作镜补预算、累计"
          "相接）：分镜1（0-3s）动作建立（无台词）；分镜2（3-6s）"
          "情绪：平静叙事，人物说：\"台词原文\"（15字÷5.6+0.3≈3s）；"
          "分镜3（6-9s）对方反应（无台词）。段头18s=分镜最大结束9s"
          "时禁止标18s，段头必须等于9s或补动作镜到18s。")
    rows = []
    for s in segs[:max_segments]:
        lines_txt = "；".join(
            f"{j + 1}){ln['speaker']}「{ln['text']}」"
            f"（{len(ln['normalized'])}字/{ln['emotion']}"
            f"≈{_line_speech_seconds(ln):.1f}s）"
            for j, ln in enumerate(s["lines"])) or "（无台词动作段）"
        _up = "、".join(
            f"图片{u['n']}={u['file']}（{u['name']}）"
            for u in s.get("uploads") or [])
        _range = ""
        if s.get("start_seconds") is not None:
            _range = (f"｜起止{_fmt_header_clock(s['start_seconds'])}"
                      f"–{_fmt_header_clock(s['end_seconds'])}")
        rows.append(
            f"- 段{s['index']}｜场{s['scene']}｜预算"
            f"{s['budget_seconds']:g}s（台词镜约{s['speech_seconds']:g}s"
            f"+动作/反应约{s['action_seconds']:g}s）{_range}"
            f"｜出镜说话人：{'、'.join(s['speakers']) or '无'}"
            f"｜上传清单（系统定，逐字抄）：{_up}｜台词：{lines_txt}")
    if len(segs) > max_segments:
        rows.append(f"- ……其余 {len(segs) - max_segments} 段规划"
                    "同口径，续写时系统逐批下发任务卡")
    return head + "\n" + "\n".join(rows)


def validate_segment_batch_plan(batch_text: str, plan: dict) -> list[str]:
    """批落盘前规划校验：本批每段台词逐字齐全、不串段、正文非空。

    返回错误列表（空=合格）。只校验规划内段号；规划外段号由
    段号连续校验拦截。台词匹配用归一化拼接（长句拆相邻分镜
    仍可匹配），串段只查≥6字句防短句误报。
    """
    segs = (plan or {}).get("segments") or []
    if not segs:
        return []
    by_index = {s["index"]: s for s in segs}
    parsed = parse_segment_prompts(batch_text or "")
    errs: list[str] = []
    for _u in parsed.get("unparsed_headings") or []:
        errs.append(
            f"第{_u['line']}行段标题未被解析识别、未落盘："
            f"「{_u['text']}」请按「## 段N｜场M｜标题｜起止｜Xs｜"
            "N分镜」重写本批标题（段号后不要加括号备注、起止照"
            "任务卡累计时间码、禁止 xx 占位）")
    for seg in parsed.get("segments") or []:
        declared = seg.get("declared_index") or seg["index"]
        card = by_index.get(declared)
        if card is None:
            continue
        label = seg.get("label") or f"段{declared}"
        if not (seg.get("prompt") or "").strip() \
                or not (seg.get("shots") or []):
            errs.append(
                f"{label} 正文为空/无分镜时间戳，未落盘：按任务卡"
                f"补齐本段{len(card['lines'])}句台词与分镜后重写本批"
                "（空段落盘会造成台词缺失与段号空占）")
            continue
        if card.get("scene") and seg.get("scene_no") \
                and seg["scene_no"] != card["scene"]:
            errs.append(
                f"{label} 场次与规划不符：规划场{card['scene']}，"
                f"本段写场{seg['scene_no']}，未落盘，请按任务卡改场号")
        joined = "".join(d["normalized"]
                          for d in extract_segment_dialogues(seg))
        if not joined:
            joined = normalize_dialogue(seg.get("prompt") or "")
        for ln in card["lines"]:
            if ln["normalized"] not in joined:
                errs.append(
                    f"{label} 缺规划台词：{ln['speaker']}「{ln['text']}」"
                    "须逐字写进本段分镜引文，未落盘，只重写本批补齐"
                    "（禁止改字/合并/挪到其它段）")
        own = {ln["normalized"] for ln in card["lines"]}
        for other in segs:
            if other["index"] == declared:
                continue
            for ln in other["lines"]:
                if len(ln["normalized"]) >= 6 \
                        and ln["normalized"] not in own \
                        and ln["normalized"] in joined:
                    errs.append(
                        f"{label} 串段台词：「{ln['text']}」是段"
                        f"{other['index']}规划台词，禁止提前写进本段，"
                        "未落盘，只重写本批")
                    break
    return errs


# ---------------------------------------------------------------- 素材提取
def asset_kind(filename: str, name: str = "") -> str:
    """按文件名约定判素材类别：s<数字><可选字母>_ 场景首帧、<数字>_ 人物、
    _ref_product / 产品|包装 产品图、*_使用 产品使用图、其余道具。"""
    fn = Path(filename).name
    stem = Path(fn).stem
    # 外部资产包目录即类别（…/场景图/01_….jpg、…/道具图/…、
    # …/产品参考/…、…/人物三视图/…）：目录优先于数字前缀，
    # 否则场景/道具的 01_ 前缀全被误判人物三视图
    dirs = "/".join(Path(str(filename)).parts[:-1])
    if "场景" in dirs:
        return "scene"
    if "道具" in dirs:
        return "prop"
    if "产品" in dirs:
        return "product_use" if "使用" in stem or "使用" in name \
            else "product"
    if "人物" in dirs:
        return "character"
    if "使用" in stem or "使用" in name:
        return "product_use"
    if stem.startswith("_ref_product") or "包装" in name or "产品" in name:
        return "product"
    if re.match(r"[sS]\d+[a-zA-Z]?_", stem) \
            or re.match(r"[sS]\d+[a-zA-Z]?$", stem):
        return "scene"
    if re.match(r"\d+_", stem) or re.match(r"C\d+(_|$)", stem):
        return "character"
    if stem == "P00":
        return "product"
    # P01/P02 等编码多为道具/产品相关物件（如羽绒服），按道具生成；
    # 名字带使用/包装/产品时已在上方按 product_use/product 判定
    return "prop"


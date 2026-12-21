"""商品短剧③段解析/挂载/台词/规划/校验/修复层（架构拆分第 2a/2b 步自 product_drama.py 搬出，只搬不改）。

段提示词解析、资产类别判定、出镜必挂核对与一键补挂、占位清理、
台词提取/覆盖、段规划与批次计划校验、语速/重复/完整性校验、
格式修复与段头同步。顶层 import hashlib/re/shutil/Path 与
pd_duration 与 pd_common（7b 文件 IO 助手）顶层直引无循环；
segment_format_block 7b 随簇并入本模块，其 pd_video 依赖
（UNIVERSAL_NEGATIVE/model_spec/ref_limits）函数内延迟直引防循环。
product_drama.py 保留转发层 re-export 全部名字供测试，7c 删除。
"""
from __future__ import annotations

import hashlib
import re
import shutil
from pathlib import Path

from .pd_common import _backup_doc_version, _check_doc_mtime, _prompts_path
from .pd_duration import (
    DEFAULT_TARGET_SECONDS, DURATION_MISMATCH_TOLERANCE, SEGMENT_DEFAULT_SECONDS, SEGMENT_DURATION_MAX,
    SEGMENT_DURATION_MIN, SPEECH_RATES, _HEADER_PLACEHOLDER_RANGE,
    _HEADER_RANGE_TOKEN, _fmt_header_clock, _header_clock_parts,
    _line_speech_seconds, dialogue_emotion, duration_mismatch_report,
    plan_segments, script_scene_blocks, segment_duration_mismatch,
    segment_duration_range,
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
    from .pd_video import ref_limits  # 延迟import防循环（拆分7a直引）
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
    from .pd_script import load_character_table  # 延迟import防循环（拆分7a直引）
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


def speech_rate_report(parsed: dict) -> dict:
    """逐镜语速校验：台词字数/情绪档估算应有时长 vs 标注镜时长。

    应有时长 = 字数/档位语速 + 句末停顿0.3s（多句另加句间0.2s/句）。
    容差取 ±25% 与绝对秒数更宽者：压缩判定容差 max(25%, 1.0s)，
    拖延判定更宽（镜内常含动作/反应）max(60%, 2.5s)。
    解析不到逐镜时长的段明示 unverifiable，不静默通过。
    """
    issues, per_seg, unverifiable = [], {}, []
    for s in parsed.get("segments") or []:
        label = s.get("label") or f"段{s['index']}"
        shots = s.get("shots") or []
        if not shots:
            unverifiable.append(label)
            per_seg[s["index"]] = {"label": label, "chars": 0,
                                   "unverifiable": True}
            continue
        seg_chars = 0
        speak_seconds = 0.0
        expected_total = 0.0
        for sh in shots:
            dur = round(float(sh["end"]) - float(sh["start"]), 2)
            ds = extract_segment_dialogues(
                {"shots": [sh], "prompt": ""})
            chars = sum(len(d["normalized"]) for d in ds)
            if not chars:
                expected_total += dur
                continue
            emotion = ds[0]["emotion"]
            rate = SPEECH_RATES[emotion]
            pauses = 0.3 + 0.2 * max(0, len(ds) - 1)
            expected = chars / rate + pauses
            expected_total += expected
            seg_chars += chars
            speak_seconds += dur
            implied = round(chars / dur, 2) if dur > 0 else 0
            kind = ""
            if dur < expected - max(expected * 0.25, 1.0):
                kind = "compressed"
            elif dur > expected + max(expected * 0.6, 2.5):
                kind = "dragged"
            if kind:
                issues.append({
                    "segment": s["index"], "label": label,
                    "shot": sh.get("n"), "kind": kind,
                    "emotion": emotion,
                    "emotion_labeled": ds[0]["emotion_labeled"],
                    "chars": chars, "shot_seconds": dur,
                    "expected_seconds": round(expected, 1),
                    "implied_rate": implied, "rate": rate,
                    "text": "；".join(d["text"] for d in ds)[:80],
                    "message": (
                        f"{label}分镜{sh.get('n')}：台词{chars}字"
                        f"（{emotion}约{rate}字/秒）应约"
                        f"{expected:.1f}s，标注{dur:g}s，"
                        f"隐含语速{implied}字/秒，"
                        + ("疑似压缩台词（讲太快），拉长本镜/段时长"
                           if kind == "compressed" else
                           "疑似拖延台词（讲太慢），缩短本镜或加动作反应"))})
        suggested = round(min(SEGMENT_DURATION_MAX,
                              max(SEGMENT_DURATION_MIN, expected_total)), 1)
        per_seg[s["index"]] = {
            "label": label, "chars": seg_chars,
            "duration": s.get("duration"),
            "speak_seconds": round(speak_seconds, 1),
            "implied_rate": (round(seg_chars / speak_seconds, 2)
                             if speak_seconds else None),
            "expected_seconds": round(expected_total, 1),
            "suggested_seconds": suggested,
            "needs_split": expected_total > SEGMENT_DURATION_MAX,
            "unverifiable": False}
    # 12s 锚定分布异常：多数段卡 11–13s 但台词量差异大
    segs = [s for s in parsed.get("segments") or []
            if per_seg.get(s["index"], {}).get("chars")]
    anchor = None
    if len(segs) >= 10:
        in_band = [s for s in segs
                   if 11 <= float(s.get("duration") or 0) <= 13]
        chars_list = [per_seg[s["index"]]["chars"] for s in in_band]
        if len(in_band) / len(segs) >= 0.7 and chars_list and \
                max(chars_list) >= max(30, min(chars_list) * 1.8):
            anchor = {
                "band_count": len(in_band), "total": len(segs),
                "chars_min": min(chars_list), "chars_max": max(chars_list),
                "message": (
                    f"疑似12s锚定：{len(in_band)}/{len(segs)}段时长卡在"
                    f"11–13s，但台词量{min(chars_list)}–{max(chars_list)}字"
                    "差异大；段时长应由台词量+情绪语速决定，"
                    "密集段拉长（≤28s）、稀疏段缩短（≥5s）")}
    return {"issues": issues,
            "compressed": [x for x in issues if x["kind"] == "compressed"],
            "dragged": [x for x in issues if x["kind"] == "dragged"],
            "per_segment": per_seg, "unverifiable_segments": unverifiable,
            "anchor_warning": anchor, "rates": dict(SPEECH_RATES)}


def _segment_body_normalized(seg: dict) -> str:
    """段正文归一化（去图号引用/时间码/空白标点），供重复哈希。"""
    t = seg.get("prompt") or ""
    t = re.sub(r"分镜\s*\d+\s*[（(][^）)]*[）)]", "", t)
    t = re.sub(r"(?:图片|图)\s*\d+", "", t)
    return normalize_dialogue(t)


def duplicate_body_report(parsed: dict) -> dict:
    """③正文重复检测：归一化哈希完全相同=未完成；高相似=警告可放行。"""
    segs = parsed.get("segments") or []
    bodies = [(s, _segment_body_normalized(s)) for s in segs]
    by_hash: dict[str, list[dict]] = {}
    for s, body in bodies:
        if len(body) >= 50:
            by_hash.setdefault(
                hashlib.sha256(body.encode()).hexdigest(), []).append(s)
    exact = [{"segments": [x.get("label") or f"段{x['index']}"
                           for x in group],
              "indices": [x["index"] for x in group]}
             for group in by_hash.values() if len(group) > 1]
    exact_pairs = {(g["indices"][i], g["indices"][j])
                   for g in exact for i in range(len(g["indices"]))
                   for j in range(i + 1, len(g["indices"]))}
    similar = []
    shingles = []
    for s, body in bodies:
        grams = {body[i:i + 8] for i in range(max(0, len(body) - 7))}
        shingles.append((s, grams))
    for i in range(len(shingles)):
        for j in range(i + 1, len(shingles)):
            a, ga = shingles[i]
            b, gb = shingles[j]
            if (a["index"], b["index"]) in exact_pairs or not ga or not gb:
                continue
            sim = len(ga & gb) / max(1, len(ga | gb))
            if sim > 0.90:
                similar.append({
                    "segments": [a.get("label") or f"段{a['index']}",
                                 b.get("label") or f"段{b['index']}"],
                    "indices": [a["index"], b["index"]],
                    "similarity": round(sim, 3)})
    return {"exact_groups": exact, "similar_pairs": similar,
            "exact_count": sum(len(g["indices"]) for g in exact)}


DIALOGUE_DUP_MIN_CHARS = 20


def _segment_dialogue_concat(seg: dict) -> tuple[str, str]:
    """整段台词拼接（归一化口径与台词覆盖校验一致，含旁白/口播/
    画外音）+ 原文摘要。画面描述被改写不影响台词哈希——2026-12-18
    丝瓜抹布段17=19/18=20 台词逐字相同、正文相似度仅0.29/0.36，
    只查正文漏报，故台词单独成检。"""
    ds = extract_segment_dialogues(seg)
    return ("".join(d["normalized"] for d in ds),
            "；".join(d["text"] for d in ds))


def duplicate_dialogue_report(parsed: dict,
                              script_text: str | None = None) -> dict:
    """③台词级重复检测：整段台词归一化后完全相同且总字数≥20
    =重复判未完成（短句如「嗯」「推了」<20字不误报）；与②对照，
    剧本本身有意重复的台词按②出现次数放行，超出次数的后出现段
    才报（indices=超出段，⑤只拦超出段，首现段照常生成）；台词
    高度相似（>0.90）不完全相同只警告可人工放行，不判未完成、
    不拦生成（与既有正文高相似警告同口径）。无②时放行次数=1。"""
    segs = parsed.get("segments") or []
    items = []
    for seg in segs:
        norm, preview = _segment_dialogue_concat(seg)
        items.append((seg, norm, preview))
    script_joined = "".join(
        d["normalized"] for d in extract_script_dialogues(script_text or ""))
    by_hash: dict[str, list[tuple]] = {}
    for seg, norm, preview in items:
        if len(norm) >= DIALOGUE_DUP_MIN_CHARS:
            by_hash.setdefault(
                hashlib.sha256(norm.encode()).hexdigest(),
                []).append((seg, norm, preview))
    exact = []
    for group in by_hash.values():
        if len(group) < 2:
            continue
        norm = group[0][1]
        allowance = 1
        if script_joined:
            # ②里整段台词序列出现几次就放行几段（有意重复如口播
            # 复述/回声台词）；非连续拼接查不到时按1次，不误放行
            allowance = max(1, script_joined.count(norm))
        if len(group) <= allowance:
            continue
        excess = group[allowance:]
        exact.append({
            "segments": [x[0].get("label") or f"段{x[0]['index']}"
                         for x in group],
            "indices": [x[0]["index"] for x in excess],
            "all_indices": [x[0]["index"] for x in group],
            "excess_segments": [x[0].get("label") or f"段{x[0]['index']}"
                                for x in excess],
            "chars": len(norm), "script_allowance": allowance,
            "preview": group[0][2][:60]})
    exact.sort(key=lambda g: g["all_indices"][0])
    exact_pairs = {(g["all_indices"][i], g["all_indices"][j])
                   for g in exact
                   for i in range(len(g["all_indices"]))
                   for j in range(i + 1, len(g["all_indices"]))}
    similar = []
    shingles = []
    for seg, norm, preview in items:
        if len(norm) < DIALOGUE_DUP_MIN_CHARS:
            continue
        grams = {norm[i:i + 8] for i in range(max(0, len(norm) - 7))}
        shingles.append((seg, norm, preview, grams))
    for i in range(len(shingles)):
        for j in range(i + 1, len(shingles)):
            a, na, pa, ga = shingles[i]
            b, nb, pb, gb = shingles[j]
            if na == nb or not ga or not gb:
                continue
            if (a["index"], b["index"]) in exact_pairs:
                continue
            sim = len(ga & gb) / max(1, len(ga | gb))
            if sim > 0.90:
                similar.append({
                    "segments": [a.get("label") or f"段{a['index']}",
                                 b.get("label") or f"段{b['index']}"],
                    "indices": [a["index"], b["index"]],
                    "similarity": round(sim, 3),
                    "preview": pa[:60]})
    return {"exact_groups": exact, "similar_pairs": similar,
            "exact_count": sum(len(g["indices"]) for g in exact),
            "min_chars": DIALOGUE_DUP_MIN_CHARS}


def load_script_text(project_root: Path, ep: str = "EP001") -> str:
    f = Path(project_root) / "剧集" / ep / "剧本.md"
    return f.read_text(encoding="utf-8", errors="replace") \
        if f.is_file() else ""


DIALOGUE_RULE_BLOCK = """【台词完整+语速·硬规则】
1. 台词完整：逐句覆盖②剧本全部对白（含旁白/口播），原文不删字、
   不改字、不合并改写、不新增；长句只能在自然停顿处拆到相邻分镜，
   拼接后与原句逐字一致。写完逐场核对台词清单，缺一句即未完成。
2. 语速分档（字/秒）：平静/叙事约5.6、喜悦轻快约6.2、急促/怒斥
   约6.0、口播带货约6.0、悲伤/哽咽/低语约4.6、迟疑/沉思约4.8；
   喜怒哀乐时长不一，禁止全剧统一语速。每镜标注情绪与台词，
   分镜时长=台词字数/该情绪语速+句末停顿约0.3s+无台词动作/反应时间。
3. 禁止默认12s锚定：段时长由台词量+情绪语速+动作反应决定，
   在5–28s内自由拉长/缩短；台词密集段优先拉长到18–28s，
   仍装不下才拆段；台词稀疏段可短至5–8s，不拉长空镜凑12s。
   段数与总时长是台词和剧情的自然结果，不是生成指标。
4. 禁止为达到目标总时长拖慢语速、为塞进段长压缩语速、把无台词
   空镜时间算进台词时长、复制已有段正文/台词凑时长。
   与目标时长偏差时如实呈现实际总时长；调整只能拆分/合并分镜、
   增删无台词动作镜或回②改剧本。"""


def segment_completeness(parsed: dict, target_seconds: float,
                         model: str = "wan3",
                         characters: dict | None = None,
                         script_text: str | None = None,
                         duration_source: dict | None = None) -> dict:
    """③完整性对照（2026-12-18 新口径）。

    完成条件 = 台词全覆盖（有②可提取对白时）+ 无正文完全重复 +
    无台词完全重复（整段台词≥20字相同、超出②出现次数）+
    段号无缺口/无重复条目 + 无占位行。总时长与目标偏差只警告
    （超目标同样报警），不再以「总时长≥目标」判完成、不自动续写
    凑时长；续写只补缺失台词/缺失场次/段号缺口。语速异常、
    高相似段、12s锚定分布只警告可人工放行。
    script_text=None 时不查台词覆盖（旧调用兼容），页面/引擎/
    上传预览都应传入②剧本。
    """
    plan = plan_segments(target_seconds, model)
    lo, hi = plan["duration_min"], plan["duration_max"]
    segs = parsed.get("segments") or []
    latest: dict[tuple, dict] = {}
    counts: dict[tuple, int] = {}
    for s in segs:
        key = (s.get("declared_index") or s["index"], s.get("part") or "")
        latest[key] = s
        counts[key] = counts.get(key, 0) + 1
    actual = len(latest)
    dup_keys = sorted(k for k, v in counts.items() if v > 1)
    duplicate_segments = [f"段{n}{part}" for n, part in dup_keys]
    uniq = {"segments": list(latest.values())}
    total = round(sum(float(s.get("duration") or 0)
                      for s in latest.values()), 1)
    placeholders = int(parsed.get("placeholder_count") or 0)
    target = plan["total_seconds"]
    tolerance = min(SEGMENT_DURATION_MIN, max(1.0, target * 0.01))
    remaining = round(max(0.0, target - total), 1)
    deviation = round(total - target, 1)
    declared = sorted({n for n, _ in latest})
    gaps: list[int] = []
    if declared:
        gaps = [n for n in range(declared[0], declared[-1] + 1)
                if n not in declared]
    coverage = dialogue_coverage(script_text or "", uniq) \
        if script_text is not None else {
            "known": False, "total_lines": 0, "covered_lines": 0,
            "coverage": None, "missing": [], "missing_count": 0,
            "script_chars": 0, "covered_chars": 0,
            "note": "未传入②剧本，台词覆盖未校验"}
    # 缺失场次：②场号 vs ③段场号（两边都有场号才判，防误报）
    script_scenes = sorted({x["scene"] for x in
                            extract_script_dialogues(script_text or "")
                            if x["scene"]})
    seg_scenes = sorted({s["scene_no"] for s in latest.values()
                         if s.get("scene_no")})
    missing_scenes = [n for n in script_scenes if n not in seg_scenes] \
        if script_scenes and seg_scenes else []
    dup_body = duplicate_body_report(uniq)
    dup_dialogue = duplicate_dialogue_report(uniq, script_text)
    speech = speech_rate_report(uniq)
    # 续写段号：段号缺口优先；无缺口但缺台词/缺场时按缺失台词
    # 自然时长估算续写段数（每段承载约20s台词+动作，不锚定12s）
    if gaps:
        missing_segments = gaps
    elif coverage["missing_count"] or missing_scenes:
        # 缺失段数与续写规划同口径（横幅报13段、续写规划14段
        # 的口径差曾让用户对不上）：按缺失台词装箱规划计数
        start = (declared[-1] + 1) if declared else 1
        _plan = plan_segment_dialogues(
            script_text or "", target, start_index=start,
            only_lines=coverage["missing"])
        n = max(1, _plan["segment_count"]) if coverage["missing"] \
            else max(1, len(missing_scenes))
        missing_segments = list(range(start, start + n))
    else:
        missing_segments = []
    negative_missing = [s.get("label") or f"段{s['index']}"
                        for s in latest.values()
                        if s.get("negative_missing")]
    out_of_range = [s.get("label") or f"段{s['index']}"
                    for s in latest.values()
                    if not (lo <= float(s.get("duration") or 0) <= hi)]
    # 单段时长/段号顺序/上传文件名重复是硬格式问题：此前只算
    # out_of_range 却不进 complete，42s 段+乱序段号+重复文件名
    # 照样标完成进④⑤（2026-12-19 山珍海味）。现一律判未完成，
    # 恢复入口③「拆分超限段/重排段号」确定性修复。
    _fmt = segment_format_issues(parsed, model)
    unparsed_headings = parsed.get("unparsed_headings") or []
    # 段头/分镜时长不一致：横幅明示+一键同步入口；不改 complete
    # 口径（台词覆盖），否则一键自动化会误判③未完成去重跑文本
    # 阶段付费——拦截点在⑤生成前（validate/run_segment_api）
    duration_mismatches = duration_mismatch_report(uniq)
    complete = (actual > 0 and not dup_keys and not gaps
                and placeholders == 0
                and not dup_body["exact_groups"]
                and not dup_dialogue["exact_groups"]
                and not coverage["missing_count"]
                and not missing_scenes
                and not unparsed_headings
                and not _fmt["out_of_range"]
                and not _fmt["order_errors"]
                and not _fmt["duplicate_uploads"]
                and not _fmt.get("placeholder_timecodes"))
    mount = segment_mount_report(uniq, characters, model)
    target_count = actual + len(missing_segments) if actual else plan["count"]
    duration_warning = ""
    if actual and abs(deviation) > tolerance:
        duration_warning = (
            f"实际总时长{total:g}s，目标{target:g}s"
            + (f"（{(duration_source or {}).get('label')}）"
               if (duration_source or {}).get("label") else "")
            + f"，偏差{deviation:+g}s"
            f"（{'台词量超出/段时长偏长' if deviation > 0 else '台词量不足/段时长偏短'}）；"
            "总时长是台词自然结果，不靠改语速/复制段/拉长空镜凑数，"
            "调整只能拆合分镜、增删无台词动作镜或回②改剧本")
    return {"target_count": target_count, "actual_count": actual,
            "entry_count": len(segs),
            "duplicate_segments": duplicate_segments,
            "duplicate_count": len(segs) - actual,
            "missing_segments": missing_segments,
            "missing_count": len(missing_segments),
            "missing_scenes": missing_scenes,
            "over_count": 0,
            "target_seconds": target, "total_seconds": total,
            "duration_source": duration_source or {},
            "remaining_seconds": remaining,
            "duration_deviation": deviation,
            "duration_warning": duration_warning,
            "duration_min": lo, "duration_max": hi,
            "negative_missing_segments": negative_missing,
            "negative_missing_count": len(negative_missing),
            "duration_out_of_range": out_of_range,
            "duration_out_of_range_detail": _fmt["out_of_range"],
            "segment_order_errors": _fmt["order_errors"],
            "duplicate_upload_files": _fmt["duplicate_uploads"],
            "duplicate_declared": _fmt["duplicate_declared"],
            "format_issue_count": _fmt["issue_count"],
            "format_issue_messages": _fmt["messages"] + [
                f"第{u['line']}行标题未被解析识别：{u['text']}"
                for u in unparsed_headings],
            "unparsed_headings": unparsed_headings,
            "duration_mismatches": duration_mismatches,
            "duration_mismatch_count": len(duration_mismatches),
            "duration_mismatch_blocking_count":
                sum(1 for x in duration_mismatches if x["blocking"]),
            "dialogue_coverage": coverage,
            "duplicate_bodies": dup_body,
            "duplicate_dialogues": dup_dialogue,
            "speech_issues": speech["issues"],
            "speech_compressed_count": len(speech["compressed"]),
            "speech_dragged_count": len(speech["dragged"]),
            "speech_unverifiable_segments":
                speech["unverifiable_segments"],
            "anchor_warning": speech["anchor_warning"],
            "speech_rates": speech["rates"],
            "mount_missing_count": mount["missing_count"],
            "mount_missing_item_count": mount["missing_item_count"],
            "mount_missing_items": mount["missing_items"],
            "mount_tradeoff_items": mount["tradeoff_items"],
            "ref_over_limit_segments": mount["over_limit_segments"],
            "ref_limits": mount["ref_limits"],
            "placeholder_count": placeholders, "complete": complete}

def dedupe_segment_text(text: str) -> tuple[str, dict]:
    """清理③重复段与占位行：每段号保留最新一版（位置不动），占位行删除。
    返回 (新文本, {removed_entries, placeholder_removed, kept_count})。"""
    events = [(h.start(), "scene", h) for h in _PD_SCENE_HEAD.finditer(text)]
    events += [(h.start(), "seg", h) for h in _SEG_HEAD.finditer(text)]
    events += [(h.start(), "seg", h) for h in _SEG_HEAD_BARE.finditer(text)]
    events += [(h.start(), "seg", h)
               for h in _SEG_HEAD_XIAOJIE.finditer(text)]
    events.sort(key=lambda x: x[0])
    seg_events = [(pos, h) for pos, kind, h in events if kind == "seg"]
    # 每段块范围：段标题到下一个段/场标题（场标题不吞进上一段）
    bounds = [pos for pos, _, _ in events]
    blocks = []
    for pos, h in seg_events:
        end = next((b for b in bounds if b > pos), len(text))
        blocks.append((pos, end, (int(h.group(1)), h.group(2) or "")))
    last_pos: dict[tuple, int] = {}
    for pos, _end, key in blocks:
        last_pos[key] = pos
    drop = [(pos, end) for pos, end, key in blocks if last_pos[key] != pos]
    kept = text
    for pos, end in sorted(drop, reverse=True):
        kept = kept[:pos] + kept[end:]
    kept, placeholder_removed = strip_placeholder_lines(kept)
    return kept, {"removed_entries": len(drop),
                  "placeholder_removed": placeholder_removed,
                  "kept_count": len(last_pos)}


def cleanup_duplicate_segments(p, ep: str = "EP001",
                               expected_mtime: int | None = None) -> dict:
    """一键清理③重复段/占位行（页面确认后调用）：旧版备份到 历史/，
    每段号保留最新完整版。无重复无占位时明确报错不写文件。"""
    f = _prompts_path(p.root, ep)
    if not f.is_file():
        raise ValueError("还没有视频提示词.md，无可清理")
    _check_doc_mtime(f, expected_mtime, "视频提示词.md")
    text = f.read_text(encoding="utf-8", errors="replace")
    cleaned, info = dedupe_segment_text(text)
    if not info["removed_entries"] and not info["placeholder_removed"]:
        raise ValueError("没有重复段或占位行，无需清理")
    backup = _backup_doc_version(p, f)
    f.write_text(cleaned, encoding="utf-8")
    parsed = parse_segment_prompts(cleaned)
    return {**info, "backup": backup,
            "segment_count": len(parsed["segments"]),
            "total_seconds": parsed["total_seconds"]}


def validate_segments(parsed: dict, model: str = "wan3", *,
                      require_segment_negative: bool = False,
                      strict_duration_range: bool = False,
                      require_mounts: bool = False,
                      characters: dict | None = None,
                      script_text: str | None = None) -> list[str]:
    """段提示词硬校验：编号连续、上传素材编号连续且不超模型参考图上限、
    分镜时间戳首尾相接、段时长在模型范围内、引用词与模型一致。

    strict_duration_range=True（新生成）单段严格 5–28s 与模型范围
    交集；默认只查模型 API 范围，旧文档（如 11.8s/4s 段）不受影响。
    require_segment_negative=True 时每段代码块必须带「负向：」行；
    默认缺失只在完整性里标记、⑤提交自动补齐，不阻断旧文档。
    require_mounts=True（新生成）出镜漏挂/错造型报错打回修正；
    默认漏挂只进完整性报告提示，旧文档不阻断⑤生成。参考素材
    超限（图片≤10/视频≤5/音频≤5 与模型上限取交集）恒报错：
    ③生成时就限制，⑤提交前拦截，不等接口报错。
    """
    from .pd_video import model_spec, ref_limits  # 延迟import防循环（拆分7a直引）
    spec = model_spec(model)
    errors: list[str] = []
    segs = parsed.get("segments") or []
    for _u in parsed.get("unparsed_headings") or []:
        errors.append(
            f"第{_u['line']}行标题未被解析识别（未静默合并进上一段）："
            f"{_u['text']}——请改成「### 段N｜场M｜标题｜起止｜Xs｜N分镜」")
    if not segs:
        diag = parsed.get("diagnosis") or ""
        return [f"未解析到任何段。{diag}（{SEGMENT_FORMAT_HINT}）"]
    if parsed.get("placeholder_count"):
        errors.append(f"文档含 {parsed['placeholder_count']} 行生成占位符，"
                      "清理占位行后按缺失段号续写补齐")
    prev_declared, prev_part = 0, ""
    for pos, s in enumerate(segs, 1):
        tag = s.get("label") or f"段{s['index']}"
        # 段号连续按声明段号校验：段16上→段16下→段17 合法，
        # 内部 index 顺延不撞号；跳号/重号仍报错
        declared = s.get("declared_index") or s["index"]
        part = s.get("part") or ""
        if pos == 1:
            pass  # 节选文档可从任意号起（如小节32–52），只查后续连续
        elif declared == prev_declared:
            if not (prev_part == "上" and part == "下"):
                errors.append(f"{tag}: 段号重复（同段拆分请标上/下）")
        elif declared != prev_declared + 1:
            errors.append(f"{tag}: 段号不连续（期望段{prev_declared + 1}）")
        prev_declared, prev_part = declared, part
        if not s["uploads"]:
            errors.append(f"{tag}: 缺上传素材清单")
        ns = [u["n"] for u in s["uploads"]]
        if ns != list(range(1, len(ns) + 1)):
            errors.append(f"{tag}: 上传素材图号不连续 {ns}")
        _limits = ref_limits(model)
        _counts = dict(s.get("ref_counts") or {})
        _counts["image"] = len(s["uploads"])
        for _k, _unit in (("image", "张"), ("video", "条"), ("audio", "条")):
            if _counts.get(_k, 0) > _limits[_k]:
                errors.append(
                    f"{tag}: 参考{'图' if _k == 'image' else '视频' if _k == 'video' else '音频'} "
                    f"{_counts[_k]} {_unit}超上限 {_limits[_k]} {_unit}"
                    f"（{spec['label']}；③单段图片≤10/视频≤5/音频≤5，"
                    "请拆段或减挂：优先主出镜人物+场景+产品，"
                    "反应/背景人物与小道具先取舍）")
        files = [u["file"] for u in s["uploads"]]
        if len(set(files)) != len(files):
            _dupf = sorted({x for x in files if files.count(x) > 1})
            errors.append(f"{tag}: 上传素材文件名重复"
                          f"（{'、'.join(_dupf)}），同一素材只挂一次，"
                          "删重复项后图号顺延、引用同步；"
                          "或回③点「拆分超限段」一并去重")
        if not s["prompt"]:
            errors.append(f"{tag}: 缺提示词正文（代码块或纯文本正文）")
            continue
        if require_segment_negative and s.get("negative_missing", True):
            errors.append(f"{tag}: 缺每段负向行（代码块末尾须带「负向：…」）")
        if not s["shots"]:
            errors.append(f"{tag}: 提示词内无「分镜N（起-止s）」时间戳")
            continue
        prev_end = 0.0
        for sh in s["shots"]:
            if abs(sh["start"] - prev_end) > 0.15:
                errors.append(f"{tag}分镜{sh['n']}: 起始 {sh['start']}s 与上一镜结束 "
                              f"{prev_end}s 不相接")
            if sh["end"] <= sh["start"]:
                errors.append(f"{tag}分镜{sh['n']}: 结束秒必须大于起始秒")
            prev_end = sh["end"]
        _lo, _hi = (segment_duration_range(model) if strict_duration_range
                    else (spec["duration_min"], spec["duration_max"]))
        if not (_lo <= s["duration"] <= _hi):
            _dchars = sum(len(d["normalized"])
                          for d in extract_segment_dialogues(s))
            errors.append(f"{tag}: 段时长 {s['duration']}s 不在 {spec['label']} "
                          f"{_lo:g}–{_hi:g}s 范围"
                          + ("（新生成单段严格 5–28s 按剧情变）"
                             if strict_duration_range else "")
                          + f"，本段台词{_dchars}字/{len(s['shots'])}分镜；"
                          "禁止截断时长或压缩台词凑段长，"
                          "请在分镜边界拆成两段（台词逐字保留）"
                          "或回③点「拆分超限段」确定性拆分")
        # 段头/分镜时长不一致硬拦（分镜超时/跨度不符）：生成自检
        # 打回修正、上传预览明示、⑤ errors 拦截同口径；未填满
        # 只进完整性横幅警告，不在此报错放行
        _mm = s.get("duration_mismatch") or segment_duration_mismatch(s)
        if _mm and _mm["blocking"]:
            errors.append(_mm["message"])
        word = spec["ref_word"]
        if s.get("ref_declared"):
            continue
        for u in s["uploads"]:
            # 引用词写法兼容：图N / 图片N / @图片N 都算引用（模板
            # 导入的③常写图N、目标模型口径是图片N，不误报未引用）
            if not re.search(r"(?:@\s*)?(?:图片|图)\s*" + str(u["n"])
                             + r"(?!\d)", s["prompt"]):
                errors.append(f"{tag}: 提示词未引用{word}{u['n']}（{u['name']}）")
    for group in duplicate_body_report(parsed)["exact_groups"]:
        errors.append(
            "段正文完全重复：" + "、".join(group["segments"])
            + " 正文相同（疑似复制凑时长），判未完成；"
            "请重写指定段覆盖缺失台词/场次，禁止复制已有段")
    for group in duplicate_dialogue_report(
            parsed, script_text)["exact_groups"]:
        errors.append(
            "段台词完全重复：" + "=".join(group["segments"])
            + f" 整段台词{group['chars']}字逐字相同"
            f"（②只出现{group['script_allowance']}次，"
            f"超出段{'、'.join(group['excess_segments'])}），"
            f"台词「{group['preview']}…」，判未完成、⑤拦截超出段；"
            "请删段或重写指定段，禁止复制已有段台词凑时长")
    if script_text:
        cov = dialogue_coverage(script_text, parsed)
        for x in cov["missing"][:20]:
            errors.append(
                f"台词缺失：场{x['scene'] or '?'} {x['speaker']}："
                f"「{x['text'][:60]}」未在③逐字出现，"
                "续写只补缺失台词对应段落")
        if cov["missing_count"] > 20:
            errors.append(f"台词缺失共{cov['missing_count']}句"
                          f"（覆盖率{cov['coverage']:.0%}），逐句补齐")
    if require_mounts:
        mount = segment_mount_report(parsed, characters, model)
        for x in mount["missing_items"]:
            if x.get("tradeoff"):
                continue    # 已达上限的低优先级取舍已明示，不打回
            errors.append(
                f"{x['label']}: 出镜漏挂「{x['name']}"
                f"{x.get('look') or ''}」{x['reason']}，"
                "每段分镜出镜具名人物（含反应/背景/段尾入场）必须挂"
                "对应造型阶段设定图，场景/关键道具实物出镜同理；"
                "台词仅提及不挂、无名群演不挂")
    return errors


# ------------------------------------------------------------ 段格式确定性修复
# 2026-12-19 山珍海味：②→③生成产出段23=42s/段25=32s/段13,14=29s/
# 段39=30s、段号 1–29,37–42,30–36,43 乱序、段28 上传素材文件名
# 重复，完整性却标完成。根因：5–28s 只是生成指令软约束，write_file
# 每批落盘前不校验单段，模型停下后打回话术只让 append 补缺失段
# （修不了已落盘超限段），续写模式又关 strict 只查 API 4–30，
# segment_completeness 的 out_of_range 不进 complete、段号只查缺口
# 集合不查顺序。修复闭环：生成落盘前（engine write_file）与 Muse
# 回写确认前先跑本确定性修复——超限段按分镜边界拆分（台词逐字
# 保留、不截断时长不压缩台词）、乱序段按声明段号排序、重复上传
# 文件名去重并顺延图号引用；修不了的（单镜>28s/整段<5s）明示
# blocked 打回模型重写，校验通过才标完成。存量文档③横幅同入口
# 预览→确认写回（备份+登记映射迁移）。

def fix_segment_mounts_text(text: str, characters: dict | None = None,
                            model: str = "seedance-2.5",
                            only_labels: set | None = None
                            ) -> tuple[str, dict]:
    """漏挂确定性补挂（纯文本版，生成落盘/一键补挂共用）。

    已知资产（全片有先例文件名）追加进段上传清单+补引用句；
    错造型换正确造型文件；超10张上限低优先级不补列 tradeoff；
    无先例不编造列 skipped。群像（村婶们）由成员覆盖不误补。
    """
    parsed = parse_segment_prompts(text)
    report = segment_mount_report(parsed, characters, model)
    if not report["missing_items"]:
        return text, {"fixed": [], "skipped": [], "tradeoff": [],
                      "report": report}
    limits = report["ref_limits"]
    events = [(h.start(), "scene", h)
              for h in _PD_SCENE_HEAD.finditer(text)]
    events += [(h.start(), "seg", h) for h in _SEG_HEAD.finditer(text)]
    events += [(h.start(), "seg", h)
               for h in _SEG_HEAD_BARE.finditer(text)]
    events += [(h.start(), "seg", h)
               for h in _SEG_HEAD_XIAOJIE.finditer(text)]
    events.sort(key=lambda x: x[0])
    seg_events = [(i, pos, h) for i, (pos, kind, h) in enumerate(events)
                  if kind == "seg"]
    fixed, skipped, tradeoff = [], [], []
    for order_idx in range(len(seg_events) - 1, -1, -1):
        i, pos, h = seg_events[order_idx]
        seg = parsed["segments"][order_idx] \
            if order_idx < len(parsed["segments"]) else None
        if not seg:
            continue
        if only_labels is not None and seg["label"] not in only_labels:
            continue  # append 批次只修本批，已有段原样保留
        items = report["segments"].get(seg["index"], {}).get("missing") \
            or []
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
    after = segment_mount_report(parse_segment_prompts(text),
                                 characters, model)
    return text, {"fixed": fixed, "skipped": skipped,
                  "tradeoff": tradeoff, "report": after}


def _repair_shot_speech_timing(block: str, seg: dict) -> tuple[str, list]:
    """单段拖延/压缩镜确定性缩/扩镜并重排时间戳（台词逐字不动）。

    台词镜时长钳回语速容差带：拖延镜缩到 应有+max(60%,2.5s)，
    压缩镜扩到 应有-max(25%,1s)；后续镜时间戳顺延重排。缩后
    整段<5s 补一镜无台词反应停顿到5s（不拉长台词镜）。返回
    (新块, [{shot, from, to, kind}])；分镜行对不齐原样返回。
    """
    shots = seg.get("shots") or []
    if not shots:
        return block, []
    lines = block.splitlines(keepends=True)
    shot_idx = [i for i, ln in enumerate(lines) if _SHOT_LINE.search(ln)]
    if len(shot_idx) != len(shots):
        return block, []
    changes = []
    new_durs = []
    for sh in shots:
        dur = round(float(sh["end"]) - float(sh["start"]), 2)
        ds = extract_segment_dialogues({"shots": [sh], "prompt": ""})
        chars = sum(len(d["normalized"]) for d in ds)
        if not chars:
            new_durs.append(dur)
            continue
        rate = SPEECH_RATES[ds[0]["emotion"]]
        expected = chars / rate + 0.3 + 0.2 * max(0, len(ds) - 1)
        hi = expected + max(expected * 0.6, 2.5)
        lo = expected - max(expected * 0.25, 1.0)
        if dur > hi:
            nd = max(1.0, int(hi * 2) / 2)
            changes.append({"shot": sh.get("n"), "kind": "dragged",
                            "from": dur, "to": nd})
            new_durs.append(nd)
        elif dur < lo:
            nd = -(-int(lo * 2) // 1) / 2 if lo * 2 == int(lo * 2) else (int(lo * 2) + 1) / 2
            changes.append({"shot": sh.get("n"), "kind": "compressed",
                            "from": dur, "to": nd})
            new_durs.append(nd)
        else:
            new_durs.append(dur)
    if not changes:
        return block, []
    total = round(sum(new_durs), 1)
    cursor = 0.0
    for k, li in enumerate(shot_idx):
        start, end = cursor, round(cursor + new_durs[k], 1)
        cursor = end
        lines[li] = _SHOT_LINE.sub(
            lambda mm, k=k, start=start, end=end: (
                f"分镜{k + 1}（{start:g}-{end:g}s）：{mm.group(4)}"),
            lines[li], count=1)
    if total < SEGMENT_DURATION_MIN:
        # 补无台词反应镜到5s，插在末镜之后（负向/音效行之前）
        need = round(SEGMENT_DURATION_MIN - total, 1)
        tail = (f"分镜{len(shots) + 1}（{total:g}-"
                f"{SEGMENT_DURATION_MIN:g}s）：反应停顿，人物神色"
                "变化、环境声延续（无台词）。\n")
        insert_at = shot_idx[-1] + 1
        lines.insert(insert_at, tail)
        changes.append({"shot": len(shots) + 1, "kind": "tail_reaction",
                        "from": 0, "to": need})
    return "".join(lines), changes


def _fill_segment_negative(block: str, seg: dict) -> tuple[str, bool]:
    """缺每段负向自动补通用负向（系统注入，不靠模型默写）。"""
    if not seg.get("negative_missing"):
        return block, False
    if not (seg.get("prompt") or "").strip():
        return block, False  # 空正文段不补负向掩盖，规划校验打回
    line = f"负向：{SEGMENT_NEGATIVE_CN}\n"
    # 插到代码块闭合 ``` 之前；无代码块追加段尾
    closes = [m.start() for m in re.finditer(r"(?m)^```\s*$", block)]
    if len(closes) >= 2:
        at = closes[-1]
        return block[:at] + line + block[at:], True
    return block.rstrip() + "\n" + line, True


def segment_format_issues(parsed: dict, model: str = "seedance-2.5") -> dict:
    """③硬格式问题清单：单段时长超 5–28s（与模型范围交集）、段号
    顺序不连续（按文档顺序查，不只查缺口集合）、上传素材文件名
    重复。完整性/生成打回/③横幅/⑤拦截共用同一口径。"""
    lo, hi = segment_duration_range(model)
    segs = parsed.get("segments") or []
    # 同段号重复条目只认最新一版（与完整性 total 口径一致），
    # 按其在文档中的位置排序
    latest_pos: dict[tuple, int] = {}
    for i, s in enumerate(segs):
        latest_pos[(s.get("declared_index") or s["index"],
                    s.get("part") or "")] = i
    ordered = [segs[i] for i in sorted(latest_pos.values())]
    out_of_range, order_errors, duplicate_uploads = [], [], []
    placeholder_timecodes = []
    prev_declared, prev_part = None, ""
    for s in ordered:
        label = s.get("label") or f"段{s['index']}"
        declared = s.get("declared_index") or s["index"]
        part = s.get("part") or ""
        if prev_declared is not None:
            if declared == prev_declared:
                if not (prev_part == "上" and part == "下"):
                    order_errors.append({
                        "index": s["index"], "label": label,
                        "expected": prev_declared + 1,
                        "message": f"{label}: 段号重复/顺序错乱"
                                   f"（期望段{prev_declared + 1}）"})
            elif declared != prev_declared + 1:
                order_errors.append({
                    "index": s["index"], "label": label,
                    "expected": prev_declared + 1,
                    "message": f"{label}: 段号不连续"
                               f"（期望段{prev_declared + 1}，"
                               "段块顺序与段号不一致）"})
        prev_declared, prev_part = declared, part
        dur = float(s.get("duration") or 0)
        if not (lo <= dur <= hi):
            dchars = sum(len(d["normalized"])
                         for d in extract_segment_dialogues(s))
            out_of_range.append({
                "index": s["index"], "label": label,
                "declared_index": declared, "duration": dur,
                "dialogue_chars": dchars, "shots": len(s.get("shots") or []),
                "message": f"{label}: 段时长 {dur:g}s 不在单段 "
                           f"{lo:g}–{hi:g}s 范围（台词{dchars}字/"
                           f"{len(s.get('shots') or [])}分镜），"
                           "须在分镜边界拆分，禁止截断/压缩台词"})
        if s.get("header_placeholder"):
            placeholder_timecodes.append({
                "index": s["index"], "label": label,
                "message": f"{label}: 段头起止是 xx 占位时间码，"
                           "点「拆分超限段/重排段号」系统按累计"
                           "时长回填，或照任务卡累计时间码改写"})
        files = [u["file"] for u in s.get("uploads") or []]
        dupf = sorted({x for x in files if files.count(x) > 1})
        if dupf:
            duplicate_uploads.append({
                "index": s["index"], "label": label, "files": dupf,
                "message": f"{label}: 上传素材文件名重复"
                           f"（{'、'.join(dupf)}），同一素材只挂一次"})
    # 重复段号明示（解析不聚合：每条段块独立成段、时长不相加，
    # 完整性 total 只认最新版并在横幅明示重复条目数）
    _key_counts: dict[tuple, int] = {}
    for s in segs:
        _k = (s.get("declared_index") or s["index"], s.get("part") or "")
        _key_counts[_k] = _key_counts.get(_k, 0) + 1
    duplicate_declared = [
        {"label": f"段{n}{part}", "count": c,
         "message": f"段{n}{part}: 段号重复{c}条（解析不聚合时长，"
                    "每条独立成段），请清理重复段保留最新版"
                    "或重排段号"}
        for (n, part), c in sorted(_key_counts.items()) if c > 1]
    messages = ([x["message"] for x in duplicate_declared]
                + [x["message"] for x in out_of_range]
                + [x["message"] for x in order_errors]
                + [x["message"] for x in duplicate_uploads]
                + [x["message"] for x in placeholder_timecodes])
    return {"out_of_range": out_of_range, "order_errors": order_errors,
            "duplicate_declared": duplicate_declared,
            "duplicate_uploads": duplicate_uploads,
            "placeholder_timecodes": placeholder_timecodes,
            "issue_count": len(messages), "messages": messages,
            "duration_min": lo, "duration_max": hi}


def _partition_shots(shots: list) -> list | None:
    """分镜序列切成每块 5–28s（块时长=末镜结束-首镜起始）：
    先最少块数，再块时长尽量均衡（42s 四镜切 20+22 而非
    10+32 式贴边）；单镜本身超 28s 或怎么切都有块<5s 返回
    None（确定性拆不了，打回模型在自然停顿处拆镜重写）。"""
    n = len(shots)
    if not n:
        return None
    total = float(shots[-1]["end"]) - float(shots[0]["start"])
    best = [None]

    def score(chunks):
        durs = [float(shots[b - 1]["end"]) - float(shots[a]["start"])
                for a, b in chunks]
        avg = total / len(durs)
        return (len(durs), max(durs),
                sum((d - avg) ** 2 for d in durs),
                tuple(-d for d in durs))

    def walk(i, chunks):
        if best[0] is not None and len(chunks) > len(best[0]):
            return
        if i == n:
            if chunks and (best[0] is None
                           or score(chunks) < score(best[0])):
                best[0] = list(chunks)
            return
        for j in range(i + 1, n + 1):
            dur = float(shots[j - 1]["end"]) - float(shots[i]["start"])
            if dur > SEGMENT_DURATION_MAX + 1e-9:
                break
            if dur < SEGMENT_DURATION_MIN - 1e-9:
                continue
            walk(j, chunks + [(i, j)])

    walk(0, [])
    return best[0]


def _dedupe_uploads_in_block(block: str) -> tuple[str, list]:
    """单段上传清单同文件名去重：保留首次出现，后续重复项删除、
    图号顺延，正文「图N/图片N」引用同步改号（重复项引用指向
    保留项）。返回 (新块, 被删文件名列表)。"""
    um = _UPLOAD_LINE.search(block)
    if not um:
        return block, []
    items = list(_UPLOAD_ITEM.finditer(um.group(1)))
    if not items:
        return block, []
    seen: dict[str, int] = {}
    mapping: dict[int, int] = {}
    kept, removed = [], []
    for m in items:
        n, fn, name = int(m.group(1)), m.group(2), m.group(3)
        fname = Path(fn).name if Path(fn).suffix.lower() in _IMG_EXTS \
            else f"{Path(fn).stem}.jpg"
        if fname in seen:
            mapping[n] = seen[fname]
            removed.append(fname)
            continue
        new_n = len(kept) + 1
        seen[fname] = new_n
        mapping[n] = new_n
        word = "图片" if m.group(0).startswith("图片") else "图"
        kept.append(f"{word} {new_n} = `{fn}`"
                    + (f"（{name}）" if name else ""))
    if not removed:
        return block, []
    head = um.group(0)[:um.start(1) - um.start()]
    new_line = head + "、".join(kept)
    block = block[:um.start()] + new_line + block[um.end():]

    def _renum(m):
        old = int(m.group(2))
        return m.group(1) + str(mapping.get(old, old))
    # 只改上传行之后的正文引用；占位符防连环改号
    pos = block.find(new_line) + len(new_line)
    body = re.sub(r"((?:@\s*)?(?:图片|图)\s*)(\d+)(?!\d)",
                  lambda m: m.group(1) + "\x00" + str(
                      mapping.get(int(m.group(2)), int(m.group(2))))
                  + "\x00", block[pos:])
    return block[:pos] + body.replace("\x00", ""), removed


def _dedupe_reference_lines(block: str) -> str:
    """同一参考行重复堆叠去重（每次修复/补挂追加不去重曾堆8次）。"""
    seen, out = set(), []
    for ln in block.splitlines(keepends=True):
        key = ln.strip()
        if key and re.fullmatch(
                r"(?:人物形象|场景|道具)?参考(?:图片|图)\s*\d+"
                r"(?:（[^）]*）)?。?", key):
            if key in seen:
                continue
            seen.add(key)
        out.append(ln)
    return "".join(out)


def _reference_unreferenced_uploads_in_block(block: str) -> tuple[str, list]:
    """上传清单正文未引用图N：补一条参考句（不摘挂载）。

    段35式挂了村婶甲/宁母但分镜没引用图号：补引用后⑤不再报
    未引用，人物一致性保留；已有同参考句不重复追加。
    """
    block = _dedupe_reference_lines(block)
    um = _UPLOAD_LINE.search(block)
    if not um:
        return block, []
    items = list(_UPLOAD_ITEM.finditer(um.group(1)))
    if not items:
        return block, []
    body = block[um.end():]
    referenced = {int(m.group(1)) for m in re.finditer(
        r"(?:@\s*)?(?:图片|图)\s*(\d+)(?!\d)", body)}
    adds, names = [], []
    for m in items:
        n, fn, name = int(m.group(1)), m.group(2), m.group(3)
        if n in referenced:
            continue
        word = "图片" if m.group(0).startswith("图片") else "图"
        label = (name or Path(fn).stem).strip()
        kind_txt = "场景" if "场景" in label else "人物形象"
        line = f"{kind_txt}参考{word}{n}（{label}）。"
        if line not in block:
            adds.append(line)
            names.append(Path(fn).name)
    if not adds:
        return block, []
    # 参考句须进提示词正文（代码块内首镜前），放上传行后代码块外
    # 解析器不认、⑤仍报未引用
    shot_m = re.search(r"(?m)^分镜\s*1\s*[（(]", block)
    if shot_m:
        at = shot_m.start()
        return block[:at] + "".join(adds) + "\n" + block[at:], names
    at = um.end()
    return block[:at] + "\n" + "".join(adds) + block[at:], names


def _rewrite_head_tokens(head: str, *, declared: int, part: str,
                         start: float, dur: float, shots: int) -> str:
    """段头行改段号/起止/秒数/分镜数 token，其余标题逐字保留。"""
    toks = head.split("｜")
    if toks:
        toks[0] = re.sub(
            r"(段|小节)(\s*)\d+\s*(?:上|下)?",
            lambda m: f"{m.group(1)}{m.group(2)}{declared}{part}",
            toks[0], count=1)
    for i, tok in enumerate(toks):
        t = tok.strip()
        if (_HEADER_RANGE_TOKEN.fullmatch(t)
                or _HEADER_PLACEHOLDER_RANGE.fullmatch(t)):
            toks[i] = (f"{_fmt_header_clock(start)}–"
                       f"{_fmt_header_clock(start + dur)}")
        elif re.fullmatch(r"(?:约\s*)?\d+(?:\.\d+)?\s*s(?:——.*)?", t):
            toks[i] = f"{dur:g}s"
        elif re.fullmatch(r"\d+\s*分镜", t):
            toks[i] = f"{shots}分镜"
    return "｜".join(toks)


def repair_segment_format_text(text: str, model: str = "seedance-2.5",
                               *, renumber: bool = True,
                               characters: dict | None = None,
                               only_labels: set | None = None,
                               script_text: str = "",
                               drop_duplicate_dialogue: bool = False,
                               sync_header: bool = True
                               ) -> tuple[str, dict]:
    """确定性修复③硬格式问题（纯文本变换，预览/生成落盘/确认共用）。

    - 上传素材同文件名去重（图号顺延+引用同步）；
    - 超 28s 段按分镜边界拆分，台词/分镜正文逐字保留，镜号与
      时间戳在子段内从 0 重排，段头起止按累计时长重排；
    - 段号乱序按声明段号排序（场标题留在原槽位）；renumber=True
      拆分后全段顺序重排段号（存量修复），False 时两拆用上/下
      保留原段号（生成中途落盘不扰动后续批次段号），三拆以上
      仍须重排并在 plan 明示；
    - 单镜>28s/整段<5s/无分镜时间戳拆不了：原样保留并列 blocked，
      不静默截断。台词拼接修复前后不一致则整体放弃返回原文。
    """
    text = text or ""
    parsed = parse_segment_prompts(text)
    segs = parsed["segments"]
    plan = {"before_count": len(segs), "after_count": len(segs),
            "before_seconds": parsed["total_seconds"],
            "after_seconds": parsed["total_seconds"],
            "splits": [], "deduped_uploads": [], "blocked": [],
            "order_sorted": False, "renumbered": False,
            "negatives_filled": [], "speech_timing_fixed": [],
            "header_synced": [], "mounts_fixed": [], "referenced_unreferenced": [],
            "dropped_duplicate_dialogue": [],
            "declared_mapping": [], "registry_mapping": {},
            "dropped_registry": [],
            "dialogue_chars_before": 0, "dialogue_chars_after": 0,
            "changed": False, "remaining_issues": []}
    if not segs:
        return text, plan
    plan["dialogue_chars_before"] = sum(
        len(d["normalized"]) for s in segs
        for d in extract_segment_dialogues(s))
    # 文档切成 prefix + item 序列（场标题/段块），段块与 parsed 对齐
    events = [(h.start(), "scene", h)
              for h in _PD_SCENE_HEAD.finditer(text)]
    events += [(h.start(), "seg", h) for h in _SEG_HEAD.finditer(text)]
    events += [(h.start(), "seg", h)
               for h in _SEG_HEAD_BARE.finditer(text)]
    events += [(h.start(), "seg", h)
               for h in _SEG_HEAD_XIAOJIE.finditer(text)]
    events.sort(key=lambda x: x[0])
    if not events or sum(1 for _, k, _ in events if k == "seg") != len(segs):
        plan["blocked"].append("段块与解析段数不一致，未自动修复")
        return text, plan
    prefix = text[:events[0][0]]
    items = []          # {kind, block, seg(仅段), origin(内部段序)}
    seg_i = 0
    for i, (pos, kind, _h) in enumerate(events):
        end = events[i + 1][0] if i + 1 < len(events) else len(text)
        if kind == "scene":
            items.append({"kind": "scene", "block": text[pos:end]})
        else:
            items.append({"kind": "seg", "block": text[pos:end],
                          "seg": segs[seg_i], "origin": seg_i + 1})
            seg_i += 1
    if drop_duplicate_dialogue and script_text:
        # 生成落盘前：台词完全重复且超出②出现次数的超出段当场
        # 删除去重再落盘，不打回模型、不带问题进横幅
        _dup = duplicate_dialogue_report(parsed, script_text)
        _excess_idx = {i for g in _dup["exact_groups"]
                       for i in g.get("indices") or []}
        if _excess_idx:
            plan["dropped_duplicate_dialogue"] = sorted(_excess_idx)
            items = [it for it in items if it["kind"] != "seg"
                     or it["seg"]["index"] not in _excess_idx]
            segs = [s for s in segs if s["index"] not in _excess_idx]
    # 1) 上传去重 + 超限拆分（逐段）
    expanded = []
    for it in items:
        if it["kind"] != "seg":
            expanded.append(it)
            continue
        seg, block = it["seg"], it["block"]
        if only_labels is not None and seg["label"] not in only_labels:
            # append 批次已有段正文逐字保留，但确定性格式垃圾
            # （重复上传文件名/xx 占位段头）仍修：旧口径整段跳过，
            # 段21重复挂载、段31/32占位标题在续写后一直留横幅
            block, _removed_old = _dedupe_uploads_in_block(block)
            if _removed_old:
                plan["deduped_uploads"].append(
                    {"label": seg["label"], "files": _removed_old})
            block, _unref_old = _reference_unreferenced_uploads_in_block(block)
            if _unref_old:
                plan["referenced_unreferenced"].append(
                    {"label": seg["label"], "files": _unref_old})
            _dur = float(seg.get("shot_max_end") or 0) or \
                float(seg.get("duration") or 0)
            expanded.append({**it, "block": block, "dur": _dur,
                             "shots": len(seg.get("shots") or []),
                             "keep_head": not seg.get(
                                 "header_placeholder")})
            continue
        block, removed = _dedupe_uploads_in_block(block)
        block, _unref = _reference_unreferenced_uploads_in_block(block)
        if _unref:
            plan["referenced_unreferenced"].append(
                {"label": seg["label"], "files": _unref})
        # 兜底确定性修复（规划式生成后只处理残余）：缺负向系统
        # 补齐、拖延/压缩镜缩扩镜重排时间戳（台词逐字不动）
        block, _neg = _fill_segment_negative(block, seg)
        if _neg:
            plan["negatives_filled"].append(seg["label"])
        # 超28s段先走拆分/单镜拦截口径，不靠缩拖延镜把42s段
        # 缩成18s绕过拆分（台词镜可长，动作占时不判拖延）
        if float(seg.get("shot_max_end") or 0) > SEGMENT_DURATION_MAX:
            _timing = []
        else:
            block, _timing = _repair_shot_speech_timing(block, seg)
        if _timing:
            plan["speech_timing_fixed"].append(
                {"label": seg["label"], "shots": _timing})
            seg = parse_segment_prompts(block)["segments"][0] \
                if parse_segment_prompts(block)["segments"] else seg
            it = {**it, "seg": {**it["seg"],
                                "shots": seg.get("shots") or [],
                                "shot_max_end": seg.get("shot_max_end"),
                                "duration": seg.get("duration")}}
        if removed:
            plan["deduped_uploads"].append(
                {"label": seg["label"], "files": removed})
        shot_end = float(seg.get("shot_max_end") or 0)
        # 段时长以分镜最大结束为准（段头秒数/起止跨度是标注，
        # 0:00–0:00 占位或写错时系统按分镜累计同步段头，
        # 不再报「段头9s/分镜9s不一致」式跨度误报）
        dur = (shot_end or float(seg.get("duration") or 0)) if sync_header \
            else float(seg.get("duration") or 0)
        _mm = seg.get("duration_mismatch") or \
            segment_duration_mismatch(seg)
        if _mm and sync_header:
            plan["header_synced"].append(
                {"label": seg["label"],
                 "header_seconds": _mm["header_seconds"],
                 "shot_seconds": _mm["shot_seconds"],
                 "span_seconds": _mm["span_seconds"]})
        if SEGMENT_DURATION_MIN <= dur <= SEGMENT_DURATION_MAX:
            expanded.append({**it, "block": block, "dur": dur,
                             "shots": len(seg.get("shots") or [])})
            continue
        if dur < SEGMENT_DURATION_MIN and shot_end < SEGMENT_DURATION_MIN:
            plan["blocked"].append(
                f"{seg['label']} 段时长 {dur:g}s 不足 "
                f"{SEGMENT_DURATION_MIN:g}s，确定性拆分解决不了，"
                "请补动作/反应镜或与相邻段合并后重写该段")
            expanded.append({**it, "block": block, "dur": dur,
                             "shots": len(seg.get("shots") or [])})
            continue
        chunks = _partition_shots(seg.get("shots") or [])
        if not chunks:
            plan["blocked"].append(
                f"{seg['label']} 段时长 {dur:g}s 超限且单镜超 "
                f"{SEGMENT_DURATION_MAX:g}s 或无分镜时间戳，"
                "确定性拆分解决不了，请打回模型在自然停顿处"
                "拆镜重写该段（台词逐字保留）")
            expanded.append({**it, "block": block, "dur": dur,
                             "shots": len(seg.get("shots") or [])})
            continue
        if len(chunks) == 1:
            # 段头秒数虚高、分镜本身在范围内：同步段头到分镜秒数
            cdur = float(seg["shots"][chunks[0][1] - 1]["end"]) \
                - float(seg["shots"][chunks[0][0]]["start"])
            expanded.append({**it, "block": block, "dur": cdur,
                             "shots": len(seg["shots"]), "head_sync": True})
            plan["splits"].append({
                "label": seg["label"], "from_seconds": dur,
                "to_seconds": [cdur], "head_sync_only": True,
                "dialogue_chars": sum(
                    len(d["normalized"])
                    for d in extract_segment_dialogues(seg))})
            continue
        # 按分镜行拆块：代码块内首镜前/末镜后行每子段原样带入
        lines = block.splitlines(keepends=True)
        shot_line_idx = [i for i, ln in enumerate(lines)
                         if _SHOT_LINE.search(ln)]
        if len(shot_line_idx) != len(seg.get("shots") or []):
            plan["blocked"].append(
                f"{seg['label']} 分镜行与解析镜数不一致，未自动拆分")
            expanded.append({**it, "block": block, "dur": dur,
                             "shots": len(seg.get("shots") or [])})
            continue
        pre = lines[:shot_line_idx[0]]
        post = lines[shot_line_idx[-1] + 1:]
        shot_lines = []
        for k, li in enumerate(shot_line_idx):
            nxt = shot_line_idx[k + 1] if k + 1 < len(shot_line_idx) \
                else shot_line_idx[-1] + 1
            shot_lines.append(lines[li:nxt])
        head_line = lines[0]
        to_seconds = []
        for ci, (a, b) in enumerate(chunks):
            base = float(seg["shots"][a]["start"])
            cdur = float(seg["shots"][b - 1]["end"]) - base
            to_seconds.append(round(cdur, 1))
            body_lines = list(pre[1:])
            for k in range(a, b):
                for ln in shot_lines[k]:
                    m = _SHOT_LINE.search(ln)
                    if m and ln is shot_lines[k][0]:
                        ln = _SHOT_LINE.sub(
                            lambda mm, k=k, base=base: (
                                f"分镜{k - a + 1}"
                                f"（{float(mm.group(2)) - base:g}-"
                                f"{float(mm.group(3)) - base:g}s）："
                                f"{mm.group(4)}"), ln, count=1)
                    body_lines.append(ln)
            body_lines += post
            part = ""
            if not renumber and len(chunks) == 2 and not seg.get("part"):
                part = "上" if ci == 0 else "下"
            expanded.append({
                "kind": "seg", "seg": seg, "origin": it["origin"],
                "split_part": ci, "part": part,
                "block": head_line + "".join(body_lines),
                "dur": cdur, "shots": b - a})
        plan["splits"].append({
            "label": seg["label"], "from_seconds": dur,
            "to_seconds": to_seconds, "head_sync_only": False,
            "dialogue_chars": sum(
                len(d["normalized"])
                for d in extract_segment_dialogues(seg))})
        plan["dropped_registry"].append(it["origin"])
    items = expanded
    # 2) 段号乱序：声明段号唯一时按声明号排序，场标题留原槽位
    seg_items = [it for it in items if it["kind"] == "seg"]
    declared_keys = [(it["seg"].get("declared_index") or it["seg"]["index"],
                      it.get("part") or it["seg"].get("part") or "")
                     for it in seg_items]
    # 乱序判定按原段（拆分子段同号相邻不算乱序）；原段号唯一
    # 才排序，重复段号不猜哪条是正文（清理重复段入口处理）
    _orig_keys = [(s.get("declared_index") or s["index"],
                   s.get("part") or "") for s in segs]
    order_bad = any(
        _orig_keys[i][0] > _orig_keys[i + 1][0]
        or (_orig_keys[i][0] == _orig_keys[i + 1][0]
            and not (_orig_keys[i][1] == "上"
                     and _orig_keys[i + 1][1] == "下"))
        for i in range(len(_orig_keys) - 1))
    if order_bad and only_labels is None and len(set(_orig_keys)) == len(_orig_keys):
        part_rank = {"上": 0, "": 1, "下": 2}
        sorted_segs = sorted(
            seg_items,
            key=lambda it: (it["seg"].get("declared_index")
                            or it["seg"]["index"],
                            part_rank.get(it.get("part")
                                          or it["seg"].get("part") or "", 1),
                            it.get("split_part") or 0))
        it_iter = iter(sorted_segs)
        items = [next(it_iter) if it["kind"] == "seg" else it
                 for it in items]
        seg_items = [it for it in items if it["kind"] == "seg"]
        plan["order_sorted"] = True
    # 3) 段号重排（存量修复或三拆以上）+ 段头起止累计重排
    need_renumber = renumber and (
        plan["splits"] or plan["order_sorted"]
        or any(declared_keys[i][0] != declared_keys[0][0] + i
               for i in range(len(declared_keys))))
    if not renumber and any(
            s["to_seconds"] and len(s["to_seconds"]) > 2
            for s in plan["splits"]):
        need_renumber = True
    first_declared = min((it["seg"].get("declared_index")
                          or it["seg"]["index"] for it in seg_items),
                         default=1)
    cursor = None
    for it in seg_items:
        if cursor is None:
            hs = it["seg"].get("header_start")
            cursor = float(hs) if hs is not None else 0.0
        it["start"] = cursor
        cursor += float(it["dur"])
    new_declared = first_declared
    registry_mapping = {}
    for pos, it in enumerate(seg_items, 1):
        seg = it["seg"]
        old_declared = seg.get("declared_index") or seg["index"]
        if need_renumber:
            declared, part = new_declared, ""
            new_declared += 1
        else:
            declared = old_declared
            part = it.get("part") or seg.get("part") or ""
        if declared != old_declared or part != (seg.get("part") or ""):
            plan["declared_mapping"].append({
                "from": seg["label"],
                "to": f"段{declared}{part}",
                "title": it["block"].splitlines()[0].strip()[:90]
                if it["block"].splitlines() else ""})
        it["new_declared"], it["new_part"] = declared, part
        if it["origin"] not in plan["dropped_registry"]:
            registry_mapping[it["origin"]] = pos
        head, sep, rest = it["block"].partition("\n")
        if it.get("keep_head") and not need_renumber:
            pass  # 已有段段头逐字保留
        elif seg.get("head_kind") == "seg":
            head = _rewrite_head_tokens(
                head, declared=declared, part=part, start=it["start"],
                dur=float(it["dur"]), shots=int(it["shots"]))
        else:
            head = re.sub(r"(段|小节)(\s*)\d+\s*(?:上|下)?",
                          lambda m: f"{m.group(1)}{m.group(2)}"
                                    f"{declared}{part}", head, count=1)
        it["block"] = head + sep + rest
    plan["renumbered"] = bool(need_renumber and plan["declared_mapping"])
    plan["registry_mapping"] = {str(k): v for k, v in
                                registry_mapping.items() if k != v}
    # 4) 场标题起止/共Xs/N段按修复后段序同步
    out_items = []
    seg_pos = 0
    seg_starts = [(it["start"], float(it["dur"])) for it in seg_items]
    for i, it in enumerate(items):
        if it["kind"] == "seg":
            seg_pos += 1
            out_items.append(it["block"])
            continue
        _scene_m = re.search(r"场\s*(\d+)", it["block"].splitlines()[0]
                             if it["block"].splitlines() else "")
        _scene_no = int(_scene_m.group(1)) if _scene_m else None
        following = []
        for jt in items[i + 1:]:
            if jt["kind"] == "scene":
                break
            if _scene_no is not None and jt["seg"].get("scene_no") \
                    not in (None, _scene_no):
                break
            following.append(jt)
        block = it["block"]
        if following and only_labels is None:
            start = following[0]["start"]
            total = sum(float(x["dur"]) for x in following)
            head, sep, rest = block.partition("\n")
            head = _HEADER_RANGE_TOKEN.sub(
                f"{_fmt_header_clock(start)}–"
                f"{_fmt_header_clock(start + total)}", head, count=1)
            head = re.sub(r"共\s*\d+(?:\.\d+)?\s*s",
                          f"共 {total:g}s", head, count=1)
            head = re.sub(r"\d+\s*段(?=[）)]|$)",
                          f"{len(following)} 段", head, count=1)
            block = head + sep + rest
        out_items.append(block)
    new_text = prefix + "".join(out_items)
    if characters:
        new_text, _mount = fix_segment_mounts_text(
            new_text, characters, model, only_labels=only_labels)
        plan["mounts_fixed"] = [
            {"label": x["label"], "name": x["name"]}
            for x in _mount["fixed"]]
        # 补挂后终局再去重/摘未引用，保证一键修复清零不回潮
        _final = parse_segment_prompts(new_text)
        for _s in _final["segments"]:
            pass
        _blocks = re.split(r"(?m)(?=^#{2,4}\s*段\s*\d+)", new_text)
        _out = []
        for _b in _blocks:
            if re.match(r"#{2,4}\s*段\s*\d+", _b):
                _b, _rm = _dedupe_uploads_in_block(_b)
                _b, _un = _reference_unreferenced_uploads_in_block(_b)
            _out.append(_b)
        new_text = "".join(_out)
    new_parsed = parse_segment_prompts(new_text)
    plan["after_count"] = len(new_parsed["segments"])
    plan["after_seconds"] = new_parsed["total_seconds"]
    plan["dialogue_chars_after"] = sum(
        len(d["normalized"]) for s in new_parsed["segments"]
        for d in extract_segment_dialogues(s))
    if not plan["dropped_duplicate_dialogue"] and \
            plan["dialogue_chars_after"] != plan["dialogue_chars_before"]:
        plan["blocked"].append(
            "修复后台词字数变化（"
            f"{plan['dialogue_chars_before']}→"
            f"{plan['dialogue_chars_after']}），已放弃自动修复保留原文")
        return text, plan
    plan["remaining_issues"] = segment_format_issues(
        new_parsed, model)["messages"]
    plan["changed"] = new_text != text
    return new_text, plan


def repair_segment_format(p, ep: str = "EP001", *, confirm: bool = False,
                          expected_mtime: int | None = None) -> dict:
    """③拆分超限段/重排段号/上传去重：confirm=False 只预览（拆后
    段数/每段秒数/台词覆盖/总时长/段号映射/受影响选定版，不写盘
    不计费）；confirm=True 备份旧③+旧段版本.json 后写回并迁移
    版本登记（被拆段登记解除、视频文件保留）。"""
    from .pd_script import load_character_table  # 延迟import防循环（拆分7a直引）
    from .pd_video import (  # 拆分7a直引
        _SEG_REGISTRY_LOCK, _load_seg_registry, _save_seg_registry,
        _seg_registry_path)
    f = _prompts_path(p.root, ep)
    if not f.is_file():
        raise ValueError("还没有视频提示词.md，无可修复")
    text = f.read_text(encoding="utf-8", errors="replace")
    new_text, plan = repair_segment_format_text(
        text, renumber=True,
        characters=load_character_table(p.root, ep)["characters"])
    reg = _load_seg_registry(p.root, ep)
    affected = []
    for old_i in plan["dropped_registry"]:
        entry = reg.get(str(old_i)) or {}
        if entry.get("versions"):
            affected.append({"index": old_i,
                             "versions": len(entry["versions"]),
                             "selected": entry.get("selected") or 0,
                             "note": "被拆段原视频与子段不对应，"
                                     "登记解除（文件保留、旧登记备份）"})
    for old_s, new_i in plan["registry_mapping"].items():
        entry = reg.get(old_s) or {}
        if entry.get("selected"):
            affected.append({"from": int(old_s), "to": new_i,
                             "selected": entry["selected"],
                             "note": "选定版随段号映射迁移"})
    plan.update({"confirm": bool(confirm), "backup": "",
                 "registry_backup": "", "affected_selected": affected,
                 "existing_mtime": int(f.stat().st_mtime),
                 "issues_before": segment_format_issues(
                     parse_segment_prompts(text))["messages"]})
    if not confirm:
        return plan
    if not plan["changed"]:
        reasons = "；".join(plan["blocked"])
        raise ValueError("没有可确定性修复的段格式问题"
                         + (f"：{reasons}" if reasons
                            else "（段时长/段号/上传清单已合规）"))
    _check_doc_mtime(f, expected_mtime, "视频提示词.md")
    plan["backup"] = _backup_doc_version(p, f)
    reg_file = _seg_registry_path(p.root, ep)
    if reg_file.is_file() and (plan["registry_mapping"]
                               or plan["dropped_registry"]):
        hist = reg_file.parent / "历史"
        hist.mkdir(parents=True, exist_ok=True)
        n = len(list(hist.glob("段版本_v*.json"))) + 1
        dst = hist / f"段版本_v{n}.json"
        while dst.exists():
            n += 1
            dst = hist / f"段版本_v{n}.json"
        shutil.copyfile(reg_file, dst)
        plan["registry_backup"] = dst.relative_to(p.root).as_posix()
    with _SEG_REGISTRY_LOCK:
        reg = _load_seg_registry(p.root, ep)
        if plan["registry_mapping"] or plan["dropped_registry"]:
            dropped = set(plan["dropped_registry"])
            new_reg = {k: v for k, v in reg.items()
                       if not str(k).isdigit()}
            # 未移位的段登记原样保留
            moved_from = {int(k) for k in plan["registry_mapping"]}
            for k, v in reg.items():
                if str(k).isdigit() and int(k) not in dropped \
                        and int(k) not in moved_from:
                    new_reg[k] = v
            for old_s, new_i in plan["registry_mapping"].items():
                if old_s in reg:
                    new_reg[str(new_i)] = reg[old_s]
            _save_seg_registry(p.root, ep, new_reg)
        f.write_text(new_text, encoding="utf-8")
    plan["mtime"] = int(f.stat().st_mtime)
    return plan


# ------------------------------------------------------------ 一键同步段头


def _rewrite_segment_head(line: str, new_start: float, new_dur: float,
                          has_range: bool, has_dur: bool) -> str:
    """只改段头行的起止时间码与秒数 token，标题/分镜数原样保留。"""
    range_txt = f"{_fmt_header_clock(new_start)}–{_fmt_header_clock(new_start + new_dur)}"
    dur_txt = f"{new_dur:g}s"
    if has_range:
        line = _HEADER_RANGE_TOKEN.sub(range_txt, line, count=1)
    if has_dur:
        line = re.sub(r"([｜|]\s*)(?:约\s*)?\d+(?:\.\d+)?\s*s"
                      r"(?=\s*(?:[｜|]|$))",
                      lambda m: m.group(1) + dur_txt, line, count=1)
    if not has_range and has_dur:
        line = re.sub(r"([｜|]\s*)" + re.escape(dur_txt) +
                      r"(?=\s*(?:[｜|]|$))",
                      lambda m: m.group(1) + range_txt + "｜" + dur_txt,
                      line, count=1)
    elif has_range and not has_dur:
        line = line.replace(range_txt, range_txt + "｜" + dur_txt, 1)
    return line


def sync_segment_duration_text(text: str, index: int | None = None) -> tuple:
    """按分镜最大结束秒同步段头（纯文本变换，预览/执行共用）。

    不一致段（超时/跨度不符/未填满）段头秒数改成分镜最大结束秒、
    起止按累计时长重排、后续段起止顺延；正文/台词逐字不动。
    同步后段长须 5–28s：超 28 明示拆段不截断、不足 5 明示补
    动作/合并，该段不改并列入 blocked。index 只同步指定段
    （后续段仍顺延）。返回 (新文本, plan)。"""
    text = text or ""
    parsed = parse_segment_prompts(text)
    heads = iter(_SEG_HEAD.finditer(text))
    changes, shifted, blocked, replacements = [], [], [], []
    cursor: float | None = None
    for seg in parsed["segments"]:
        h = next(heads, None) if seg.get("head_kind") == "seg" else None
        if h is None:
            # 裸段/小节格式无段头秒数可同步，只推进累计时长
            base = cursor if cursor is not None else 0.0
            cursor = base + float(seg.get("duration") or 0)
            continue
        header = seg.get("header_duration")
        shot = float(seg.get("shot_max_end") or 0)
        orig_start = seg.get("header_start")
        base_start = cursor if cursor is not None \
            else float(orig_start or 0)
        new_dur = float(header) if header is not None \
            else float(seg.get("duration") or 0)
        mm = seg.get("duration_mismatch")
        want = bool(mm) and (index is None or seg["index"] == index)
        dur_changed = False
        if want:
            if shot > SEGMENT_DURATION_MAX:
                blocked.append({
                    "index": seg["index"], "label": seg["label"],
                    "header_seconds": header, "shot_seconds": shot,
                    "reason": f"{seg['label']} 分镜最大结束{shot:g}s超单段"
                              f"上限{SEGMENT_DURATION_MAX:g}s，同步不截断，"
                              "请回③拆段后再同步/生成"})
            elif shot < SEGMENT_DURATION_MIN:
                blocked.append({
                    "index": seg["index"], "label": seg["label"],
                    "header_seconds": header, "shot_seconds": shot,
                    "reason": f"{seg['label']} 分镜最大结束{shot:g}s不足单段"
                              f"下限{SEGMENT_DURATION_MIN:g}s，同步不硬缩，"
                              "请补动作/反应镜或与相邻段合并后再同步"})
            else:
                new_dur = shot
                dur_changed = header is None or \
                    abs(new_dur - float(header)) \
                    > DURATION_MISMATCH_TOLERANCE
        # 起止重写条件：本段改时长/跨度不符，或前段改时长使本段
        # 原起止与累计时长错位（顺延）；原有间隔/重叠不擅自抹平
        span_bad = bool(mm and "span" in mm["kinds"])
        start_shifted = orig_start is not None and \
            abs(base_start - float(orig_start)) \
            > DURATION_MISMATCH_TOLERANCE
        if orig_start is not None and (dur_changed or span_bad
                                       or start_shifted):
            new_start = base_start
            new_line = _rewrite_segment_head(
                h.group(0), new_start, new_dur,
                has_range=True, has_dur=header is not None)
            if new_line != h.group(0):
                replacements.append((h.start(), h.end(), new_line))
                entry = {"index": seg["index"], "label": seg["label"],
                         "old_header_seconds": header,
                         "new_seconds": new_dur,
                         "shot_seconds": shot,
                         "old_range": f"{_fmt_header_clock(float(orig_start))}–"
                                      f"{_fmt_header_clock(float(seg['header_end']))}",
                         "new_range": f"{_fmt_header_clock(new_start)}–"
                                      f"{_fmt_header_clock(new_start + new_dur)}"}
                (changes if dur_changed or span_bad
                 else shifted).append(entry)
            cursor = new_start + new_dur
        elif dur_changed:
            # 段头只有秒数无起止：补起止（累计位置）+改秒数
            new_start = base_start
            new_line = _rewrite_segment_head(
                h.group(0), new_start, new_dur,
                has_range=False, has_dur=True)
            replacements.append((h.start(), h.end(), new_line))
            changes.append({"index": seg["index"], "label": seg["label"],
                            "old_header_seconds": header,
                            "new_seconds": new_dur, "shot_seconds": shot,
                            "old_range": "",
                            "new_range": f"{_fmt_header_clock(new_start)}–"
                                         f"{_fmt_header_clock(new_start + new_dur)}"})
            cursor = new_start + new_dur
        else:
            cursor = (float(orig_start) + new_dur
                      if orig_start is not None else base_start + new_dur)
    new_text = text
    for start, end, line in sorted(replacements, reverse=True):
        new_text = new_text[:start] + line + new_text[end:]
    total_before = parsed["total_seconds"]
    total_after = parse_segment_prompts(new_text)["total_seconds"] \
        if replacements else total_before
    plan = {"changes": changes, "shifted": shifted, "blocked": blocked,
            "changed_count": len(changes), "shifted_count": len(shifted),
            "total_before": total_before, "total_after": total_after,
            "total_delta": round(total_after - total_before, 1)}
    return new_text, plan


def sync_segment_durations(p, ep: str = "EP001", *, confirm: bool = False,
                           index: int | None = None,
                           expected_mtime: int | None = None) -> dict:
    """一键同步段头：confirm=False 只预览（改动段数/总时长变化/
    拆段拦截清单，不写盘不计费）；confirm=True 备份旧版到历史/
    后写回（与③其它编辑一致），正文台词不动。"""
    f = _prompts_path(p.root, ep)
    if not f.is_file():
        raise ValueError("还没有视频提示词.md，无可同步")
    text = f.read_text(encoding="utf-8", errors="replace")
    new_text, plan = sync_segment_duration_text(text, index=index)
    plan.update({"confirm": bool(confirm), "backup": "",
                 "existing_mtime": int(f.stat().st_mtime)})
    if not confirm:
        return plan
    if not plan["changes"] and not plan["shifted"]:
        reasons = "；".join(x["reason"] for x in plan["blocked"])
        raise ValueError("没有可同步的段头不一致"
                         + (f"：{reasons}" if reasons else
                            "（段头与分镜已一致）"))
    _check_doc_mtime(f, expected_mtime, "视频提示词.md")
    plan["backup"] = _backup_doc_version(p, f)
    f.write_text(new_text, encoding="utf-8")
    plan["mtime"] = int(f.stat().st_mtime)
    return plan


# ------------------------------------------------------------ ③ 段格式块（7b 自 product_drama 搬入）
def segment_format_block(model: str, target_seconds: float = DEFAULT_TARGET_SECONDS) -> str:
    """③段提示词生成硬格式（两套共用注入；按目标模型渲染引用词/上限/段长）。"""
    from .pd_video import UNIVERSAL_NEGATIVE, model_spec, ref_limits  # 延迟直引防循环（pd_video 顶层引本模块）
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

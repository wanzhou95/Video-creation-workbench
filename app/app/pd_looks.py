"""商品短剧人物一致性：多造型人物图（三视图+人脸近景同图）与段参考图解析。

用户定版（2026-12-16）：每套造型一张人物图，图内含三视图全身
（正/侧/背，锁服装鞋）+ 人脸近景特写（锁脸），单资产命名
01_苏晚_前期.jpg（单造型 01_苏晚.jpg）。不同场景不同穿着按造型拆图，
⑤段生成挂对应造型一张图同时锁脸与服装，第二套以第一套为参考保脸。

本模块只做纯规则：资产展开、提示词主体、段造型判定、参考图优先级与
图号重写。不读 .env、不计费、不碰真实数据。
"""
from __future__ import annotations

import re
from pathlib import Path

ROLE_LABEL = {"sheet": "三视图+人脸"}
# 参考图超限取舍优先级：人物图（锁脸+服装）> 场景 > 产品 > 道具
_REF_PRIORITY = {"sheet": 0, "character": 0, "scene": 1, "product": 2,
                 "product_use": 3, "prop": 4}
_LOOK_TAG = (r"(?:换装前|换装后|变装前|变装后|童年|少年|青年|中年|老年|"
             r"伪装|前期|后期|初期|中期|末期|造型[一二三四五六七八九十\d]+|"
             # 编号+造型后缀文件名（01_沈知夏_现在.jpg/十年前）：
             # 不认会把「沈知夏_现在」当人名，漏挂假警告上百处
             r"十年前|多年后|长大后|现在|过去|当年|如今|成年|幼年)")
# 清单括号名常带描述后缀（张佳琳前期人物图，三视图+人脸同图 /
# 万鑫人物图）：不剥掉就匹配不到人物表人名，造型一个没用上、
# 提示词只剩通用三视图句，模型默认生成黑色西装套装（2026-12-16
# 用户截图实测三人同造型）。匹配前统一归一化人名。
_NAME_DESCRIPTORS = (
    "三视图+人脸同图", "三视图＋人脸同图", "三视图+人脸",
    "三视图＋人脸", "人脸近景特写", "人物三视图", "人物设定图",
    "角色设定图", "人脸近景", "人物图", "角色图", "定妆照",
    "设定图", "三视图", "人脸图", "造型图", "人物", "角色", "造型")


def _strip_name_descriptors(text: str) -> str:
    s = re.split(r"[，,；;]", text or "")[0].strip()
    changed = True
    while changed and s:
        changed = False
        s2 = re.sub(r"_v\d+$", "", s)
        s2 = re.sub(r"[（(][^）)]*[）)]$", "", s2).strip(" _-·:：")
        for suf in _NAME_DESCRIPTORS:
            if s2.endswith(suf) and len(s2) > len(suf):
                s2 = s2[:-len(suf)].strip(" _-·:：")
                break
        if s2 != s:
            s, changed = s2, True
    return s.strip(" _-·:：")


def normalize_character_name(name: str = "",
                             file: str = "") -> tuple[str, str]:
    """清单名/文件名 → (人物表人名, 造型标签)。

    01_张佳琳_前期.jpg +「张佳琳前期人物图，三视图+人脸同图」
    → (张佳琳, 前期)；03_万鑫.jpg +「万鑫人物图」→ (万鑫, "")；
    编码 C01 +「张佳琳」→ (张佳琳, "")，C02+「张佳琳后期」→
    (张佳琳, 后期)。名字是编码/为空时从文件名剥序号推导。"""
    stem = Path(file or "").stem
    raw = (name or "").strip()
    if not raw or raw == stem or re.fullmatch(r"[CSP]\d+", raw):
        raw = stem
    s = _strip_name_descriptors(raw)
    s = _strip_name_descriptors(re.sub(r"^\d+[_-]", "", s))
    m = re.match(r"^(.+?)[_-]?(" + _LOOK_TAG + r")$", s)
    if m and m.group(1).strip(" _-"):
        return m.group(1).strip(" _-"), m.group(2)
    if stem:
        fs = _strip_name_descriptors(
            re.sub(r"^\d+[_-]", "", stem))
        fm = re.match(r"^(.+?)[_-]?(" + _LOOK_TAG + r")$", fs)
        if fm and (not s or fm.group(1).strip(" _-") == s):
            return fm.group(1).strip(" _-"), fm.group(2)
        if not s:
            s = fs
    return s, ""


def look_tag(label: str) -> str:
    """造型标签 → 文件名段：前期（路口/医院）→ 前期；造型二 → 造型二。"""
    m = re.match(r"\s*(换装前|换装后|变装前|变装后|童年|少年|青年|中年|老年|伪装|前期|后期|初期|中期|末期|十年前|多年后|长大后|现在|过去|当年|如今|成年|幼年|造型\s*[一二三四五六七八九十\d]+)",
                 label or "")
    return re.sub(r"\s+", "", m.group(1)) if m else ""


# 造型标签剧情时间顺序：年龄只能顺向（童年→成年→老年），
# 换装前/后是同期间换装（同龄），不是变年轻
_TAG_ORDER = {"童年": 0, "少年": 1, "青年": 2, "初期": 3, "前期": 3,
              "换装前": 3, "变装前": 3, "中期": 4, "中年": 5,
              "后期": 6, "末期": 6, "换装后": 6, "变装后": 6,
              "老年": 7}
_CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def tag_order(tag: str) -> int | None:
    """造型标签 → 剧情顺序值；造型二/造型2 → 10+序号。"""
    tag = (tag or "").strip()
    if tag in _TAG_ORDER:
        return _TAG_ORDER[tag]
    m = re.fullmatch(r"造型([一二三四五六七八九十\d]+)", tag)
    if m:
        n = _CN_NUM.get(m.group(1)) or (
            int(m.group(1)) if m.group(1).isdigit() else 1)
        return 10 + n
    return None


def is_later_look(a: dict) -> bool:
    """是否非首套造型（需参考首套保脸）。

    清单已拆造型且人物表造型标签对不上时 look_index 曾全为 0，
    换装后图因此没挂前期参考、生成另一张脸（2026-12-18 苏总
    实测）；标签本身是后期类（换装后/后期/老年/造型二…）即后套。
    """
    if (a.get("look_index") or 0) > 0:
        return True
    order = tag_order(a.get("look_tag") or
                      normalize_character_name(
                          a.get("character") or a.get("name") or "",
                          a.get("file") or "")[1])
    return order is not None and order > 3


def identity_age_constraint(name: str, age: str = "",
                            look_tag_text: str = "") -> str:
    """同人多造型同脸+年龄顺向硬约束（进④人物图提示词汇总）。"""
    age_part = f"本套年龄{age}，" if str(age or "").strip() else ""
    tag_part = f"（{look_tag_text}造型）" if look_tag_text else ""
    return (
        f"【同人同脸·年龄顺向】{name}{tag_part}与同人物其他造型是"
        f"同一人同一张脸：五官、脸型、标志特征（眉形/法令纹/痣/"
        f"疤痕等）必须一致，仅服装、发型、年龄状态按本套造型变；"
        f"{age_part}多造型按剧情时间顺序年龄只能顺向变化"
        f"（童年→成年→老年递进），后期造型不得比前期年轻，"
        f"同期间换装前后同龄、不得年轻化磨皮；不要换脸、"
        f"不要变成另一个人、不要变年轻")


def character_looks(info: dict | None) -> list[dict]:
    """人物表造型列表；无表/无造型时一套默认造型（不编造服装）。"""
    looks = [x for x in ((info or {}).get("looks") or []) if x.get("desc")]
    return looks or [{"label": "", "desc": ""}]


def look_asset_file(base_file: str, tag: str, role: str = "sheet") -> str:
    """01_苏晚.jpg + 前期 → 01_苏晚_前期.jpg；单造型就是原文件名。"""
    p = Path(base_file)
    return f"{p.stem}_{tag}{p.suffix or '.jpg'}" if tag else p.name


def character_info(characters: dict | None, base: str) -> dict | None:
    """人物表查找：直查不到时按括号别名匹配（苏总（苏父）↔苏总/苏父）。"""
    chars = characters or {}
    if base in chars:
        return chars[base]
    for key, info in chars.items():
        names = {key, (info or {}).get("name") or ""}
        for nm in list(names):
            m = re.match(r"^(.+?)[（(]([^）)]+)[）)]$", nm or "")
            if m:
                names |= {m.group(1).strip(), m.group(2).strip()}
        if base in names:
            return info
    return None


def expand_character_asset(a: dict, characters: dict | None) -> list[dict]:
    """一张人物清单资产 → 每套造型一张人物图（三视图+人脸同图）。

    单造型文件名不变（01_苏晚.jpg，旧图直接兼容）；多造型拆
    01_苏晚_前期.jpg / 01_苏晚_后期.jpg，旧单图转自定义卡保留不丢。
    清单本身已按造型拆图（01_张佳琳_前期 / 02_张佳琳_后期、C01/C02）
    时只返回本套一张，造型描述按归一化人名+造型标签对人物表取，
    不再按多造型二次展开、也不因括号名带「人物图」后缀匹配失败。
    """
    base, file_tag = normalize_character_name(
        a.get("character") or a.get("name") or "", a.get("file") or "")
    tag = a.get("look_tag") or file_tag
    info = character_info(characters, base)
    looks = character_looks(info)
    common = {
        "character": base,
        "asset_role": "sheet",
        "role_label": ROLE_LABEL["sheet"],
        "consistency_note": (
            "一致性锚点：⑤生成视频时作为参考图传入，"
            "图内人脸近景锁脸、三视图锁服装全身"),
    }
    if tag:
        idx = next((i for i, lk in enumerate(looks)
                    if look_tag(lk.get("label") or "") == tag), None)
        if idx is None:
            # 人物表标签对不上清单造型名（如表里前期/后期、清单
            # 前期/换装后）：后期类标签仍是后套，必须参考首套保脸，
            # 不能 idx=0 当首套无参考生成另一张脸
            order = tag_order(tag)
            idx = 1 if (order is not None and order > 3) else 0
        look = looks[idx] if idx < len(looks) else {}
        return [{**a, **common,
                 "name": (f"{base}{file_tag}" if base and file_tag
                          else base or a.get("name") or ""),
                 "base_file": a["file"], "look_index": idx,
                 "look_label": look.get("label") or tag,
                 "look_tag": tag, "look_desc": look.get("desc") or "",
                 "group": f"{base}·{tag}" if base else tag}]
    multi = len(looks) > 1
    out = []
    for i, look in enumerate(looks):
        ltag = look_tag(look.get("label") or "") if multi else ""
        if multi and not ltag:
            ltag = f"造型{i + 1}"
        out.append({
            **a, **common,
            "name": base or a.get("name") or "",
            "file": look_asset_file(a["file"], ltag),
            "base_file": a["file"],
            "look_index": i,
            "look_label": look.get("label") or "",
            "look_tag": ltag,
            "look_desc": look.get("desc") or "",
            "group": (f"{base}·{ltag}" if ltag else base),
        })
    return out


def parse_look_asset_file(fname: str) -> dict | None:
    """01_苏晚_前期.jpg → {base_stem, tag, role:sheet}；无造型段返回 None。"""
    stem = Path(fname or "").stem
    m = re.match(r"^(.+?)_(" + _LOOK_TAG + r")$", stem)
    if not m:
        return None
    return {"base_stem": m.group(1), "tag": m.group(2), "role": "sheet"}


def character_body(name: str, role: str = "sheet", *, photoreal: bool,
                   look_label: str = "") -> str:
    """人物图主体句：一张图含三视图全身 + 人脸近景特写。

    真人画风强约束实拍照片 + 英文锁同一真人，避开动漫版式词
    （设定图/character sheet/表情拼图）；非真人画风同规格按画风块走。
    """
    look = f"（{look_label}造型）" if look_label else ""
    if photoreal:
        return (f"真人演员人物图：{name}{look}，同一位真实中国演员的实拍照片，"
                "同一画面内左侧并排正面、侧面、背面全身三视图站立，"
                "右侧一张人脸近景特写，photorealistic photo collage of "
                "the same real person, full-body front, side and back "
                "views plus a close-up portrait of the same face, "
                "head to shoes fully visible, 服装与鞋完整可见，同一张脸"
                "同一发型同一套服装，照片级皮肤质感与毛孔，真实人体比例，"
                "干净浅灰背景，不要表情拼图")
    return (f"人物图：{name}{look}，同一画面内正面、侧面、背面全身三视图"
            "并排 + 一张人脸近景特写，服装与鞋完整可见，同一张脸同一发型"
            "同一套服装，干净浅灰背景")


def generation_reference(a: dict, home: Path, project_root: Path) -> dict | None:
    """造型图生成保脸参考：非首套造型以首套人物图为参考，只换服装。"""
    if a.get("kind") != "character" or not is_later_look(a):
        return None
    base = a.get("base_file") or a.get("file") or ""
    # 清单已拆造型时 base_file 是本套文件（01_苏总_换装后.jpg），
    # 先剥掉本套造型段再拼首套，否则拼成 01_苏总_换装后_前期.jpg
    # 永远不存在、参考图挂不上（2026-12-18 苏总两张脸根因之一）
    stem = Path(base).stem
    stem = re.sub(r"_(?:" + _LOOK_TAG + r")$", "", stem)
    base = stem + (Path(base).suffix or ".jpg")
    ref_file = look_asset_file(base, "前期")
    if not (home / ref_file).is_file():
        alt = look_asset_file(base, "造型1")
        if (home / alt).is_file():
            ref_file = alt
    if not (home / ref_file).is_file():
        # 清单已拆造型且序号不同（01_张佳琳_前期 / 02_张佳琳_后期）：
        # 按归一化人名在设定图目录找首套造型图保脸
        char, _ = normalize_character_name(
            a.get("character") or a.get("name") or "", a.get("file") or "")
        if char and home.is_dir():
            for pat in (f"*_{char}_前期.*", f"{char}_前期.*",
                        f"*_{char}_初期.*", f"{char}_初期.*",
                        f"*_{char}_换装前.*", f"{char}_换装前.*",
                        f"*_{char}_变装前.*", f"{char}_变装前.*",
                        f"*_{char}_童年.*", f"{char}_童年.*",
                        f"*_{char}_少年.*", f"{char}_少年.*",
                        f"*_{char}_青年.*", f"{char}_青年.*",
                        f"*_{char}_造型1.*", f"{char}_造型1.*",
                        f"*_{char}_造型一.*", f"{char}_造型一.*"):
                hit = next((f for f in sorted(home.glob(pat))
                            if f.is_file() and f.name != a.get("file")
                            and not re.search(r"_v\d+$", f.stem)), None)
                if hit:
                    ref_file = hit.name
                    break
    ref_path = home / ref_file
    try:
        rel = ref_path.relative_to(project_root).as_posix()
    except ValueError:
        rel = ref_file
    return {"file": ref_file, "path": rel,
            "label": f"首套造型人物图（{ref_file}）保同一张脸、只换服装",
            "exists": ref_path.is_file()}


def detect_segment_look(seg: dict, name: str, looks: list[dict]) -> tuple[int, bool]:
    """判定本段人物当前造型：返回 (look_index, 是否明确标注)。

    依据：上传清单文件名带造型段、段文「苏晚造型：前期」类标注、
    造型标签括号里的场景词与段场景名匹配。判不出默认第一套并标未标注，
    ⑤卡面提醒核对，不默默当成确定。
    """
    if len(looks) <= 1:
        return 0, True
    tags = [look_tag(x.get("label") or "") or f"造型{i + 1}"
            for i, x in enumerate(looks)]
    base, _ = normalize_character_name(name)
    for u in seg.get("uploads") or []:
        ubase, utag = normalize_character_name(
            u.get("character") or u.get("name") or "", u.get("file") or "")
        if ubase == base:
            tag = u.get("look_tag") or utag
            if tag in tags:
                return tags.index(tag), True
    text = (seg.get("prompt") or "") + "\n" + (seg.get("title") or "")
    for i, tag in enumerate(tags):
        if re.search(re.escape(base) + r"[^。\n]{0,12}" + re.escape(tag), text) \
                or re.search(re.escape(tag) + r"造型", text):
            return i, True
    scene = seg.get("scene") or ""
    for i, look in enumerate(looks):
        m = re.search(r"[（(]([^）)]*)[）)]", look.get("label") or "")
        if m and scene and any(w and w in scene
                               for w in re.split(r"[/、，,\s]+", m.group(1))):
            return i, True
    return 0, False


def assign_look_segments(assets: list[dict], segments: list[dict],
                         characters: dict | None) -> None:
    """多造型人物卡的引用段按造型拆分（原地修改 assets）。

    展开时每套造型复制了人物全部引用段，后期卡会标「段1、2、3等
    64段引用」与前期重复。按 detect_segment_look 逐段判定归属：
    清单文件名造型段/段造型标注/造型场景词命中算明确；判不出归
    第一套并记 segments_unmarked + segments_note「未标注·暂按前期」，
    不把全部段同时算给每套造型。⑤缺图判定走 resolve_segment_refs
    同一判定，后期图缺失只影响真正引用后期的段。
    """
    groups: dict[tuple, list[dict]] = {}
    for a in assets:
        if a.get("kind") == "character" and a.get("look_tag"):
            char, _ = normalize_character_name(
                a.get("character") or a.get("name") or "",
                a.get("file") or "")
            # 已拆造型序号不同（01_前期/02_后期）也按同一人物分组，
            # 不再以 base_file 区分成两组各标全部段
            groups.setdefault((char, ""), []).append(a)
    for (name, base), group in groups.items():
        if len(group) <= 1:
            continue
        group.sort(key=lambda x: x.get("look_index") or 0)
        looks = character_looks((characters or {}).get(name))
        files = {a["file"] for a in group} | {
            a.get("base_file") or "" for a in group}
        for a in group:
            a["segments"] = []
            a["segments_unmarked"] = []
            a["segments_note"] = ""
        for seg in segments or []:
            if not any(normalize_character_name(
                    u.get("character") or u.get("name") or "",
                    u.get("file") or "")[0] == name
                    or u.get("file") in files
                    for u in seg.get("uploads") or []):
                continue
            idx, explicit = detect_segment_look(seg, name, looks)
            target = group[min(idx, len(group) - 1)]
            if seg["index"] not in target["segments"]:
                target["segments"].append(seg["index"])
            if not explicit:
                target["segments_unmarked"].append(seg["index"])
        for a in group:
            a["segments"].sort()
            if a["segments_unmarked"]:
                a["segments_note"] = (
                    f"含{len(a['segments_unmarked'])}段未标注造型·"
                    f"暂按{a.get('look_tag') or '第一套'}")


def resolve_segment_refs(seg: dict, *, home: Path, project_root: Path,
                         characters: dict | None, asset_kind_fn,
                         max_refs: int, extra_homes=()) -> dict:
    """段上传清单 → 实际传入参考图：人物换成对应造型一张人物图。

    返回 refs（按原清单位置排序、带新图号）、missing、dropped
    （超上限按人物>场景>产品>道具舍弃）、warnings（造型未标注等）。
    """
    refs: list[dict] = []
    warnings: list[str] = []
    for u in seg.get("uploads") or []:
        kind = asset_kind_fn(u.get("source") or u["file"],
                             u.get("name") or "")
        parsed = parse_look_asset_file(u["file"]) if kind == "character" else None
        char, name_tag = normalize_character_name(
            u.get("character") or u.get("name") or "", u["file"])
        utag = u.get("look_tag") or name_tag
        # 已按造型拆图（01_张佳琳_前期、C01/C02）：清单文件本身就是
        # 该造型图，原样挂载，不按人物表再换造型文件名
        if kind == "character" and utag:
            refs.append({"file": u["file"],
                         "name": f"{char}{utag}" if char else u.get("name") or "",
                         "kind": "character", "asset_role": "sheet",
                         "role_label": ROLE_LABEL["sheet"],
                         "look_tag": utag, "src_n": u.get("n")})
        elif kind == "character" and not parsed:
            info = (characters or {}).get(char)
            looks = character_looks(info)
            idx, explicit = detect_segment_look(seg, char, looks)
            if len(looks) > 1 and not explicit:
                warnings.append(
                    f"{char}有多套造型、本段未标注当前造型，"
                    f"暂按{look_tag(looks[idx].get('label') or '') or '第一套'}"
                    "挂载，请在③标注造型或核对")
            tag = (look_tag(looks[idx].get("label") or "")
                   or f"造型{idx + 1}") if len(looks) > 1 else ""
            refs.append({"file": look_asset_file(u["file"], tag),
                         "name": char or u.get("name") or "",
                         "kind": "character",
                         "asset_role": "sheet",
                         "role_label": ROLE_LABEL["sheet"],
                         "look_tag": tag, "src_n": u.get("n")})
        else:
            role = parsed["role"] if parsed else kind
            refs.append({"file": u["file"], "name": u.get("name") or "",
                         "kind": kind, "asset_role": role,
                         "role_label": ROLE_LABEL.get(role, ""),
                         "look_tag": parsed["tag"] if parsed else "",
                         "src_n": u.get("n")})
    seen, uniq = set(), []
    for r in refs:
        if r["file"] not in seen:
            seen.add(r["file"])
            uniq.append(r)
    refs = uniq
    dropped: list[dict] = []
    if max_refs and len(refs) > max_refs:
        ranked = sorted(range(len(refs)),
                        key=lambda i: (_REF_PRIORITY.get(refs[i]["asset_role"], 9), i))
        keep = set(ranked[:max_refs])
        dropped = [refs[i] for i in range(len(refs)) if i not in keep]
        refs = [refs[i] for i in range(len(refs)) if i in keep]
        warnings.append(
            f"参考图超通道上限 {max_refs} 张，已按人物>场景>产品>道具"
            "优先级舍弃：" + "、".join(d["file"] for d in dropped))
    missing = []
    for i, r in enumerate(refs):
        # 同名不同扩展名算同一张（上传任意名按资产名落盘、
        # 扩展名按实际图片），与④ assets_status 同口径
        f = home / Path(str(r["file"])).name
        if not f.is_file() and home.is_dir():
            for ext in (".png", ".jpg", ".jpeg", ".webp"):
                cand = home / (f.stem + ext)
                if cand.is_file():
                    f = cand
                    break
        if not f.is_file():
            # 广告单元产品原图等额外挂载目录（scope extra_homes）：
            # 同名同口径解析，商品/正剧默认空零变化
            for eh in extra_homes or ():
                eh = Path(eh)
                cand = eh / Path(str(r["file"])).name
                if not cand.is_file() and eh.is_dir():
                    for ext in (".png", ".jpg", ".jpeg", ".webp"):
                        c2 = eh / (cand.stem + ext)
                        if c2.is_file():
                            cand = c2
                            break
                if cand.is_file():
                    f = cand
                    break
        if f.is_file():
            r["file"] = f.name
        r["n"] = i + 1
        r["exists"] = f.is_file()
        r["path"] = (f.relative_to(project_root).as_posix()
                     if f.is_file() else "")
        if not f.is_file():
            missing.append(r["file"])
    return {"refs": refs, "missing": missing, "dropped": dropped,
            "warnings": warnings}


def rewrite_ref_numbers(prompt: str, refs: list[dict], word: str = "图") -> str:
    """段提示词图号按实际传入顺序重写（超限舍弃后顺移）。

    人物图号标注「三视图+人脸锁脸锁服装」，让模型知道一张图同时
    锚定脸与服装。用占位符两段替换避免连锁误改。
    """
    by_src: dict[int, list[dict]] = {}
    for r in refs:
        if r.get("src_n"):
            by_src.setdefault(int(r["src_n"]), []).append(r)
    if not by_src:
        return prompt

    def repl(m: re.Match) -> str:
        targets = by_src.get(int(m.group(2)))
        if not targets:
            return m.group(0)
        parts = []
        for r in targets:
            label = r.get("name") or ""
            if r.get("asset_role") == "sheet":
                label += "三视图+人脸锁脸锁服装"
            parts.append(f"\x00{r['n']}\x00（{label}）" if label
                         else f"\x00{r['n']}\x00")
        return m.group(1) + "、".join(parts)

    out = re.sub(r"((?:参考|形象参考|场景参考)?\s*(?:图|图片))\s*(\d+)"
                 r"(?:\s*[（(][^）)]*[）)])?", repl, prompt or "")
    return re.sub(r"\x00(\d+)\x00", lambda m: f"{word}{m.group(1)}", out)

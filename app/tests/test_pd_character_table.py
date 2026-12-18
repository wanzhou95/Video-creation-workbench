"""人物表缺失影响④人物图回归（2026-12-16 用户核查）。

根因：①规则只写文件头含人物表、无造型列要求，实测人物表只有
年龄/身份/性格；②植入规则没要求保留人物表；21212 只有③段提示词
无①②。④人物图只能从段提示词捡线索。修复：①②规则五列+造型可
生图、④优先读人物表、多造型默认第一套、缺表标注+补生成入口。
tmp 项目 mock，不计费，不碰真实数据。
"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import engine, media, product_drama, styles
from app.config import settings
from app.project import Project

PROMPTS = (
    "## 段 1｜场 1｜工厂 · 开场\n\n"
    "**上传素材**：图 1 = `s1_工厂.jpg`（场景首帧）、"
    "图 2 = `01_张佳琳.jpg`（张佳琳）、图 3 = `02_万鑫.jpg`（万鑫）\n\n"
    "```text\n"
    "写实电影感短剧，工厂车间，清晨。11.8 秒，六个分镜。\n"
    "人物形象参考图 2（张佳琳）、图 3（万鑫），场景参考图 1。\n"
    "分镜1（0-2s）：中景，张佳琳站在流水线旁，张佳琳说：\"开始吧。\"\n"
    "风格：35mm 胶片，冷灰色调。\n"
    "```\n")

TABLE = (
    "# 《测试剧》\n\n## 人物表\n\n"
    "| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n"
    "|---|---|---|---|---|\n"
    "| 张佳琳 | 30 | 董事长继承人 | 前期（工厂/家里）：素色针织衫+深色工装外套"
    "+直筒长裤+平底鞋，低马尾、几乎素颜；后期（公司）：深灰西装套装+白衬衫，"
    "头发盘起，唇色转正红 | 委屈痛苦、话少刀快 |\n"
    "| 万鑫 | 33 | 张佳琳丈夫 | 起球深色卫衣+松垮运动裤，胡子拉碴、头发油腻 | 爱赌博 |\n\n"
    "## 场景表\n\n- 工厂车间\n")


def _proj(tmp_path, monkeypatch, script=None, suite="api"):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    preset = styles._PRESET_BY_ID["photoreal_drama"]
    cfg = {"title": "demo", "generation_suite": suite,
           "creator_authority": {"production_profile": {"choices": {"form": "商品短剧"}}},
           "product_drama": {"flow": "drama10", "target_model": "seedance-2.5",
                             "product": {"name": "湿巾"}},
           "style_id": "photoreal_drama", "style_name": preset["name"],
           "style_prompt": preset["prompt"], "style_negative": preset["negative"]}
    (root / "short-drama.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(settings, "volcengine_image_configured", True)
    (root / "剧集" / "EP001" / "视频提示词.md").write_text(PROMPTS, encoding="utf-8")
    if script is not None:
        (root / "剧集" / "EP001" / "剧本.md").write_text(script, encoding="utf-8")
    return Project(root)


def test_parse_table_formats():
    t = product_drama.parse_character_table(TABLE)
    assert t["张佳琳"]["age"] == "30"
    assert len(t["张佳琳"]["looks"]) == 2
    assert "低马尾" in t["张佳琳"]["looks"][0]["desc"]
    assert "西装" in t["张佳琳"]["looks"][1]["desc"]
    lst = product_drama.parse_character_table(
        "## 人物表\n- 周小禾：28 岁，女主。\n## 场景表\n")
    assert lst["周小禾"]["age"] == "28岁"
    plain = product_drama.parse_character_table(
        "## 人物表\n苏晚\t26\t女主\t米白羊毛大衣，长发低盘\t温柔坚定\n")
    assert "羊毛大衣" in plain["苏晚"]["look"]


def test_character_prompt_from_table_multi_look_not_mixed(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, script=TABLE)
    d = product_drama.assets_status(p, "EP001")
    assert d["character_table"]["missing_characters"] == []
    a = {x["file"]: x for x in d["assets"]}["01_张佳琳_前期.jpg"]
    raw = a["prompt_raw"]
    for token in ("30岁", "素色针织衫", "低马尾", "几乎素颜", "利落干练的气质"):
        assert token in raw, (token, raw)
    # 后期造型不混进默认图，只在提醒里说明可改
    assert "深灰西装" not in raw and "唇色转正红" not in raw
    assert "多套造型" in a["prompt_note"] and "后期" in a["prompt_note"]
    assert a["has_character_table"] is True


def test_missing_table_marked(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)  # 只有③，无①②（21212 同款）
    d = product_drama.assets_status(p, "EP001")
    assert set(d["character_table"]["missing_characters"]) == {"张佳琳", "万鑫"}
    a = {x["file"]: x for x in d["assets"]}["01_张佳琳.jpg"]
    assert "缺人物表" in a["prompt_note"]
    assert "补生成人物表" in a["prompt_note"]
    assert a["has_character_table"] is False


def test_table_without_look_column_marked(tmp_path, monkeypatch):
    script = ("# 剧\n\n## 人物表\n\n- 张佳琳：30 岁，女主，话少刀快。\n"
              "- 万鑫：33 岁，丈夫。\n\n## 场景表\n")
    p = _proj(tmp_path, monkeypatch, script=script)
    a = {x["file"]: x for x in
         product_drama.assets_status(p, "EP001")["assets"]}["01_张佳琳.jpg"]
    assert "30岁" in a["prompt_raw"]
    assert "缺造型列" in a["prompt_note"]


def test_stage_rules_require_character_table():
    for stage in ("script-source", "product-implant"):
        task = engine._STAGE_TASKS[stage]
        assert "人物表" in task and "造型" in task and "发型" in task
        # 样例质量标准：生活质感细节 + 禁止空话
        assert "生活质感" in task and "普通服装" in task
    assert "起球" in engine._STAGE_TASKS["script-source"]
    assert "洗得发白" in engine._STAGE_TASKS["script-source"]
    assert "不得删除" in engine._STAGE_TASKS["product-implant"]
    brief = product_drama.product_brief(
        {"target_seconds": 600, "target_model": "wan3"}, "product-implant")
    assert "人物表" in brief and "造型" in brief
    rule = product_drama.CHARACTER_TABLE_RULE
    for token in ("隐藏信息", "服装档次", "起球的深色卫衣", "洗得发白的校服",
                  "脏球鞋", "袖口常卷起", "粗金链", "手机壳发黄", "挂工牌",
                  "脸蛋冻得通红", "几乎素颜", "唇色转正红", "前期（工厂/家里）",
                  "后期（公司）", "禁止", "普通服装/日常打扮/穿着得体",
                  "性格决定表情", "功能关联产品植入"):
        assert token in rule, token
    # 样例人物不进应用规则（匿名化示例）
    for name in ("张佳琳", "万鑫", "周城", "连景琳"):
        assert name not in rule


# 样例式人物表（虚构人物）：身份含隐藏信息、造型带状态词与标志物、
# 多造型分阶段、性格与剧情功能用「；」分开
SAMPLE_TABLE = (
    "## 人物表\n\n"
    "| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n"
    "|---|---|---|---|---|\n"
    "| 沈小禾 | 30 | 沈氏集团董事长继承人，隐瞒身份在自家工厂做普工"
    "（她自己也不知道） | 前期（工厂/家里）：素色针织衫+深色工装外套"
    "+直筒长裤+平底鞋，低马尾、几乎素颜，袖口常卷起；后期（公司）："
    "深灰西装套装+白衬衫，头发盘起，极简耳钉，唇色转正红 | "
    "委屈痛苦、话少刀快；布置好最坏的结果 |\n"
    "| 高大勇 | 33 | 沈小禾丈夫，爱赌博游手好闲 | 起球深色卫衣或旧夹克"
    "+松垮运动裤+脏球鞋，胡子拉碴、头发油腻，粗金链（假金），手机壳发黄 | "
    "爱赌博、邋里邋遢；色厉内荏，爱给人洗脑 |\n"
    "| 小石头 | 10 | 沈小禾之子，农村小学生 | 洗得发白的校服或旧棉袄"
    "+深色裤子+运动鞋，旧书包，脸蛋冻得通红 | 懂事天真；护母，"
    "也是第一个用上产品的人 |\n"
    "| 阿芬 | 22 | 工厂职工，沈小禾好友，湿巾配方的改良者 | "
    "工厂蓝色工装+围裙+袖套，马尾、素颜、挂工牌 | 唯唯诺诺、老实本分；"
    "产品的制作人 |\n")


def test_sample_table_prompt_assembly():
    t = product_drama.parse_character_table(SAMPLE_TABLE)
    part, note = product_drama.character_table_prompt_part(t["沈小禾"])
    # 默认第一套造型完整进提示词（服装/发型/妆容/状态细节）
    for token in ("30岁", "素色针织衫", "深色工装外套", "低马尾",
                  "几乎素颜", "袖口常卷起", "沉静克制的气质",
                  "利落干练的气质"):
        assert token in part, (token, part)
    # 后期造型不混图、隐藏身份与剧情功能不进画面
    for token in ("深灰西装", "唇色转正红", "继承人", "隐瞒",
                  "她自己也不知道", "布置好最坏的结果"):
        assert token not in part, (token, part)
    # 提醒列出其他造型全文，确认框可切换
    assert "其他造型可切换" in note
    assert "后期（公司）" in note and "深灰西装套装" in note

    part, _ = product_drama.character_table_prompt_part(t["高大勇"])
    for token in ("起球深色卫衣", "脏球鞋", "粗金链（假金）",
                  "手机壳发黄", "胡子拉碴", "散漫随意的气质"):
        assert token in part, (token, part)
    assert "洗脑" not in part

    part, _ = product_drama.character_table_prompt_part(t["小石头"])
    for token in ("洗得发白的校服", "旧书包", "脸蛋冻得通红",
                  "身份气质：农村小学生", "清澈懂事的气质"):
        assert token in part, (token, part)
    assert "第一个用上产品" not in part and "护母" not in part

    part, _ = product_drama.character_table_prompt_part(t["阿芬"])
    for token in ("工厂蓝色工装", "围裙", "袖套", "挂工牌", "马尾",
                  "素颜", "身份气质：工厂职工", "拘谨内敛的气质",
                  "憨厚拘谨的气质"):
        assert token in part, (token, part)
    assert "产品的制作人" not in part and "配方" not in part


def test_generate_character_table_paid_mock(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    pv = product_drama.generate_character_table(p, "EP001", preview=True)
    assert pv["suite"] == "api" and "DeepSeek" in pv["model"]
    assert "按 token 计费" in pv["cost_note"]
    try:
        product_drama.generate_character_table(p, "EP001")  # 无 confirm 不调用
        raise AssertionError("should require confirm")
    except ValueError as e:
        assert "confirm" in str(e)

    class FakeReply:
        text = TABLE.split("## 人物表", 1)[1].join(["## 人物表", ""])
        usage = {"prompt": 10, "completion": 10}

    class FakeClient:
        used_label = "DeepSeek-V4.1-Flash（火山方舟）"
        def chat(self, messages, tools):
            assert "张佳琳" in messages[1]["content"]
            return FakeReply()

    out = product_drama.generate_character_table(
        p, "EP001", confirm=True, client=FakeClient())
    assert out["status"] == "generated"
    assert (p.root / "剧集" / "EP001" / "人物表.md").is_file()
    d = product_drama.assets_status(p, "EP001")
    assert d["character_table"]["missing_characters"] == []


def test_generate_character_table_muse_task(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, suite="muse")
    pv = product_drama.generate_character_table(p, "EP001", preview=True)
    assert pv["estimated_cost"] == 0
    out = product_drama.generate_character_table(p, "EP001")
    assert out["status"] == "muse_task"
    task_file = (p.root / "剧集" / "EP001" / ".muse-tasks"
                 / f"{out['task_id']}.json")
    manifest = json.loads(task_file.read_text(encoding="utf-8"))
    assert manifest["target"]["path"].endswith("人物表.md")
    assert "造型" in manifest["prompt"]
    # 补生成按新标准：推断标注 + 不编造矛盾设定 + 禁空话
    assert "推断说明" in manifest["prompt"]
    assert "不编造与剧本矛盾" in manifest["prompt"]
    assert "普通服装" in manifest["prompt"]


def test_frontend_character_table_wiring():
    adapter = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(
        encoding="utf-8")
    assert "补生成人物表" in adapter
    assert "character-table/generate" in adapter
    assert "缺人物表" in adapter


def test_character_table_view_and_save_embedded(tmp_path, monkeypatch):
    script = TABLE + "\n## 场次正文\n\n张佳琳走进工厂。\n"
    p = _proj(tmp_path, monkeypatch, script=script)
    v = product_drama.character_table_view(p, "EP001")
    assert v["found"] and v["parse_ok"] and v["count"] == 2
    assert v["source"] == "剧本.md" and "②" in v["source_label"]
    assert "张佳琳" in v["raw"]
    rows = v["characters"]
    rows[0]["look"] = "前期（工厂）：藏青工装+黑框眼镜，短发利落"
    rows = rows[:1]  # 删万鑫
    rows.append({"name": "连景琳", "age": "22", "identity": "工厂职工",
                 "look": "蓝色工装+围裙袖套，马尾、素颜、挂工牌",
                 "personality": "唯唯诺诺、老实本分；产品的制作人"})
    out = product_drama.save_character_table(
        p, "EP001", rows=rows, expected_mtime=v["mtime"])
    assert out["count"] == 2 and out["backup"]
    text = (p.root / "剧集" / "EP001" / "剧本.md").read_text(encoding="utf-8")
    assert "藏青工装" in text and "连景琳" in text and "万鑫" not in text
    # 只换人物表区块：场景表与正文原样保留
    assert "## 场景表" in text and "工厂车间" in text
    assert "张佳琳走进工厂" in text
    assert (p.root / out["backup"]).is_file()
    # 保存后④提示词按新表组装
    d = product_drama.assets_status(p, "EP001")
    a = {x["file"]: x for x in d["assets"]}["01_张佳琳.jpg"]
    assert "藏青工装" in a["prompt_raw"]
    assert d["character_table"]["count"] == 2
    assert d["character_table"]["source_label"]


def test_character_table_save_conflict_and_raw(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, script=TABLE)
    v = product_drama.character_table_view(p, "EP001")
    import pytest as _pytest
    with _pytest.raises(ValueError, match="保存冲突"):
        product_drama.save_character_table(
            p, "EP001", rows=v["characters"],
            expected_mtime=v["mtime"] - 100)
    with _pytest.raises(ValueError, match="解析不出"):
        product_drama.save_character_table(
            p, "EP001", raw_markdown="随便写写没有表格")
    out = product_drama.save_character_table(
        p, "EP001", raw_markdown=(
            "## 人物表\n\n| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n"
            "|---|---|---|---|---|\n"
            "| 张佳琳 | 31 | 继承人 | 米色风衣，长发低盘 | 温柔坚定 |\n"),
        expected_mtime=v["mtime"])
    assert out["characters"][0]["age"] == "31"


def test_character_table_missing_create_and_stale(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)  # 无①②，只有③
    v = product_drama.character_table_view(p, "EP001")
    assert v["found"] is False and v["count"] == 0
    out = product_drama.save_character_table(p, "EP001", rows=[
        {"name": "张佳琳", "age": "30", "identity": "女主",
         "look": "素色针织衫，低马尾", "personality": "话少刀快"},
        {"name": "万鑫", "age": "33", "identity": "丈夫", "look": "",
         "personality": "爱赌博"}])
    assert out["source"] == "人物表.md"
    assert any("万鑫" in w for w in out["warnings"])
    assert (p.root / "剧集" / "EP001" / "人物表.md").is_file()
    # 已有人物图 + 改表 → 过期标记
    home = product_drama.asset_home(p.root, "EP001")
    home.mkdir(parents=True, exist_ok=True)
    (home / "01_张佳琳.jpg").write_bytes(b"x")
    import os, time as _time
    old = _time.time() - 100
    os.utime(home / "01_张佳琳.jpg", (old, old))
    v2 = product_drama.character_table_view(p, "EP001")
    rows = v2["characters"]
    rows[0]["look"] = "深灰西装套装，头发盘起"
    out2 = product_drama.save_character_table(
        p, "EP001", rows=rows, expected_mtime=v2["mtime"])
    assert out2["stale_characters"] == ["张佳琳"]
    d = product_drama.assets_status(p, "EP001")
    a = {x["file"]: x for x in d["assets"]}["01_张佳琳.jpg"]
    assert a["character_table_stale"] is True
    assert "深灰西装" in a["prompt_raw"]


def test_character_table_unparseable_raw_visible(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch,
              script="# 剧\n\n## 人物表\n\n这里写了一段散文没有表格。\n\n## 正文\n\n开场。\n")
    v = product_drama.character_table_view(p, "EP001")
    assert v["found"] and v["parse_ok"] is False
    assert "散文" in v["raw"]


def test_frontend_character_table_view_edit_wiring():
    adapter = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(
        encoding="utf-8")
    for token in ("👥 人物表", "查看 / 编辑人物表", "openCharacterTable",
                  "data-char-table-open", "＋ 增加人物", "原文编辑",
                  "保存冲突", "人物表已更新·人物图过期",
                  "/product-drama/character-table?ep="):
        assert token in adapter, token
    main = (Path(__file__).resolve().parent.parent / "app" / "main.py").read_text(
        encoding="utf-8")
    assert '"/api/projects/{pid}/product-drama/character-table"' in main


# 补生成把雨中临时状态写进基础造型回归（2026-12-16 用户核查）：
# 无剧本只有③时，推断把段1雨中状态（打湿/雨渍/散乱/苍白）拼进
# 造型列，人物图会生成湿漉漉的样子。规则只写常态、补生成多段
# 交叉验证+存疑标注、④组装再过滤一层。
def test_transient_state_not_in_base_look(tmp_path, monkeypatch):
    rule = product_drama.CHARACTER_TABLE_RULE
    for token in ("基础造型常态", "场景临时状态不进造型列", "淋雨打湿",
                  "沾雨渍", "头发散乱", "唇色/脸色苍白", "临时披的外套",
                  "长期生活质感是常态"):
        assert token in rule, token
    for stage in ("script-source", "product-implant"):
        assert "场景临时状态不进造型列" in engine._STAGE_TASKS[stage]
    # 补生成指令：多段交叉验证 + 具体存疑点 + 无剧本提醒
    p = _proj(tmp_path, monkeypatch, suite="muse")
    out = product_drama.generate_character_table(p, "EP001")
    manifest = json.loads(
        (p.root / "剧集" / "EP001" / ".muse-tasks"
         / f"{out['task_id']}.json").read_text(encoding="utf-8"))
    for token in ("多段交叉验证", "出现频次", "不把单段场景细节",
                  "只有段提示词、没有剧本", "具体存疑点", "存疑"):
        assert token in manifest["prompt"], token


def test_prompt_part_strips_transient_state():
    table = (
        "## 人物表\n\n"
        "| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n"
        "|---|---|---|---|---|\n"
        "| 林小雨 | 26 | 工厂厂长 | 前期（路口/医院）：香槟色礼服裙"
        "（雨水打湿裙摆发梢）+蓝色工装外套（衣角沾雨渍），低马尾散乱，"
        "几乎素颜，唇色苍白，平底浅口鞋，手指戴订婚戒指；后期（车间）："
        "蓝色工装外套+素色针织衫+直筒长裤，低马尾，挂工牌，袖口常卷起 "
        "| 善良果决；产品实测第一人 |\n"
        "| 老周 | 68 | 节俭老人 | 洗得发白的旧棉袄，旧黑布鞋沾泥 "
        "| 节俭执拗 |\n")
    t = product_drama.parse_character_table(table)
    part, note = product_drama.character_table_prompt_part(t["林小雨"])
    # 真实搭配与常态保留，临时状态剔除
    for token in ("香槟色礼服裙", "蓝色工装外套", "低马尾", "几乎素颜",
                  "平底浅口鞋", "订婚戒指"):
        assert token in part, (token, part)
    for token in ("打湿", "雨渍", "散乱", "苍白"):
        assert token not in part, (token, part)
    assert "已剔除场景临时状态" in note and "按常态造型生成" in note
    # 其他造型提醒同样过滤、后期常态完整
    assert "袖口常卷起" in note and "打湿" not in note.split("其他造型")[1]
    # 长期生活质感保留，沾泥剔除
    part, _ = product_drama.character_table_prompt_part(t["老周"])
    assert "洗得发白的旧棉袄" in part and "旧黑布鞋" in part
    assert "沾泥" not in part



def test_character_clues_skip_transient_state():
    # 段线索叠加不能把雨中临时状态带回人物图提示词
    parsed = {"segments": [{
        "index": 1, "scene": "城市路口", "title": "城市路口 · 路口救人",
        "uploads": [{"n": 1, "file": "01_林小雨.jpg", "name": "林小雨"}],
        "prompt": "", "duration": 11.8,
        "shots": [{"n": 1, "start": 0, "end": 2,
                   "text": "林小雨穿香槟色礼服裙，雨水瞬间打湿了她的裙摆，"
                           "裙摆还在往下滴水，低马尾散乱"}]}]}
    raw, _ = product_drama.summarize_asset_prompt(
        {"file": "01_林小雨.jpg", "name": "林小雨", "kind": "character"},
        parsed, {}, None, characters={})
    assert "礼服裙" in raw
    for token in ("打湿", "滴水", "雨水", "散乱"):
        assert token not in raw, (token, raw)


def test_alias_and_change_look_recognition(tmp_path, monkeypatch):
    # 真实命名回归（2026-12-18 羊年垃圾袋）：资产 苏总前期造型/
    # 01_苏总_换装后.jpg，人物表 苏总（苏父）一行同格前期+换装后，
    # 旧解析三处对不上仍报缺造型。
    from app import pd_looks
    assert pd_looks.normalize_character_name("苏总前期造型") == ("苏总", "前期")
    assert pd_looks.normalize_character_name(
        "苏总换装后造型", "01_苏总_换装后.jpg") == ("苏总", "换装后")
    assert pd_looks.parse_look_asset_file("01_苏总_换装后.jpg")["tag"] == "换装后"
    table = (
        "## 人物表\n\n"
        "| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n"
        "|---|---|---|---|---|\n"
        "| 苏总（苏父） | 约60岁 | 企业家，寻子30年 | "
        "前期（雪街/店内）：黑色羊绒长大衣、黑色高领毛衣、深灰西裤、黑色皮鞋，"
        "花白短发向后梳齐、两鬓霜白；换装后（第8场入店起）：藏青色旧蓝布工装外套"
        "（洗得发白、肘部磨亮）、深灰补丁工装裤、黑布棉鞋，同一块旧钢表带不摘 "
        "| 有魄力、讲体面；亲手试袋 |\n"
        "| 苏婉晴 | 28 | 女主 | 前期：米白大衣；换装后：蓝色工装 | 坚定 |\n")
    t = product_drama.parse_character_table(table)
    assert t["苏总"] is t["苏父"]  # 括号别名双键
    looks = t["苏总"]["looks"]
    assert [pd_looks.look_tag(x["label"]) for x in looks] == ["前期", "换装后"]
    assert "羊绒长大衣" in looks[0]["desc"] and "工装外套" not in looks[0]["desc"]
    assert "工装外套" in looks[1]["desc"] and "羊绒" not in looks[1]["desc"]
    prompts = (
        "## 段 1｜场 1｜雪街 · 开场\n\n"
        "**上传素材**：图 1 = `01_苏总_前期.jpg`（苏总前期造型）、"
        "图 2 = `01_苏总_换装后.jpg`（苏总换装后造型）、"
        "图 3 = `02_苏婉晴_前期.jpg`（苏婉晴前期造型）、"
        "图 4 = `02_苏婉晴_换装后.jpg`（苏婉晴换装后造型）\n\n"
        "```text\n写实短剧，雪街。12 秒。苏总站在店门口。\n```\n")
    p = _proj(tmp_path, monkeypatch, script=table)
    (p.root / "剧集" / "EP001" / "视频提示词.md").write_text(
        prompts, encoding="utf-8")
    d = product_drama.assets_status(p, "EP001")
    assert d["character_table"]["missing_characters"] == []
    assert d["character_table"]["count"] == 2  # 别名不重复计人数
    by_file = {x["file"]: x for x in d["assets"]}
    assert "羊绒长大衣" in by_file["01_苏总_前期.jpg"]["prompt_raw"]
    assert "工装外套" in by_file["01_苏总_换装后.jpg"]["prompt_raw"]
    assert "羊绒" not in by_file["01_苏总_换装后.jpg"]["prompt_raw"]


def test_generate_character_table_coverage_warning(tmp_path, monkeypatch):
    # 补生成后覆盖校验：模型漏人物/漏造型明示，不静默落盘
    prompts = (
        "## 段 1｜场 1｜雪街\n\n"
        "**上传素材**：图 1 = `01_苏总_换装后.jpg`（苏总换装后造型）\n\n"
        "```text\n苏总进店。\n```\n")
    p = _proj(tmp_path, monkeypatch)
    (p.root / "剧集" / "EP001" / "视频提示词.md").write_text(
        prompts, encoding="utf-8")
    (p.root / "剧集" / "EP001" / "剧本.md").write_text(
        "# 剧\n苏总进店试袋。\n", encoding="utf-8")

    class _Reply:
        text = ("## 人物表\n\n| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n"
                "|---|---|---|---|---|\n"
                "| 苏总（苏父） | 约60岁 | 企业家 | 前期：黑色长大衣 | 有魄力 |\n")
        usage = {}

    class _Client:
        used_label = "mock"
        def chat(self, messages, tools=None):
            return _Reply()

    out = product_drama.generate_character_table(
        p, "EP001", confirm=True, client=_Client())
    assert out["missing_characters"] == []
    assert out["missing_looks"] == ["苏总换装后"]
    assert "覆盖不全" in out["warning"] and "苏总换装后" in out["warning"]


# 人物表在但年龄/造型列全空时补生成按钮不出现回归
# （2026-12-18 丝瓜抹布：12 人五列齐全、年龄造型全空，④资产
# 9 人都在表内，旧条件只看 missing_characters，横幅/弹窗均无
# 补生成入口，只有黄字警告）。缺口口径扩到缺年龄/造型/分时期
# 条目；补生成落盘后④优先读补充文件、弹窗显示补齐、已有图
# 标过期不自动重生。
EMPTY_LOOK_TABLE = (
    "# 《测试剧》\n\n## 人物表\n\n"
    "| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n"
    "|---|---|---|---|---|\n"
    "| 张佳琳 |  | 董事长继承人 |  | 委屈痛苦、话少刀快 |\n"
    "| 万鑫 |  | 张佳琳丈夫 |  | 爱赌博 |\n"
    "| 路人甲 |  | 未出场配角 |  | 被提到 |\n\n"
    "## 正文\n\n张佳琳走进工厂。\n")


def test_empty_age_look_columns_need_supplement(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, script=EMPTY_LOOK_TABLE)
    d = product_drama.assets_status(p, "EP001")
    ct = d["character_table"]
    assert ct["found"] and ct["missing_characters"] == []
    assert set(ct["missing_age_characters"]) == {"张佳琳", "万鑫"}
    assert set(ct["missing_look_characters"]) == {"张佳琳", "万鑫"}
    assert set(ct["incomplete_characters"]) == {"张佳琳", "万鑫"}
    assert ct["needs_supplement"] is True
    v = product_drama.character_table_view(p, "EP001")
    assert set(v["incomplete_characters"]) == {"张佳琳", "万鑫", "路人甲"}
    assert any("张佳琳 缺年龄/造型列" in w for w in v["warnings"])
    pv = product_drama.generate_character_table(p, "EP001", preview=True)
    assert set(pv["incomplete_characters"]) == {"张佳琳", "万鑫", "路人甲"}
    assert "路人甲" in pv["characters"]  # 非资产人物一并覆盖不丢行
    assert pv["needs_supplement"] is True and "标过期" in pv["stale_note"]


def test_complete_table_no_supplement_prompt(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, script=TABLE)
    ct = product_drama.assets_status(p, "EP001")["character_table"]
    assert ct["needs_supplement"] is False
    assert ct["incomplete_characters"] == []
    assert ct["missing_look_entries"] == []
    v = product_drama.character_table_view(p, "EP001")
    assert v["needs_supplement"] is False and v["warnings"] == []


def test_missing_look_entry_needs_supplement(tmp_path, monkeypatch):
    # 旧情形不回归：资产已拆换装后、表里只有前期造型条目
    prompts = (
        "## 段 1｜场 1｜雪街\n\n"
        "**上传素材**：图 1 = `01_张佳琳_换装后.jpg`（张佳琳换装后造型）\n\n"
        "```text\n张佳琳进店。\n```\n")
    p = _proj(tmp_path, monkeypatch, script=TABLE)
    (p.root / "剧集" / "EP001" / "视频提示词.md").write_text(
        prompts, encoding="utf-8")
    ct = product_drama.assets_status(p, "EP001")["character_table"]
    assert ct["missing_characters"] == []
    assert ct["missing_look_entries"] == ["张佳琳换装后"]
    assert ct["needs_supplement"] is True


def test_supplement_lands_and_assets_read_it(tmp_path, monkeypatch):
    # 补生成落盘链路：独立人物表.md 最高优先级，④提示词读到新
    # 造型、缺口清零、弹窗显示补齐、已有图过期、②正文不动
    p = _proj(tmp_path, monkeypatch, script=EMPTY_LOOK_TABLE)
    home = product_drama.asset_home(p.root, "EP001")
    home.mkdir(parents=True, exist_ok=True)
    (home / "01_张佳琳.jpg").write_bytes(b"x")
    filled = (
        "## 人物表\n\n"
        "| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n"
        "|---|---|---|---|---|\n"
        "| 张佳琳 | 30 | 董事长继承人 | 素色针织衫+深色工装外套，"
        "低马尾、几乎素颜 | 委屈痛苦、话少刀快 |\n"
        "| 万鑫 | 33 | 张佳琳丈夫 | 起球深色卫衣，胡子拉碴 | 爱赌博 |\n"
        "| 路人甲 | 45 | 未出场配角 | 灰色夹克，短发 | 被提到 |\n")

    class _Reply:
        text = filled
        usage = {}

    class _Client:
        used_label = "mock"
        def chat(self, messages, tools=None):
            body = messages[1]["content"]
            assert "重点补齐" in body and "张佳琳" in body
            assert "只补缺失的年龄与造型" in body
            return _Reply()

    out = product_drama.generate_character_table(
        p, "EP001", confirm=True, client=_Client())
    assert out["status"] == "generated" and out["warning"] == ""
    assert out["missing_fields"] == []
    assert (p.root / "剧集" / "EP001" / "人物表.md").is_file()
    script = (p.root / "剧集" / "EP001" / "剧本.md").read_text(
        encoding="utf-8")
    assert "素色针织衫" not in script  # 不覆盖②
    d = product_drama.assets_status(p, "EP001")
    assert d["character_table"]["needs_supplement"] is False
    assert d["character_table"]["source"] == "人物表.md"
    a = {x["file"]: x for x in d["assets"]}["01_张佳琳.jpg"]
    assert "素色针织衫" in a["prompt_raw"] and "30岁" in a["prompt_raw"]
    assert a["character_table_stale"] is True  # 已有图标过期不自动重生
    v = product_drama.character_table_view(p, "EP001")
    assert v["source"] == "人物表.md" and v["warnings"] == []
    assert {r["name"]: r["look"] for r in v["characters"]}["张佳琳"]


def test_supplement_still_incomplete_warns_and_muse_dedupes(
        tmp_path, monkeypatch):
    # 模型仍漏造型：明示 missing_fields，不静默当补齐
    p = _proj(tmp_path, monkeypatch, script=EMPTY_LOOK_TABLE)

    class _Reply:
        text = EMPTY_LOOK_TABLE.split("## 人物表", 1)[1].join(
            ["## 人物表", ""])
        usage = {}

    class _Client:
        used_label = "mock"
        def chat(self, messages, tools=None):
            return _Reply()

    out = product_drama.generate_character_table(
        p, "EP001", confirm=True, client=_Client())
    assert "张佳琳缺年龄/造型" in out["missing_fields"]
    assert "覆盖不全" in out["warning"]
    # Muse 套连点不重复建任务（生成中状态可见）
    p2 = _proj(tmp_path / "m", monkeypatch, script=EMPTY_LOOK_TABLE,
               suite="muse")
    first = product_drama.generate_character_table(p2, "EP001")
    second = product_drama.generate_character_table(p2, "EP001")
    assert first["status"] == second["status"] == "muse_task"
    assert second["task_id"] == first["task_id"]
    assert second.get("deduped") is True
    manifest = json.loads(
        (p2.root / "剧集" / "EP001" / ".muse-tasks"
         / f"{first['task_id']}.json").read_text(encoding="utf-8"))
    assert "张佳琳" in manifest["params"]["incomplete_characters"]
    assert "重点补齐" in manifest["prompt"]


def test_frontend_supplement_button_wiring():
    adapter = (Path(__file__).resolve().parent.parent / "web"
               / "adapter.js").read_text(encoding="utf-8")
    # ④横幅与人物表弹窗都按缺年龄/造型显示补生成按钮
    assert "incomplete_characters" in adapter
    assert "missing_look_entries" in adapter
    assert "人物表缺年龄/造型" in adapter
    assert adapter.count('data-char-table-gen="1"') >= 2
    assert "重点补齐" in adapter and "标过期" in adapter

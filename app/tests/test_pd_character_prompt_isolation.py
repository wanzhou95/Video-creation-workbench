"""④人物图提示词隔离回归（2026-12-16 张佳琳后期围裙串入）。

根因：段线索提取只要求分镜含本人名+子句含外貌词，
「张佳琳伸手把她的围裙带子扶正」这类动作句把连景琳的围裙
捡进张佳琳后期提示词；性格「委屈痛苦」转强表情生成皱眉图。
修复：线索服装词须与本套造型一致、其他人物标志物负向排除、
性格只转轻微气质且表情中性。tmp mock，不计费。
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import product_drama

TABLE = (
    "## 人物表\n\n"
    "| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n"
    "|---|---|---|---|---|\n"
    "| 张佳琳 | 30 | 董事长继承人 | 前期（工厂/家里）：素色针织衫+深色工装外套"
    "+直筒长裤+平底鞋，低马尾、几乎素颜；后期（公司）：深灰西装套装＋白衬衫，"
    "头发盘起，极简耳钉，唇色转正红 | 委屈痛苦、话少刀快；布置好最坏的结果 |\n"
    "| 连景琳 | 22 | 工厂职工 | 工厂蓝色工装+围裙+袖套，马尾、素颜、挂工牌 "
    "| 唯唯诺诺、老实本分；产品的制作人 |\n")

PARSED = {"segments": [{
    "index": 28, "scene": "公司", "title": "公司 · 后期",
    "uploads": [{"n": 1, "file": "02_张佳琳_后期.jpg", "name": "张佳琳后期人物图"},
                {"n": 2, "file": "06_连景琳.jpg", "name": "连景琳人物图"}],
    "prompt": "", "duration": 11.8,
    "shots": [{"n": 1, "start": 0, "end": 2,
               "text": "张佳琳伸手把她的围裙带子扶正，张佳琳的指尖还搭在"
                       "围裙带子上，手心在裤缝上擦了一下，看向几个穿工装的"
                       "员工，笔帽扣稳；连景琳系着围裙站在旁边"}]}]}


def _prompt(file, name, look_index=0):
    chars = product_drama.parse_character_table(TABLE)
    raw, _ = product_drama.summarize_asset_prompt(
        {"file": file, "name": name, "kind": "character",
         "look_index": look_index},
        PARSED, {}, None, characters=chars)
    return raw


def test_late_look_no_apron_clue_neutral_expression():
    raw = _prompt("02_张佳琳_后期.jpg", "张佳琳后期人物图", look_index=1)
    for token in ("深灰西装套装", "白衬衫", "头发盘起", "极简耳钉",
                  "唇色转正红", "表情中性自然", "不皱眉"):
        assert token in raw, (token, raw)
    # 围裙只能出现在负向排除里，不能作为穿着线索
    assert "围裙带子" not in raw and "穿工装的员工" not in raw, raw
    assert "不要围裙" in raw and "不要袖套" in raw, raw
    # 性格不转强表情：原始性格词与皱眉式描述不进提示词
    for token in ("委屈痛苦", "眉眼带委屈", "话少刀快"):
        assert token not in raw, (token, raw)


def test_apron_owner_keeps_apron():
    raw = _prompt("06_连景琳.jpg", "连景琳人物图")
    assert "围裙" in raw and "袖套" in raw and "挂工牌" in raw, raw
    assert "不要围裙" not in raw, raw
    assert "表情中性自然" in raw, raw
    assert "唯唯诺诺" not in raw, raw

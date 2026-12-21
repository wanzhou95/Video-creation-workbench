"""③纯文本粘贴格式（2026-12-16 用户截图：保存弹「解析不到段落」）。

真实格式特征（脱敏构造，不含用户剧本）：无 Markdown 井号，
「场 1｜场景名」+「段 1｜标题」，上传素材无星号无反引号
「上传素材：图 1 = S01、图 2 = C01」，正文无代码块且带
网页复制残留 TEXT/复制 标记，通用负向词也是裸文本。
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import pd_assets, pd_segments
from app.tests._adapter_src import adapter_source

PLAIN = """示例剧 · 分镜提示词
每段 11.8 秒、六个分镜。注意：段 9、10 台词偏密，生成时语速会偏快。
素材编号：人物 C01-C02、场景 S01、产品 P00。

通用负向词（每段都带）
TEXT
复制
No face distortion, no subtitles, no watermark,
no cartoon look, no slow motion
场 1｜小店
段 1｜开场
上传素材：图 1 = S01、图 2 = C01、图 3 = C02

TEXT
复制
写实电影感短剧，小店，夜晚。11.8 秒，六个分镜，节奏紧凑。
人物形象参考图 2（阿青）、图 3（阿蓝），场景参考图 1。
分镜1（0-2s）：中景，阿青推门进来，阿青说："我回来了。"
分镜2（2-3.9s）：近景，阿蓝抬头，阿蓝说："等你半天了。"
分镜3（3.9-5.9s）：近景，阿青放下包。
分镜4（5.9-7.9s）：中景，两人对视。
分镜5（7.9-9.8s）：近景，阿青笑出声。
分镜6（9.8-11.8s）：特写，桌上的茶冒着热气。
音效：门铃、茶杯轻响。
风格：35mm 胶片，暖光。
段 2：转折
上传素材：图 1 = S01、图 2 = C01、图 3 = P00

TEXT
复制
写实电影感短剧，小店，夜晚。11.8 秒，六个分镜。
人物形象参考图 2（阿青），产品参考图 3，场景参考图 1。
分镜1（0-2s）：中景，阿青拿起产品。
分镜2（2-3.9s）：近景，包装特写。
分镜3（3.9-5.9s）：近景，阿青说："就它了。"
分镜4（5.9-7.9s）：中景，阿蓝点头。
分镜5（7.9-9.8s）：近景，两人击掌。
分镜6（9.8-11.8s）：全景，小店灯光温暖。
音效：轻快 BGM。
风格：35mm 胶片，暖光。
"""


def test_plain_paste_format_parses():
    r = pd_segments.parse_segment_prompts(PLAIN)
    assert len(r["segments"]) == 2
    assert r["total_seconds"] == 23.6
    assert "No face distortion" in r["negative"]
    assert "TEXT" not in r["negative"]
    s1, s2 = r["segments"]
    assert s1["label"] == "段1" and s1["scene"] == "小店"
    assert s1["duration"] == 11.8 and len(s1["shots"]) == 6
    assert [u["file"] for u in s1["uploads"]] == ["S01.jpg", "C01.jpg", "C02.jpg"]
    assert [u["name"] for u in s1["uploads"]] == ["小店", "阿青", "阿蓝"]
    assert "TEXT" not in s1["prompt"] and "上传素材" not in s1["prompt"]
    assert s2["title"].endswith("转折")
    assert {a["file"] for a in pd_assets.extract_assets(r)} == {
        "S01.jpg", "C01.jpg", "C02.jpg", "P00.jpg"}
    assert pd_segments.validate_segments(r, "wan3") == []


def test_zero_segments_diagnosis_points_at_nearest_marker():
    r = pd_segments.parse_segment_prompts("随手写的\n镜号1（2.5s）：近景，人物开口。\n")
    assert r["segments"] == []
    assert "第2行" in r["diagnosis"] and "镜号1" in r["diagnosis"]
    errs = pd_segments.validate_segments(r, "wan3")
    assert "未解析到任何段" in errs[0] and "第2行" in errs[0]
    r2 = pd_segments.parse_segment_prompts("没有任何标记的正文\n")
    assert "缺段标题行" in r2["diagnosis"]


def test_frontend_save_and_upload_show_diagnosis():
    js = adapter_source()
    assert "pv.diagnosis" in js and "解析不到段落" in js


BARE = """段1
场景：白天｜小店·店堂（报恩与试吃）｜小店：木格花窗、店招、货架、茶台
人物：阿青、阿蓝、老爷子
站位：店堂柜台后
参考图：场景【04_小店店堂】｜角色【阿青_店里、阿蓝、老爷子】
镜号1（2.5s）：【近景】阿青在柜台后开口，镜头缓慢推近。
镜号2（2.5s）：【特写】阿青继续说配比。
镜号3（2s）：【过肩中景】阿青开口。
镜号4（3s）：特写：阿青捏起一片陈皮。
镜号5（2.5s）：【特写】阿青介绍果肉。
镜号6（2s）：【双人中景】阿青与阿蓝对视。
段2
场景：夜晚｜小店门口
人物：阿青
参考图：场景【05_小店门口】｜角色【阿青_店里】
镜号1（5s）：【全景】阿青关门。
正文里提到段1的台词不算新段标题。
"""


def test_bare_segment_head_mirror_shots_and_ref_line():
    r = pd_segments.parse_segment_prompts(BARE)
    assert len(r["segments"]) == 2
    s1, s2 = r["segments"]
    assert s1["label"] == "段1" and s1["duration"] == 14.5
    assert len(s1["shots"]) == 6
    assert s1["shots"][0]["start"] == 0 and s1["shots"][-1]["end"] == 14.5
    assert [u["file"] for u in s1["uploads"]] == [
        "s04_小店店堂.jpg", "C01_阿青_店里.jpg", "C02_阿蓝.jpg",
        "C03_老爷子.jpg"]
    assert [pd_segments.asset_kind(u["file"], u["name"]) for u in s1["uploads"]] == [
        "scene", "character", "character", "character"]
    # 同名资产跨段同文件，场景编号递进
    assert s2["uploads"][0]["file"] == "s05_小店门口.jpg"
    assert s2["uploads"][1]["file"] == "C01_阿青_店里.jpg"
    assert s2["duration"] == 5.0
    assert pd_segments.validate_segments(r, "seedance-2.5") == []
    assert {a["kind"] for a in pd_assets.extract_assets(r)} == {"scene", "character"}


XIAOJIE = """小节32　（约13.5s · 4:53–7:29）
场景：白天｜小店·店堂（试吃）｜小店：木格花窗、货架、茶台
人物：阿青、阿蓝
站位：店堂柜台后
参考图：场景【04_小店店堂】｜角色【阿青_店里、阿蓝】
镜号1（2.5s）：【近景】阿青开口。
镜号2（2s）：【特写】阿蓝点头。
镜号3（2.5s）：【中景】阿青递茶。
镜号4（2.5s）：【近景】阿蓝尝一口。
镜号5（2s）：【特写】茶汤特写。
镜号6（2s）：【双人中景】两人对视。
小节33　（约5s · 4:53–7:29）
场景：白天｜小店·直播台｜茶台前：手机支架、玻璃壶
人物：阿青
参考图：场景【05_小店直播台】｜角色【阿青_店里】
镜号1（5s）：【全景】阿青对镜头举杯，正文提到小节32不算新段。
小节34｜门口（约6s）
场景：夜晚｜小店门口
人物：阿蓝
参考图：场景【06_小店门口】｜角色【阿蓝】
镜号1（3s）：【中景】阿蓝关门。
镜号2（3s）：【全景】招牌熄灯。
"""


def test_xiaojie_heads_from_32_mirror_shots_and_ref_line():
    r = pd_segments.parse_segment_prompts(XIAOJIE)
    assert [s["label"] for s in r["segments"]] == ["小节32", "小节33", "小节34"]
    assert [s["duration"] for s in r["segments"]] == [13.5, 5.0, 6.0]
    assert r["total_seconds"] == 24.5
    s1 = r["segments"][0]
    assert s1["title"] == "小店·店堂（试吃）" and s1["scene"] == s1["title"]
    assert [u["file"] for u in s1["uploads"]] == [
        "s04_小店店堂.jpg", "C01_阿青_店里.jpg", "C02_阿蓝.jpg"]
    assert r["segments"][2]["title"] == "门口"
    # 节选从 32 起不报段号不连续；跳号仍报
    assert pd_segments.validate_segments(r, "seedance-2.5") == []
    bad = pd_segments.parse_segment_prompts(XIAOJIE.replace("小节34", "小节36"))
    assert any("段号不连续" in e
               for e in pd_segments.validate_segments(bad, "seedance-2.5"))
    assert {a["file"] for a in pd_assets.extract_assets(r)} == {
        "s04_小店店堂.jpg", "s05_小店直播台.jpg", "s06_小店门口.jpg",
        "C01_阿青_店里.jpg", "C02_阿蓝.jpg"}
    errs = pd_segments.validate_segments(pd_segments.parse_segment_prompts("# 无段\n"), "wan3")
    assert "小节N（约Xs）" in errs[0]
    js = adapter_source()
    assert "小节N（约Xs）" in js

"""假 LLM：按阶段把 vendor 自带样例文档分两次 write_file 写进项目，再 run_check。
只用来证明引擎管线（工具循环 / 白名单 / 校验 / 落盘）是通的——不调模型、不花钱。"""
from __future__ import annotations

from pathlib import Path

from app.config import settings
from app.llm import Reply, ToolCall

_EXAMPLE = settings.skills_root.parent / "examples" / "creator-first" / "EP001"
# 三阶段真实样例（vendor 自带）；新阶段用硬编码占位文本 + target_scope
_DOC = {"write": "剧本.md", "assets": "视觉设定.md", "storyboard": "分镜.md"}
_DOC_ROOT = {
    "product-analyze": "项目开发/product-brief.md",
    "novel-analyze": "项目开发/source-analysis/triage.md",
    "develop": "项目开发/creative-brief.md",
}
_DOC_EXTRA = {
    "image-prompts": "图片提示词.md",
    "video-prompts": "视频提示词.md",
    "script-source": "原剧本.md",
    "product-implant": "剧本.md",
    "segment-prompts": "视频提示词.md",
    "manju-adapt": "改编剧本.md",
    "manju-segments": "视频提示词.md",
}
# 新四阶段的硬编码占位文本（让引擎以为完成）
_HARDCODE = {
    "product-analyze": "# 商品剧情分析\n\n## 1. 商品信息卡\n品类：充电宝\n核心卖点：1.轻薄便携 2.快充 30分钟充满80%\n目标用户：25-35岁都市白领\n\n## 2. 剧情核心钩子\n为什么你还在用砖头一样的充电宝？\n\n## 3. 四幕式商品短片结构\n- 钩子（1s）：特写旧充电宝 + 疑问旁白\n- 冲突（4s）：女生出差路上手机没电焦虑\n- 解决方案（6s）：新充电宝出场 + 快充特写\n- CTA（4s）：效果对比 + 点击小黄车\n\n## 4. 情绪曲线\n好奇→焦虑→惊艳→心动\n\n## 5. 风格关键词\n都市轻奢 / 明亮简洁 / 科技感\n",
    "novel-analyze": "# 原著快评\n\n改编价值：★★★★☆（可做漫剧）\n核心看点：xxx\n建议拆解区间：第 1–30 章\n",
    "develop": "# creative-brief\n\n项目定位：漫剧《xxx》\n核心看点：xxx\n题材：悬疑\n分集：3 集 × 20s\n",
    "image-prompts": "## IMG-CHAR-01 · 主角\n- 参考：无（待补参考图：主角参考照片）\n### 可复制提示词\n一张穿着xxx服装的年轻男子，正面，表情严肃\n",
    "video-prompts": "## MOTION-SHOT-EP001-01 · 开场\n- 参考：IMG-CHAR-01\n### 可复制提示词\n主角缓缓抬头，看到xxx，镜头推近，4s\n",
    "script-source": "# EP001 原剧本\n\n## 场1 外景·街道 日\n人物：主角\n主角：我回来了。\n",
    "product-implant": "# EP001 剧本（植入版）\n\n## 植入说明\n产品：测试品\n## 场1 外景·街道 日\n主角：这东西真好用。\n",
    "manju-adapt": "# EP001 改编剧本\n\n## 人物表\n\n| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n|---|---|---|---|---|\n| 主角 | 28岁 | 归乡青年，与妹妹相依为命 | 深灰夹克配牛仔裤，运动鞋，短发 | 沉稳；推动剧情 |\n\n#### 第1场｜街道 0:00–0:30\n**场景**｜街道，白天\n**人物**｜主角\n\n【段落1｜30s｜中景】主角走进街道。\n**主角**：（平静）我回来了。\n",
    "segment-prompts": "通用负向词：字幕，水印\n\n## 段1｜开场（0:00-0:12，12秒）\n上传素材：\n图1=CHAR-主角.jpg\n```text\n整体描述：开场。\n引用：图1 主角。\n分镜1（0-2秒）：主角抬头。\n分镜2（2-4秒）：走近。\n分镜3（4-6秒）：停步。\n分镜4（6-8秒）：开口。\n分镜5（8-10秒）：反应。\n分镜6（10-12秒）：收尾。\n音效：环境声。\n风格：写实。\n```\n",
    # 漫剧③合格最小段：台词逐字覆盖② mock 稿（主角「我回来了。」）、
    # 场景首帧+出镜人物挂载齐全、单段 5s 在 5–28s 内、语速自然
    "manju-segments": "# 视频提示词（Seedance 2.5 / Ciyuan）\n\n## 通用负向词（每段都带）\n```\nno subtitles, no watermark\n```\n\n## 段 1｜场 1｜街道 · 归来｜0:00–0:05｜5s｜2分镜\n**上传素材**：图片 1 = `s1_街道.jpg`（场景首帧）、图片 2 = `01_主角.jpg`（主角）\n\n```\n整体描述：街道白天，冷白光。场景首帧参考图片1，主角参考图片2。\n分镜1（0-3.8s）：中景，主角走进街道，停下脚步环顾四周，情绪：平静叙事\n分镜2（3.8-5s）：近景，主角望向前方，情绪：平静叙事，主角说：\"我回来了。\"\n音效：街道环境声\n风格：写实真人，冷白光，浅景深\n负向：不要字幕、水印、logo、品牌字样、变脸、多指、肢体扭曲、人物换装、场景跳变、慢动作、多余文字\n```\n",
}


class MockLLM:
    def __init__(self, project_root: Path | None = None, source: Path = _EXAMPLE):
        self.source = source
        self.stage: str | None = None
        self.step = 0
        self._n = 0

    def chat(self, messages: list[dict], tools: list[dict]) -> Reply:
        sysmsg = messages[0]["content"]
        # 匹配所有已知 skill：3 阶段用真实样例，新阶段用硬编码
        # 自建 skill 用 "技能说明：{name}" 精确匹配；vendor skill 用 "技能说明：short-drama-{name}"
        all_stages = [*_DOC_ROOT, *_DOC, *_DOC_EXTRA]
        stage = None
        for s in all_stages:
            if (f"技能说明：{s}" in sysmsg or f"技能说明：short-drama-{s}" in sysmsg
                    or f"技能说明：product-{s}" in sysmsg):
                stage = s
                break
        if stage is None:
            # 未知 skill → 直接返回完成
            return Reply(text="[mock] 未知阶段完成")

        if stage != self.stage:
            self.stage, self.step = stage, 0

        # storyboard 也没有 run_check 工具（引擎侧 _NO_CHECK_STAGES）
        _NO_CHECK = {"storyboard", "image-prompts", "video-prompts", "novel-analyze", "develop", "product-analyze", "script-source", "product-implant", "segment-prompts", "manju-adapt", "manju-segments"}

        # 真实样例阶段（write/assets 有 run_check）
        if stage in _DOC and stage not in _NO_CHECK:
            target_doc = _DOC[stage]
            text = (self.source / target_doc).read_text(encoding="utf-8")
            cut = text.find("\n", len(text) // 2)
            first, second = text[:cut], text[cut:]
            # write/assets：read → write overwrite → write append → run_check → done = 5 轮
            calls = {
                0: [("read_file", {"path": "short-drama.json"})],
                1: [("write_file", {"path": f"剧集/EP001/{target_doc}", "content": first, "mode": "overwrite"})],
                2: [("write_file", {"path": target_doc, "content": second, "mode": "append"})],
                3: [("run_check", {})],
            }.get(self.step, [])
        elif stage in _DOC:
            # storyboard：真实样例 + 无 run_check = 4 轮
            target_doc = _DOC[stage]
            text = (self.source / target_doc).read_text(encoding="utf-8")
            cut = text.find("\n", len(text) // 2)
            first, second = text[:cut], text[cut:]
            calls = {
                0: [("read_file", {"path": "short-drama.json"})],
                1: [("write_file", {"path": f"剧集/EP001/{target_doc}", "content": first, "mode": "overwrite"})],
                2: [("write_file", {"path": target_doc, "content": second, "mode": "append"})],
            }.get(self.step, [])
        elif stage == "manju-segments":
            # ③批校验要求每批段台词逐字齐全，不能像其它阶段对半拆写：
            # read → 整篇 overwrite → done（3 轮）
            calls = {
                0: [("read_file", {"path": "short-drama.json"})],
                1: [("write_file", {"path": _DOC_EXTRA[stage],
                                     "content": _HARDCODE[stage],
                                     "mode": "overwrite"})],
            }.get(self.step, [])
        else:
            # 新四阶段（novel-analyze/develop/image-prompts/video-prompts）+ storyboard（已排除）
            hard_text = _HARDCODE[stage]
            target_doc = _DOC_ROOT.get(stage, _DOC_EXTRA.get(stage))
            cut = hard_text.find("\n", len(hard_text) // 2)
            cut = cut + 1 if cut >= 0 else max(1, len(hard_text) // 2)
            first, second = hard_text[:cut], hard_text[cut:]
            calls = {
                0: [("read_file", {"path": "short-drama.json"})],
                1: [("write_file", {"path": target_doc, "content": first, "mode": "overwrite"})],
                2: [("write_file", {"path": target_doc, "content": second, "mode": "append"})],
            }.get(self.step, [])

        self.step += 1
        self._n += 1
        if not calls:
            return Reply(text=f"[mock] {stage} 完成")
        return Reply(tool_calls=[ToolCall(id=f"call_{self._n}_{i}", name=n, arguments=a) for i, (n, a) in enumerate(calls)])

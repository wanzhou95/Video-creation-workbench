# 清影动画创作 · story-map-delta-schema
# 源文件: _internal\backend\resources\comic_studio_skills\webtoon\webtoon-skill\templates\story-map-delta-schema.md
# 字符数: 1858
==========================================================================

# story-map 增量协议

每波只输出一个 JSON 对象，不输出完整 `story-map.md`、Markdown 代码围栏或解释。后端把增量写入结构化故事账本；所有波次完成后才统一导出 Markdown 兼容视图。

```json
{
  "schema_version": 1,
  "covered_chapters": [81, 82],
  "upserts": {
    "chapter_index": [{"chapter": 81, "title": "标题", "word_count": 2200, "summary": "一句话梗概"}],
    "plot_arcs": [{"name": "弧线名", "chapter_range": "第61-90章", "climax_chapter": "第88章", "summary": "一句话"}],
    "conflict_density": [{"chapter_range": "第81-90章", "density": "高", "highlights": "主要爆点"}],
    "characters": [{"name": "角色名", "aliases": ["别名"], "source_chapters": [81, 82], "first_chapter": "第81章", "role": "定位", "voice": "性别/年龄/音色/语速", "arc_stage": "阶段"}],
    "clues": [{"clue": "伏笔自然键", "aliases": ["令牌"], "source_chapters": [81, 82], "introduced_chapter": "第70章", "resolved_chapter": "第82章", "status": "已回收"}],
    "pacing": [{"text": "峰：第82章 爆点"}],
    "world_building": [{"category": "关键地点/势力/道具", "text": "新增或更新内容"}],
    "milestones": [{"name": "里程碑", "chapter": "第82章", "progress": "成功"}],
    "hooks": [{"text": "第82章 强悬念"}]
  },
  "relations": [
    {"from": {"section": "characters", "key": "角色名"}, "to": {"section": "clues", "key": "伏笔自然键"}, "type": "追查", "source_chapters": [81, 82], "evidence": "短证据"}
  ],
  "deletes": {
    "chapter_index": [80],
    "plot_arcs": ["弧线名"],
    "conflict_density": ["第61-80章"],
    "characters": ["角色名"],
    "clues": ["伏笔自然键"],
    "pacing": ["原完整文本"],
    "world_building": ["分类名"],
    "milestones": [["里程碑", "第82章"]],
    "hooks": ["原完整文本"]
  }
}
```

规则：

- `covered_chapters` 必须与本波章节号完全一致。
- 本波每章必须在 `chapter_index.upserts` 中出现；已删除章节不属于本波，单独写入 `deletes`。
- 更新旧记录时使用同一个自然键；不要复制一条近似记录。
- 人物、伏笔、弧线、势力等长期实体尽量提供 `aliases` 和 `source_chapters`；后端生成并保留稳定 ID。
- `relations` 只写本波新增或发生变化的跨实体关系，端点必须引用本波或已有账本中的自然键/别名。
- 与本波无关的旧记录不要输出，后端会保留。
- `deletes` 只用于明确删除或校正旧事实；常规追加时使用空对象。
- 九维允许只输出本波发生变化的维度，禁止为了凑齐九维复写旧记录。

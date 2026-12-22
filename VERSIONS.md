# 版本记录 · Tags

> 每个 tag 对应一个**能确认可回滚的稳定点**。回滚前先看这里，别只看 sha。
> 查某个 tag 的详情：`git show v0.4-m2.5`
> 查有哪些 tag：`git tag -l -n9`

---

## 怎么用

```powershell
cd F:\AItool\aivideo

git tag -l -n9                    # 列出所有 tag 及其说明
git show v0.4-m2.5                # 看某个 tag 的完整信息（含附注）
git log --oneline v0.3-m0..HEAD   # 从某个 tag 到现在都改了什么
git diff v0.4-m2.5 HEAD --stat    # 某个 tag 和现在的差异

# 回滚（危险，只在明确要放弃后续改动时用）
git reset --hard v0.4-m2.5
```

> ⚠️ `git reset --hard` 会丢弃工作区，属 AGENTS.md 8.4 禁止项。
> 只在「确认要整体回退」时用，且先 `git diff > 备份.patch` 存底。

---

## tag 清单

| tag | 日期 | 对应 sha | 内容 |
|---|---|---|---|
| `v0.1-m0-init` | 2026-12-01 | `48aa9ec` | 初始提交，M0 完成态 |
| `v0.2-m0-film` | 2026-12-01 | `b0bc464` | **首支完整成片**：minsu_test EP001，5 镜 22s，真实扣费 ¥3.52 |
| `v0.3-m2-manju` | 2026-12-01 | `c16e42e` | 漫剧主线 7/7 模块打通 + Speech/Image 薄适配 + 前端三 tab |
| `v0.4-m2.5-product` | 2026-12-01 | `27dcff7` | 商品短剧工作室全链路（自建 product-analyze） |
| `v0.5-real-app` | 2026-12-03 | `00e2acf` | **去原型化**：删 demo 数据，改只读后端（−2825 行） |
| `v0.6-fixed-domain` | 2026-12-04 | `74e68b3` | 固定域名隧道 + QuickEdit 冻死修复 + JOBS 落库 |
| `v0.7-wan3` | 2026-12-06 | `df99cbf` | 接入百炼万相 3.0（wan3.0-video） |
| `v0.8-dsh` | 2026-12-12 | `12fb28f` | DSH 版交接 + AGENTS.md + git 规则与钩子 + 提示词全集入库 |
| `v2026.12.17-1` | 2026-12-17 | 合并提交（内容 `1b4be02`） | 首个 dev→main 发布：列表轻量加载 + 测试环境 8001/分支规则 + 文本模型下拉移除硅基流动 |
| `v2026.12.17-2` | 2026-12-17 | 合并提交（内容 `65405dd`） | 设定图提示词修复（s4b 场景分类/道具提取/空提示词拦截）+ 设定图从素材库选择 |
| `v2026.12.18-1` | 2026-12-18 | 合并提交（内容 `c8164a2`） | ④设定图卡紧凑布局 + 素材库入口/分页/批量上传 + 登录 cookie 按端口区分 |
| `v2026.12.18-2` | 2026-12-18 | 合并提交（内容 `430c6ba`） | 素材库只收图片+④空状态入口 + 防图片二进制误读爆上下文 + 图片只进素材库自动关联④ |
| `v2026.12.18-3` | 2026-12-18 | 合并提交（内容 `5ee40b0`） | ②产物③可识别格式规则 + ③续写只补缺失段/轮次放大 + 人物表造型识别修复 |
| `v2026.12.18-4` | 2026-12-18 | 合并提交（内容 `3986902`） | 人物设定图提示词差异化三层组装 + 缓存过期 + 批量确认可改 |
| `v2026.12.18-5` | 2026-12-18 | 合并提交（内容 `55e3317`） | 人物差异化提示词默认自动生成（进④自动触发，付费一次确认） |
| `v2026.12.18-6` | 2026-12-18 | 合并提交（内容 `41c9e3d`+`ffb2050`+`4f02d53`） | ④增量更新不闪烁 + 过期标记可消除 + 同人多造型保同脸年龄顺向 |
| `v2026.12.18-7` | 2026-12-18 | 合并提交（内容 `dd486cb`+`eb1907e`） | 生图下载失败自动重试 + 保留URL重新下载不重复扣费（含旧记录） |
| `v2026.12.18-8` | 2026-12-18 | 合并提交（内容 `863789a`） | 上传③「上传素材（按顺序）」清单可识别，④清单不再为零 |
| `v2026.12.18-9` | 2026-12-18 | 合并提交（内容 `aee8430`+`35c9cf8`） | 人物表补生成入口补齐 + ⑤段卡按钮两行/点选定不刷新 |
| `v2026.12.18-10` | 2026-12-18 | 合并提交（内容 `3b06e4f`） | ③台词全覆盖与情绪语速校验、去12s锚定、重复拦截、费用熔断 |
| `v2026.12.18-11` | 2026-12-18 | 合并提交（内容 `6c16502`） | ④设定图提示词双框：固定框只读+差异框可编辑锁定，拼接预览=提交 |
| `v2026.12.18-12` | 2026-12-18 | 合并提交（内容 `f0d0fa3`） | 台词级重复检测+安全删段：③横幅/上传预览/⑤硬拦，删段预览备份重排 |
| `v2026.12.19-1` | 2026-12-19 | 合并提交（内容 `90a4143`+`36ab87a`+`709d20f`） | 时长默认空/853误报修复 + 批量差异化去重防重复付费 + 三工作室零费用E2E |
| `v2026.12.19-2` | 2026-12-19 | 合并提交（内容 `1e0101c`+`eea14bb`+`74d40f9`） | ③目标时长以上传为准 + ①②③轮次放大自动续跑 + 分镜/段头不一致拦截同步 |
| `v2026.12.19-3` | 2026-12-19 | 合并提交（内容 `8c7691f`+`807a2e2`） | ③落盘硬校验5-28s超限拆分 + ②时长预算逐场分配正文实测闸门 |
| `v2026.12.19-4` | 2026-12-19 | 合并提交（内容 `629741c`+`4b792d1`） | 生成按钮防闪烁 + ①→②逐场规划/②→③分段规划生成 |
| `v2026.12.19-5` | 2026-12-19 | 合并提交（内容 `29e6eb2`+`b20a208`+`420549e`） | ②③直调减轮次token + 时间码回填清单去重 + 道具/场景拦截与④不生成 |
| `v2026.12.19-6` | 2026-12-19 | 合并提交（内容 `c7f9689`+`a938b0f`） | 遮罩/变暗修复④三行按钮 + 确定性格式自动修复生成前删重复 |
| `v2026.12.20-1` | 2026-12-20 | 合并提交（内容 `b0d720f`） | ④卡片第三行提示词/下载/删除三等分防溢出 |
| `v2026.12.20-2` | 2026-12-20 | 合并提交（内容 `2361b4a`） | 架构拆分第1步：pd_duration 时长口径层搬出，只搬不改 |
| `v2026.12.20-3` | 2026-12-20 | 合并提交（内容 `3959f9f`+`151bf02`+`d03f566`+`8a1e2d4`） | 标题名称（ID）+ ⑤保留段显示提醒与③保存闸门 + 保留卡样式/选版 |
| `v2026.12.20-4` | 2026-12-20 | 合并提交（内容 `1506632`） | 架构拆分第2a步：pd_segments 解析/挂载/台词/规划搬出，只搬不改 |
| `v2026.12.20-5` | 2026-12-20 | 合并提交（内容 `c417b1c`） | 架构拆分第2b步：pd_segments 语速/重复/完整性/修复搬出，只搬不改 |
| `v2026.12.20-6` | 2026-12-20 | 合并提交（内容 `ef816b2`+`8c36830`+`922872e`） | 拆分第3a步 adapter 抽 core/confirm/account + 编辑态绑定项目 + 红条修复 |
| `v2026.12.20-7` | 2026-12-20 | 合并提交（内容 `07195af`） | pre-commit 合并提交豁免文件数上限、普通上限 50→200 |
| `v2026.12.20-8` | 2026-12-20 | 合并提交（内容 `6cd9eb9`+`861ec48`+`355cfa3`） | 拆分第3b步 adapter 抽 projects/creation + 单独入口↗/minsu + 冒烟测试底座 |
| `v2026.12.20-9` | 2026-12-20 | 合并提交（内容 `4164e76`+`534bf25`） | 拆分第3c步 adapter 抽 cost/video + 项目弹窗点击修复 |
| `v2026.12.20-10` | 2026-12-20 | 合并提交（内容 `03f8002`+`dfb7f20`+`9174c3f`） | 拆分第3d步 adapter 抽 pd-segcards + 冒烟点击审计两项 |
| `v2026.12.20-11` | 2026-12-20 | 合并提交（内容 `be4b52b`） | 拆分第3e步 adapter 抽 pd-assets 设定图 |
| `v2026.12.21-1` | 2026-12-21 | 合并提交（内容 `5f50500`） | 拆分第3f步第一刀 adapter 抽 muse-queue 队列 |
| `v2026.12.21-2` | 2026-12-21 | 合并提交（内容 `ee8adec`+`bcf7e78`） | Seedance FY切RXMF+0.17 + 拆分第3f步第二刀 adapter 抽 nodes |
| `v2026.12.21-3` | 2026-12-21 | 合并提交（内容 `6d7532f`） | 拆分第3g步 adapter 抽 studio-common 共用层 |
| `v2026.12.21-4` | 2026-12-21 | 合并提交（内容 `0e236f8`） | 拆分第3h步第一刀 adapter 抽 pd-steps 设置/上传/自动化 |
| `v2026.12.21-5` | 2026-12-21 | 合并提交（内容 `fa65292`） | 拆分第3h步第二刀 pd-steps 五步接线 |
| `v2026.12.21-6` | 2026-12-21 | 合并提交（内容 `5b86701`） | 拆分第3i收尾 删除 adapter.js，前端拆分第3步完成 |
| `v2026.12.21-7` | 2026-12-21 | 合并提交（内容 `4c63598`） | 拆分第4a步 pd_script 剧本/人物表/参考解析搬出 |
| `v2026.12.21-8` | 2026-12-21 | 合并提交（内容 `2c1cf8e`） | 拆分第4b步 pd_assets 主簇搬出 |
| `v2026.12.21-9` | 2026-12-21 | 合并提交（内容 `e824c86`） | 拆分第4c步 pd_assets 生成簇，第4步完成 |
| `v2026.12.21-10` | 2026-12-21 | 合并提交（内容 `ef5c051`） | 拆分第5a步 pd_video 登记/状态/下载/拼接搬出 |
| `v2026.12.21-11` | 2026-12-21 | 合并提交（内容 `58e7cd8`） | 拆分第5b步 pd_video 注册表+通道搬出 |
| `v2026.12.21-12` | 2026-12-21 | 合并提交（内容 `3775f31`） | 拆分第5c步 价格表三处合并 pricing.py |
| `v2026.12.21-13` | 2026-12-21 | 合并提交（内容 `0957a4b`） | 拆分第5d步 nodes materials 搬出 |
| `v2026.12.21-14` | 2026-12-21 | 合并提交（内容 `2165a25`） | 拆分第5e步 nodes queue 搬出，第5步完成 |
| `v2026.12.21-15` | 2026-12-21 | 合并提交（内容 `aaab6b0`+`6c54746`） | 拆分第6a公共层 + 6b第一刀 routes_pd |
| `v2026.12.21-16` | 2026-12-21 | 合并提交（内容 `df33ec5`） | 拆分第6b第二刀 routes_pd 段/维护/自动化 |
| `v2026.12.21-17` | 2026-12-21 | 合并提交（内容 `68da863`） | 拆分第6c步 routes_projects 项目/阶段/produce |
| `v2026.12.21-18` | 2026-12-21 | 合并提交（内容 `1ac54d6`） | 新建项目时长默认空、可清空 |
| `v2026.12.21-19` | 2026-12-21 | 合并提交（内容 `89a0e56`） | 拆分第6d步 routes_nodes 节点/canvas/素材 |
| `v2026.12.21-20` | 2026-12-21 | 合并提交（内容 `1041087`） | 拆分第6e步 routes_creation/routes_video 入口页 |
| `v2026.12.21-21` | 2026-12-21 | 合并提交（内容 `e00330a`） | 拆分第6f步 routes_account，第6步完成 |
| `v2026.12.21-22` | 2026-12-21 | 合并提交（内容 `e408f7f`+`94e5471`+`50c789b`） | 拆分第7a/7b步 直引+自有定义搬出，浏览器点测脚本 |
| `v2026.12.21-23` | 2026-12-21 | 合并提交（内容 `0a74671`+`5df2192`+`d121ffa`+`5a64ed4`） | 浏览器点测脚本修复四批 |
| `v2026.12.21-24` | 2026-12-21 | 合并提交（内容 `d1270e6`） | 拆分第7c步 删 product_drama.py，架构拆分完成 |
| `v2026.12.22-1` | 2026-12-22 | 合并提交（内容 `0e8c7df`+`3f27f26`） | 漫剧1a地基+①拆集删旧漫剧，费用口径修复 |
| `v2026.12.22-2` | 2026-12-22 | 合并提交（内容 `a7a1c04`） | 漫剧1b ②改编剧本 |
| `v2026.12.22-3` | 2026-12-22 | 合并提交（内容 `2ac81d0`+`50ce53a`+`981cbc9`） | 漫剧③段提示词，仓库整理 _local |
| `v2026.12.22-4` | 2026-12-22 | 合并提交（内容 `275913b`…`a51de86` 共9批） | 漫剧④⑤+长剧情+第二季+广告，key池批1+2，mock哨兵 |
| `v2026.12.22-5` | 2026-12-22 | 合并提交（内容 `b72bb7a`） | 漫剧剧本灵活改写，方案全项落地 |
| `v2026.12.22-6` | 2026-12-22 | 合并提交（内容 `1a482cd`） | 通用保存验项目身份与结构 |

---

## 逐个说明

### `v0.1-m0-init` · 2026-12-01 09:41 · `48aa9ec`

M0 完成态初始提交。此时架构已定型：`app/app/` 后端 + `app/web/` 前端 + `vendor/drama-skills` 技能库。
**回滚到这里等于丢掉整个项目历史**，只在考古时用。

### `v0.2-m0-film` · 2026-12-01 11:39 · `b0bc464`

**最重要的功能里程碑**：第一支能看的完整成片。
minsu_test EP001，5 镜 22 秒，真实扣费 ¥3.52。
回滚到这里能得到一个「生产链路已验证可用」的基线，但前端还很原始。

### `v0.3-m2-manju` · 2026-12-01 13:35 · `c16e42e`

漫剧主线 7/7 模块全通：novel-analyze / develop / write / assets / storyboard / image-prompts / video-prompts。
同一批还接了 Speech（speech-2.8-hd）和 Image（image-01-live）薄适配 + 前端 Image/Voice 接线。
回滚到这里，漫剧能跑通但商品短剧还没有。

### `v0.4-m2.5-product` · 2026-12-01 14:12 · `27dcff7`

商品短剧工作室全链路：自建 `product-analyze` 技能（**唯一的 app 自建技能**）、商品图上传、
商品 form 校验、引擎测试同步。回滚到这里，三种形态（民宿/漫剧/商品）都能跑。

### `v0.5-real-app` · 2026-12-03 18:56 · `00e2acf`

**架构转折点**：去掉原型与 demo 数据，改为只读后端的真实应用。`−2825 行`。
回滚到这里之前，前端还带着 `demo-data.js` 那套假数据；回滚到这里之后，页面没有数据就是空态。
同时这一步删掉了「根 `index.html` → `build_web.py`」老链路。

### `v0.6-fixed-domain` · 2026-12-04 22:36 · `74e68b3`

上线相关的一批：
- 固定域名隧道（后来在 12-12 换成 frp，此处的 openstart 是 Cloudflare 路径）
- JOBS 落 SQLite（`ddf6e60`，重启不再 404）
- QuickEdit 冻死修复 + 429 自动退避重试 + 后端健康探测

回滚到这里，公网访问走的是 Cloudflare 临时域名，不是 `app.qinjieyichao.top`。

### `v0.7-wan3` · 2026-12-06 21:42 · `df99cbf`

接入百炼万相 3.0：`wan3_adapter.py` + provider 抽象 + 三档分辨率计价
（480P 0.3 / 720P 0.6 / 1080P 1.2 元每秒）。这是**当前生产环境的代码基线**。

### `v0.8-dsh` · 2026-12-12 02:47 · `12fb28f`

DSH 时代的第一批基础设施：
- 交接文档改 DSH 版 + 新增 `AGENTS.md`（DSH 自动注入）
- `appstart.py`（frp 隧道）+ `openstart.py` QuickEdit 修复
- `.gitattributes` + `projects/` 白名单（只跟踪 `minsu_test`）
- 清影提示词全集 111 文件入库
- **git 操作规则 + pre-commit 钩子**（防覆盖事故，见事故记录）


### `v2026.12.17-1` · 2026-12-17 · dev 合并发布

首个按 §8.11 流程发布的版本，标签打在 dev→main 的合并提交上。内容提交：

- `7903c43` perf(projects)：列表轻量加载 + ⑤完成判定查登记，不再逐视频 ffprobe
- `1b4be02` feat(dev)：测试环境 8001 分支规则 + 文本模型下拉移除硅基流动

验证：8001 健康检查/首页 200、文本模型下拉实测只剩火山方舟/智谱/Muse；
dev 全量 pytest 599 passed。发布前备份：`app/data/backup-release-v2026.12.17-1/`。
回滚点：合并前 main `f22d2b6`；出问题 revert 本次合并或切回该版本部署，不用 reset --hard。


### `v2026.12.17-2` · 2026-12-17 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `0abab94` fix(pd4)：s4b 场景分类 + 通用名取词干 + 道具模糊提取 + 空提示词拦截（不完整跳过不计费）
- `65405dd` feat(pd4)：设定图从素材库选择（预览搜索筛选 + 覆盖确认，免费）

验证：dev 全量 pytest 607 passed；真实项目只读重算 s4b/转让协议提示词均含真实描述，未真生成扣费。
发布前备份：`app/data/backup-release-v2026.12.17-2/`。
回滚点：合并前 main `141117d`（v2026.12.17-1）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.18-1` · 2026-12-18 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `b059a9b` ④设定图卡紧凑布局：去已就绪行，信息合并悬停，按钮两行
- `4b4bd1f` feat(pd)：④设定图页加素材库入口弹窗（浏览/搜索/下载/引用登记）
- `9bf8744` fix：素材库弹窗分页显示，卡片不再压成细条
- `7ca90e7` 素材库批量上传：不自动对应落素材库目录，三处入口带进度
- `c8164a2` fix：登录 cookie 按端口区分，8000/8001 互不顶掉登录

验证：dev 全量 pytest 615 passed；8000 发布前正常响应，8001 发布时未运行，
页面验证以用户重启线上后 Ctrl+F5 实测为准。
发布前备份：`app/data/backup-release-v2026.12.18-1/`。
回滚点：合并前 main `6e3ff86`（v2026.12.17-2）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.18-2` · 2026-12-18 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `c0dbdd2` 素材库只显示图片 + ④空状态素材库入口（先上传自己的图）
- `c5fdb4d` fix：stage engine 上下文防护，禁止读二进制文件、防图片误读爆 1M token 上限、超限调用前拦截
- `430c6ba` feat(product-drama)：图片只进素材库，③清单同名/词干自动关联④，匹配不上标待选不乱配

验证：合并后全量 pytest 626 passed；8000/8001 发布时均在运行（200），
页面验证以用户重启线上后 Ctrl+F5 实测为准。dev 里②剧本格式规则的未提交改动未包含在本版。
发布前备份：`app/data/backup-release-v2026.12.18-2/`。
回滚点：合并前 main `f87c43e`（v2026.12.18-1）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.18-3` · 2026-12-18 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `d415673` feat(product-drama)：②产物③可识别格式规则 + 结构校验打回（场标题时间码/场景人物行/五列人物表）
- `174bb2a` fix(engine)：③续写强制 append 只补缺失段 + 轮次按目标放大 + 缺参容错 + 未完成明示
- `5ee40b0` fix(product-drama)：人物表造型识别（剥造型后缀/换装后标签/括号别名双键/补生成覆盖校验）

验证：合并后全量 pytest 638 passed；8000/8001 发布时均在运行（200），
页面验证以用户重启线上后 Ctrl+F5 实测为准。
发布前备份：`app/data/backup-release-v2026.12.18-3/`。
回滚点：合并前 main `59ea769`（v2026.12.18-2）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.18-4` · 2026-12-18 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `3986902` feat(product-drama)：人物设定图提示词差异化三层组装（全剧风格层 + 人物差异互斥 + 剧情状态层）+ 缓存过期 + 批量确认可改

验证：合并后全量 pytest 643 passed + 1 项 video_page 恢复时序偶发失败，单跑复验通过（合计 644）；
8000/8001 发布时均在运行（200），页面验证以用户重启线上后 Ctrl+F5、小批生成主角看差异度为准。
发布前备份：`app/data/backup-release-v2026.12.18-4/`。
回滚点：合并前 main `d5b7550`（v2026.12.18-3）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.18-5` · 2026-12-18 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `55e3317` feat(product-drama)：人物差异化提示词默认自动生成，进④/生成人物图自动触发 + 付费一次确认 + 失败明示回落

验证：合并后全量 pytest 648 passed；8000/8001 发布时均在运行（200），
8001 已实测进④自动弹付费确认框；线上页面验证以用户重启后 Ctrl+F5 为准。
发布前备份：`app/data/backup-release-v2026.12.18-5/`。
回滚点：合并前 main `903157a`（v2026.12.18-4）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.18-6` · 2026-12-18 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `41c9e3d` fix(product-drama)：④设定图提交/轮询/取消增量更新卡片，不整页刷新闪烁
- `ffb2050` fix(product-drama)：④重生指纹与状态汇总同口径（含差异化三层），过期标记可消除
- `4f02d53` fix(product-drama)：同人多造型后套强制参考首套保同脸，年龄顺向不得变年轻

验证：合并后全量 pytest 655 passed，1 项批量进度时序偶发失败单跑复验通过，合计 656；
8000/8001 发布时均在运行（200），线上页面验证以用户重启后 Ctrl+F5 为准。
发布前备份：`app/data/backup-release-v2026.12.18-6/`。
回滚点：合并前 main `62b5255`（v2026.12.18-5）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.18-7` · 2026-12-18 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `dd486cb` fix：生图下载失败自动重试并保留URL可重新下载不重复扣费
- `eb1907e` fix：旧下载失败记录也可重新下载找回不重复扣费

验证：合并后全量 pytest 659 passed，1 项 video_page 恢复时序偶发失败单跑复验通过，合计 660；
8000/8001 发布时均在运行（200），线上页面验证以用户重启后 Ctrl+F5 为准。
发布前备份：`app/data/backup-release-v2026.12.18-7/`。
回滚点：合并前 main `106eff7`（v2026.12.18-6）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.18-8` · 2026-12-18 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `863789a` fix(product-drama)：上传③素材清单（按顺序）写法可识别，④清单不再为零；人物表防误注册、预览硬警告、④空状态分情形、商品映射产品图

验证：快速发布口径——dev 全量 pytest 667 passed（含新增 7 个回归测试），
online 合并后增量测试 test_pd_upload_list_format.py 7 passed；
dev 代码只读复验线上 projects/12121 真实文件：56 段/166 项素材/13 个资产，假漏挂 165→28（剩余为真漏挂，点一键补挂）。
8000/8001 发布时均在运行（200），线上页面验证以用户重启后 Ctrl+F5 为准。
发布前备份：`app/data/backup-release-v2026.12.18-8/`。
回滚点：合并前 main `5d2e1fd`（v2026.12.18-7）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.18-9` · 2026-12-18 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `aee8430` fix(product-drama)：人物表缺年龄/造型列也显示补生成入口+横幅/弹窗，补生成覆盖全表只补年龄造型，落盘覆盖校验含缺字段，Muse任务去重
- `35c9cf8` fix(product-drama)：⑤段卡四按钮压两行，恢复下载只在失败/不明时出现，点选定增量更新不整页刷新

验证：快速发布口径——dev 全量 pytest 676 passed，
online 合并后增量测试 test_pd_character_table.py + test_pd_segment_grid.py 35 passed；
8000/8001 发布时均在运行（200），线上页面验证以用户重启后 Ctrl+F5 为准。
发布前备份：`app/data/backup-release-v2026.12.18-9/`。
回滚点：合并前 main `f929d05`（v2026.12.18-8）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.18-10` · 2026-12-18 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `3b06e4f` feat(product-drama)：③台词全覆盖与情绪语速校验，去12s锚定、重复拦截、重写指定段、费用熔断与时长来源

验证：发布前先更新快照（2026-12-18 20:13 robocopy 同步线上 projects 到 dev，
266 文件/412MB，丝瓜抹布 12121 与 product_20261218_1 已进 dev），8001 健康 200 并核对 12121 项目文件齐全；
快速发布口径——dev 全量 pytest 692 passed，
online 合并后增量测试 5 个文件 60 passed；
线上页面验证以用户重启后 Ctrl+F5 为准。
发布前备份：`app/data/backup-release-v2026.12.18-10/`。
回滚点：合并前 main `5268b82`（v2026.12.18-9）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.18-11` · 2026-12-18 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `6c16502` feat(product-drama)：④设定图提示词双框，固定框只读+差异框可编辑锁定，拼接预览=提交

验证：发布前更新快照（2026-12-18 20:39 robocopy，线上无新增文件，dev 已含 12121 等最新项目）；
快速发布口径——dev 全量 pytest 711 passed，
online 合并后增量双框测试 8 passed；线上页面验证以用户重启后 Ctrl+F5 为准。
注：台词级重复检测+安全删段仍未提交（与双框同文件），未包含在本版。
发布前备份：`app/data/backup-release-v2026.12.18-11/`。
回滚点：合并前 main `9839149`（v2026.12.18-10）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.18-12` · 2026-12-18 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `f0d0fa3` feat(product-drama)：台词级重复检测+安全删段，③横幅/上传预览/⑤硬拦，删段预览备份重排登记迁移

验证：发布前更新快照（2026-12-18 20:42 robocopy，线上无新增，dev 已含 12121 丝瓜抹布），8001 健康 200；
快速发布口径——dev 全量 pytest 711 passed（定向 42 passed），
online 合并后增量台词测试 27 passed；线上页面验证以用户重启后 Ctrl+F5 为准
（丝瓜抹布③横幅应报段17=19、18=20 台词完全重复，删 19/20 预览总时长 685→660 秒）。
发布前备份：`app/data/backup-release-v2026.12.18-12/`。
回滚点：合并前 main `6f06f91`（v2026.12.18-11）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.19-1` · 2026-12-19 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `90a4143` fix(product-drama)：手动目标时长默认空，留空按剧本/视频实际，确认框标来源，改编原作时长不误读（853 误报修复）
- `36ab87a` fix(商品短剧)：批量设定图去重，差异化整批只尝试一次防重复付费
- `709d20f` test：三工作室零费用全流程测试用例与 E2E

验证：发布前更新快照（2026-12-19 01:41 robocopy，复制 43 文件/179MB，含丝瓜抹布最新状态）；
8001 当时未运行，未做页面验证；快速发布口径——dev 全量 pytest 719 passed，
online 合并后增量 4 个测试文件 47 passed；线上页面验证以用户重启后 Ctrl+F5 为准
（丝瓜抹布③横幅目标应为 660 秒不再误报 853）。
发布前备份：`app/data/backup-release-v2026.12.19-1/`。
回滚点：合并前 main `46a6b5b`（v2026.12.18-12）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.19-2` · 2026-12-19 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `1e0101c` fix：③横幅目标时长以上传剧本/参考视频为准，旧默认 600 不算手动
- `eea14bb` fix(商品短剧)：①②③轮次按规模放大+到顶自动续跑，完整性认正文场次/段落，续写只补缺失
- `74d40f9` fix(商品短剧)：分镜时长与段头不一致拦截+一键同步段头，⑤不静默按段头提交

验证：发布前更新快照（2026-12-19 18:31 robocopy，复制 230 文件/114MB，含山珍海味等最新项目）；
8001 当时未运行，未做页面验证；快速发布口径——dev 全量 pytest 742 passed，
online 合并后增量 4 个测试文件 55 passed；线上页面验证以用户重启后 Ctrl+F5 为准
（山珍海味②续写只补场6–11、团2横幅偏差约 +77 秒、分镜28s段头同步）。
注：③解析器段号/42秒误报修复仍在 dev 未提交，未包含在本版。
发布前备份：`app/data/backup-release-v2026.12.19-2/`。
回滚点：合并前 main `dd204d7`（v2026.12.19-1）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.19-3` · 2026-12-19 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `8c7691f` fix(商品短剧)：③生成落盘硬校验单段 5-28s/段号连续/上传去重，超限确定性拆分，⑤拦截跳过不扣费
- `807a2e2` fix(商品短剧)：②时长预算逐场分配+正文实测闸门，页眉系统生成，超支只改该场

验证：发布前更新快照（2026-12-19 18:54 robocopy，线上无新增，dev 已含山珍海味最新状态）；
8001 当时未运行，未做页面验证；快速发布口径——dev 全量 pytest 763 passed，
online 合并后增量 2 个测试文件 21 passed；线上页面验证以用户重启后 Ctrl+F5 为准
（山珍海味②按 660 秒预算重新生成、③超限段一键拆分重排）。
发布前备份：`app/data/backup-release-v2026.12.19-3/`。
回滚点：合并前 main `16267cc`（v2026.12.19-2）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.19-4` · 2026-12-19 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `629741c` fix(前端)：生成中按钮稳定禁用态防闪烁，进度增量更新不重建 DOM
- `4b792d1` fix(商品短剧)：①→②逐场规划与②→③分段规划生成，批校验与无进展自动续跑

验证：发布前更新快照（2026-12-19 20:06 robocopy，复制 14 文件，含山珍海味最新状态）；
8001 当时未运行，未做页面验证；快速发布口径——dev 全量 pytest 773 passed，
online 合并后增量 3 个测试文件 25 passed；线上页面验证以用户重启后 Ctrl+F5 为准
（山珍海味③续写按规划补缺失台词、生成按钮不闪烁）。
发布前备份：`app/data/backup-release-v2026.12.19-4/`。
回滚点：合并前 main `6e5336f`（v2026.12.19-3）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.19-5` · 2026-12-19 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `29e6eb2` fix(商品短剧)：②③直调批生成减轮次 token，固定前缀吃缓存命中，账本分开计命中价
- `b20a208` fix(商品短剧)：段标题括号备注解析+xx 占位时间码回填，规划系统定上传清单去重
- `420549e` fix(商品短剧)：道具/场景无本体描述不完整拦截，价格场景合并挂产品原图，差异化确认只弹一次，④不生成与⑤可选挂载降级

验证：发布前更新快照（2026-12-19 21:24 robocopy，复制 73 文件/22MB，含山珍海味最新状态）；
8001 当时未运行，未做页面验证；快速发布口径——dev 全量 pytest 796 passed，
online 合并后增量 3 个测试文件 37 passed；线上页面验证以用户重启后 Ctrl+F5 为准
（山珍海味③拆分重排修格式、④无描述道具批量跳过、差异化确认不再反复弹）。
发布前备份：`app/data/backup-release-v2026.12.19-5/`。
回滚点：合并前 main `cc97c39`（v2026.12.19-4）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.19-6` · 2026-12-19 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `c7f9689` fix(商品短剧)：弹窗串行防遮罩残留、图片变暗修复、④三行按钮与缺图口径、网络报错中文、移除挂载描述确认
- `a938b0f` fix(pd)：确定性格式识别即自动修复+生成前删重复+④删除图片

验证：发布前更新快照（2026-12-19 22:36 robocopy，复制 54 文件/82MB，含山珍海味最新状态）；
8001 当时未运行，未做页面验证；快速发布口径——dev 全量 pytest 803 passed，
online 合并后增量 3 个测试文件 31 passed；线上页面验证以用户重启后 Ctrl+F5 为准
（山珍海味打开③⑤自动修格式、④亮度恢复三行按钮、弹窗不残留遮罩；
重复台词段用户已删完，不要再按旧段号删）。
发布前备份：`app/data/backup-release-v2026.12.19-6/`。
回滚点：合并前 main `90636b8`（v2026.12.19-5）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.20-1` · 2026-12-20 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `b0d720f` fix(商品短剧)：④卡片第三行提示词/下载/删除三等分防溢出

验证：发布前更新快照（2026-12-20 00:26 robocopy，复制 8 文件/31MB）；
8001 当时未运行，未做页面验证；快速发布口径——dev 全量 pytest 804 passed，
online 合并后增量 2 个测试文件 15 passed；线上页面验证以用户重启后 Ctrl+F5 为准（④卡片第三行三等分、删除红色不溢出）。
发布前备份：`app/data/backup-release-v2026.12.20-1/`。
回滚点：合并前 main `bbeaebf`（v2026.12.19-6）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.20-2` · 2026-12-20 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `2361b4a` refactor(pd)：架构拆分第1步 pd_duration 时长口径层搬出（只搬不改），449 行搬入新文件，转发层 35 名字，调用方零改动

验证：发布前更新快照（2026-12-20 16:32 robocopy，复制 7 文件/13MB），8001 健康 200；
用户 16:14 截图页面验证通过（团2③时长来源=参考视频实际 850s；丝瓜抹布③ 52段/目标660s/覆盖78-85；④ 22张就绪三行按钮无溢出）；
快速发布口径——dev 全量 pytest 804 passed（改动区 132 passed），
online 合并后增量 3 个时长测试文件 43 passed。
剩余验证债不阻塞本版：山珍海味⑤预检、8000/8001 登录互踢、丝瓜抹布段35。
发布前备份：`app/data/backup-release-v2026.12.20-2/`。
回滚点：合并前 main `27ede2b`（v2026.12.20-1）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.20-3` · 2026-12-20 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `3959f9f` fix(项目显示)：标题显示名称（ID）·EP001，同名项目可区分
- `151bf02` fix(商品短剧)：③变更后⑤已生成段保留显示+提醒，③保存段数闸门防碎片覆盖
- `d03f566` fix(商品短剧)：⑤保留段卡片注入网格样式，不再通栏大图
- `8a1e2d4` fix(pd)：⑤保留段选版按钮绑委托可手动选版，选版校验版本文件存在

验证：发布前更新快照（2026-12-20 18:03 robocopy，复制 3 文件），8001 健康 200；
快照后核对团2 product_20261217_1 ③为 59 段（线上 v3 恢复版已同步，⑤保留横幅应消失）；
用户 8001 截图验证标题 ID、⑤横幅与保留卡片、卡片尺寸；选版按钮 8001 点选复验未明确回报。
快速发布口径——dev 全量 pytest 813 passed，online 合并后增量 2 个测试文件 9 passed。
费用显示口径 bug 按用户决定拆分后再修，本版不含。
发布前备份：`app/data/backup-release-v2026.12.20-3/`。
回滚点：合并前 main `1ee0144`（v2026.12.20-2）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.20-4` · 2026-12-20 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `1506632` refactor(pd)：架构拆分第2a步 pd_segments 解析/挂载/台词/规划搬出（只搬不改），1,414 行搬入新文件，转发层 48 名字，调用方零改动

验证：发布前更新快照（2026-12-20 18:43 robocopy，复制 1 文件），8001 健康 200；
快照后核对团2 product_20261217_1 ③ dev 与 online 逐字一致（59段、154,071 字节、sha 一致），横幅口径两边同源；
用户 8001 截图验证团2 59段/927s、丝瓜抹布 52段/覆盖78-85、山珍海味 37段/覆盖129-129。
快速发布口径——dev 全量 pytest 813 passed（改动区 115 passed），
online 合并后增量 2 个测试文件 35 passed。
发布前备份：`app/data/backup-release-v2026.12.20-4/`。
回滚点：合并前 main `b4d278a`（v2026.12.20-3）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.20-5` · 2026-12-20 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `c417b1c` refactor(pd)：架构拆分第2b步 pd_segments 语速/重复/完整性/修复搬出（只搬不改），1,674 行搬入 pd_segments（现 3,132 行），product_drama.py 降至 7,214 行，转发本步 26 名字（与 2a 合计 74）

验证：发布前更新快照（2026-12-20 19:05 robocopy，复制 1 文件），8001 健康 200；
用户 8001 三张截图核对一致（团2 59段/927s 横幅原样、丝瓜抹布 52段/覆盖78-85、山珍海味 37段/覆盖129-129）。
快速发布口径——dev 全量 pytest 812 passed + 1 项时序偶发单跑通过（基线 813，改动区 162 passed），
online 合并后增量 2 个测试文件 35 passed。
发布前备份：`app/data/backup-release-v2026.12.20-5/`。
回滚点：合并前 main `d367bf8`（v2026.12.20-4）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.20-6` · 2026-12-20 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `ef816b2` refactor(web)：架构拆分第3a步 adapter 抽 core/confirm/account+测试 helper（只搬不改）
- `8c36830` fix(pd)：编辑态绑定项目，切项目不残留旧内容、未保存三选守卫
- `922872e` fix(web)：_nodeTextEdit 提升到 IIFE 顶层，修 8001 后端未连接红条

验证：发布前更新快照（2026-12-20 20:16 robocopy，复制 1 文件），8001 健康 200；
用户 8001 验完：红条消失、拆分 3a 五项与编辑态跨项目修复三项都正常。
快速发布口径——dev 全量 pytest 815 passed，
online 合并后增量 3 个前端测试文件 17 passed。
发布前备份：`app/data/backup-release-v2026.12.20-6/`。
回滚点：合并前 main `8e00e47`（v2026.12.20-5）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.20-7` · 2026-12-20 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `07195af` fix(hooks)：pre-commit 合并提交豁免文件数上限、普通上限 50 提到 200、adapter 分段语法全查

验证：发布前更新快照（2026-12-20 20:30 robocopy，线上无新增），8001 健康 200；
仅钩子改动，无应用代码变更，未跑 pytest（dev 全量基线 815 passed 不变）。
发布前备份：`app/data/backup-release-v2026.12.20-7/`。
回滚点：合并前 main `9979252`（v2026.12.20-6）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.20-8` · 2026-12-20 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `6cd9eb9` test(smoke)：冒烟脚本+DOM桩加载检查+人工探查清单（零费用只读）
- `861ec48` refactor(web)：架构拆分第3b步 adapter 抽 projects/creation+工作室单独入口↗与 /minsu 路由
- `355cfa3` test(smoke)：DOM桩支持 SMOKE_PATH 测 /short 与 /minsu 模式加载

验证：发布前更新快照（2026-12-20 20:53 robocopy，线上无新增），8001 /minsu 健康 200；
测试窗口冒烟 PASS 33/FAIL 0/SKIP 1（浏览器项沙箱限制），三种模式加载无异常，用户重启 dev 后复测 /minsu 200。
快速发布口径——dev 全量 pytest 820 passed，
online 合并后增量 2 个路由测试文件 12 passed。
发布前备份：`app/data/backup-release-v2026.12.20-8/`。
回滚点：合并前 main `5bf64e9`（v2026.12.20-7）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.20-9` · 2026-12-20 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `4164e76` refactor(web)：架构拆分第3c步 adapter 抽 cost-produce/video
- `534bf25` fix(web)：导出残余 IIFE 守卫/reload 全局，修项目弹窗点击无反应

验证：发布前更新快照（2026-12-20 21:36 robocopy，线上无新增），8001 健康 200；
测试窗口冒烟 PASS 39/FAIL 0/SKIP 1，四种模式加载无异常；弹窗点击修复 dev 全量 822 passed。
快速发布口径——dev 全量 pytest 822 passed，
online 合并后增量 2 个前端测试文件 12 passed。
发布前备份：`app/data/backup-release-v2026.12.20-9/`。
回滚点：合并前 main `cf3cf90`（v2026.12.20-8）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.20-10` · 2026-12-20 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `03f8002` test(smoke)：DOM桩加内联 on* 处理函数全局审计，防点击无反应漏接
- `dfb7f20` refactor(web)：架构拆分第3d步 adapter 抽 pd-segcards 段卡
- `9174c3f` test(smoke)：DOM桩加抽出段裸名调用审计，守项目弹窗点击漏接形态

验证：发布前更新快照（2026-12-20 22:41 robocopy，线上无新增），8001 健康 200；
冒烟 PASS 42/FAIL 0/SKIP 1。
快速发布口径——dev 全量 pytest 822 passed，
online 合并后增量 2 个前端测试文件 13 passed。
发布前备份：`app/data/backup-release-v2026.12.20-10/`。
回滚点：合并前 main `900bf3e`（v2026.12.20-9）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.20-11` · 2026-12-20 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `be4b52b` refactor(web)：架构拆分第3e步 adapter 抽 pd-assets 设定图

验证：发布前更新快照（2026-12-20 23:47 robocopy，线上无新增），8001 健康 200；
冒烟 PASS 45/FAIL 0/SKIP 1，点击审计两项通过。
快速发布口径——dev 全量 pytest 822 passed，
online 合并后增量 2 个④测试文件 15 passed。
发布前备份：`app/data/backup-release-v2026.12.20-11/`。
回滚点：合并前 main `7a572d4`（v2026.12.20-10）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-1` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `5f50500` refactor(web)：架构拆分第3f步第一刀 adapter 抽 muse-queue 队列

验证：发布前更新快照（2026-12-21 00:27 robocopy，复制 1 文件），8001 健康 200；
冒烟 PASS 48。RXMF 配置改动未提交、不含本版。
快速发布口径——dev 全量 pytest 822 passed，
online 合并后增量 2 个前端测试文件 8 passed。
发布前备份：`app/data/backup-release-v2026.12.21-1/`。
回滚点：合并前 main `2e21bc9`（v2026.12.20-11）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-2` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `ee8adec` fix(ciyuan)：Seedance 型号 FY 下线切 RXMF-seedance2.5-flash，480P 单价 0.18 改 0.17，FY 提交拦截不扣费
- `bcf7e78` refactor(web)：架构拆分第3f步第二刀 adapter 抽 nodes 节点工作台

验证：发布前更新快照（2026-12-21 00:51 robocopy，线上无新增），8001 健康 200；
冒烟 PASS 51/FAIL 0。线上 app/.env 的 SEEDANCE_MODEL 为空，无 FY 旧覆盖，重启后走新默认值 RXMF。
快速发布口径——dev 全量 pytest 822 passed，
online 合并后增量 2 个测试文件 13 passed。
发布前备份：`app/data/backup-release-v2026.12.21-2/`。
回滚点：合并前 main `16ab53b`（v2026.12.21-1）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-3` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `6d7532f` refactor(web)：架构拆分第3g步 adapter 抽 studio-common 共用层

验证：发布前更新快照（2026-12-21 01:08 robocopy，线上无新增），8001 健康 200；
冒烟 PASS 54/FAIL 0。
快速发布口径——dev 全量 pytest 822 passed，
online 合并后增量 2 个测试文件 12 passed。
发布前备份：`app/data/backup-release-v2026.12.21-3/`。
回滚点：合并前 main `beee316`（v2026.12.21-2）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-4` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `0e236f8` refactor(web)：adapter 3h1 pd-steps settings upload auto

验证：发布前更新快照（2026-12-21 01:17 robocopy，复制 1 文件），8001 健康 200；
冒烟 PASS 57/FAIL 0。
快速发布口径——dev 全量 pytest 822 passed（1 项时序偶发单跑通过），
online 合并后增量 2 个测试文件 18 passed。
发布前备份：`app/data/backup-release-v2026.12.21-4/`。
回滚点：合并前 main `fc9def4`（v2026.12.21-3）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-5` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `fa65292` refactor(web)：adapter 3h2 pd-steps bindProductDrama step1

验证：发布前更新快照（2026-12-21 01:43 robocopy，复制 1 文件），8001 健康 200；
冒烟 PASS 57/FAIL 0。
快速发布口径——dev 全量 pytest 822 passed，
online 合并后增量 2 个测试文件 10 passed。
发布前备份：`app/data/backup-release-v2026.12.21-5/`。
回滚点：合并前 main `8dcc62f`（v2026.12.21-4）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-6` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `5b86701` refactor(web)：adapter 3i parse-load scenes-boot init, remove adapter.js

验证：发布前更新快照（2026-12-21 02:03 robocopy，复制 2 文件），8001 健康 200；
冒烟 PASS 63/FAIL 0。前端拆分第3步全部完成：原 adapter.js 11,848 行拆成 16 个分段文件。
快速发布口径——dev 全量 pytest 822 passed，
online 合并后增量 3 个测试文件 15 passed。
发布前备份：`app/data/backup-release-v2026.12.21-6/`。
回滚点：合并前 main `f99f7cb`（v2026.12.21-5）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-7` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `4c63598` refactor(pd)：split 4a pd_script script character-table reference

验证：发布前更新快照（2026-12-21 13:22 robocopy，复制 2 文件）；
8001 当时未运行，未做页面验证。
快速发布口径——dev 全量 pytest 822 passed，
online 合并后增量 2 个测试文件 33 passed。
发布前备份：`app/data/backup-release-v2026.12.21-7/`。
回滚点：合并前 main `94d3e7a`（v2026.12.21-6）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-8` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `2c1cf8e` refactor(pd)：split 4b pd_assets main cluster, forwarding layer kept

验证：发布前更新快照（2026-12-21 14:07 robocopy，线上无新增），8001 健康 200；
冒烟 PASS 63。
快速发布口径——dev 全量 pytest 822 passed，
online 合并后增量 2 个④测试文件 14 passed。
发布前备份：`app/data/backup-release-v2026.12.21-8/`。
回滚点：合并前 main `e3d5be3`（v2026.12.21-7）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-9` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `e824c86` refactor(pd)：split 4c pd_assets generation cluster, forwarding layer kept

验证：发布前更新快照（2026-12-21 14:25 robocopy，线上无新增），8001 健康 200；
冒烟 PASS 63。第4步全部搬完，product_drama.py 降至 2,597 行。
快速发布口径——dev 全量 pytest 822 passed，
online 合并后增量 2 个④测试文件 16 passed。
发布前备份：`app/data/backup-release-v2026.12.21-9/`。
回滚点：合并前 main `3e0d11f`（v2026.12.21-8）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-10` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `ef5c051` refactor(pd)：split 5a pd_video registry status download splice, forwarding layer kept

验证：发布前更新快照（2026-12-21 15:17 robocopy，线上无新增），8001 健康 200。
快速发布口径——dev 全量 pytest 822 passed，
online 合并后增量 2 个⑤测试文件 15 passed。
发布前备份：`app/data/backup-release-v2026.12.21-10/`。
回滚点：合并前 main `2d47c00`（v2026.12.21-9）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-11` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `58e7cd8` refactor(pd)：split 5b pd_video model registry and channel runtime, forwarding layer kept

验证：发布前更新快照（2026-12-21 15:38 robocopy，线上无新增），8001 健康 200；冒烟 PASS 63。
快速发布口径——dev 全量 pytest 822 passed，
online 合并后增量 2 个测试文件 13 passed。
发布前备份：`app/data/backup-release-v2026.12.21-11/`。
回滚点：合并前 main `2c5429e`（v2026.12.21-10）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-12` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `3775f31` refactor(pd)：split 5c pricing consolidation

验证：发布前更新快照（2026-12-21 16:07 robocopy，线上无新增），8001 健康 200；冒烟 PASS 63。
价格口径逐项保持不改价。
快速发布口径——dev 全量 pytest 825 passed，
online 合并后增量 2 个测试文件 12 passed。
发布前备份：`app/data/backup-release-v2026.12.21-12/`。
回滚点：合并前 main `4966948`（v2026.12.21-11）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-13` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `0957a4b` refactor(nodes)：split 5d materials into node_materials, forwarding layer kept

验证：发布前更新快照（2026-12-21 17:02 robocopy，线上无新增），8001 健康 200；冒烟 PASS 63。
快速发布口径——dev 全量 pytest 825 passed，
online 合并后增量 2 个测试文件 8 passed。
发布前备份：`app/data/backup-release-v2026.12.21-13/`。
回滚点：合并前 main `4585ec7`（v2026.12.21-12）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-14` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `2165a25` refactor(nodes)：split 5e queue into node_queue, forwarding layer kept

验证：发布前更新快照（2026-12-21 17:17 robocopy，线上无新增），8001 健康 200；冒烟 PASS 63。
第5步全部完成，nodes.py 降至 1,903 行，队列语义零改动。
快速发布口径——dev 全量 pytest 825 passed，
online 合并后增量 2 个队列测试文件 7 passed。
发布前备份：`app/data/backup-release-v2026.12.21-14/`。
回滚点：合并前 main `a80fdd9`（v2026.12.21-13）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-15` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `aaab6b0` refactor(web)：split 6a web_common from main, forwarding kept
- `6c54746` refactor(web)：split 6b1 routes_pd settings reference assets

验证：发布前更新快照（2026-12-21 18:33 robocopy，线上无新增），8001 健康 200；冒烟 PASS 63。
main.py 降至 3,795 行，194 条路由顺序守卫一致。
快速发布口径——dev 全量 pytest 826 passed，
online 合并后增量 2 个测试文件 15 passed。
发布前备份：`app/data/backup-release-v2026.12.21-15/`。
回滚点：合并前 main `43e1cc3`（v2026.12.21-14）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-16` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `df33ec5` refactor(web)：split 6b2 routes_pd segments maintenance auto

验证：发布前更新快照（2026-12-21 19:12 robocopy，线上无新增），8001 健康 200；冒烟 PASS 63。
routes_pd 现 2,090 行，main.py 降至 2,612 行，194 条路由守卫一致。
快速发布口径——dev 全量 pytest 826 passed，
online 合并后增量 2 个测试文件 15 passed。
发布前备份：`app/data/backup-release-v2026.12.21-16/`。
回滚点：合并前 main `bd0476f`（v2026.12.21-15）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-17` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `68da863` refactor(web)：split 6c routes_projects project stage produce

验证：发布前更新快照（2026-12-21 19:28 robocopy，线上无新增），8001 健康 200。
快速发布口径——dev 全量 pytest 826 passed，
online 合并后增量 2 个测试文件 6 passed。
发布前备份：`app/data/backup-release-v2026.12.21-17/`。
回滚点：合并前 main `b86c8a9`（v2026.12.21-16）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-18` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `1ac54d6` fix(projects)：default target duration empty, clearable

验证：发布前更新快照（2026-12-21 20:09 robocopy，线上无新增），8001 健康 200；冒烟 PASS 63。
三类型新建时长统一留空、清空不再强制 22、空值显示「未设时长」、切类型同步、编辑清空生效，存量 22 保留。
快速发布口径——dev 全量 pytest 830 passed，
online 合并后增量 2 个测试文件 3 passed。
发布前备份：`app/data/backup-release-v2026.12.21-18/`。
回滚点：合并前 main `2160bb4`（v2026.12.21-17）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-19` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `89a0e56` refactor(web)：split 6d routes_nodes nodes canvas materials

验证：发布前更新快照（2026-12-21 20:26 robocopy，线上无新增），8001 健康 200；冒烟 PASS 63。
routes_nodes 539 行，main.py 降至 873 行，194 条路由守卫一致。
快速发布口径——dev 全量 pytest 830 passed，
online 合并后增量 2 个测试文件 7 passed。
发布前备份：`app/data/backup-release-v2026.12.21-19/`。
回滚点：合并前 main `d04956f`（v2026.12.21-18）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-20` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `1041087` refactor(web)：split 6e routes_creation routes_video entry pages

验证：发布前更新快照（2026-12-21 21:19 robocopy，线上无新增），8001 健康 200；冒烟 PASS 63。
main.py 降至 374 行，194 条路由守卫一致。6f 未提交改动未包含。
快速发布口径——dev 全量 pytest 830 passed，
online 合并后增量 2 个测试文件 14 passed。
发布前备份：`app/data/backup-release-v2026.12.21-20/`。
回滚点：合并前 main `3662001`（v2026.12.21-19）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-21` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `e00330a` refactor(web)：split 6f routes_account, main slimmed to entry

验证：发布前更新快照（2026-12-21 21:21 robocopy，线上无新增），8001 健康 200；冒烟 PASS 63。
第6步全部完成，main.py 5,125→134 行，194 条路由守卫一致。
快速发布口径——dev 全量 pytest 830 passed，
online 合并后增量 2 个测试文件 15 passed。
发布前备份：`app/data/backup-release-v2026.12.21-21/`。
回滚点：合并前 main `5ceb224`（v2026.12.21-20）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-22` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `e408f7f` refactor(pd)：split 7a direct pd_* imports, forwarding kept
- `94e5471` test(click)：真浏览器点测脚本+dev种项目，付费请求拦截
- `50c789b` refactor(pd)：split 7b own definitions into pd_common pd_doc_edit

验证：发布前更新快照（2026-12-21 21:58 robocopy，线上无新增），8001 健康 200；冒烟 PASS 63。
product_drama.py 只剩 147 行转发，app 内引用 0 处。
快速发布口径——dev 全量 pytest 830 passed，
online 合并后增量 2 个测试文件 12 passed。
发布前备份：`app/data/backup-release-v2026.12.21-22/`。
回滚点：合并前 main `e3df53b`（v2026.12.21-21）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-23` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `0a74671` test(click)：真浏览器点测脚本+dev种项目，付费请求拦截
- `5df2192` test(click)：真浏览器点测脚本+dev种项目，付费请求拦截
- `d121ffa` test(click)：真浏览器点测脚本+dev种项目，付费请求拦截
- `5a64ed4` test(click)：真浏览器点测脚本+dev种项目，付费请求拦截

验证：发布前更新快照（2026-12-21 22:10 robocopy，线上无新增），8001 健康 200。
点测 12 步全 PASS（五步选择器弱点待修）。7c 未提交改动未包含。
快速发布口径——dev 全量 pytest 830 passed，
online 合并后增量 1 个测试文件 3 passed。
发布前备份：`app/data/backup-release-v2026.12.21-23/`。
回滚点：合并前 main `a07d10b`（v2026.12.21-22）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.21-24` · 2026-12-21 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `d1270e6` refactor(pd)：split 7c delete product_drama forwarding, tests direct pd_*

验证：发布前更新快照（2026-12-21 22:35 robocopy，线上无新增），8001 健康 200；冒烟 PASS 63。
架构拆分全部完成，转发层已删，零引用守卫在位。
快速发布口径——dev 全量 pytest 832 passed，
online 合并后增量 2 个测试文件 6 passed。
发布前备份：`app/data/backup-release-v2026.12.21-24/`。
回滚点：合并前 main `08797f8`（v2026.12.21-23）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.22-1` · 2026-12-22 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `0e8c7df` feat(manju)：1a foundation and source planning, remove legacy manju
- `3f27f26` fix(cost)：missing-segment preview and cost scope labels

验证：发布前更新快照（2026-12-22 07:29 robocopy，线上无新增），8001 健康 200。
漫剧新流程 1a：/manju 入口、混合拆集勾选 1–2 集、旧漫剧项目与旧页面已删；费用口径：生成缺失段预览价、付费次数/历史累计/估算标注。
快速发布口径——dev 全量 pytest 834 passed（费用批口径），
online 合并后增量 2 个测试文件 8 passed。
发布前备份：`app/data/backup-release-v2026.12.22-1/`。
回滚点：合并前 main `0f096b2`（v2026.12.21-24）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.22-2` · 2026-12-22 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `a7a1c04` feat(manju)：1b episode adaptation script

验证：发布前更新快照（2026-12-22 08:48 robocopy，线上无新增），8001 健康 200；冒烟 PASS 45。
②逐集独立生成、台词覆盖闸门、共享人物表合并、画风推荐。真实付费生成未跑。
快速发布口径——dev 全量分片覆盖（改动区 29 passed），
online 合并后增量 2 个测试文件 29 passed。
发布前备份：`app/data/backup-release-v2026.12.22-2/`。
回滚点：合并前 main `f2b5b69`（v2026.12.22-1）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.22-3` · 2026-12-22 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `2ac81d0` feat(manju)：step3 segment prompts reusing pd_segments
- `50ce53a` chore(repo)：local-only _local, untrack minsu photos and prompt collection, archive root docs
- `981cbc9` chore(repo)：ignore *.bak backups

验证：发布前先把 dev `_local/` 拷到线上 `aivideo/_local/`（118 文件，动画全集 111 文件确认），
再更新快照（2026-12-22 10:20 robocopy，线上无新增），8001 健康 200；冒烟 PASS 45。
漫剧④提交在发布期间落地，未包含。
快速发布口径——dev 全量 pytest 869 passed（③口径），
online 合并后增量 2 个测试文件 19 passed。
发布前备份：`app/data/backup-release-v2026.12.22-3/`。
回滚点：合并前 main `d2a61e9`（v2026.12.22-2）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.22-4` · 2026-12-22 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `275913b` feat(manju)：step4 shared setting assets reusing pd_assets
- `517ffe7` feat(manju)：step5 segment generation reusing pd_video
- `2f74ecc` fix(manju)：register muse segment version on confirm
- `fd4554d` feat(manju)：long-story incremental source editing with versions and continuation
- `958fc46` feat(keypool)：admin key pool storage assignment injection
- `543cfe8` feat(manju)：season linking inheriting shared assets into new project
- `de31042` feat(keypool)：admin UI, probe and account-aware readiness
- `6f5e457` feat(manju)：in-drama standalone ad unit with separate costs and insert splice
- `a51de86` test：global no-network sentinel and clear ark key in missing-key tests

验证：发布前更新快照（2026-12-22 13:57 robocopy，线上无新增），8001 健康 200；冒烟 PASS 66。
漫剧五步收官+长剧情/第二季/广告；管理员 key 池批1+2；零费用哨兵。真实付费生成未跑。
快速发布口径——dev 全量 pytest 919 passed（key池批2口径），
online 合并后增量 5 个测试文件 32 passed。
发布前备份：`app/data/backup-release-v2026.12.22-4/`。
回滚点：合并前 main `4026d14`（v2026.12.22-3）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.22-5` · 2026-12-22 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `b72bb7a` feat(manju)：flexible script rewrite with two-level ideas and draft diff

验证：发布前更新快照（2026-12-22 14:24 robocopy，线上无新增），8001 健康 200；冒烟 PASS 66。
漫剧方案最后一项，至此方案全部落地。真实付费生成未跑。
快速发布口径——dev 全量分片 943 passed（新增 10 passed），
online 合并后增量 1 个测试文件 4 passed。
发布前备份：`app/data/backup-release-v2026.12.22-5/`。
回滚点：合并前 main `e111357`（v2026.12.22-4）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。


### `v2026.12.22-6` · 2026-12-22 · dev 合并发布

标签打在 dev→main 的合并提交上。内容提交：

- `1a482cd` fix(save)：verify project identity and structure before doc overwrite

验证：发布前更新快照（2026-12-22 14:53 robocopy，线上无新增），8001 健康 200。
用户明示直接发布，未做 8001 页面验证。
快速发布口径——online 合并后增量 2 个测试文件 13 passed。
发布前备份：`app/data/backup-release-v2026.12.22-6/`。
回滚点：合并前 main `c4afb06`（v2026.12.22-5）；出问题 revert 本次合并或切回该标签部署，不用 reset --hard。

---

## 事故记录（为什么有这些 tag）

### 事故 1 · 2026-12-01 · 整文件重写覆盖前端修改

**证据**：提交 `1e92e5b` 的标题里明写「**补回被上次提交覆盖的两处**」。

被覆盖的内容：
```diff
-  h3: {name:'MiniMax H3', ..., price:0.09, ...}        ← 被改回旧单价
+  h3: {name:'MiniMax H3', ..., price:0.16, ...}        ← 补回的 0.16

-  kling: {name:'Kling', ..., price:0.20, ...}          ← 已删除的模型又出现了
+  wan3:  {name:'Wan 3.0', ...}                          ← 补回的 Wan 3.0
```

**成因**：`app/web/index.html` 被**整文件重写**（成因 A）。写的时候用的是改之前的旧内容，
把另一处已经落盘的修改（删 Kling、加 Wan 3.0、H3 单价改 0.16）一起抹掉了。

**现在的防线**：AGENTS.md 8.3 —— 用 `write` 前必须先 `read` 当前内容；
`index.html` 这类大文件只用 `edit` 精确锚点。

### 应对 · 2026-12-12 · 固化规则 + 机器兜底

- `AGENTS.md` 新增第八节：10 条 git 规则，核心是「**提交随便提，丢弃一律禁**」
- `git-hooks/pre-commit`：拦冲突标记、拦 >50 文件批量提交、拦密钥、跑语法检查
- `git config core.hooksPath git-hooks`（对所有窗口/会话/脚本生效）

---

## 打 tag 的规矩（以后照做）

**什么时候打**：

- ✅ 一个功能**完整可用**（能跑通、有验证）时
- ✅ 生产环境要部署前
- ✅ 大重构前后各打一个
- ❌ 改到一半、测试不过时**不打**

**怎么打**（必须带附注，不要轻量 tag）：

```powershell
# 附注 tag：消息里写清单，git show 就能看懂
git tag -a v0.9-xxx -F 消息文件
git show v0.9-xxx          # 验证
```

**tag 命名**：`v<大版本>-<里程碑短名>`，例如 `v0.8-dsh`。
不要用纯数字 `v1.0`——说不出含义。

**推 tag**（只有需要备份到远程时）：

```powershell
git push origin v0.9-xxx               # 单个
git push origin --tags                 # 全部（谨慎，会推所有未推的）
```

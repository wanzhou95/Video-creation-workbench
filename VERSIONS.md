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

# AGENTS.md · AI 视频与漫剧工作台

> DSH 自动注入的工作区指令。**新规矩写这里**，不要再写 `.workbuddy/memory/`。
> 完整交接见 `_local/新窗口交接说明-2026-12-11.md`（本地不上传）；长期记忆（只读参考）在 `.workbuddy/memory/`。

## 一、路径与环境（先说清，别猜）

- 代码根：`F:\AItool\aivideo`。会话 cwd 可能是别的目录，**一律用绝对路径**。
- 后端：`app/app/`（FastAPI + SQLite）；前端只有 `app/web/index.html` + `adapter.js`。
- 运行 Python 只有一条：`F:\AItool\aivideo\app\.venv\Scripts\python.exe`（3.11.4）。
  PATH 上是 `F:\anaconda\python.exe`，直接 `python` 会跑错环境。
- 起后端：`cd F:\AItool\aivideo\app` 然后
  `..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000`。
  隧道：`F:\AItool\aivideo\app\.venv\Scripts\python.exe appstart.py`（从仓库根跑）。
- 验证后端不需要浏览器：`Invoke-WebRequest 'http://127.0.0.1:8000/api/health' -UseBasicParsing`。
- 测试基线：`pytest app/tests` → 17 passed。
- 远程：`git@github.com:wanzhou95/Video-creation-workbench.git`，**只能 SSH**。分支 `main`。

## 二、改大文件的铁律（最高优先级）

`app/web/adapter.js`（2389 行）和 `index.html`（1513 行）是超大单文件。

- 只用 `edit` 工具精确锚点，`old_string` 唯一且带足上下文。
- **禁止** Python / Node 脚本做跨函数区间切片替换。万不得已时只允许整行精确匹配替换，
  改完立刻 `git diff --stat`，删行数明显大于预期就回滚。
- 改完必做三项体检：
  1. `node --check app\web\adapter.js`
  2. 函数清单：`adapter.js` 顶层 **72** 个（2026-12-12 画风定版实测，新增 addStyleButton/openStylePicker）、`index.html` **42** 个，数量对不上就是改坏了
  3. 被改函数的调用点仍在
- 口诀：**「页面能打开」≠「没改坏」**。按钮点了没反应，先查函数还在不在、事件绑没绑。
- `index.html` 的内联 `onclick` 拼在单引号 JS 字符串里，带引号的调用要写 `\'`；
  改完用 `new Function(<script内容>)` 校验。

## 三、花钱与安全

- 花钱只在：`/produce/run?confirm=true`、`/produce/run-batch`、`/media/jobs/{jid}/collect`、
  `/produce/voice`、`/produce/image`、`/edit/run`。所有 `preview` 不扣费。
- 前端单价不硬编码，用 `/produce/preview` 的 `price_per_second`。
- `ADMIN_PASSWORD` 当前为空（实测），公网 `https://app.qinjieyichao.top` 任何人可触发付费接口。
  **这是唯一安全红线**，动线上前先确认这件事。
- 写文档只允许白名单字段，并带 `expected_mtime` 做冲突检测。

## 四、公网与环境

- `app.qinjieyichao.top` → 腾讯云 nginx:443 → frps:7100 → 家里 frpc → `127.0.0.1:8000`。
- `tunnel/` 已 gitignore；令牌在 `logs/frp-token.txt`。frp 会把 `HTTP_PROXY` 当隧道代理，
  启动前必须清空（`appstart.py` 已代劳）。
- 服务器 `62.234.117.149`：动 nginx 前备份 `/etc/nginx/conf.d/`，只新增、不动已有站点
  （notes / qinjie / cookbook 在跑）。
- `start.py`（0.0.0.0:8000，PATH python）、`start_backend.ps1`（8010，--reload）、
  `openstart.py`（旧 Cloudflare 隧道）都是备用/调试，别和 8000 隧道混。

## 五、产品结构（改动前先认这一层）

- 阶段 8 个：`product-analyze` `novel-analyze` `develop` `write` `assets` `storyboard`
  `image-prompts` `video-prompts`，注册表在 `app/app/skills.py`。
- 文档即数据库：`剧本.md` `视觉设定.md` `分镜.md` `图片提示词.md` `视频提示词.md` `剪辑单.md`，
  ID 跨文档对齐（`SHOT-*` `MOTION-*` `REF-*` `LOCK-*` `GROUP-*`）。
- 门禁 `app/app/checker.py`：调 vendor `creator_markdown_check.py`，再叠加民宿/漫剧/商品三套规则。
- 两套「技能」别混：
  - 工作台运行时技能：`vendor/drama-skills/skills/<name>/SKILL.md` + `references/`，由 `skills.py` 加载；
  - DSH agent 技能：`.dsh/skills/<name>/SKILL.md`（项目级）或 `C:\Users\Alger\.dsh\skills\`（用户级）。
- `JOBS` 已落 `app/data/jobs.db`（重启不再丢任务；SSE `events` 仍只活内存）。

## 六、工具选择（DSH）

- 读大文件用 `read_range`，别整文件读；找文件 `glob`，搜内容 `grep`。
- 跑命令用 `pwsh` + `workdir`，不要 `cd`。
- `F:\AItool\deepseek\resources\app.asar`（209MB）**禁止全文 grep/Select-String**，会卡住转后台；
  查 DSH 行为加载 skill `dsh-doc`。
- 规划多步用 `todo_write`；独立调研可丢 `subagent`。
- git 操作规则见第八节（**必读，优先级仅次于第二节**）。
- **要回滚先查 `VERSIONS.md`**：8 个里程碑 tag（`v0.1-m0-init` … `v0.8-dsh`）都在那里，
  含每个 tag 的 sha、日期、内容说明与事故记录。`git tag -l -n9` 也能一行看全。

## 七、已作废 / 别重复做

- `JOBS` 全内存（已由 `jobs.py` + `jobs.db` 解决）。
- 「根 `index.html` → `build_web.py` 生成产物」老链路已删除，不要重建。
- 旧文档写的 `index.html` 函数基线 41 是错的，实测 **42**。

## 八、git 操作规则（**第二优先级**，2026-12-12 起生效）

### 8.1 唯一的最高目标

**任何一次改动都必须能回滚到错误发生之前。**
优先级高于「提交得整齐」「历史好看」「省事」。

### 8.2 铁律：不许覆盖别人未提交的改动

这个仓库**可能同时有多个窗口/会话在改同一批文件**。曾经发生过：自动提交把另一窗口
已落盘的修改覆盖掉。根因只有两种，两种都必须防：

| 成因 | 怎么发生的 | 怎么防 |
|---|---|---|
| **A. 陈旧缓冲整文件重写** | 会话开始时 `read` 了文件 → 另一窗口改了 → 本会话用旧内容 `write` 整个文件 → 别人的改动消失 | **改前 10 秒内重读**；能用 `edit` 就不用 `write` |
| **B. 静默丢弃工作区** | `git checkout -- <file>`、`git restore`、`git stash` 会把别人未提交的改动无声吃掉，**且不进 reflog** | **平时一律禁用**，见 8.4 |

### 8.3 改文件前的强制动作（成因 A）

1. **改之前必须重读**：距上次读超过 10 秒、或不确定期间有没有人改过，就再读一次。
2. **优先 `edit` 精确锚点**，只有新建文件或整文件替换才用 `write`。
3. **用 `write` 前必须先 `read`** 当前内容，确认没有自己不认识的改动。
   发现内容里出现「我没写过的东西」= 别人正在改这个文件 → **停下来问，不要覆盖**。
4. 改完立刻 `git diff --stat`，删行数明显大于预期就立刻停下报告。

### 8.4 明令禁止的 git 命令（成因 B）

以下命令会**静默丢弃工作区未提交内容，而且不留 reflog**，平时一律不许用：

```
git checkout -- <文件>        git checkout .
git restore <文件>            git restore .
git reset --hard              git clean -fd / -fdx
git stash                     git stash pop / drop
```

**允许的替代做法**：

| 想做什么 | 用这个 |
|---|---|
| 撤掉自己刚改坏的文件 | `git diff <文件>` 先看，再 `edit` 改回去；或 `git show HEAD:<文件> > 临时文件` 对照 |
| 想要干净的回滚点 | `git commit` 一个新提交（提交是可回滚的，丢弃是不可回滚的） |
| 想看某个文件历史版本 | `git show <sha>:<路径>`，只读，不碰工作区 |

**只有一种情况允许 `reset --hard`**：用户明确说「丢掉这些改动」，且我先把
`git stash create` 或 `git diff > 备份.patch` 存了底，并报出备份路径。

### 8.5 提交频率：由我判断，按这个节奏

**每次「一个可独立回滚的完整改动」结束就提交一次**，不等用户发话。判定标准：

- ✅ **该提交**：修了一个 bug、加了一个功能、改了一组配置、写完一份文档、接上一处 refs
- ✅ **该提交**：一次会话里做完的连续小改，收尾时合并成一个提交
- ❌ **不该提交**：改到一半、语法没过、测试不过、还在试错
- ❌ **不该提交**：把「修 A」和「重构 B」混在一个提交里

**提交前必须全绿**（任一失败就不提交，先修）：

```
node --check app\web\adapter.js          # 动了前端才跑
pytest app/tests -q                      # 动了后端才跑
python -m py_compile <改动的 py 文件>
```

**提交粒度**：一个提交只说一件事，文件数尽量 ≤ 5；超过就是该拆。

### 8.6 提交前必做的并发检查

```powershell
cd F:\AItool\aivideo
git status --porcelain          # 预期只有我这次要提交的项
git diff --stat                 # 核对改动范围
```

- `git status` 里出现**我没碰过**的条目 → 别人正在改 → **先问，不要 `git add -A`**。
- **禁止 `git add -A` / `git add .`**，一律显式列文件名。
  （这一条直接堵死「把别人改动顺手提交进去」）

### 8.7 本地优先：默认不 push

你要的是**本地 git 管理**，所以：

- **默认只 `commit`，不 `push`**。本地提交已经满足「随时回滚」。
- 只有用户明说「推」才 `git push origin main`。
- push 前先 `git fetch origin && git log --oneline origin/main..main` 确认领先几个。

### 8.8 提交被拒 / 有冲突时

`commit` 因 index 锁失败、或 `push` 被拒时：

- **不要** `reset --hard`、**不要** `git checkout .` 去「清干净再试」——那会吃掉别人的改动。
- 先 `git status` 看清状态，报告给我，由我决定。

### 8.9 一句话总结

> **提交随便提，丢弃一律禁。**
> 提交是最强的后悔药；`checkout` / `reset --hard` / `stash` 是最强的后悔药清除器。

### 8.10 tag 与版本记录

- 打到 tag 上的点 = **能确认可回滚的稳定点**。现有 8 个，清单在 `VERSIONS.md`。
- 打 tag 必须带附注（`git tag -a`），不要轻量 tag——轻量 tag 没有说明，等于没写。
- 打 tag 的时机：功能完整可用、上线前、大重构前后。改到一半/测试不过时**不打**。
- **每次打 tag 必须同步更新 `VERSIONS.md`**，否则下次没人知道这个 tag 是什么。

### 8.11 分支与环境规则（2026-12-17 起生效，系统已上线给别人用）

- **目录/端口**：`F:\AItool\aivideo` = 线上，`main` 分支，8000 端口；
  `F:\AItool\aivideo-dev` = 测试，`dev` 分支（git worktree 共用仓库），8001 端口，
  双击 `启动测试8001.bat` 启动。两边数据目录独立（app/data、projects），互不污染；
  测试目录共用线上 venv 与 SenseVoice 模型（环境变量指向线上 app/models）。
- **main = 线上稳定版**：只接受合并，禁止直接在 main 上改代码/提交日常开发。
- **dev = 日常开发**：新功能、改 UI、修普通 bug 都在 aivideo-dev 的 dev 分支做，
  8001 验证 + 全量测试通过后才合并到 main。dev 可正常 commit/push。
- **hotfix**：线上紧急 bug 从 main 拉 `hotfix/<简述>` 分支修，修完合并回 main 并同步回 dev。
- **发布**：合并 dev→main 后打 annotated 标签（如 `v2026.12.17-1`，同步更新 VERSIONS.md），
  线上目录拉取后重启 8000，避开使用高峰，发布前备份数据目录。
- **回滚**：线上出问题回滚到上一个发布标签，几分钟恢复；不许用 reset --hard 清理（见 8.4），
  回滚用 revert 或切回标签版本部署。
- 8.5/8.6 提交规则在 dev 同样适用；8.7「默认不 push」对 dev 放宽为可 push dev，
  push main 仍只在发布合并时。

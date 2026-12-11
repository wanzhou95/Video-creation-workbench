# AGENTS.md · AI 视频与漫剧工作台

> DSH 自动注入的工作区指令。**新规矩写这里**，不要再写 `.workbuddy/memory/`。
> 完整交接见 `新窗口交接说明-2026-12-11.md`；长期记忆（只读参考）在 `.workbuddy/memory/`。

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
  2. 函数清单：`adapter.js` 顶层 **29** 个、`index.html` **42** 个，数量对不上就是改坏了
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
- 不要替用户 `git commit` / `push`，除非他明说。

## 七、已作废 / 别重复做

- `JOBS` 全内存（已由 `jobs.py` + `jobs.db` 解决）。
- 「根 `index.html` → `build_web.py` 生成产物」老链路已删除，不要重建。
- 旧文档写的 `index.html` 函数基线 41 是错的，实测 **42**。

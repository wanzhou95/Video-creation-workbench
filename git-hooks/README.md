# git hooks · 并发与安全硬性保障

AGENTS.md 第八节的条款靠自觉，这里靠机器。启用一次，对所有窗口所有会话生效
（包括任何自动化脚本、IDE 插件、其他 agent）。

## 启用（每个 clone 做一次）

在仓库根目录执行：

```powershell
cd F:\AItool\aivideo
git config core.hooksPath git-hooks
```

验证：

```powershell
git config --get core.hooksPath     # 应输出 git-hooks
```

撤销：

```powershell
git config --unset core.hooksPath
```

## pre-commit 拦什么

| # | 检查 | 为什么 |
|---|---|---|
| 1 | 未解决的冲突标记 `<<<<<<<` | 半成品不能入库 |
| 2 | 单次提交 **> 50 文件** | 这是 `git add -A` / `git add .` 的典型特征——**正是覆盖别人改动的成因** |
| 3 | `.env` / `*.pem` / `*.key` / `id_rsa*` / `*frp-token*`，以及正文里 24 位以上的疑似硬编码密钥 | 密钥不入库 |
| 4 | 暂存区 `.py` 的语法（`py_compile`） | 语法错不进历史 |
| 5 | 改了 `app/web/adapter.js` 时跑 `node --check` | 前端大文件的基本体检 |

## 拜过钩子的正确方式

确需整批入库（例如初次导入 `vendor` 素材、`动画创作_提示词全集/` 这类 111 文件的目录）：

```powershell
git commit --no-verify -F 消息文件
```

**用之前必须在提交信息里写清为什么要绕过**，方便日后追查。

## 钩子做不到的事（必须人工守）

钩子**发现不了**「这次暂存的文件里混进了别人刚做的修改」——
那需要知道「哪些文件是我碰过的」，只有发起改动的会话自己知道。

所以 AGENTS.md 8.6 那条是硬约束：**禁止 `git add -A` / `git add .`，一律显式列文件名**。
钩子的 50 文件上限只是兜底拦截，不是许可。

# mygit

<p align="center">
  <img src="docs/assets/mygit-mark.svg" width="112" alt="mygit logo">
</p>

<p align="center">
  <strong>从零实现的迷你 Git + 本地 Web 可视化</strong><br>
  用 Python 标准库写出 blob / tree / commit / refs / index / diff；再用 React 把 <code>.git</code> 的内部画出来。
</p>

<p align="center">
  <a href="#为什么做-mygit">为什么做</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#cli-与真实-git-互操作">CLI 与互操作</a> ·
  <a href="#web-可视化">Web 可视化</a> ·
  <a href="#测试与验收">测试与验收</a> ·
  <a href="#设计取舍与限制">设计取舍</a> ·
  <a href="docs/internals.md">Git 原理笔记</a>
</p>

> 对象、引用、tree、commit 与真实 Git 格式兼容：**用 `mygit` 创建的仓库，真实 `git` 能 `log` / `cat-file` / `show` / `diff` / `fsck`。**
> 没有第三方 Python 依赖；前端纯本地构建，不加载任何 CDN / 在线字体 / 外链资源。

---

## 为什么做 mygit

用 Git 很多年，可能从没打开过 `.git/objects`。这个项目把 Git 最核心的部分用不到 3000 行 Python 重写一遍：

- **对象系统**：内容寻址、`blob` / `tree` / `commit` / `tag`、zlib 压缩，真实 Git 能读；
- **引用系统**：`HEAD`、分支、标签、`packed-refs`、detached HEAD；
- **暂存区与提交流程**：`add` → `commit` → `log`，以及 `status`、`branch`、`checkout`、`diff`；
- **读取真实仓库**：loose objects + **packfile**（`.idx` v2、OFS_DELTA / REF_DELTA）+ packed-refs + linked worktree + bare 仓库；
- **Web 可视化**：提交图（含 merge 分叉）、提交详情与 diff、文件树/对象浏览。

它**不是** Git 的替代品，也**不是** GitHub 客户端：不联网、不 push/pull、不实现 merge/rebase。它是一个「把 Git 内部打开来看」的学习型项目 + 一个真能用的本地历史查看器。

## 演示

**提交图**：merge 分叉、分支/HEAD 徽标、提交列表与仓库概览。

![提交图](docs/assets/screenshot-graph.png)

**提交详情与 diff**：文件变更列表、unified diff 着色、父提交/树入口，支持 merge 提交。

![提交详情](docs/assets/screenshot-commit.png)

**文件树与对象浏览**：从任意 commit/分支/HEAD 浏览目录，点文件查看对象信息（类型 / hash / 大小）和带行号的内容。

![文件树与对象浏览](docs/assets/screenshot-tree.png)

> 截图由真实运行中的 `mygit web --repo <本仓库>` 渲染（headless Chrome 截取），展示的正是本仓库自己的提交历史。

## 快速开始

**环境**：Python ≥ 3.10（实测 3.15）、Node.js ≥ 20 + npm（实测 Node 26 / npm 11；仅构建前端需要）。

```powershell
git clone <你的仓库地址> mygit
cd mygit

# 1) 构建前端（只需一次；产物在 frontend/dist）
cd frontend
npm install
npm run build
cd ..

# 2) 启动本地可视化（默认 http://127.0.0.1:8765/，自动打开浏览器）
.\mygit.cmd web --repo .
# 或：cd backend; python -m mygit web --repo ..
```

macOS / Linux：

```bash
git clone <你的仓库地址> mygit && cd mygit
(cd frontend && npm install && npm run build)
./mygit web --repo .        # 或：cd backend && python3 -m mygit web --repo ..
```

可选：安装成命令行工具，之后可像 `git` 一样直接敲 `mygit`：

```powershell
python -m pip install -e .
mygit web --repo .
```

> 也可以直接查看**任意真实 Git 仓库**（包括已经 `git gc` 打包过的）：
> `.\mygit.cmd web --repo D:\some\repo`。
> 常用参数：`--host 127.0.0.1`、`--port 8765`、`--no-open`、`--frontend <dist 目录>`。

### 前端开发模式

```powershell
# 终端 A：后端（端口 8765）
cd backend; python -m mygit web --repo .. --no-open

# 终端 B：Vite dev server（5173，/api 代理到 8765）
cd frontend; npm run dev
```

## CLI 与真实 Git 互操作

先看一个完整的小例子：

```powershell
New-Item -ItemType Directory demo | Out-Null
Set-Location demo

..\mygit.cmd init
Set-Content -Encoding ascii hello.txt 'hello'
..\mygit.cmd add .
..\mygit.cmd commit -m "first commit"
..\mygit.cmd log --oneline
```

然后让**真实 Git** 来验货：

```powershell
git log --oneline          # 5ad1391 first commit
git cat-file -p HEAD       # tree / author / committer / message
git show --stat HEAD       # 正常统计
git fsck                   # 无输出、退出码 0
```

这是因为 `mygit` 写出的 `.git` 完全遵循 Git 的对象与引用格式：`sha1("<type> <size>\0" + content)`、`.git/objects/xx/yyyy` zlib 压缩、tree 的 `mode name\0<20 字节 hash>`、commit 的 `tree / parent / author / committer` 头部、`refs/heads/*` 与 `HEAD`。

### 命令一览

| 命令 | 说明 |
|---|---|
| `mygit init [path]` | 初始化仓库（默认分支 `main`；拒绝覆盖已有 `.git`） |
| `mygit hash-object [-w] <file>` | 计算 blob 哈希；`-w` 写入对象库 |
| `mygit cat-file -t\|-p\|-s <object>` | 查看对象类型 / 内容 / 大小；支持 hash 前缀与 `HEAD`/分支/标签 |
| `mygit add <path>...` | 加入暂存区（支持目录递归、`.`、删除暂存） |
| `mygit status` | 工作区 / 暂存区 / HEAD 三方比较 |
| `mygit commit -m <msg> [--allow-empty]` | 生成 tree + commit，更新当前分支；支持多 `-m` |
| `mygit log [--oneline] [--graph] [-n N]` | 提交历史；`--graph` 显示分叉/合并 |
| `mygit branch [name]` | 列出分支 / 创建分支 |
| `mygit checkout [-b] <target>` | 切换分支或 commit（detached HEAD）；`-b` 创建并切换 |
| `mygit diff [--staged] [<rev>]` | 工作区↔暂存区 / HEAD↔暂存区 / 指定提交↔工作区 |
| `mygit web [--repo PATH] [--host H] [--port P] [--no-open]` | 启动本地只读可视化服务 |

**git 互操作速查**

| 真实 Git 命令 | 对 mygit 仓库是否可用 | 说明 |
|---|---|---|
| `git log` / `git log --all --graph` | ✅ | 读取 commit 链与分支 |
| `git cat-file -p` / `-t` | ✅ | 读取对象 |
| `git ls-tree` / `git show` / `git diff` | ✅ | 读取 tree / 提交 / 差异 |
| `git fsck` | ✅ | 校验对象格式、引用与树排序 |
| `git status` | ❌ | mygit 暂存区是 `.git/index.mygit.json`，不是真实 DIRC 二进制格式 |
| `git merge` / `git rebase` / `git push` | ❌ | v0.1 不实现写操作类命令 |

> `mygit` 按原始字节存取文件，不做 `core.autocrlf` 换行过滤；用 `git hash-object` 对 CRLF 文件交叉验证时请加 `--no-filters`，LF 文件则完全一致。
> 详细原理与设计取舍见 **[docs/internals.md](docs/internals.md)**。

## Web 可视化

启动后打开 `http://127.0.0.1:8765/`：

- **提交图 `/`**：DAG 泳道布局、merge 多父边、分支/标签/HEAD 徽标、分支切换、`limit` 50/100/200、`total`/`has_more`、空仓库引导；
- **提交详情 `/commit/:hash`**：作者/时间/父提交/refs、文件变更列表、默认选中第一个文件并加载 diff、binary/truncated 提示；merge 提交相对第一父提交；
- **文件树 `/tree/:rev?path=...`**：目录优先、面包屑、上一层、点击文件查看对象信息与带行号内容（binary 提示）；中文/空格路径正确编码；
- 顶栏可切换分支；支持浏览器前进/后退与**刷新直达**（后端 SPA 回退）；
- 只读浏览、API 相对路径 `/api`、无外部网络请求；深色开发者工具风格，响应式布局。

**架构**：`mygit web`（Python 标准库 `ThreadingHTTPServer`）托管 `frontend/dist` 并提供只读 JSON API；前端是 Vite + React + TypeScript 单页应用，提交图布局、diff 解析、路由均为纯函数并有单测。接口契约见 **[docs/api-contract.md](docs/api-contract.md)**（mock 数据在 [docs/api-mock.json](docs/api-mock.json)）。

## 项目结构

```text
mygit/
├─ backend/
│  ├─ mygit/
│  │  ├─ objects.py    # 哈希、loose/pack 读取、delta、tree/commit/tag 编解码、日期
│  │  ├─ refs.py       # HEAD、分支、标签、packed-refs、rev 解析、写引用
│  │  ├─ config.py     # 最小 git config 解析 + 提交身份
│  │  ├─ index.py      # 简化暂存区（.git/index.mygit.json）
│  │  ├─ diff.py       # 文本判定、unified diff、增删统计、截断
│  │  ├─ repo.py       # 仓库发现、图/详情/树/对象数据层、add/status/commit/branch/checkout/diff
│  │  ├─ web.py        # HTTP 服务、API 路由、静态资源/SPA 回退、CORS、错误格式
│  │  └─ cli.py        # argparse CLI 与输出格式
│  └─ tests/           # 58 个 unittest：对象/CLI/Web/packfile/worktree/bare
├─ frontend/           # Vite + React + TypeScript 可视化（114 个 Vitest 测试）
│  ├─ src/lib/         # graph / diff / router / format 纯函数
│  ├─ src/pages/       # CommitGraphPage / CommitDetailPage / TreePage
│  └─ src/api/         # 契约类型 + fetch 封装
├─ docs/
│  ├─ requirements.md  # v0.1 需求
│  ├─ api-contract.md  # Web API 契约（冻结）
│  ├─ api-mock.json    # 示例响应
│  ├─ internals.md     # Git 内部原理 + 实现笔记
│  └─ assets/          # logo + 截图
├─ scripts/check.ps1   # 一键：后端测试 + 前端 typecheck/test/build
├─ mygit.cmd / mygit   # 免安装启动脚本（Windows / POSIX）
├─ pyproject.toml      # 可选 pip install -e .
└─ LICENSE             # MIT
```

## 测试与验收

**后端 58 个测试**（`unittest`，零第三方依赖）：

```powershell
cd backend
python -m unittest discover -s tests -v
```

覆盖：对象哈希/编码与真实 `git` 对比、delta 还原、diff 统计与截断、CLI 全流程（add/status/commit/log/branch/checkout/diff/detached/空提交/错误态）、真实 Git 互操作（`log`/`cat-file`/`fsck`/`show`/`diff`/`ls-tree`，含 mygit 构造 merge commit）、Web API 每个端点与错误格式、静态资源/SPA/CORS/405、缺失 dist 的 503、空仓库、packed 真实仓库、annotated tag、linked worktree、bare 仓库、中文/空格路径。

**前端 114 个测试**（Vitest + Testing Library，全部 mock，不发真实网络请求）：

```powershell
cd frontend
npm run typecheck
npm test
npm run build
```

覆盖：提交图布局（线性/分叉/merge/复用泳道/截断悬空边）、分支切换与编码、提交详情默认选中/切换 diff、binary/空 patch/truncated/renamed、文件树导航/面包屑/中文空格路径、对象浏览、404/500/网络错误、空仓库、路由前进后退与可访问性。

**一键验收**：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\check.ps1
```

集成验收已实际执行：`mygit web --repo D:\mygit` 启动，浏览器（headless Chrome）真实访问提交图、提交详情、文件树并触发文件点击 / 分支切换 / 404 等交互，全部正常。

## 设计取舍与限制

| 能力 | v0.1 | 说明 |
|---|---|---|
| 对象/引用/tree/commit 格式 | ✅ 兼容真实 Git | `git log`/`cat-file`/`fsck`/`show`/`diff` 通过 |
| 读取 loose + packed 对象 | ✅ | pack `.idx` v2/v1、OFS_DELTA / REF_DELTA、packed-refs、worktree、bare |
| 创建 merge / rebase / cherry-pick | ❌ | 能读取并展示已有 merge；v0.1 不创建 |
| push / pull / fetch / remote / clone | ❌ | 纯本地只读工具，不联网 |
| packfile 写入 | ❌ | 写 loose objects；读取支持 pack |
| 重命名检测 | ❌ | 重命名报告为 `deleted` + `added`；前端两种都兼容 |
| submodule（gitlink） | ❌ | 读取时忽略 |
| `git status` 读 mygit 暂存区 | ❌ | 简化 JSON index；其余对象/引用/commit 完全兼容 |
| 非 UTF-8 路径/内容 | ⚠️ | 路径替换字符显示；内容按二进制兜底 |

更完整的兼容边界、packfile/delta 细节与后续路线见 [docs/internals.md](docs/internals.md)。

## 文档

- [docs/requirements.md](docs/requirements.md) — v0.1 需求与验收标准
- [docs/api-contract.md](docs/api-contract.md) — Web API 契约（端点、类型、错误格式、静态资源/SPA 约定）
- [docs/api-mock.json](docs/api-mock.json) — 接口示例响应
- [docs/internals.md](docs/internals.md) — Git 内部原理 + 本项目的实现笔记（推荐先读）
- [frontend/README.md](frontend/README.md) — 前端开发/测试说明、目录结构、API 假设

## 参考

- Pro Git（*Git Internals*：objects / refs / packfiles）
- *Write yourself a Git*（wyag）
- Git 文档：`Documentation/technical/pack-format.txt`、`Documentation/gitformat-index.txt`

## License

[MIT](LICENSE) © 2026 kirito

本项目为学习与个人项目用途，与 Git 官方、GitHub 无关联。

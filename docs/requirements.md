# mygit · v0.1 需求文档

> 项目定位：从零实现的迷你 Git，附本地 Web 可视化。面向学习与作品集：
> 代码要真的能跑，仓库要能被真实 `git` 读懂，可视化要能直接看提交历史。

## 1. 目标与非目标

### v0.1 目标

1. **可用的 CLI**：`mygit` 实现 Git 核心闭环，且对象/引用格式与真实 Git 兼容。
2. **真实 Git 互操作**：用 `mygit` 创建的仓库，真实 `git log` / `git cat-file` / `git fsck` 能读懂。
3. **本地 Web 可视化**：`mygit web` 启动本地服务，浏览器查看提交图、提交详情与 diff、文件树与对象内容。
4. **工程完整**：后端与前端均有自动化测试、README、原理文档、MIT License、v0.1 Release。

### 非目标（v0.1 不做）

- 不做 merge / rebase / cherry-pick / stash / tag 创建。
- 不做 push / pull / fetch / remote / clone。
- 不做 packfile **写入**、submodule；不读取 `.gitignore`（`add` 会把除 `.git` 外的工作区文件纳入，无忽略规则）。
- 不追求 `.git/index` 二进制格式兼容（`git status` 不要求读懂 mygit 的暂存区）。
- 不做写接口、登录鉴权、多人协作、云端部署。
- 不依赖任何第三方 Python 运行时库；前端不依赖外部 CDN / 在线字体。

## 2. 仓库结构与写入范围

```
mygit/
├─ backend/                 # 后端（Python 标准库）
│  ├─ mygit/                # Python 包：CLI + Git 核心 + Web 服务
│  └─ tests/                # unittest 测试
├─ frontend/                # 前端（Vite + React + TypeScript）
├─ docs/                    # 需求、API 契约、mock、原理文档、logo
├─ README.md
├─ LICENSE
├─ pyproject.toml           # 打包/入口配置（可选安装）
└─ .gitignore
```

- 前端只允许修改 `frontend/`。
- 后端只允许修改 `backend/`。
- 根目录配置（README、LICENSE、pyproject、.gitignore、docs/）由集成方统一处理。

## 3. 后端需求（backend/）

### 3.1 CLI 命令

| 命令 | 说明 |
|---|---|
| `mygit init [path]` | 初始化仓库（`.git/`），拒绝覆盖已有 `.git` |
| `mygit hash-object [-w] <file>` | 计算 blob 哈希；`-w` 写入对象库 |
| `mygit cat-file -t\|-p\|-s <object>` | 查看对象类型 / 内容 / 大小；支持 hash 前缀与 `HEAD`/分支/标签（annotated tag 返回 tag 对象本身）；blob 原始字节输出 |
| `mygit add <path>...` | 把文件加入暂存区（简化 index 即可）；缺少专用 index 时从 HEAD tree 建立基准；`add .` / 目录 pathspec 同时暂存已删除的已跟踪文件 |
| `mygit status` | 显示工作区/暂存区/HEAD 的差异 |
| `mygit commit -m <msg>` | 用暂存区生成 tree + commit，更新当前分支 |
| `mygit log [--oneline] [--graph]` | 沿 parent 输出提交历史 |
| `mygit branch [name]` / `mygit checkout [-b] <name\|hash>` | 分支与切换；存在 staged/unstaged 修改时拒绝切换，不覆盖本地修改；拒绝非法 tree/index 路径和逃逸工作区的符号链接父目录 |
| `mygit diff [--staged] [<rev>]` | 工作区/暂存区/提交之间的差异（含 mode-only 与末尾换行变化） |
| `mygit web [--repo PATH] [--host H] [--port P] [--no-open] [--allow-origin ORIGIN]...` | 启动可视化服务（只读）；默认不发送 CORS 头，`--allow-origin` 可配置精确来源白名单 |

### 3.2 兼容性要求

- 对象：`blob` / `tree` / `commit`，SHA-1 内容寻址，`zlib` 压缩，存于 `.git/objects/xx/yyyy...`。
- 引用：`.git/HEAD`、`.git/refs/heads/*`；读取时兼容 `packed-refs`、松散引用、detached HEAD。
- `mygit` 仓库创建后：`git log`、`git cat-file -p`、`git fsck` 必须可用。
- 暂存区允许自定义格式（如 `.git/index.mygit.json`），不要求真实 Git 读取；该文件缺失时以 HEAD tree 为内存基准，但不读取真实 Git 已暂存的修改。HEAD 含 submodule/gitlink 时明确拒绝初始化，不生成不完整快照。
- **只读浏览**真实 Git 仓库时，必须支持：
  - loose objects；
  - packfile（`.idx` v2 + `.pack`，含 OFS_DELTA / REF_DELTA）；
  - `packed-refs`、annotated tag 解引用；
  - `.git` 为文件（`gitdir: ...`，worktree/submodule）的情况；
  - 裸仓库（`is_bare: true`）。
- 核心 Git 逻辑不得调用真实 `git` 子进程；真实 `git` 只允许用于测试中的交叉验证。

### 3.3 Web 服务

- 默认监听 `127.0.0.1:8765`，可用 `--host` / `--port` 覆盖；`--repo` 默认当前目录。
- 静态资源：托管 `frontend/dist`；非 `/api/*` GET 找不到静态文件时回退 `index.html`（SPA 路由）。
- API：只读 GET JSON，详见 `docs/api-contract.md`；所有请求校验本机 Host 与绑定端口，除 `/api/session` 引导端点外要求每进程随机 `X-Mygit-Token`。
- CORS：默认不发送任何 CORS 头（同源页面与 Vite 代理不需要）；仅当通过 `--allow-origin` 或 `MYGIT_CORS_ORIGINS` 配置了精确来源白名单且请求 `Origin` 命中时，才回显该来源。
- 启动失败（路径不是 Git 仓库、端口占用、frontend/dist 不存在）要有清晰报错。
- 未执行 `npm run build` 时，`/` 给出可读提示（例如“请先构建前端：cd frontend && npm run build”），API 仍可用。

## 4. 前端需求（frontend/）

### 4.1 技术栈与交付

- Vite + React + TypeScript（如选其他方案需保证同样的构建/测试能力）。
- 仅使用相对路径 `/api` 调用接口，禁止硬编码 host/port。
- 不引用外部 CDN、在线字体、外部图片；所有资源本地化。
- 交付：`frontend/src/**`、`frontend/package.json`、`package-lock.json`、`vite.config.ts`、测试、`frontend/README.md`。
- 脚本必须包含：`dev`、`build`、`test`（非 watch，退出码 0）、`typecheck`。
- 产物：`frontend/dist/index.html` 及静态资源。
- 开发代理：`npm run dev` 时 `/api` 代理到 `http://127.0.0.1:8765` 并改写为合法后端 Host；无服务端注入 meta 时先从同源 `/api/session` 获取 token，再随所有 API 请求发送 `X-Mygit-Token`。
- 可选 logo：`docs/assets/mygit-mark.svg`（可复制到 `frontend/public/` 或内联）。

### 4.2 页面与交互

路由（History API，刷新/直达可用）：

| 路由 | 页面 |
|---|---|
| `/` | 提交图（默认） |
| `/commit/:hash` | 提交详情 + 文件 diff |
| `/tree/:rev`，可选 `?path=dir` | 文件树 + 对象/文件内容浏览 |

**全局**

- 顶栏：mygit 标识、仓库名、HEAD 状态（分支@短 hash 或 detached）、分支切换下拉、导航（提交图 / 文件树）。
- 深浅色不做硬性要求；默认深色开发者工具风格，信息密度高、层次清晰。
- 所有接口请求都要有：加载态、错误态（展示 `error.message` + 重试）、空态；不白屏。
- 响应式：≥1280 宽屏完整三栏/两栏；≥768 可用；窄屏不横向溢出。
- 基本可访问性：语义化元素、可见焦点、图标按钮有 `aria-label`，键盘可达。

**提交图 `/`**

- 展示当前分支（或 HEAD）的提交 DAG：节点、父子边、merge 多父边、分支/标签徽标、HEAD 标记。
- 提交列表：短 hash、subject、作者、日期；点击节点或列表项进入 `/commit/:hash`。
- 父提交不在当前返回列表时不得崩溃；不画断边。
- 分支切换（来自 `/api/repo` 的 branches）；`limit` 可切换（如 50/100/200），显示 `total` 与 `has_more` 提示。
- 侧栏/概览：仓库路径、HEAD、分支列表、标签、提交总数、加载的提交数。
- 空仓库（无提交）展示引导文案（`mygit init` / `add` / `commit`）。
- 提交图布局算法应为纯函数，可单测（至少覆盖线性、分叉、merge 三种情况）。

**提交详情 `/commit/:hash`**

- 头部：subject、完整 message、作者/邮箱、作者时间、提交时间、完整 hash、父提交链接、refs 徽标、“浏览该提交文件树”入口。
- 文件变更列表：状态徽标（added/modified/deleted/renamed）、路径、+/− 行数；点击文件请求 diff 并展示。
- 默认选中第一个文件；选中项有明确高亮；切换文件有加载态。
- Diff 渲染：unified diff；新增行绿、删除行红、hunk 头区别显示；空 patch、binary、truncated 有对应提示。
- `404`/无效 hash：显示“未找到提交”，可返回提交图。
- 父提交可点击跳转 `/commit/<parent>`。

**文件树 `/tree/:rev`**

- 从任意 rev（HEAD/分支/提交 hash）浏览目录；`?path=` 表示当前目录；面包屑可返回上级；点击目录更新 URL 并加载；浏览器前进/后退可用。
- 条目展示：类型（目录/文件）、名称、mode、短 hash、大小；目录优先。
- 点击文件调用 `/api/objects/{hash}`：文本显示带行号内容与对象信息（类型/大小/hash）；binary 显示“二进制文件”；truncated 显示截断提示。
- 提交详情里的“浏览文件树”进入 `/tree/<commit hash>`。
- 路径含中文/空格时，URL 与请求参数正确编码。
- 空目录、路径不存在、rev 不存在、对象读取失败均有清晰提示。

### 4.3 视觉建议

- 深色 GitHub 风格：背景 `#0d1117`、面板 `#161b22`、边框 `#30363d`、正文 `#e6edf3`、次要文字 `#8b949e`、强调蓝 `#58a6ff`、新增绿 `#3fb950`、删除红 `#f85149`、警告黄 `#d29922`。
- 字体：系统无衬线 + 等宽（hash/diff/代码）；不加载网络字体。
- 有明确的产品感：品牌区、状态徽标、图例（HEAD/分支/标签）、悬停与选中反馈；不要默认浏览器样式。

### 4.4 验收命令（在 `D:\mygit` 下）

```powershell
cd frontend
npm install
npm run typecheck
npm test
npm run build
# 必须生成 frontend/dist/index.html
```

测试禁止访问真实网络：`fetch` 用 mock 或 fixtures（可参考 `docs/api-mock.json`）。

## 5. 后端验收（在 `D:\mygit\backend` 下）

```powershell
python -m unittest discover -s tests -v
```

覆盖：对象哈希与真实 `git` 一致性、add/commit/log、branch/checkout/diff、真实 `git` 交叉验证、Web API 每个端点（含错误格式）、静态文件与 SPA 回退、packfile/packed-refs 读取、CLI 冒烟。

## 6. 集成验收

1. `python -m mygit web --repo D:\mygit --port 8765`（在 `backend` 下或安装后）启动。
2. 浏览器访问 `http://127.0.0.1:8765/`：提交图、提交详情、文件树、diff 全部可用。
3. 打开一个真实 Git 仓库（`--repo` 指向已 gc 的仓库）同样可用。
4. 接口字段与 `docs/api-contract.md` 一致；错误格式一致。
5. 两边测试与前端构建全绿；`git log --oneline` 查看我的提交历史完整。

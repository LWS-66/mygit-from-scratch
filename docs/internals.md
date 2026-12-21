# Git 内部原理 · mygit 实现笔记

> 这份文档解释 `mygit` 在做什么、为什么这样做，以及它与真实 Git 的兼容边界。
> 读完后你应该能回答：一个 commit 是怎么被"算"出来的？分支到底是什么？为什么改一行代码只影响那一行？

## 1. 一切皆对象：内容寻址

Git 不保存"文件的差异"，它保存**完整快照**，并把快照拆成四种对象：

| 类型 | 内容 | 说明 |
|---|---|---|
| `blob` | 文件内容字节 | 不包含文件名、权限、路径 |
| `tree` | 目录清单 | 每项：`mode name\0<20 字节 hash>` |
| `commit` | 一次提交 | 根 tree、父提交、作者/提交者、时间、说明 |
| `tag` | 带注释的标签 | 指向某个对象（通常是一个 commit） |

对象的地址就是内容的 SHA-1：

```text
hash = sha1( "<type> <byte-size>\0" + content )
```

例如 `hello world\n` 的 blob 哈希是 `3b18e512dba79e4c8300dd08aeb37f8e728b8dad`——与 `git hash-object` 完全一致。
`mygit` 把对象用 zlib 压缩后写到 `.git/objects/ab/cdef...`（前 2 位做目录，后 38 位做文件名）。

由此得到三个重要性质：

1. **内容相同 → 哈希相同**，天然去重；同一个文件在两个提交里只存一份。
2. **任何改动都会改变哈希**，且哈希"包含"了它引用的所有内容，无法悄悄篡改历史。
3. **对象不可变**：写入后不修改，只新增。

## 2. 一次 commit 发生了什么

`mygit` 的暂存区是 `.git/index.mygit.json`（简化设计，见 §5）。执行：

```text
$ mygit add src/a.py
  读取文件 → 计算 blob 哈希 → 写对象 → 在 index 里记下 (path, mode, hash)

$ mygit commit -m "feat: update a.py"
  1. 把 index 的扁平路径列表组装成嵌套目录，自底向上写 tree 对象；
  2. 生成 commit 对象：
       tree <tree-hash>
       parent <parent-hash>          ← 根提交没有
       author kirito <mail> 1797661800 +0800
       committer kirito <mail> 1797661800 +0800
       <空行>
       feat: update a.py
  3. 移动当前分支引用：.git/refs/heads/main = <commit-hash>
  4. HEAD 仍然指向 refs/heads/main
```

```
工作区文件
   │ add：读内容、算哈希、写 blob
   ▼
index（暂存清单：path → mode + blob hash）
   │ commit：组装目录、写 tree、写 commit
   ▼
tree ──► blob / 子 tree
   ▲
commit ──► parent commit（链/图）
   ▲
refs/heads/main（分支就是一张写着 commit hash 的便签）
   ▲
HEAD（ref: refs/heads/main 或直接一个 commit hash）
```

### tree 的细节

tree 对象的每一项是：

```text
<mode> <name>\0<20 字节原始 hash>
```

- `mode`：`100644` 普通文件、`100755` 可执行文件、`120000` 符号链接、`40000` 目录；
- 排序：**按字节序**，目录项按 `name + "/"` 参与比较（所以 `App.tsx` 排在 `components/` 前面）；
- 子目录名指向一个 tree 对象的 hash，递归形成目录树。

`mygit` 从 index 构造 tree 时，会先检查"文件/目录路径冲突"（例如同时存在 `a` 和 `a/b`），然后递归写入对象。

### 为什么 `git fsck` 能通过

只要对象格式、引用格式、mode、排序都符合 Git 的约定，真实 Git 就会把 `mygit` 写的对象当作自己的对象。
补上 `.git/config`、`.git/HEAD`、`.git/refs/heads/main` 后，`git log`、`git cat-file`、`git show --stat`、`git diff`、`git ls-tree` 都能正常工作。
`git fsck` 还会检查对象引用完整性、tree 排序与 mode，通过它说明我们的格式是干净的。

> 注意：`mygit` 按**原始字节**存取文件，不做 `core.autocrlf` 换行过滤。若用真实 Git 的 `git hash-object` 交叉验证 CRLF 文件，请加 `--no-filters`；LF 文件则完全一致。

## 3. 分支、HEAD 与提交图

- **分支** = `.git/refs/heads/<name>` 文件里的一行 commit hash。创建分支就是复制这个 hash；删除分支就是删文件。
- **HEAD** 在 `.git/HEAD`：
  - `ref: refs/heads/main` → 当前在 `main` 分支；
  - 40 位 hash → detached HEAD（直接指向某个提交）。
- **tag**：`refs/tags/<name>` 可以直接指向 commit（轻量标签），也可以指向一个 `tag` 对象（annotated tag，带说明/签名）。展示与解析时需要 peel 到 commit。
- **packed-refs**：Git 会把引用打包进 `.git/packed-refs`，松散引用优先于打包引用。
- **merge commit** 有多个 `parent`；`parents[0]` 是第一父提交（通常是被合并到的分支）。
- **提交图**是一个 DAG。`mygit web` 的 `/api/commits` 按拓扑序返回（子提交一定出现在父提交之前），前端据此计算 lane、画分叉和合并边。

```text
        c8  Merge branch 'feature'   (parents: c5, c6)
       /  \
     c5    c6   (feature)
      |    /
     c4  /
      | /
     c3
      |
     c2
      |
     c1
```

`mygit` 创建提交时会更新 `refs/heads/<branch>`；如果 HEAD 是 detached，则直接写 `.git/HEAD`。`mygit` v0.1 不创建 merge，但能正确读取和展示真实 Git 产生的合并提交。

## 4. 读取真实 Git 仓库

`mygit web --repo <path>` 不只会读自己创建的仓库；它按 Git 的磁盘格式解析真实仓库：

- **loose objects**：`.git/objects/xx/yyyy`，zlib 解压；
- **packfile**：`objects/pack/*.idx` + `*.pack`
  - 解析 `.idx`（v2，兼容 v1）得到 hash → offset；
  - 读取 pack 头部（类型 + 变长大小）；支持 `OFS_DELTA`（相对偏移）与 `REF_DELTA`（引用 base hash）；
  - 递归还原 delta（copy / insert 指令），并缓存已读对象；
- **packed-refs**、松散引用、annotated tag peel；
- **`.git` 文件**（`gitdir: ...`，用于 linked worktree / submodule）和 **`commondir`**（worktree 共享主仓库的 objects/refs，HEAD 独立）；
- **bare 仓库**（`--repo` 指向裸仓库时 `is_bare: true`）。

测试里用 `git gc --aggressive` 强制打包，再验证 `mygit` 能读出所有提交、blob、tree（见 `backend/tests/test_pack.py`）。

## 5. 暂存区：为什么不用真实 `.git/index`

真实 Git 的 `.git/index` 是二进制 DIRC 格式（每个条目含 ctime/mtime/dev/ino/mode/uid/gid/size、20 字节 hash、flags、路径、padding，末尾有校验和）。
它实现起来并不难，但容易在时间戳/大小字段上踩坑，且 v0.1 的交互价值主要不在"让真实 `git status` 认识我们的暂存区"。

因此 v0.1 选择：

- 暂存区保存在 `.git/index.mygit.json`（`{path, mode, hash}` 列表）；
- `add`/`status`/`commit`/`diff` 都由 `mygit` 自己读写它；
- 已有 Git 仓库缺少该文件时，从 HEAD tree 建立**内存基准**；首次 `add`/`commit`/`checkout` 不会把“文件不存在”误解成空暂存区。基准只在后续写操作时保存；显式存在的空 JSON index 仍表示空暂存区。HEAD 含 submodule/gitlink 时明确拒绝初始化，不静默丢弃引用。真实 Git 的二进制 index 和其中已暂存的修改不会被读取；
- **不承诺** `git status` 能读懂 `mygit` 的暂存区；但 commit、tree、refs 完全兼容，真实 Git 的只读命令（`log`、`cat-file`、`show`、`diff`、`fsck`）都可以用；
- 未来若要对齐 DIRC，只需替换 `backend/mygit/index.py`，上层命令不变。

这是一次有意的取舍：**先把"对象模型"这条主线的兼容性做扎实**，而不是一开始就陷入二进制索引格式的细节。

## 6. `status` 与 `diff` 的比较模型

`mygit status` 做三方比较：

| 比较 | 含义 |
|---|---|
| HEAD tree ↔ index | 已暂存的变更（staged：added / modified / deleted） |
| index ↔ 工作区 | 未暂存的变更（modified / deleted）+ untracked 文件 |

`mygit diff` 有三个视图：

- `mygit diff`：index ↔ 工作区；
- `mygit diff --staged`：HEAD ↔ index；
- `mygit diff <rev>`：指定提交 ↔ 工作区。

实现上不直接对文件做 `diff`，而是先**把 tree 拍平成 `path → (mode, blob hash)` 的 map**，对比两边的 map 找出新增/删除/修改的路径，再读取对应 blob 生成 unified diff。
这样天然支持任意子目录、嵌套树和重命名前的"删除+新增"表达。

差异生成细节（`backend/mygit/diff.py`）：

- 文本判定：合法 UTF-8 且不含 NUL 字节；否则按二进制处理（`binary: true`，`patch: ""`，增删行数为 0）；
- 用 `difflib.unified_diff` 生成标准 `diff --git` / `---` / `+++` / `@@` 文本；文本行按 `splitlines(keepends=True)` 保留行尾；
- 仅 mode 变化（内容相同，如 `100644` → `100755`）也视为 modified：patch 输出 `diff --git` + `old mode` / `new mode`，不含 hunk，增删行数为 0；
- 文件末尾缺少换行时，按 Git 习惯在对应 `-` / `+` 行后输出 `\ No newline at end of file`；
- 增删行数从 hunk 中统计（不把 `---` / `+++` 文件头或 `\ No newline` 行误算成删除/新增）；
- `patch` 超过 200,000 字节时截断（`truncated: true`），统计值仍为完整值；
- 根提交与空树比较（全部 added）；merge 提交与**第一父提交**比较；
- 不做重命名检测（可选项）：重命名会表现为 `deleted` + `added`。前端两种都兼容。

## 7. Web 可视化架构

```
浏览器（React + Vite 构建产物 frontend/dist）
   │  fetch('/api/...')
   ▼
mygit web（Python 标准库 ThreadingHTTPServer，只读）
   ├─ /api/health /api/repo /api/commits /api/commits/{rev}
   ├─ /api/commits/{rev}/diff?path=... /api/tree/{rev}?path=... /api/objects/{hash}
   └─ 静态文件 + SPA 回退（/commit/...、/tree/... 刷新直达）
```

- **只读**：没有写接口；Web 只是"看"仓库，不会修改 `.git`。
- **同一份数据层**：Web API 与 CLI 共用 `backend/mygit/repo.py` 的解析逻辑，只有一套对象/引用读取代码。
- **API 契约**：见 [`docs/api-contract.md`](./api-contract.md)，前端/后端并行实现时以它为准；示例见 [`docs/api-mock.json`](./api-mock.json)。
- **静态资源**：`mygit web` 默认托管 `frontend/dist`；未构建时页面返回 503 提示（API 仍可用）。
- **前端路由**：`/` 提交图、`/commit/:hash` 提交详情、`/tree/:rev?path=...` 文件树；后端对无扩展名的非 API 路径回退 `index.html`。
- **提交图布局**：前端 `src/lib/graph.ts` 是纯函数——先按拓扑序给每个提交分配 lane，再**按每个父子关系生成一条直接边**（`from`/`to` 就是子提交与父提交节点，边从子节点坐标直接连到父节点坐标，跨多行画竖线或斜线汇入）；merge 的每个父提交各得一条边（`parentIndex` 0/1/…）。父提交不在当前 `limit` 列表内时标记 `dangling: true`，不绘制、不崩溃。

### 安全与边界

- 默认只监听 `127.0.0.1`（可通过 `--host` 改）；面向本机同源浏览，不替代公网多用户认证；
- **Host 校验**：所有 HTML、静态资源、API 请求只接受绑定端口的本机主机名/IP。外域、错误端口、userinfo、控制字符和畸形 Host 返回 `403`；静态/API 403 均不带 CORS 头，阻止恶意域名 DNS rebinding 后按同源读取；
- **每进程 API token**：`/api/session` 是唯一无需 token 的 API（仍需合法 Host）；其余 API `GET` 必须携带 `X-Mygit-Token`。`create_server` 每次生成新的随机 token；`mygit web` 在托管的 `index.html` 中注入 meta 并 `no-store`，Vite 开发页经 `changeOrigin` 代理从 `/api/session` 获取；带哈希的静态资源不包含 token；
- 静态文件只允许读取 `frontend/dist` 内路径，拒绝 `..`、`%2e%2e`、反斜杠、NUL；
- API 的 `path` 参数拒绝绝对路径与 `..`；
- 只接受 GET/OPTIONS；其他方法返回 405 JSON（带 `Allow: GET, OPTIONS`）；
- **CORS 默认关闭**：默认任何响应都不带 `Access-Control-Allow-Origin`，只允许同源页面（`mygit web` 托管的前端）或 Vite 开发代理访问；确需跨源时用 `--allow-origin ORIGIN`（可重复）或 `MYGIT_CORS_ORIGINS`（逗号分隔）配置**精确来源白名单**，仅命中时才回显该 `Origin` 并带 `Vary: Origin`，其它来源（含 `Origin: null` 与恶意站点）一律不带 CORS 头。

## 8. 与真实 Git 的兼容边界

| 能力 | v0.1 | 说明 |
|---|---|---|
| 对象/引用/tree/commit 格式 | ✅ 兼容 | `git log`/`cat-file`/`fsck`/`show`/`diff` 通过 |
| 读取 loose + packed 对象 | ✅ | pack v2/v1 idx、OFS/REF delta、packed-refs、worktree、bare |
| 读取 reflog / notes / replace / alternates | ❌ | 不展示；不影响常规仓库 |
| `git status` 读取 mygit 暂存区 | ❌ | 二进制 DIRC 不在 v0.1 范围 |
| merge / rebase / cherry-pick / stash | ❌ | 可读取已有 merge 提交，不能创建 |
| push / pull / fetch / remote / clone | ❌ | 本地工具，不联网 |
| packfile **写入** | ❌ | 只读支持；mygit 写 loose objects |
| 重命名检测 | ❌ | 表达为 deleted + added |
| submodule（gitlink 160000） | ❌ | 普通读取时忽略；HEAD 含 gitlink 且专用 index 缺失时明确拒绝相关操作，不静默删除引用 |
| `.gitignore` 规则 | ❌ | 不读取 `.gitignore`；`add` 会纳入除 `.git` 外的全部工作区文件（无忽略规则） |
| 符号链接（mode `120000`） | ⚠️ | POSIX：显式 `add` 用链接本身路径 + `readlink` 目标字节写入 blob（不解引用）；checkout 可按 mode 创建链接。Windows 无 symlink 权限时 checkout 明确报错，不静默降级成普通文件 |
| linked worktree 提交 | ⚠️ | 可读取与提交；`.git` 文件由保留路径守卫排除，不会被暂存/写入 tree；mygit 暂存区是每 worktree 独立的简化 JSON，与真实 `git status` 不互通 |
| checkout 本地修改保护 | ⚠️ | v0.1 简化策略：staged/unstaged 任一非空即拒绝切换，不覆盖或丢弃未提交修改 |
| Web API 来源与跨域 | 🔒 | 所有请求校验 Host 与绑定端口；受保护 API 要求每进程随机 token；默认不发送 CORS 头，仅显式精确来源白名单（`--allow-origin` / `MYGIT_CORS_ORIGINS`）可跨源读取 |
| 非 UTF-8 路径/内容 | ⚠️ | 路径以替换字符显示；内容按二进制兜底 |

### v0.1.1 加固与修复

- **checkout**：存在 staged/unstaged 修改时拒绝切换；`checkout -b` 的所有校验先于任何写入，失败不会留下新分支或半改的工作区。
- **保留路径**：`.git`（任意层同名文件/目录）不会被 `add`/`status`/tree 接受；linked worktree 的 `.git` 文件不再被误暂存。
- **add**：`add .` 与目录 pathspec 会暂存已删除的已跟踪文件（清理范围内 index 条目）。
- **Web CORS**：移除 `Access-Control-Allow-Origin: *`；默认不发 CORS 头，仅保留精确来源白名单。
- **cat-file**：`-t/-p/-s` 对 annotated tag 返回 tag 对象本身（与真实 git 一致）；`log`/`diff`/`checkout`/Web API 仍 peel 到 commit。
- **diff**：mode-only 变化输出 `old mode`/`new mode`；文本保留换行并输出 `\ No newline at end of file`；增删统计与截断保持正确。
- **符号链接**：POSIX 可暂存链接本身（mode `120000`）；Windows 无法创建链接时 checkout 明确报错而非写普通文件。
- **提交图**：改为“每个父子关系一条直接边”，跨多行竖线/斜线汇入目标节点（覆盖分叉汇聚、merge、截断）。
- **Web 前端**：消除提交图 `<li>` 嵌套警告；`?branch=<tag|hash>` 时“浏览文件树”指向目标 commit 而非 `HEAD` 分支。

### v0.1.2 加固与修复

- **index 初始化**：专用 JSON index 缺失时从 HEAD tree 建立内存基准，覆盖 `add`/`status`/`commit`/`checkout`/`diff`；首次提交不会误写空 tree，首次 `add` 不会漏掉其他 HEAD 文件，显式删除全部文件仍可使用。
- **gitlink 保护**：HEAD 含 submodule/gitlink 且专用 index 缺失时，`add`/`status`/`commit`/`checkout`/`diff` 明确拒绝，不生成丢失 gitlink 的不完整快照；v0.1 仍不宣称支持 submodule。
- **checkout 路径**：tree 解析拒绝空名称、`.`、`..` 和内嵌 `/`；tree 与旧 index 在任何删除/写入前统一校验。Windows 下覆盖 `.git` 大小写、NTFS `GIT~1` 短名称别名、盘符/UNC、ADS/保留字符、保留设备名、末尾点/空格与反斜杠；父目录 realpath 必须留在 worktree 内，阻止符号链接父目录逃逸。预检会考虑即将删除的旧 symlink，允许安全地替换为同名目录；实际写入前重新执行 containment。
- **checkout 事务回滚**：首次磁盘变更前把当前已跟踪普通文件、文件/目录符号链接、目录结构及 POSIX mode/mtime、index 字节、HEAD 字节（及已有目标分支 ref）备份到 `.git/.mygit-checkout-backup-*/`，其中 `files/` 保存工作区原文件，`metadata/` 落盘保存 index/HEAD。删除、写入、index 保存、创建新分支或 HEAD 更新任一阶段失败时，删除本次目标文件、恢复原文件/链接/目录（目录权限与时间在子项恢复后写回）、index、HEAD 和新分支；成功或回滚成功后清理备份。若回滚自身失败，保留完整备份目录并在错误中给出实际路径，避免假称恢复成功。
- **cat-file 字节保真**：`-p` 直接写 blob 原始字节，不再为缺少末尾换行的内容额外补 `\n`，并按二进制 stdout 与真实 Git 对照。
- **分支名**：补齐 `HEAD`、控制字符、以点开头的路径段和各路径段 `.lock` 等 `git check-ref-format` 规则，同时保留 `@`、中文、嵌套分支等合法名称。
- **工作目录别名**：`add` 解析相对 pathspec 前先规范化当前工作目录，兼容 Windows 短路径与 CI runner 的目录别名；最终路径组件仍不解引用，添加符号链接时不会误暂存目标内容。
- **Web 防护**：Host 校验 + 每进程随机 token 防 DNS rebinding；前端从注入 meta（生产）或 `/api/session`（Vite 开发）读取 token 并发送 `X-Mygit-Token`；CORS 预检允许该请求头，但只有显式 `--allow-origin` 来源才回显 CORS。
- **回归测试**：新增 `backend/tests/test_hardening_regressions.py`、`test_checkout_transaction.py`、`test_web_security.py`；linked worktree 测试同步验证缺失 index 时 HEAD 文件已处于跟踪状态。CI 在 Windows/Ubuntu、Python 3.10/3.12、Node 20/22 上运行；前端测试固定 `Asia/Shanghai` 时区并等待异步默认选中，避免依赖 runner 环境。

## 9. 代码地图

```text
backend/
  mygit/
    objects.py   # 哈希、loose/pack 读取、delta、tree/commit/tag 编解码、日期
    refs.py      # HEAD、分支、标签、packed-refs、rev 解析、写 refs
    config.py    # 最小 git config 解析 + 提交身份
    index.py     # 简化暂存区（JSON）
    diff.py      # 文本判定、unified diff、增删统计、截断
    repo.py      # 仓库发现、图/详情/树/对象数据层、add/status/commit/branch/checkout/diff
    web.py       # HTTP 服务、Host/token 防护、API 路由、静态资源/SPA、可选 CORS、错误格式
    cli.py       # argparse CLI 与输出格式
  tests/         # 175 个 unittest（对象/CLI/Web/packfile/worktree/bare/安全与回归）
frontend/        # Vite + React + TypeScript 可视化（见 frontend/README.md）
docs/            # 需求、API 契约、mock、本文件、logo
```

## 10. 可以继续做什么

- 对齐真实 `.git/index`（DIRC），让 `git status` 也能读懂；
- merge / rebase 与冲突处理；
- 重命名检测（相似度）、gitlinks 展示；
- 支持 `fetch/push`（smart HTTP 协议）——那就真的能替代 Git 的一小部分了；
- Web 端增加提交对比、搜索、分支图过滤、暗/亮主题切换；
- 把 `mygit` 打包为独立可执行文件（PyInstaller / uv）方便分发。

## 参考

- Pro Git, *Git Internals*（objects / refs / packfiles）
- *Write yourself a Git*（wyag）——按原理自己实现一遍是最快的理解方式
- Git 源码中的 `Documentation/technical/pack-format.txt`、`Documentation/gitformat-index.txt`

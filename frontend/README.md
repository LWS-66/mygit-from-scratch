# mygit Web 前端

`mygit` 的本地只读 Web 可视化前端：**提交图**、**提交详情 + diff**、**文件树 + 对象浏览**。
Vite + React + TypeScript，手写 CSS（无 UI 框架），Vitest + Testing Library 测试。

> 后端（Git 核心 + Web API）位于 `../backend/`，接口契约见 [`../docs/api-contract.md`](../docs/api-contract.md)。
> 本前端只使用相对路径 `/api`，不写死 host/port，不加载任何外部网络资源（无 CDN、无在线字体、无外链图片）。

## 快速开始

```powershell
cd frontend
npm install            # 首次安装；若 npm 缓存不可写，见下方「npm 缓存」
npm run dev            # http://127.0.0.1:5173，/api 代理到 http://127.0.0.1:8765
npm run typecheck      # tsc --noEmit
npm test               # vitest run（非 watch，全部 mock，不发真实网络请求）
npm run build          # tsc --noEmit && vite build → dist/
npm run preview        # 预览构建产物（proxy 不生效，需配合后端或自行代理）
```

联调时先启动后端：

```powershell
# 在仓库根目录（或 backend 目录）下
python -m mygit web --repo D:\mygit --port 8765
# 然后浏览器打开 http://127.0.0.1:8765/ （由后端托管 dist/ 并做 SPA 回退）
```

- 开发模式（`npm run dev`）下 `/api` 由 Vite 代理到 `http://127.0.0.1:8765`，`changeOrigin: true` 让后端看到合法的后端 Host；页面没有服务端注入 meta 时，API 客户端先从同源 `/api/session` 取得当前进程 token。
- 生产模式下前端由 `mygit web` 托管：访问 `http://127.0.0.1:8765/`，`/commit/<hash>`、`/tree/<rev>` 刷新直达由后端的 SPA 回退支持。

### npm 缓存

本目录的 `.npmrc` 把 npm 缓存固定到 `frontend/.npm-cache`（已 `.gitignore`），避免依赖机器上共享缓存的权限。
若共享缓存报 `EPERM`，也可以显式指定（PowerShell）：

```powershell
$env:npm_config_cache='D:\mygit\frontend\.npm-cache'
npm install
```

## 脚本

| 脚本 | 说明 |
|---|---|
| `npm run dev` | Vite 开发服务器，`/api` → `http://127.0.0.1:8765` |
| `npm run build` | 类型检查 + 生产构建，输出 `frontend/dist/`（`base: '/'`） |
| `npm test` | `vitest run`，单次运行，exit 0 即通过 |
| `npm run test:watch` | vitest watch 模式（开发用） |
| `npm run typecheck` | `tsc --noEmit` |
| `npm run preview` | `vite preview` 预览 `dist/`（不代理 `/api`，仅做静态检查） |

## 目录结构

```
frontend/
├─ index.html                  # 入口 HTML（lang=zh-CN，深色 color-scheme，favicon 指向 /mygit-mark.svg）
├─ package.json / package-lock.json
├─ vite.config.ts              # base:'/'、server.proxy['/api']、build.outDir=dist、vitest(jsdom) 配置
├─ tsconfig.json               # strict + noUnusedLocals/Parameters + verbatimModuleSyntax
├─ .npmrc / .gitignore
├─ public/
│  └─ mygit-mark.svg           # 来自 docs/assets/mygit-mark.svg（同时内联在顶栏 Brand 中）
└─ src/
   ├─ main.tsx                 # createRoot + RouterProvider + App
   ├─ App.tsx                  # 外壳：顶栏（品牌/仓库名/HEAD/分支下拉/导航）、错误横幅、页脚、路由分发
   ├─ styles.css               # 全部样式：CSS 变量、深色主题、响应式断点（1280/1023/860/768/560）
   ├─ api/
   │  ├─ types.ts              # docs/api-contract.md §3 的 TypeScript 镜像
   │  ├─ client.ts             # apiGet + 各端点封装；ApiError；error.message 解析；统一编码
   │  └─ client.test.ts        # URL 编码、错误解析（JSON / 非 JSON / 网络 / abort）
   ├─ lib/                     # 纯函数（无 React/DOM/网络）
   │  ├─ graph.ts              # layoutGraph：节点泳道分配 + 直接父子边（跨行竖线/斜线；截断标 dangling）
   │  ├─ diff.ts               # parsePatch：unified diff → 文件段/hunk/行分类；splitLines
   │  ├─ router.ts             # parseLocation / commitHref / treeHref（History 路由的纯逻辑）
   │  ├─ format.ts             # 日期/相对时间/size/short hash/状态标签
   │  └─ *.test.ts
   ├─ hooks/
   │  └─ useApi.ts             # 带 abort、按 key 重新请求、reload 重试的取数 hook
   ├─ router/
   │  └─ context.tsx           # RouterProvider（popstate）、useRouter、<Link>（真实 href + 客户端导航）
   ├─ components/
   │  ├─ common.tsx            # Brand / LoadingState / ErrorState / EmptyState / 徽标 / DiffStat / Legend / Icon
   │  ├─ GraphCanvas.tsx       # 提交图 SVG（节点 + 直连父子边：跨行竖线/斜线；悬空边不画；data-* 供几何断言）
   │  ├─ DiffView.tsx          # diff 渲染：hunk 头、+/-/上下文、mode 头、noeol 提示、binary、空 patch、truncated、错误重试
   │  ├─ ObjectView.tsx        # 对象面板：类型/hash/大小、行号文本、binary、truncated、错误
   │  └─ *.test.tsx
   ├─ pages/
   │  ├─ CommitGraphPage.tsx   # /            提交图 + 分支/limit 筛选 + 概览侧栏 + 空仓库引导
   │  ├─ CommitDetailPage.tsx  # /commit/:hash 头部 + 文件变更列表 + 默认选中首个文件 + diff
   │  ├─ TreePage.tsx          # /tree/:rev   目录表格 + 面包屑 + 目录导航 + 对象浏览侧栏
   │  └─ *.test.tsx
   ├─ test/
   │  ├─ setup.ts              # jest-dom、scrollTo polyfill、默认拦截未 mock 的 fetch
   │  ├─ fixtures.ts           # 契约同构 fixtures（repo/commits/commit/diff/tree/object/errors）
   │  ├─ mockFetch.ts          # installFetchMock / routeFetch（精确 path、`path?query`、正则）
   │  └─ render.tsx            # renderApp(path)：history.replaceState → 渲染整个 App
   └─ App.test.tsx             # 外壳/导航/后退前进/404/可访问性
```

## 路由

History API 路由（刷新直达可用，由后端 SPA 回退到 `index.html` 保证）：

| 路由 | 页面 |
|---|---|
| `/`（可带 `?branch=<name>&limit=<50\|100\|200>`） | 提交图（默认页） |
| `/commit/:hash` | 提交详情 + 文件 diff |
| `/tree/:rev`（可带 `?path=<dir>`） | 文件树 + 对象浏览 |

- 路径参数在 `parseLocation` 中 `decodeURIComponent`；构造链接时用 `encodeURIComponent`。
- 分支名可含 `/`（`/tree/feature%2Fgraph`）；`rev` 可为 `HEAD` / 分支 / tag / hash。
- 文件树里的目录/文件链接使用响应中解析后的完整 commit hash（`TreeResponse.rev`），因此首次进入 `/tree/HEAD` 后 URL 会变为稳定的 `/tree/<hash>` 形式。
- 未匹配的路径展示「页面不存在」并提供返回提交图的入口。

## 实现要点

### 提交图布局（`src/lib/graph.ts`，纯函数）

输入是契约约定的拓扑序 `commits`；输出 `{ rows, nodes, edges, lanes }`。采用**直接父子边**模型（两遍）：

- `lanes[i]` 表示第 i 条泳道正在等待的 commit hash（`null` 为空闲）。
- 第一遍分配节点泳道：每个 commit 落在「第一条等待它的泳道」，否则第一空闲泳道，否则新开泳道；同一 commit 的其它等待泳道被释放（其子边在节点处汇入）。第一父提交延续当前泳道；merge 的多余父提交复用已在等待它的泳道，否则取第一空闲泳道，否则新开。
- 第二遍按**每个父子关系**生成一条边（保留 `parentIndex`）：父提交在列表且行号在子提交下方时，`from`/`to` 即子/父节点，`fromLane`/`toLane` 与 `fromRow`/`toRow` 精确等于两个节点坐标；边可以跨多行，同泳道画竖线，跨泳道画斜线（cubic）直接汇入父节点。不存在“过路竖段”。
- **父提交不在返回列表中**（截断响应）或不在下方（畸形输入/自父提交）时，该父关系仍生成一条边但标记 `dangling: true`，`edgeSegments`/`GraphCanvas` 不画；不会抛异常、也不会画断边。`layout.lanes` 会计入为截断 merge 父预留的泳道，`laneCount` 只统计节点泳道。
- 截图/渲染对齐：`GraphCanvas` 的 row 高 44px、泳道宽 16px，与列表行高一致；行 r 的中心在 `rowHeight*r + rowHeight/2`。`data-from`/`data-to`/`data-from-lane`/`data-to-lane`/`data-from-row`/`data-to-row` 可用于几何断言。
- 单测覆盖（21 条）：统一不变量（一节点=一提交；每条边=一个 parent 关系且 `parentIndex` 保留、无重复；drawable 边端点坐标=节点坐标且 `toRow>fromRow`；dangling 不进 drawable；`laneCount`/`layout.lanes` 账目）；线性、空输入/单提交、分叉汇聚（a→c, b→c, c→d）、merge（e→c,d；c→f；d→f）、泳道复用、多 tip 共享父、截断（含最后一行、截断 merge、未知/上方/自父提交）、复杂混合图、`reachableHashes`。

### 请求与错误（`src/api/client.ts`）

- 所有 URL 以 `/api` 开头，只使用 GET；动态值一律 `encodeURIComponent`：
  - `/api/commits?branch=<enc>&limit=<n>`
  - `/api/commits/<enc rev>`
  - `/api/commits/<enc rev>/diff?path=<enc path>`
  - `/api/tree/<enc rev>[?path=<enc path>]`
  - `/api/objects/<enc hash>`
- 成功响应必须是 JSON（否则 `invalid_response` 中文兜底）；非 2xx 时若 body 是 `{error:{code,message}}` 则抛 `ApiError`，`message` 取 `error.message` 原文展示；非 JSON/网络错误给兜底文案并允许重试。
- `useApi(key, fetcher)` 在 key 变化时 abort 旧请求、清空旧数据、重新加载；`reload()` 触发重试；被 abort 的请求静默忽略。

### 状态与空态

- 每个资源（repo / commits / commit / diff / tree / object）都有加载态、错误态（`error.message` + 重试）、空态，不白屏。
- 提交图：空仓库展示 `mygit init` / `add` / `commit` 引导；`has_more` 显示未加载数量提示；limit 50/100/200 可切换。
- 提交详情：`404`/无效 hash 显示「未找到提交」/「无效的提交引用」并可返回提交图；`files` 为空显示空态；默认选中第一个文件并自动请求 diff。
- 文件树：空目录、路径不存在、rev 不存在、path 指向文件、对象读取失败均有对应错误态；对象面板区分 binary / truncated / 文本。
- Diff：`binary: true` → 「二进制文件」；`patch` 为空 → 「没有文本差异」；`truncated: true` → 截断提示；`renamed` 同时显示旧路径与新路径。

### 可访问性

- 语义化 landmark（`header`/`nav`/`main`/`aside`/`footer`）、跳转链接（skip link）、面包屑 `nav[aria-label]`。
- 所有图标按钮/下拉有 `aria-label` 或可见文字标签；选中文件行 `aria-pressed`；选中分支 `aria-current`。
- 焦点可见（`:focus-visible` 外描边）；SVG 有 `role="img"` 与 `aria-label`；表格行使用 `role="row"/"cell"`。
- 支持 `prefers-reduced-motion`。

### 响应式

- ≥1280：提交图两栏（列表 + 概览侧栏）、提交详情两栏（文件列表 + diff）、文件树两栏（目录 + 对象面板）。
- 1023 以下侧栏折到下方；768 以下表格隐藏部分列、侧栏单列；560 以下压缩顶栏/列表，均不产生横向溢出（diff/代码区内部横向滚动）。

### 视觉

- 深色 GitHub 风格（`#0d1117` / `#161b22` / `#30363d` / `#e6edf3` / `#8b949e` / `#58a6ff` / `#3fb950` / `#f85149` / `#d29922`），CSS 变量集中定义在 `styles.css` 顶部。
- 系统无衬线 + 等宽字体栈，不加载网络字体；哈希/路径/mode/diff/代码使用等宽。
- 品牌区（内联 SVG logo）、状态/ref 徽标、图例（HEAD/分支/标签/合并边）、悬停与选中反馈。

## 测试

- 运行：`npm test`（= `vitest run`，jsdom 环境，`src/**/*.test.{ts,tsx}`）。
- **测试时区固定**：`vite.config.ts` 在 Vitest 启动前设置 `TZ=Asia/Shanghai`，保证日期断言在 UTC CI runner 上也稳定；生产页面仍按浏览器本地时区格式化时间。
- **不访问真实网络**：`src/test/setup.ts` 默认把 `fetch` 替换为抛错桩；每个测试用 `routeFetch()` / `installFetchMock()` 注入 mock。fixtures 位于 `src/test/fixtures.ts`，结构与 `docs/api-contract.md` 一致，不依赖 `docs/api-mock.json` 的具体文件名。
- **API token**：测试 setup 安装固定 `mygit-api-token` meta；`installFetchMock` 只记录请求头、不校验真实 token。`client.test.ts` 覆盖页面 meta 请求头、开发页 `/api/session` 引导；生产 token 由 `mygit web` 每次启动随机生成。
- `routeFetch` 匹配顺序：完整 URL（含 query）→ `path?query`（URL 的 query 必须包含 key 的所有参数，允许额外参数，如 `?branch=...&limit=50`）→ 精确 pathname → `~正则`；值可以是单个响应、响应数组（顺序消费，最后一个重复）或 `(url) => response`。
- 覆盖范围（共 131 条；本机 `npm test` 全过，0 `validateDOMNesting` / 0 React 警告）：
  - 纯函数：`graph.test.ts`（21 条，按直接父子边语义整体重写）、`diff.test.ts`（7 条）、`router.test.ts`（10 条）
  - API 客户端：`client.test.ts`（11 条，含 token 请求头与开发会话引导）
  - 页面：`CommitGraphPage.test.tsx`（18 条）、`CommitDetailPage.test.tsx`（16 条）、`TreePage.test.tsx`（15 条）
  - 组件：`DiffView.test.tsx`（13 条）、`common.test.tsx`（9 条）
  - 外壳/路由：`App.test.tsx`（11 条）
  - 覆盖：直接父子边几何（跨多行竖线/斜线汇入目标节点，端点坐标=节点圆心；分叉汇聚/merge/复用/截断）、截断不画断边、`<li>` 单层与无 DOM 嵌套警告、`?branch=<tag|hash>` 时“浏览文件树”指向目标 commit、分支切换（含 `feature/graph` 编码）、limit 切换、默认选中 + 切换 diff、binary/empty/truncated diff、mode-only（old/new mode、0/0）与 `\ No newline at end of file` 展示、文件树目录导航/面包屑/中文空格路径/对象展示（binary/truncated/commit）、404/400/500/网络错误、空仓库引导、错误 `message` 展示、后退/前进、可访问性。
- fixtures 的 `graphCommits` 严格按契约拓扑序 `c6,c4,c5,c3,c2,c1,c0`（与后端 `_topo_order` 一致；`docs/api-mock.json` 已同步修正为同一顺序）。

## 对 API 契约的假设与说明

实现严格按 `docs/api-contract.md`（v1）。以下是实现时的约定/假设，未发现契约自相矛盾；无需改动契约：

1. **`branch` 查询参数省略 vs 空串**：契约说「省略或空串表示当前 HEAD」。前端在未选择分支时**不传** `branch` 参数；选定分支时传 `branch=<encodeURIComponent(name)>`。空仓库时 `GET /api/commits`（无 branch）返回 200 + `commits: []`，前端展示空态；`/api/commits?branch=main` 返回 404 时展示「找不到分支」并给回 HEAD 的入口。
2. **`limit` 默认**：前端总是显式传 `limit`（50/100/200），不依赖服务端默认值。
3. **`refs` 徽标的跳转**：提交图/详情里的分支/标签徽标是**非链接**的展示徽标（避免与顶栏分支下拉/列表行链接冲突）；分支可通过顶栏与筛选下拉切换，标签 hash 可从概览侧栏点击进入 `/commit/<hash>`。
4. **`?hash=` 查询**：提交图支持可选的 `?hash=<full hash>` 用于预高亮某个节点（契约未要求，纯前端增强，不影响 API）。
5. **文件树链接的 rev**：目录/文件链接使用 `TreeResponse.rev`（服务端解析后的完整 commit hash），`/tree/HEAD` 首次加载后 URL 会稳定到 `/tree/<hash>`；`/tree/<branch>` 同理。用户仍可手输 `HEAD`/分支/tag/hash 作为 rev（刷新直达）。提交图页“浏览文件树”使用 `commits.branch ?? commits.head ?? repo HEAD 分支`：查看分支时指向 `/tree/<branch>`，查看 tag/hash 时（响应 `branch: null`、`head` 为目标 commit）指向 `/tree/<目标 hash>`，而不是回退到仓库 HEAD 的 `main`。
6. **对象类型为 `tree`/`commit`/`tag` 时**：`ObjectView` 仍用带行号的文本展示 `text`（ls-tree 风格或原始对象文本），`binary`/`truncated` 语义同契约；文件树的条目点击只请求 blob 对象的 hash。
7. **`files` 为空**：详情页显示「该提交没有文件变更」空态；选择文件面板显示「选择一个文件查看 diff」。
8. **错误展示**：优先展示 `error.message` 原文（英文或中文）；`not_found` 不显示错误码（改显示中文标题 + 后端 message），其它错误在下方以 `错误码：<code> · HTTP <status>` 补充。
9. **重命名**：`files` 中 `renamed` 条目同时显示 `old_path → path`；diff 的 `old_path` 非空时也在 diff 头部展示 `old → new`。兼容「未检测到重命名 → deleted + added 两条」的报告方式。
10. **时间**：`new Date(iso)` 解析后按**浏览器本地时区**格式化为 `YYYY-MM-DD HH:mm`（详情页为 `YYYY-MM-DD HH:mm:ss`），并保留 `title`/`dateTime` 原始 ISO。
11. **响应中的未知字段**：TypeScript 类型只声明契约字段，运行时不做校验、忽略多余字段（符合契约「前端必须忽略不认识的字段」）。
12. **不做**：写接口/登录/主题切换/搜索/分页（除 limit 外）/tag 创建/文件级 blame（v0.1 非目标）。

## 构建产物

`npm run build` 生成：

```
dist/
├─ index.html
├─ mygit-mark.svg
└─ assets/
   ├─ index-<hash>.js
   └─ index-<hash>.css
```

`base` 为 `/`，`index.html` 引用 `/assets/...`；后端 `mygit web` 托管 `frontend/dist`，非 `/api` 且无扩展名的路径回退到 `index.html`（见 `docs/api-contract.md` §5）。

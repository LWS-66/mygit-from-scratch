# mygit Web API 契约 · v1

> 状态：**冻结（v0.1）**。前端与后端都按本文档实现；任何字段冲突以本文档为准。
> 配套：需求见 [`docs/requirements.md`](./requirements.md)，示例数据见 [`docs/api-mock.json`](./api-mock.json)。

## 0. 总览

- **服务**：`mygit web --repo <path>` 启动的本地只读 HTTP 服务，默认 `http://127.0.0.1:8765`。
- **接口前缀**：`/api`。前端必须使用相对路径（如 `fetch('/api/repo')`），禁止写死 host/port。
- **协议**：仅 `GET`（`OPTIONS` 用于 CORS 预检/能力探测）；只读，无写接口。
- **Host 校验**：HTML、静态资源和全部 API 请求都必须携带指向本服务绑定端口的本机 `Host`（如 `127.0.0.1:<port>`、`localhost:<port>`、`[::1]:<port>`）；异常、外域、错误端口或 userinfo 形式返回 `403`，用于阻止 DNS rebinding。
- **会话令牌**：`GET /api/session` 无需令牌，只向通过 Host 校验的同源页面发放当前进程的随机 token。除 `/api/session` 外的所有 API `GET` 必须携带 `X-Mygit-Token: <token>`，缺失或错误返回 `403 forbidden`。`mygit web` 托管的 `index.html` 会注入 `<meta name="mygit-api-token">` 并 `no-store`；Vite 开发页通过同源 `/api/session` 引导获取。token 每次启动随机，不是多用户登录系统。
- **数据格式**：`application/json; charset=utf-8`；UTF-8 文本。
- **兼容原则**：
  - 下文字段为**必返字段**；服务端可追加新字段，前端必须忽略不认识的字段。
  - 数组顺序有约定（见各端点）；前端不要依赖未约定的顺序。
  - 所有 hash 为 40 位小写十六进制；`short` 固定为 hash 前 7 位。
  - 时间字段为带时区偏移的 ISO 8601 字符串，例如 `2026-12-19T14:30:00+08:00`；前端用 `new Date(value)` 解析。
  - 路径统一为仓库内相对 POSIX 路径（`/` 分隔），不带首尾斜杠；根目录为 `""`。路径可能包含中文、空格、`#`、`?` 等，**一律用 `encodeURIComponent` 编码**后放入 query 或 path。
- **CORS**：默认**不发送任何 CORS 头**（同源页面与 Vite 开发代理都不需要 CORS）。仅当启动时通过 `--allow-origin ORIGIN`（可重复）或环境变量 `MYGIT_CORS_ORIGINS`（逗号分隔）配置了来源白名单，且请求 `Origin` 与白名单**精确匹配**（`*` 永远不是通配）时，才回显 `Access-Control-Allow-Origin: <origin>` 并附 `Vary: Origin`；`OPTIONS` 命中时另带 `Access-Control-Allow-Methods: GET, OPTIONS`、`Access-Control-Allow-Headers: Content-Type, X-Mygit-Token`、`Access-Control-Max-Age: 600`。未命中、无 `Origin` 或恶意来源不返回任何 CORS 头。策略对正常、错误与 405 响应一致；显式 `--allow-origin` 优先于环境变量。Host 不合法的响应不带 CORS 头。
- **OPTIONS**：`OPTIONS /api` 与 `OPTIONS /api/*` 始终返回 `204` 且带 `Allow: GET, OPTIONS`（CORS 配置只影响是否附加上述 CORS 头）；非 `/api` 的 `OPTIONS` 也返回 `204`，但无 `Allow`。
- **缓存**：API 响应带 `Cache-Control: no-store`。

## 1. 错误格式

所有 `/api/*` 失败响应统一为：

```json
{
  "error": {
    "code": "not_found",
    "message": "Commit 'deadbeef' not found"
  }
}
```

- `code`：机器可读枚举（见下表）；`message`：可直接展示给用户的英文或中文说明（前端优先展示 `message`，可补充自己的中文提示）；可选 `detail` 字段。
- 前端必须处理：`error.message` 存在时展示它；非 JSON 响应/网络错误展示兜底文案并允许重试。

| HTTP | `error.code` | 场景 |
|---|---|---|
| 400 | `invalid_request` | 缺参数、参数非法、`limit` 越界、hash 前缀过短或有歧义、`path` 含 `..`、`path` 指向文件却请求 tree |
| 400 | `not_a_git_repo` | `--repo` 或当前目录不是 Git 仓库 |
| 403 | `forbidden` | Host 不在本机允许列表，或受保护 API 缺失/携带错误的 `X-Mygit-Token` |
| 404 | `not_found` | 未知 API 路由、未知 rev/branch/tag/对象、路径不存在、文件中不存在该变更 |
| 405 | `method_not_allowed` | `/api/*` 上使用 GET/OPTIONS 以外的方法（响应带 `Allow: GET, OPTIONS`；CORS 头遵循统一来源白名单策略） |
| 500 | `internal_error` | 未预期错误（消息不应泄露堆栈/本机敏感信息） |

错误响应示例：

```json
{"error":{"code":"invalid_request","message":"Query parameter 'limit' must be an integer between 1 and 200"}}
```

## 2. `rev` 解析规则（所有 `{rev}` 路径参数与 `branch` 查询参数通用）

`rev` 可以是：

1. `HEAD`（标准解析：符号引用 → 分支；或 detached HEAD）；
2. 本地分支名（可含 `/`，放进 path 时必须是 `encodeURIComponent` 后的 `%2F`）；
3. tag 名（annotated tag 需 peel 到 commit；指向非 commit 的 tag 视为找不到）；
4. 完整 40 位 commit hash；
5. 唯一前缀：至少 4 位十六进制（建议 ≥7 位）。

错误：

- 未知 rev（不存在的 `HEAD`/分支/tag，或找不到的 hash）→ `404 not_found`（`message` 会带上输入的 rev）；
- 形如 hash 前缀但长度 < 4 位 → `400 invalid_request`；
- hash 前缀命中多个对象 → `400 invalid_request`（message 说明 ambiguous）；
- 非十六进制字符串按"分支/tag 名"解析，找不到时同样是 `404 not_found`。

> 注意：`{hash}` 路径参数（如 `/api/objects/{hash}`）只接受 4–40 位十六进制；格式非法返回 `400 invalid_request`（见 §4.7），未知对象返回 `404 not_found`。

> 前端建议：列表/详情中始终用**完整 hash**做跳转与请求；`HEAD` / 分支名仅用于文件树入口和分支选择。

## 3. 类型定义（TypeScript）

```ts
export type RefType = "branch" | "tag";
export interface RefInfo {
  type: RefType;
  name: string;
}

export interface Person {
  name: string;
  email: string;
}

export interface BranchInfo {
  name: string;
  hash: string;
  short: string;
  /** 是否是当前检出的分支（detached HEAD 时全部为 false） */
  is_head: boolean;
}

export interface TagInfo {
  name: string;
  /** peel 后的 commit hash（非 commit 标签不出现在列表中） */
  hash: string;
  short: string;
}

export interface HeadInfo {
  /** 当前分支名；detached 时为 null */
  branch: string | null;
  /** 当前 commit；空仓库/未出生分支时为 null */
  commit: string | null;
  detached: boolean;
  unborn: boolean;
}

export interface RepoInfo {
  name: string;
  /** 仓库根目录绝对路径（bare 仓库即 git_dir） */
  path: string;
  git_dir: string;
  is_bare: boolean;
  head: HeadInfo;
  branches: BranchInfo[];
  tags: TagInfo[];
}

export interface CommitSummary {
  hash: string;
  short: string;
  /** 父提交，第一个为 first parent；merge 提交可多个 */
  parents: string[];
  author: Person;
  /** author date（ISO 8601 + 偏移） */
  date: string;
  subject: string;
  refs: RefInfo[];
  /** 该 commit 是否为当前 HEAD 所指提交 */
  is_head: boolean;
}

export interface CommitsResponse {
  /** 请求的本地分支名；未指定/HEAD 时为 HEAD 分支；detached 或目标为 tag/hash（非本地分支）时为 null */
  branch: string | null;
  /** 所选目标的 commit hash；空仓库为 null */
  head: string | null;
  /** 从目标可达的提交总数（不受 limit 影响） */
  total: number;
  /** 本次实际生效的 limit */
  limit: number;
  /** total > commits.length */
  has_more: boolean;
  commits: CommitSummary[];
}

export type ChangeStatus = "added" | "modified" | "deleted" | "renamed";

export interface FileChange {
  /** 变更后的路径（删除时为原路径） */
  path: string;
  /** 仅 renamed 时非 null */
  old_path: string | null;
  status: ChangeStatus;
  additions: number;
  deletions: number;
  binary: boolean;
  /** 变更前 blob hash；新增时为 null */
  old_hash: string | null;
  /** 变更后 blob hash；删除时为 null */
  new_hash: string | null;
}

export interface CommitDetail {
  hash: string;
  short: string;
  tree: string;
  parents: string[];
  author: Person;
  committer: Person;
  /** author date（ISO 8601 + 偏移） */
  author_date: string;
  /** committer date（ISO 8601 + 偏移） */
  commit_date: string;
  subject: string;
  /** 完整提交说明，去除末尾多余换行 */
  message: string;
  refs: RefInfo[];
  is_head: boolean;
  stats: {
    files_changed: number;
    insertions: number;
    deletions: number;
  };
  /** 按 path 升序；根提交相对空树；merge 相对第一父提交 */
  files: FileChange[];
}

export interface CommitDiffResponse {
  /** 解析后的完整 commit hash */
  rev: string;
  /** 规范化后的新路径 */
  path: string;
  old_path: string | null;
  status: ChangeStatus;
  binary: boolean;
  /** patch 超过 200,000 字节被截断时为 true */
  truncated: boolean;
  additions: number;
  deletions: number;
  /** 标准 unified diff；binary 时为空字符串 */
  patch: string;
}

export interface TreeEntry {
  name: string;
  /** 相对仓库根的完整路径 */
  path: string;
  type: "blob" | "tree";
  /** "100644" | "100755" | "120000" | "40000" */
  mode: string;
  hash: string;
  short: string;
  /** blob 内容字节数；tree 为 null */
  size: number | null;
}

export interface TreeResponse {
  /** 解析后的完整 commit hash */
  rev: string;
  path: string;
  /** 当前目录对应的 tree 对象 hash */
  hash: string;
  /** 目录在前、文件在后；各自按 name 升序（Unicode 码点） */
  entries: TreeEntry[];
}

export type ObjectType = "blob" | "tree" | "commit" | "tag";

export interface ObjectResponse {
  hash: string;
  short: string;
  type: ObjectType;
  /** 对象内容字节数 */
  size: number;
  /** 仅 blob 可能为 true（非 UTF-8 或含 NUL 字节） */
  binary: boolean;
  /** 文本超过 200,000 字节被截断时为 true */
  truncated: boolean;
  /** blob 文本 / tree 的 ls-tree 风格文本 / commit、tag 原始文本；binary 时为 null */
  text: string | null;
}

export interface HealthResponse {
  status: "ok";
  name: "mygit";
  version: "0.1.2";
  api_version: 1;
}

export interface ErrorResponse {
  error: {
    code: "invalid_request" | "not_a_git_repo" | "forbidden" | "not_found" | "method_not_allowed" | "internal_error";
    message: string;
    detail?: string;
  };
}
```

## 4. 端点

### 4.1 `GET /api/health`

服务存活探针。

```json
{"status":"ok","name":"mygit","version":"0.1.2","api_version":1}
```

### 4.2 `GET /api/repo`

仓库概况与引用。

**响应**：`RepoInfo`

```json
{
  "name": "mygit-from-scratch",
  "path": "D:\\mygit",
  "git_dir": "D:\\mygit\\.git",
  "is_bare": false,
  "head": {"branch": "main", "commit": "8f90a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2", "detached": false, "unborn": false},
  "branches": [
    {"name": "feature/graph", "hash": "6e7f8091a2b3c4d5e6f708192a3b4c5d6e7f8091", "short": "6e7f809", "is_head": false},
    {"name": "main", "hash": "8f90a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2", "short": "8f90a1b", "is_head": true}
  ],
  "tags": [
    {"name": "v0.1.0", "hash": "8f90a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2", "short": "8f90a1b"}
  ]
}
```

约定：

- `branches` 仅包含指向 commit 的本地分支，按 `name` 升序；`is_head` 标出当前分支。未出生（unborn）分支不在此数组，只体现在 `head.branch`。
- `tags` 仅包含 peel 后指向 commit 的标签，按 `name` 升序；`hash` 是 commit hash。
- 空仓库：`head = {branch: "main", commit: null, detached: false, unborn: true}`，`branches: []`，`tags: []`。
- detached HEAD：`head = {branch: null, commit: "<hash>", detached: true, unborn: false}`。
- 裸仓库：`is_bare: true`，`path == git_dir`。
- 非 Git 仓库：`400 not_a_git_repo`。

### 4.3 `GET /api/commits`

提交图数据。Query：

| 参数 | 必填 | 说明 |
|---|---|---|
| `branch` | 否 | 分支名 / `HEAD` / tag / hash；省略或空串表示当前 HEAD。未知 → `404 not_found` |
| `limit` | 否 | 默认 `50`，范围 `1..200`；非法 → `400 invalid_request` |

**响应**：`CommitsResponse`

```json
{
  "branch": "main",
  "head": "8f90a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2",
  "total": 7,
  "limit": 50,
  "has_more": false,
  "commits": [
    {
      "hash": "8f90a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2",
      "short": "8f90a1b",
      "parents": ["5d6e7f8091a2b3c4d5e6f708192a3b4c5d6e7f80", "6e7f8091a2b3c4d5e6f708192a3b4c5d6e7f8091"],
      "author": {"name": "kirito", "email": "kirito@example.com"},
      "date": "2026-12-19T14:30:00+08:00",
      "subject": "Merge branch 'feature/graph'",
      "refs": [{"type": "branch", "name": "main"}, {"type": "tag", "name": "v0.1.0"}],
      "is_head": true
    }
  ]
}
```

约定：

- **顺序**：拓扑序（每个 commit 一定出现在其所有父提交之前）；同层按 author date 降序，相同则按 hash 降序。前端按此顺序做布局即可。
- `total` 为目标可达提交总数（不受 `limit` 影响）；`commits.length <= limit`；`has_more = total > commits.length`。
- 截断时，`parents` 仍可能引用未出现在 `commits` 中的 hash；**前端必须容忍**（不画该边，不能崩溃）。
- `refs`：指向该 commit 的分支（先）与标签（后），各自按 name 升序。
- `is_head`：该 commit 是否等于仓库当前 HEAD 的 commit（与 `branch` 查询无关）。
- `branch` 与 `head`：`branch` 是**本地分支名**（省略/空串/`HEAD` 时为当前 HEAD 分支，detached 时为 `null`）；当 `branch` 查询指向 tag 或 commit hash 时 `branch` 为 `null`，`head` 始终是解析后的目标 commit hash（前端据此把“浏览文件树”等入口指向正在查看的目标）。
- 空仓库且未指定 `branch`：`200`，`branch = head.branch`，`head = null`，`total = 0`，`commits = []`；前端展示空态。
- 空仓库且指定了 `branch`：该分支不存在 → `404 not_found`。
- 未知分支 / 无此 rev → `404 not_found`。

### 4.4 `GET /api/commits/{rev}`

提交详情 + 变更文件列表。`{rev}` 按第 2 节编码与解析。

**响应**：`CommitDetail`

```json
{
  "hash": "5d6e7f8091a2b3c4d5e6f708192a3b4c5d6e7f80",
  "short": "5d6e7f8",
  "tree": "9a0b1c2d3e4f5061728394a5b6c7d8e9f0a1b2c3",
  "parents": ["4c5d6e7f8091a2b3c4d5e6f708192a3b4c5d6e7f"],
  "author": {"name": "kirito", "email": "kirito@example.com"},
  "committer": {"name": "kirito", "email": "kirito@example.com"},
  "author_date": "2026-12-18T09:15:00+08:00",
  "commit_date": "2026-12-18T09:15:00+08:00",
  "subject": "docs: 补充 Git 内部原理说明",
  "message": "docs: 补充 Git 内部原理说明\n\n补全对象模型、引用与暂存区的图解。",
  "refs": [],
  "is_head": false,
  "stats": {"files_changed": 2, "insertions": 27, "deletions": 1},
  "files": [
    {"path": "README.md", "old_path": null, "status": "modified", "additions": 3, "deletions": 1, "binary": false, "old_hash": "aa...", "new_hash": "bb..."},
    {"path": "docs/internals.md", "old_path": null, "status": "added", "additions": 24, "deletions": 0, "binary": false, "old_hash": null, "new_hash": "cc..."}
  ]
}
```

约定：

- `files` 按 `path` 升序。
- **diff 基准**：根提交与空树比较（全部 `added`）；merge 提交与**第一父提交**比较；普通提交与唯一父提交比较。
- 重命名检测为可选能力：未检测到时报告为 `deleted` + `added` 两条；检测到时形如 `{"path":"new","old_path":"old","status":"renamed",...}`。前端需同时兼容。
- `stats` 为 `files` 的汇总；二进制文件计入 `files_changed`，不贡献增删行数。
- `message` 保留首行与正文，去除末尾多余换行；`subject` 为 `message` 第一行。
- 二进制文件：`binary: true`，`additions`/`deletions` 为 `0`。
- `refs`/`is_head` 语义同 4.3。
- 错误：未知 rev → `404 not_found`；歧义/非法 rev → `400 invalid_request`。

### 4.5 `GET /api/commits/{rev}/diff?path=<path>`

某个变更文件的 unified diff。Query `path` 必填（已由 `GET /api/commits/{rev}` 的 `files[].path` 给出）。

**响应**：`CommitDiffResponse`

```json
{
  "rev": "5d6e7f8091a2b3c4d5e6f708192a3b4c5d6e7f80",
  "path": "docs/internals.md",
  "old_path": null,
  "status": "added",
  "binary": false,
  "truncated": false,
  "additions": 24,
  "deletions": 0,
  "patch": "diff --git a/docs/internals.md b/docs/internals.md\nnew file mode 100644\n--- /dev/null\n+++ b/docs/internals.md\n@@ -0,0 +1,24 @@\n+# Git 内部原理\n+...\n"
}
```

约定：

- `patch` 为标准 unified diff：`diff --git a/<old> b/<new>`、`---`、`+++`、`@@ -a,b +c,d @@` 及 `+`/`-`/` ` 行；新增/删除文件可用 `/dev/null`。不要求 `index` 行。
- **仅 mode 变化**（内容相同，如 `100644` → `100755`）：`status` 为 `modified`，`patch` 为 `diff --git a/<path> b/<path>` + `old mode <old>` + `new mode <new>`，不含 hunk，`additions`/`deletions` 均为 `0`、`binary: false`。mode 与内容同时变化时，mode 头后继续输出普通 hunk。
- **末尾换行**：文本行保留原始换行；某侧最后一行缺少换行时，按 Git 习惯在该侧 `-`/`+`（或双方都无换行时的上下文）行后输出 `\ No newline at end of file`。该标记行不计入 `additions`/`deletions`。
- 二进制：`binary: true`、`patch: ""`、`additions: 0`、`deletions: 0`。
- 截断：`patch` 超过 200,000 字节时在字符边界截断，`truncated: true`；其余字段保持完整统计值。
- `path` 缺失/为空 → `400 invalid_request`；`path` 不在该 commit 的 `files` 中 → `404 not_found`；未知 rev → `404 not_found`。
- 对 `renamed` 文件：`path` 为新路径，`old_path` 为旧路径。

### 4.6 `GET /api/tree/{rev}?path=<dir>`

浏览某个提交（或 ref）在指定目录下的 tree。`path` 省略表示根目录。

**响应**：`TreeResponse`

```json
{
  "rev": "8f90a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2",
  "path": "frontend/src",
  "hash": "7c6d5e4f3a2b1c0d9e8f7a6b5c4d3e2f1a0b9c8d",
  "entries": [
    {"name": "components", "path": "frontend/src/components", "type": "tree", "mode": "40000", "hash": "1111...", "short": "1111111", "size": null},
    {"name": "lib", "path": "frontend/src/lib", "type": "tree", "mode": "40000", "hash": "2222...", "short": "2222222", "size": null},
    {"name": "App.tsx", "path": "frontend/src/App.tsx", "type": "blob", "mode": "100644", "hash": "3333...", "short": "3333333", "size": 4200}
  ]
}
```

约定：

- `rev` 解析为 commit，取其 tree 后按 `path` 定位子目录；`rev` 返回完整 commit hash。
- 排序：`tree`（目录）在前、`blob` 在后，各自按 `name` 升序（Unicode 码点）。
- 子模块（mode `160000`）在 v0.1 中**忽略不返回**。
- `size`：blob 为内容字节数；tree 为 `null`。
- 错误：
  - `path` 指向 blob → `400 invalid_request`（message 说明不是目录）；
  - `path` 不存在 → `404 not_found`；
  - 未知 rev → `404 not_found`；
  - `path` 含 `..` 或绝对路径 → `400 invalid_request`。

### 4.7 `GET /api/objects/{hash}`

查看单个对象原始内容（对象浏览器用）。`{hash}` 仅接受完整 40 位 hash 或**唯一前缀**（≥4 位十六进制）；不接受 rev/branch。

**响应**：`ObjectResponse`

```json
{
  "hash": "3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e6f",
  "short": "3c4d5e6",
  "type": "blob",
  "size": 420,
  "binary": false,
  "truncated": false,
  "text": "export function App() {\n  ...\n}\n"
}
```

约定：

- `type` 为 `blob` / `tree` / `commit` / `tag`。
- `text`：
  - `blob`：合法 UTF-8 且不含 NUL → 文本；否则 `binary: true`、`text: null`；
  - `tree`：ls-tree 风格，每行 `<mode> <type> <hash>\t<name>\n`；
  - `commit` / `tag`：对象原始文本（含头部）；
- `size` 为对象内容字节数（blob 即文件内容；commit/tree 为原始内容字节数）。
- 文本超过 200,000 字节：截断到字符边界，`truncated: true`；`binary: true` 时 `text: null`、`truncated: false`。
- 错误：格式非法/前缀 <4 位 → `400 invalid_request`；前缀歧义 → `400 invalid_request`；不存在 → `404 not_found`。

### 4.8 `GET /api/session`

同源前端的令牌引导端点；仍需通过 Host 校验，但本身不要求 `X-Mygit-Token`。

```json
{"token":"<32-byte-url-safe-random-token>"}
```

- `Cache-Control: no-store`；除 `token` 外不返回其他字段。
- 生产页面由 `mygit web` 托管时，token 已注入 `index.html` 的 `<meta name="mygit-api-token" content="...">`，无需额外请求本端点。
- Vite 开发页由开发服务器提供，没有注入 meta；前端首次请求前调用本端点（开发代理保留同源路径并改写 Host）。token 缓存在模块内存中，不写 localStorage。
- token 每次 `create_server` / 进程启动重新随机生成，重启后旧页面需刷新。它用于 DNS rebinding 防护，不替代公网部署所需的多用户认证。

## 5. 静态资源与 SPA 回退

- `GET /` → `frontend/dist/index.html`。
- `GET /assets/*` 等存在的静态文件 → 按扩展名返回正确 `Content-Type`（`.js`、`.css`、`.svg`、`.png`、`.ico`、`.woff2`、`.json`、`.html` 等）。
- 非 `/api/*` 的 GET：先找静态文件；找不到且路径**没有文件扩展名** → 返回 `index.html`（SPA 回退，支持 `/commit/<hash>`、`/tree/<rev>` 刷新）。
- 带扩展名但不存在的静态资源 → `404`（非 JSON，纯文本即可）。
- `/api` 与 `/api/*` 永不走 SPA 回退；未知 API 路由返回 JSON `404 not_found`。
- 防目录穿越：拒绝 `..`、编码后的 `%2e%2e` 越界；只允许读取 `frontend/dist` 内文件。
- HTML 返回 `Cache-Control: no-store`，并在 `</head>` 前注入当前进程的 `mygit-api-token` meta；带 hash 的 assets 可长缓存（可选），不得包含 token。
- `frontend/dist` 不存在时：`/` 返回 `503` + 可读文本提示（先执行 `cd frontend && npm run build`），`/api/*` 仍正常工作。

## 6. 前端集成要求（给 frontend/ 实现）

- 技术栈：**Vite + React + TypeScript**；测试用 **Vitest + @testing-library/react（jsdom）**；不引入 UI 框架依赖也可以，样式手写 CSS 即可。
- **只允许修改 `frontend/` 目录**；根目录/`backend/`/`docs/` 一律不动。
- 必须提供脚本：`dev`、`build`、`test`（非 watch，退出码 0）、`typecheck`；`npm test` 与 `npm run build` 必须通过。
- `vite.config.ts`：`server.proxy` 将 `/api` 代理到 `http://127.0.0.1:8765` 并 `changeOrigin: true`；构建输出到 `frontend/dist`；`base: '/'`。
- 只用相对 `/api` 路径；所有 API `GET` 携带 `X-Mygit-Token`（优先读取页面 meta，开发页缺失时从同源 `/api/session` 引导）；不能依赖后端未在本文档中出现的字段；不能引用外部网络资源（CDN、在线字体、外链图片）。
- 路由（History API；刷新直达必须可用）：
  - `/`：提交图；
  - `/commit/:hash`：提交详情 + diff；
  - `/tree/:rev`，`?path=<dir>`：文件树 + 文件内容/对象浏览。
- 必须实现 `docs/requirements.md` §4.2 的全部交互与状态；接口调用严格按本文档；错误时读取 `error.message`。
- 提交详情默认选中第一个文件并自动请求 diff；切换文件重新请求；父提交、refs、树入口可点击。
- 提交图布局（lane 分配、merge 多父边、父不在列表时忽略）写成**纯函数**并单测；至少覆盖线性、分叉、merge 三种图。
- 文件树：目录优先渲染；点击目录更新 `?path=`；面包屑；点击文件请求 `/api/objects/{hash}`；中文/空格路径正确编码。
- 可参考 `docs/api-mock.json` 做 fixtures/测试，测试不访问真实网络；可读取 `docs/assets/mygit-mark.svg` 作 logo（复制到 `frontend/public/` 或内联；非必须）。
- 交付：`frontend/` 下完整源码、`package.json`、`package-lock.json`、`vite.config.ts`、测试、`frontend/README.md`（开发/构建/测试说明与假设）。
- 验收命令（在 `D:\mygit\frontend` 下，PowerShell）：

```powershell
npm install
npm run typecheck
npm test
npm run build
# 通过标准：前三条 exit 0；生成 dist/index.html 与 dist/assets/*
```

> 若 `npm install` 遇到 `EPERM ... npm-cache`，先执行 `$env:npm_config_cache='D:\mygit\.npm-cache'` 再安装。

## 7. Mock 数据

[`docs/api-mock.json`](./api-mock.json) 给出各端点的示例响应，键名与端点对应：

| key | 对应 |
|---|---|
| `session` | `GET /api/session`（示例 token，仅示意） |
| `health` | `GET /api/health` |
| `repo` | `GET /api/repo` |
| `commits` | `GET /api/commits?branch=main&limit=50`（含 merge 与分支标签） |
| `commits_feature` | `GET /api/commits?branch=feature%2Fgraph` |
| `commit_detail` | `GET /api/commits/5d6e7f8...`（普通提交） |
| `merge_commit_detail` | `GET /api/commits/8f90a1b...`（merge 提交，两父） |
| `commit_diff` | `GET /api/commits/5d6e7f8.../diff?path=docs%2Finternals.md` |
| `merge_commit_diff` | `GET /api/commits/8f90a1b.../diff?path=frontend%2Fsrc%2Flib%2Fgraph.ts` |
| `tree_root` | `GET /api/tree/HEAD` |
| `tree_frontend_src` | `GET /api/tree/HEAD?path=frontend%2Fsrc` |
| `object_blob` | `GET /api/objects/3c4d5e6f...`（文本） |
| `object_commit` | `GET /api/objects/8f90a1b...`（commit 原始文本） |
| `object_tree` | `GET /api/objects/7c6d5e4f...`（tree 原始文本） |
| `errors` | 错误响应示例 |

示例中的 hash、日期、文件均为**示意**；接口字段与结构以本文档为准。前端单测请基于 mock 自建 fixtures，不要依赖 mock 里的具体文件名。

## 8. 变更流程

- 契约冻结后，后端实现与前端实现并行；任何一方发现契约缺字段/自相矛盾，先改契约（由集成方批准），再改代码。
- 后端完成时运行 `python -m unittest discover -s tests -v` 并附带一个可用的演示仓库（本仓库自身）供前端联调。
- 集成验收：`mygit web --repo D:\mygit --port 8765` + 访问 `http://127.0.0.1:8765/`，逐页核对本节与需求文档。

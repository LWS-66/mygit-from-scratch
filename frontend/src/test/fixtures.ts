/**
 * Test fixtures that mirror `docs/api-contract.md` (v1) shapes and are
 * structurally compatible with `docs/api-mock.json`. Hashes/dates are
 * synthetic — the contract says tests should not depend on the mock's concrete
 * file names, so these are self-contained.
 */
import type {
  CommitDetail,
  CommitDiffResponse,
  CommitSummary,
  CommitsResponse,
  ObjectResponse,
  RepoInfo,
  TreeResponse,
} from "../api/types";

/* ------------------------------- helpers ---------------------------------- */

/** Deterministic 40-char hex hash from a short seed. */
export function h(seed: string): string {
  const clean = seed.replace(/[^0-9a-f]/gi, "").toLowerCase();
  return (clean + "0".repeat(40)).slice(0, 40);
}

export const H = {
  c0: h("a1f2e3d4c5b6a7988172635445362718091a2b3c4"),
  c1: h("2a3b4c5d6e7f8091a2b3c4d5e6f708192a3b4c5d"),
  c2: h("3b4c5d6e7f8091a2b3c4d5e6f708192a3b4c5d6e"),
  c3: h("4c5d6e7f8091a2b3c4d5e6f708192a3b4c5d6e7f"),
  c4: h("5d6e7f8091a2b3c4d5e6f708192a3b4c5d6e7f80"),
  c5: h("6e7f8091a2b3c4d5e6f708192a3b4c5d6e7f8091"),
  c6: h("8f90a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2"),
  // A commit that is NOT part of the returned list (truncated history).
  missingParent: h("9f90a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2"),
};

/* ------------------------------- repo ------------------------------------- */

export function makeRepo(overrides: Partial<RepoInfo> = {}): RepoInfo {
  const head = overrides.head ?? {
    branch: "main",
    commit: H.c6,
    detached: false,
    unborn: false,
  };
  return {
    name: "mygit-from-scratch",
    path: "D:\\mygit",
    git_dir: "D:\\mygit\\.git",
    is_bare: false,
    head,
    branches: [
      { name: "feature/graph", hash: H.c5, short: H.c5.slice(0, 7), is_head: false },
      { name: "main", hash: H.c6, short: H.c6.slice(0, 7), is_head: true },
    ],
    tags: [{ name: "v0.1.0", hash: H.c6, short: H.c6.slice(0, 7) }],
    ...overrides,
  };
}

export function makeEmptyRepo(overrides: Partial<RepoInfo> = {}): RepoInfo {
  return makeRepo({
    head: { branch: "main", commit: null, detached: false, unborn: true },
    branches: [],
    tags: [],
    ...overrides,
  });
}

/* ----------------------------- commit summaries --------------------------- */

function summary(
  hash: string,
  parents: string[],
  date: string,
  subject: string,
  extra: Partial<CommitSummary> = {},
): CommitSummary {
  return {
    hash,
    short: hash.slice(0, 7),
    parents,
    author: { name: "kirito", email: "kirito@example.com" },
    date,
    subject,
    refs: [],
    is_head: false,
    ...extra,
  };
}

/**
 * main: c6(merge) ← c4 ← c3 ← c2 ← c1 ← c0 ; feature/graph: c5 ← c3.
 *
 * The array is in the contract's topological order: every commit appears
 * before all of its parents (c4 and c5 both come before c3). This is also the
 * exact order the backend's Kahn/heap `_topo_order` produces for this graph.
 */
export const graphCommits: CommitSummary[] = [
  summary(H.c6, [H.c4, H.c5], "2026-12-19T14:30:00+08:00", "Merge branch 'feature/graph'", {
    refs: [
      { type: "branch", name: "main" },
      { type: "tag", name: "v0.1.0" },
    ],
    is_head: true,
  }),
  summary(H.c4, [H.c3], "2026-12-18T09:15:00+08:00", "docs: 补充 Git 内部原理说明"),
  summary(H.c5, [H.c3], "2026-12-17T11:05:00+08:00", "feat: 添加提交图布局算法", {
    refs: [{ type: "branch", name: "feature/graph" }],
  }),
  summary(H.c3, [H.c2], "2026-12-17T16:40:00+08:00", "feat: 实现 branch 与 checkout"),
  summary(H.c2, [H.c1], "2026-12-16T14:20:00+08:00", "feat: 实现暂存区与 commit / log"),
  summary(H.c1, [H.c0], "2026-12-15T21:30:00+08:00", "feat: 实现对象存储与 hash-object"),
  summary(H.c0, [], "2026-12-15T10:00:00+08:00", "chore: 初始化仓库结构"),
];

export function makeCommits(overrides: Partial<CommitsResponse> = {}): CommitsResponse {
  return {
    branch: "main",
    head: H.c6,
    total: graphCommits.length,
    limit: 50,
    has_more: false,
    commits: graphCommits,
    ...overrides,
  };
}

/** Picks commits from `graphCommits` by hash, preserving the given order. */
function pickGraphCommits(...hashes: string[]): CommitSummary[] {
  return hashes.map((hash) => {
    const commit = graphCommits.find((candidate) => candidate.hash === hash);
    if (!commit) throw new Error(`unknown graph fixture commit: ${hash}`);
    return commit;
  });
}

/** A truncated response: the last commit's parents are missing from the list. */
export function makeTruncatedCommits(): CommitsResponse {
  const subset = graphCommits.slice(0, 5); // c6, c4, c5, c3, c2
  const truncatedLast: CommitSummary = {
    ...subset[subset.length - 1],
    // c2's real parent c1 is beyond the page; missingParent is not in the repo
    // at all. Neither may be drawn; both must be tolerated.
    parents: [H.c1, H.missingParent],
  };
  const commits = [...subset.slice(0, -1), truncatedLast];
  return {
    branch: "main",
    head: H.c6,
    total: 42,
    limit: 5,
    has_more: true,
    commits,
  };
}

/**
 * `?branch=<tag>`: the API resolves the tag to a commit and reports
 * `branch: null`, `head: <target hash>`. The tag points at c4 (reachable:
 * c4 ← c3 ← c2 ← c1 ← c0), which is NOT the repository HEAD c6, so tests can
 * tell "the selected target" from "the repository HEAD".
 */
export function makeTagTargetCommits(): CommitsResponse {
  return {
    branch: null,
    head: H.c4,
    total: 5,
    limit: 50,
    has_more: false,
    commits: pickGraphCommits(H.c4, H.c3, H.c2, H.c1, H.c0),
  };
}

/**
 * `?branch=<commit hash>`: same shape as a tag target — `branch: null` and
 * `head` is the requested commit (c3, reachable: c3 ← c2 ← c1 ← c0).
 */
export function makeHashTargetCommits(): CommitsResponse {
  return {
    branch: null,
    head: H.c3,
    total: 4,
    limit: 50,
    has_more: false,
    commits: pickGraphCommits(H.c3, H.c2, H.c1, H.c0),
  };
}

/* --------------------------- graph geometry fixtures ----------------------- */

/** Hashes for the dedicated fork/join and merge geometry fixtures. */
export const G = {
  a: h("a1".repeat(20)),
  b: h("b2".repeat(20)),
  c: h("c3".repeat(20)),
  d: h("d4".repeat(20)),
  e: h("e5".repeat(20)),
  f: h("f6".repeat(20)),
};

/**
 * Fork/join geometry fixture (topological order: every parent is below):
 *
 *   row0 a (lane 0) ─┐
 *   row1 b (lane 1) ─┴→ row2 c (lane 0) → row3 d (lane 0)
 *
 * `b → c` must bend from lane 1 into c's node on lane 0 (never a dangling
 * vertical in lane 1).
 */
export const forkJoinCommits: CommitSummary[] = [
  summary(G.a, [G.c], "2026-12-19T10:00:00+08:00", "feat: 分支 A 的提交"),
  summary(G.b, [G.c], "2026-12-19T09:00:00+08:00", "feat: 分支 B 的提交"),
  summary(G.c, [G.d], "2026-12-18T10:00:00+08:00", "feat: 汇聚提交"),
  summary(G.d, [], "2026-12-17T10:00:00+08:00", "chore: 根提交"),
];

export const forkJoinCommitsResponse: CommitsResponse = {
  branch: "main",
  head: G.a,
  total: forkJoinCommits.length,
  limit: 50,
  has_more: false,
  commits: forkJoinCommits,
};

/**
 * Merge geometry fixture (topological order):
 *
 *   row0 e (lane 0) ──→ row1 c (lane 0) ──→ row3 f (lane 0)
 *          └──────────→ row2 d (lane 1) ──→ f
 *
 * `e → d` bends 0→1; `d → f` bends 1→0 into f's node (also spans rows 1→3 and
 * 2→3 respectively).
 */
export const mergeCommits: CommitSummary[] = [
  summary(G.e, [G.c, G.d], "2026-12-19T10:00:00+08:00", "Merge branch 'feature'"),
  summary(G.c, [G.f], "2026-12-18T10:00:00+08:00", "feat: 分支 C 的提交"),
  summary(G.d, [G.f], "2026-12-18T09:00:00+08:00", "feat: 分支 D 的提交"),
  summary(G.f, [], "2026-12-17T10:00:00+08:00", "chore: 根提交"),
];

export const mergeCommitsResponse: CommitsResponse = {
  branch: "main",
  head: G.e,
  total: mergeCommits.length,
  limit: 50,
  has_more: false,
  commits: mergeCommits,
};

export const featureCommits: CommitsResponse = {
  branch: "feature/graph",
  head: H.c5,
  total: 4,
  limit: 50,
  has_more: false,
  commits: [
    summary(H.c5, [H.c3], "2026-12-17T11:05:00+08:00", "feat: 添加提交图布局算法", {
      refs: [{ type: "branch", name: "feature/graph" }],
      is_head: true,
    }),
    summary(H.c3, [H.c2], "2026-12-17T16:40:00+08:00", "feat: 实现 branch 与 checkout"),
    summary(H.c2, [H.c1], "2026-12-16T14:20:00+08:00", "feat: 实现暂存区与 commit / log"),
    summary(H.c1, [H.c0], "2026-12-15T21:30:00+08:00", "feat: 实现对象存储与 hash-object"),
  ],
};

export const emptyCommits: CommitsResponse = {
  branch: "main",
  head: null,
  total: 0,
  limit: 50,
  has_more: false,
  commits: [],
};

/* ----------------------------- commit details ----------------------------- */

export function makeCommitDetail(overrides: Partial<CommitDetail> = {}): CommitDetail {
  return {
    hash: H.c4,
    short: H.c4.slice(0, 7),
    tree: h("6f7e8d9c0b1a2f3e4d5c6b7a8f9e0d1c2b3a4f5e"),
    parents: [H.c3],
    author: { name: "kirito", email: "kirito@example.com" },
    committer: { name: "kirito", email: "kirito@example.com" },
    author_date: "2026-12-18T09:15:00+08:00",
    commit_date: "2026-12-18T09:15:00+08:00",
    subject: "docs: 补充 Git 内部原理说明",
    message: "docs: 补充 Git 内部原理说明\n\n补全对象模型、引用与暂存区的图解。",
    refs: [],
    is_head: false,
    stats: { files_changed: 2, insertions: 27, deletions: 1 },
    files: [
      {
        path: "README.md",
        old_path: null,
        status: "modified",
        additions: 3,
        deletions: 1,
        binary: false,
        old_hash: h("c3d4e5f60718293a4b5c6d7e8f90123456789012"),
        new_hash: h("d4e5f60718293a4b5c6d7e8f9012345678901234"),
      },
      {
        path: "docs/internals.md",
        old_path: null,
        status: "added",
        additions: 24,
        deletions: 0,
        binary: false,
        old_hash: null,
        new_hash: h("b2c3d4e5f60718293a4b5c6d7e8f901234567890"),
      },
    ],
    ...overrides,
  };
}

/** Commit with a binary file, an empty patch file and a renamed file. */
export function makeMixedCommitDetail(): CommitDetail {
  return makeCommitDetail({
    hash: H.c6,
    short: H.c6.slice(0, 7),
    parents: [H.c4, H.c5],
    subject: "Merge branch 'feature/graph'",
    message: "Merge branch 'feature/graph'\n\n合并提交图布局与前端页面。",
    refs: [
      { type: "branch", name: "main" },
      { type: "tag", name: "v0.1.0" },
    ],
    is_head: true,
    stats: { files_changed: 4, insertions: 30, deletions: 2 },
    files: [
      {
        path: "assets/logo.png",
        old_path: null,
        status: "added",
        additions: 0,
        deletions: 0,
        binary: true,
        old_hash: null,
        new_hash: h("aa11bb22cc33dd44ee55ff660011223344556677"),
      },
      {
        path: "docs/new-name.md",
        old_path: "docs/old-name.md",
        status: "renamed",
        additions: 1,
        deletions: 1,
        binary: false,
        old_hash: h("bb11bb22cc33dd44ee55ff660011223344556677"),
        new_hash: h("cc11bb22cc33dd44ee55ff660011223344556677"),
      },
      {
        path: "docs/internals.md",
        old_path: null,
        status: "modified",
        additions: 20,
        deletions: 1,
        binary: false,
        old_hash: h("dd11bb22cc33dd44ee55ff660011223344556677"),
        new_hash: h("ee11bb22cc33dd44ee55ff660011223344556677"),
      },
      {
        path: "empty.txt",
        old_path: null,
        status: "added",
        additions: 0,
        deletions: 0,
        binary: false,
        old_hash: null,
        new_hash: h("ff11bb22cc33dd44ee55ff660011223344556677"),
      },
    ],
  });
}

/**
 * Commit detail with a trailing-newline change (`notes.txt`) and a mode-only
 * change (`scripts/run.sh`: 100644 → 100755, content identical). Files are in
 * the contract's ascending path order; the mode-only file has 0/0 line stats.
 */
export function makeModeChangeCommitDetail(): CommitDetail {
  return makeCommitDetail({
    hash: H.c4,
    short: H.c4.slice(0, 7),
    subject: "chore: 调整脚本权限并修正文件末尾换行",
    message: "chore: 调整脚本权限并修正文件末尾换行",
    stats: { files_changed: 2, insertions: 1, deletions: 1 },
    files: [
      {
        path: "notes.txt",
        old_path: null,
        status: "modified",
        additions: 1,
        deletions: 1,
        binary: false,
        old_hash: h("d4e5f60718293a4b5c6d7e8f9012345678901234"),
        new_hash: h("e5f60718293a4b5c6d7e8f901234567890123456"),
      },
      {
        path: "scripts/run.sh",
        old_path: null,
        status: "modified",
        additions: 0,
        deletions: 0,
        binary: false,
        old_hash: h("f60718293a4b5c6d7e8f90123456789012345678"),
        new_hash: h("0718293a4b5c6d7e8f901234567890123456789a"),
      },
    ],
  });
}

/* --------------------------------- diffs ---------------------------------- */

export function makeDiff(overrides: Partial<CommitDiffResponse> = {}): CommitDiffResponse {
  return {
    rev: H.c4,
    path: "docs/internals.md",
    old_path: null,
    status: "added",
    binary: false,
    truncated: false,
    additions: 3,
    deletions: 1,
    patch: [
      "diff --git a/docs/internals.md b/docs/internals.md",
      "new file mode 100644",
      "--- /dev/null",
      "+++ b/docs/internals.md",
      "@@ -0,0 +1,3 @@",
      "+# Git 内部原理",
      "+line two",
      "+line three",
      "",
    ].join("\n"),
    ...overrides,
  };
}

export function makeModifiedDiff(): CommitDiffResponse {
  return {
    rev: H.c4,
    path: "README.md",
    old_path: null,
    status: "modified",
    binary: false,
    truncated: false,
    additions: 2,
    deletions: 1,
    patch: [
      "diff --git a/README.md b/README.md",
      "index 1111111..2222222 100644",
      "--- a/README.md",
      "+++ b/README.md",
      "@@ -1,4 +1,5 @@ # mygit",
      " # mygit",
      "-old line",
      "+new line",
      "+another new line",
      " context line",
      "\\ No newline at end of file",
      "",
    ].join("\n"),
  };
}

/**
 * Mode-only change: content is identical, only the mode changes from 100644 to
 * 100755. Per the contract this is `modified` with `old mode`/`new mode`
 * headers, no hunk and 0 additions / 0 deletions.
 */
export function makeModeOnlyDiff(): CommitDiffResponse {
  return {
    rev: H.c4,
    path: "scripts/run.sh",
    old_path: null,
    status: "modified",
    binary: false,
    truncated: false,
    additions: 0,
    deletions: 0,
    patch: [
      "diff --git a/scripts/run.sh b/scripts/run.sh",
      "old mode 100644",
      "new mode 100755",
      "",
    ].join("\n"),
  };
}

/** Mode change plus a content change: old/new mode headers followed by a hunk. */
export function makeModeAndContentDiff(): CommitDiffResponse {
  return {
    rev: H.c4,
    path: "scripts/run.sh",
    old_path: null,
    status: "modified",
    binary: false,
    truncated: false,
    additions: 1,
    deletions: 1,
    patch: [
      "diff --git a/scripts/run.sh b/scripts/run.sh",
      "old mode 100644",
      "new mode 100755",
      "--- a/scripts/run.sh",
      "+++ b/scripts/run.sh",
      "@@ -1,2 +1,2 @@",
      " #!/bin/sh",
      "-echo old",
      "+echo new",
      "",
    ].join("\n"),
  };
}

/**
 * Trailing-newline change: the old file ends with "\n", the new file does not.
 * `\ No newline at end of file` follows the `+` line (new side).
 */
export function makeNoeolDiff(): CommitDiffResponse {
  return {
    rev: H.c4,
    path: "notes.txt",
    old_path: null,
    status: "modified",
    binary: false,
    truncated: false,
    additions: 1,
    deletions: 1,
    patch: [
      "diff --git a/notes.txt b/notes.txt",
      "--- a/notes.txt",
      "+++ b/notes.txt",
      "@@ -1,2 +1,2 @@",
      " alpha",
      "-beta",
      "+beta",
      "\\ No newline at end of file",
      "",
    ].join("\n"),
  };
}

/**
 * Trailing-newline change in the other direction: the old file has no final
 * newline, the new file has one. `\ No newline at end of file` follows the `-`
 * line (old side).
 */
export function makeOldNoeolDiff(): CommitDiffResponse {
  return {
    rev: H.c4,
    path: "notes.txt",
    old_path: null,
    status: "modified",
    binary: false,
    truncated: false,
    additions: 1,
    deletions: 1,
    patch: [
      "diff --git a/notes.txt b/notes.txt",
      "--- a/notes.txt",
      "+++ b/notes.txt",
      "@@ -1,2 +1,2 @@",
      " alpha",
      "-beta",
      "\\ No newline at end of file",
      "+beta",
      "",
    ].join("\n"),
  };
}

/* --------------------------------- trees ---------------------------------- */

export const treeRoot: TreeResponse = {
  rev: H.c6,
  path: "",
  hash: h("0a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d"),
  entries: [
    { name: "docs", path: "docs", type: "tree", mode: "40000", hash: h("5a4b3c2d1e0f9a8b7c6d5e4f3a2b1c0d9e8f7a6b"), short: "5a4b3c2", size: null },
    { name: "src", path: "src", type: "tree", mode: "40000", hash: h("6b5a4c3d2e1f0a9b8c7d6e5f4a3b2c1d0e9f8a7b"), short: "6b5a4c3", size: null },
    { name: ".gitignore", path: ".gitignore", type: "blob", mode: "100644", hash: h("1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b9c0d"), short: "1c2d3e4", size: 148 },
    { name: "README.md", path: "README.md", type: "blob", mode: "100644", hash: h("d4e5f60718293a4b5c6d7e8f9012345678901234"), short: "d4e5f60", size: 5120 },
  ],
};

/** Directory with a Chinese name and a name containing spaces. */
export const treeChineseDir: TreeResponse = {
  rev: H.c6,
  path: "docs/中文 目录",
  hash: h("7c6d5e4f3a2b1c0d9e8f7a6b5c4d3e2f1a0b9c8d"),
  entries: [
    { name: "子目录", path: "docs/中文 目录/子目录", type: "tree", mode: "40000", hash: h("2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e"), short: "2b3c4d5", size: null },
    { name: "说明 文件.md", path: "docs/中文 目录/说明 文件.md", type: "blob", mode: "100644", hash: h("3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e6f"), short: "3c4d5e6", size: 420 },
  ],
};

export const emptyTree: TreeResponse = {
  rev: H.c6,
  path: "empty",
  hash: h("8d7e6f5a4b3c2d1e0f9a8b7c6d5e4f3a2b1c0d9e8"),
  entries: [],
};

/* -------------------------------- objects --------------------------------- */

export const objectBlob: ObjectResponse = {
  hash: h("3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e6f"),
  short: "3c4d5e6",
  type: "blob",
  size: 420,
  binary: false,
  truncated: false,
  text: 'import { useState } from "react";\n\nexport function App() {\n  return null;\n}\n',
};

export const objectBinary: ObjectResponse = {
  hash: h("aa11bb22cc33dd44ee55ff660011223344556677"),
  short: "aa11bb2",
  type: "blob",
  size: 2048,
  binary: true,
  truncated: false,
  text: null,
};

export const objectTruncated: ObjectResponse = {
  hash: h("bb22cc33dd44ee55ff6600112233445566778899aa"),
  short: "bb22cc3",
  type: "blob",
  size: 250000,
  binary: false,
  truncated: true,
  text: "line 1\nline 2\nline 3",
};

export const objectCommit: ObjectResponse = {
  hash: H.c6,
  short: "8f90a1b",
  type: "commit",
  size: 312,
  binary: false,
  truncated: false,
  text: `tree 0a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d
parent ${H.c4}
parent ${H.c5}
author kirito <kirito@example.com> 1797661800 +0800
committer kirito <kirito@example.com> 1797661800 +0800

Merge branch 'feature/graph'
`,
};

/* -------------------------------- errors ---------------------------------- */

export const errorNotFound = {
  error: { code: "not_found" as const, message: "Commit 'deadbeef' not found" },
};

export const errorInvalidLimit = {
  error: {
    code: "invalid_request" as const,
    message: "Query parameter 'limit' must be an integer between 1 and 200",
  },
};

export const errorNotARepo = {
  error: { code: "not_a_git_repo" as const, message: "'D:\\not-a-repo' is not a Git repository" },
};

export const errorInternal = {
  error: { code: "internal_error" as const, message: "Unexpected server error" },
};

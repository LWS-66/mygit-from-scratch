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

/** main: c6(merge) ← c4 ← c3 ← c2 ← c1 ← c0 ; feature/graph: c5 ← c3 */
export const graphCommits: CommitSummary[] = [
  summary(H.c6, [H.c4, H.c5], "2026-12-19T14:30:00+08:00", "Merge branch 'feature/graph'", {
    refs: [
      { type: "branch", name: "main" },
      { type: "tag", name: "v0.1.0" },
    ],
    is_head: true,
  }),
  summary(H.c4, [H.c3], "2026-12-18T09:15:00+08:00", "docs: 补充 Git 内部原理说明"),
  summary(H.c3, [H.c2], "2026-12-17T16:40:00+08:00", "feat: 实现 branch 与 checkout"),
  summary(H.c5, [H.c3], "2026-12-17T11:05:00+08:00", "feat: 添加提交图布局算法", {
    refs: [{ type: "branch", name: "feature/graph" }],
  }),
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

/** A truncated response: last commit's parent is missing from the list. */
export function makeTruncatedCommits(): CommitsResponse {
  const subset = graphCommits.slice(0, 5);
  const truncatedLast: CommitSummary = {
    ...subset[subset.length - 1],
    parents: [H.c0, H.missingParent],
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

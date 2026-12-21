/**
 * TypeScript mirror of `docs/api-contract.md` §3 (mygit Web API v1).
 *
 * Only fields that are part of the frozen contract are declared here. The
 * contract says the server MAY add fields and the frontend MUST ignore unknown
 * ones — so nothing in the app should ever depend on fields not listed here.
 */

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
  /** Whether this is the currently checked-out branch (all false when HEAD is detached). */
  is_head: boolean;
}

export interface TagInfo {
  name: string;
  /** Peeled commit hash (tags that do not peel to a commit are not listed). */
  hash: string;
  short: string;
}

export interface HeadInfo {
  /** Current branch name; null when detached. */
  branch: string | null;
  /** Current commit; null for an empty repo / unborn branch. */
  commit: string | null;
  detached: boolean;
  unborn: boolean;
}

export interface RepoInfo {
  name: string;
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
  /** Parent commits; first is the first parent, merge commits may have several. */
  parents: string[];
  author: Person;
  /** Author date, ISO 8601 with offset. */
  date: string;
  subject: string;
  refs: RefInfo[];
  /** Whether this commit is the one current HEAD points at. */
  is_head: boolean;
}

export interface CommitsResponse {
  /** Requested branch; null when HEAD is detached. */
  branch: string | null;
  /** Commit hash of the selected target; null for an empty repo. */
  head: string | null;
  /** Total reachable commits (not affected by limit). */
  total: number;
  /** Effective limit. */
  limit: number;
  /** total > commits.length */
  has_more: boolean;
  commits: CommitSummary[];
}

export type ChangeStatus = "added" | "modified" | "deleted" | "renamed";

export interface FileChange {
  /** Path after the change (the original path for deletions). */
  path: string;
  /** Non-null only for renames. */
  old_path: string | null;
  status: ChangeStatus;
  additions: number;
  deletions: number;
  binary: boolean;
  /** Blob hash before the change; null for added files. */
  old_hash: string | null;
  /** Blob hash after the change; null for deleted files. */
  new_hash: string | null;
}

export interface CommitDetail {
  hash: string;
  short: string;
  tree: string;
  parents: string[];
  author: Person;
  committer: Person;
  author_date: string;
  commit_date: string;
  subject: string;
  message: string;
  refs: RefInfo[];
  is_head: boolean;
  stats: {
    files_changed: number;
    insertions: number;
    deletions: number;
  };
  files: FileChange[];
}

export interface CommitDiffResponse {
  rev: string;
  path: string;
  old_path: string | null;
  status: ChangeStatus;
  binary: boolean;
  truncated: boolean;
  additions: number;
  deletions: number;
  /** Standard unified diff; empty string for binary files. */
  patch: string;
}

export interface TreeEntry {
  name: string;
  /** Full path relative to the repository root. */
  path: string;
  type: "blob" | "tree";
  /** "100644" | "100755" | "120000" | "40000" */
  mode: string;
  hash: string;
  short: string;
  /** Blob size in bytes; null for trees. */
  size: number | null;
}

export interface TreeResponse {
  /** Resolved full commit hash. */
  rev: string;
  path: string;
  /** Tree object hash of the current directory. */
  hash: string;
  entries: TreeEntry[];
}

export type ObjectType = "blob" | "tree" | "commit" | "tag";

export interface ObjectResponse {
  hash: string;
  short: string;
  type: ObjectType;
  /** Object content size in bytes. */
  size: number;
  binary: boolean;
  truncated: boolean;
  text: string | null;
}

export interface HealthResponse {
  status: "ok";
  name: "mygit";
  version: "0.1.2";
  api_version: 1;
}

export type ErrorCode =
  | "invalid_request"
  | "not_a_git_repo"
  | "not_found"
  | "method_not_allowed"
  | "forbidden"
  | "internal_error";

export interface ErrorResponse {
  error: {
    code: ErrorCode;
    message: string;
    detail?: string;
  };
}

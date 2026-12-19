import { useMemo, useState } from "react";
import { fetchCommits, fetchRepo } from "../api/client";
import type { CommitSummary, RepoInfo } from "../api/types";
import {
  EmptyState,
  ErrorState,
  HeadBadge,
  Legend,
  LoadingState,
  RefBadge,
} from "../components/common";
import { GraphCanvas } from "../components/GraphCanvas";
import { useApi } from "../hooks/useApi";
import { layoutGraph } from "../lib/graph";
import { formatDateTime, formatRelative, shortHash } from "../lib/format";
import { commitHref, treeHref } from "../lib/router";
import { Link, useRouter } from "../router/context";

const LIMITS = [50, 100, 200] as const;
const ROW_HEIGHT = 44;

function readLimit(value: string | null): number {
  const parsed = value === null ? NaN : Number.parseInt(value, 10);
  return (LIMITS as readonly number[]).includes(parsed) ? parsed : 50;
}

function readBranch(value: string | null): string {
  return value && value.trim() !== "" ? value : "";
}

/* -------------------------------------------------------------------------- */
/* Overview panel                                                             */
/* -------------------------------------------------------------------------- */

function RepoOverview({
  repo,
  branch,
}: {
  repo: RepoInfo;
  branch: string;
}) {
  return (
    <section className="panel overview" aria-labelledby="overview-title">
      <h2 id="overview-title" className="panel__title">
        仓库概览
      </h2>
      <dl className="kv">
        <div className="kv__row">
          <dt>仓库</dt>
          <dd className="kv__mono">{repo.name}</dd>
        </div>
        <div className="kv__row">
          <dt>路径</dt>
          <dd className="kv__mono kv__break" title={repo.path}>
            {repo.path}
          </dd>
        </div>
        <div className="kv__row">
          <dt>Git 目录</dt>
          <dd className="kv__mono kv__break" title={repo.git_dir}>
            {repo.git_dir}
            {repo.is_bare ? <span className="badge badge--muted">裸仓库</span> : null}
          </dd>
        </div>
        <div className="kv__row">
          <dt>HEAD</dt>
          <dd>
            {repo.head.detached ? (
              <span className="headline">
                <HeadBadge detached />
                <span className="muted">detached</span>
                <code className="hash" title={repo.head.commit ?? undefined}>
                  {shortHash(repo.head.commit)}
                </code>
              </span>
            ) : repo.head.unborn ? (
              <span className="headline">
                <span className="badge badge--warn">未出生分支</span>
                <code>{repo.head.branch}</code>
              </span>
            ) : (
              <span className="headline">
                <span className="badge badge--branch">{repo.head.branch}</span>
                <code className="hash" title={repo.head.commit ?? undefined}>
                  {shortHash(repo.head.commit)}
                </code>
              </span>
            )}
          </dd>
        </div>
        <div className="kv__row">
          <dt>当前查看</dt>
          <dd>
            <code>{branch || repo.head.branch || "HEAD"}</code>
          </dd>
        </div>
      </dl>

      <h3 className="panel__subtitle">
        分支 <span className="count">{repo.branches.length}</span>
      </h3>
      {repo.branches.length === 0 ? (
        <p className="muted small">还没有分支指向提交。</p>
      ) : (
        <ul className="ref-list">
          {repo.branches.map((branchInfo) => (
            <li key={branchInfo.name}>
              <Link
                to={`/?branch=${encodeURIComponent(branchInfo.name)}`}
                className={
                  branch === branchInfo.name || (!branch && branchInfo.is_head)
                    ? "ref-item ref-item--active"
                    : "ref-item"
                }
                aria-current={branch === branchInfo.name ? "true" : undefined}
              >
                <span className="ref-item__glyph" aria-hidden="true">
                  ⑂
                </span>
                <span className="ref-item__name">{branchInfo.name}</span>
                {branchInfo.is_head ? <span className="ref-item__tag">HEAD</span> : null}
                <code className="hash">{branchInfo.short}</code>
              </Link>
            </li>
          ))}
        </ul>
      )}

      <h3 className="panel__subtitle">
        标签 <span className="count">{repo.tags.length}</span>
      </h3>
      {repo.tags.length === 0 ? (
        <p className="muted small">没有标签。</p>
      ) : (
        <ul className="ref-list">
          {repo.tags.map((tag) => (
            <li key={tag.name}>
              <Link to={commitHref(tag.hash)} className="ref-item">
                <span className="ref-item__glyph" aria-hidden="true">
                  ◆
                </span>
                <span className="ref-item__name">{tag.name}</span>
                <code className="hash">{tag.short}</code>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/* -------------------------------------------------------------------------- */
/* Commit row                                                                 */
/* -------------------------------------------------------------------------- */

/**
 * One commit row: a single `<li>` inside the `<ol className="commit-list">`.
 * It owns both the list-item class (`commit-list__item`, needed for the
 * layout/min-width rule) and the row class (`commit-row`, hover/border rule),
 * plus the hover handler that highlights the matching graph node. Keeping the
 * `<li>` here (and not wrapping it again at the call site) is what avoids
 * `validateDOMNesting`: `<li>` cannot be a descendant of `<li>`.
 */
function CommitRow({
  commit,
  index,
  branch,
  onMouseEnter,
}: {
  commit: CommitSummary;
  index: number;
  branch: string;
  onMouseEnter: () => void;
}) {
  const isMerge = commit.parents.length > 1;
  return (
    <li
      className="commit-list__item commit-row"
      data-testid="commit-row"
      data-hash={commit.hash}
      onMouseEnter={onMouseEnter}
    >
      <Link
        to={commitHref(commit.hash)}
        className="commit-row__link"
        aria-label={`提交 ${commit.short}：${commit.subject}`}
      >
        <span className="commit-row__index" aria-hidden="true">
          {index + 1}
        </span>
        <span className="commit-row__main">
          <span className="commit-row__title">
            <span className="commit-row__subject">{commit.subject || "（无提交说明）"}</span>
            {commit.refs.map((refInfo) => (
              <RefBadge key={`${refInfo.type}:${refInfo.name}`} refInfo={refInfo} link={false} />
            ))}
            {commit.is_head ? <HeadBadge detached={branch === "HEAD"} /> : null}
            {isMerge ? (
              <span className="badge badge--merge" title={`合并提交，${commit.parents.length} 个父提交`}>
                merge · {commit.parents.length}
              </span>
            ) : null}
          </span>
          <span className="commit-row__meta">
            <code className="hash">{commit.short || shortHash(commit.hash)}</code>
            <span className="commit-row__author">{commit.author.name}</span>
            <time dateTime={commit.date} title={formatDateTime(commit.date)}>
              {formatRelative(commit.date)}
            </time>
            <span className="commit-row__date">{formatDateTime(commit.date)}</span>
          </span>
        </span>
      </Link>
    </li>
  );
}

/* -------------------------------------------------------------------------- */
/* Page                                                                       */
/* -------------------------------------------------------------------------- */

export function CommitGraphPage() {
  const { location, navigate } = useRouter();
  const search = location.search;
  const params = useMemo(() => new URLSearchParams(search), [search]);
  const branch = readBranch(params.get("branch"));
  const limit = readLimit(params.get("limit"));
  // Hash committed by a ref-link click; highlighted in the graph when present.
  const hashFromQuery = params.get("hash") ?? "";

  const repoState = useApi<RepoInfo>("repo", (signal) => fetchRepo({ signal }));
  const commitsKey = `commits:${branch}|${limit}`;
  const commitsState = useApi(commitsKey, (signal) =>
    fetchCommits({ branch: branch || undefined, limit }, { signal }),
  );

  // Local highlight of the hovered/clicked row name is handled purely via CSS;
  // the `?hash=` query is only used for deep-linking a highlight.
  const [hoveredHash, setHoveredHash] = useState<string | null>(null);

  const layout = useMemo(
    () => layoutGraph(commitsState.data?.commits ?? []),
    [commitsState.data],
  );

  const setQuery = (next: { branch?: string; limit?: number; hash?: string | null }) => {
    const merged = new URLSearchParams(search);
    if (next.branch !== undefined) {
      if (next.branch) merged.set("branch", next.branch);
      else merged.delete("branch");
    }
    if (next.limit !== undefined) {
      if (next.limit === 50) merged.delete("limit");
      else merged.set("limit", String(next.limit));
    }
    if (next.hash !== undefined) {
      if (next.hash) merged.set("hash", next.hash);
      else merged.delete("hash");
    }
    const qs = merged.toString();
    navigate(qs ? `/?${qs}` : "/");
    if (next.branch !== undefined || next.limit !== undefined) {
      setHoveredHash(null);
    }
  };

  const onBranchChange = (value: string) => setQuery({ branch: value });
  const onLimitChange = (value: number) => setQuery({ limit: value });

  /* ----------------------------- header / filters ------------------------- */

  const headLabel = (() => {
    if (!repoState.data) return null;
    const head = repoState.data.head;
    if (head.detached) return `detached @ ${shortHash(head.commit)}`;
    if (head.unborn || !head.commit) return `${head.branch ?? "HEAD"}（未出生）`;
    return `${head.branch}@${shortHash(head.commit)}`;
  })();

  const heading = (() => {
    if (branch) return branch;
    return commitsState.data?.branch ?? repoState.data?.head.branch ?? "HEAD";
  })();

  const branchOptions = useMemo(() => {
    const names = repoState.data?.branches.map((b) => b.name) ?? [];
    // The `?branch=` query may name a tag/hash that is not in `branches`;
    // keep it selectable so the control reflects what is being viewed.
    if (branch && !names.includes(branch)) return [branch, ...names];
    return names;
  }, [repoState.data, branch]);

  // The tree link targets whatever commit is being viewed. For a branch target
  // `commits.branch` is that branch; for a tag/hash target the API reports
  // `branch: null` and `head` = the resolved target commit, so the link goes to
  // `/tree/<target hash>` instead of falling back to the repository HEAD branch
  // (`main`). Only when neither response has a target (loading / empty repo)
  // does it fall back to the HEAD branch / "HEAD".
  const treeRev =
    commitsState.data?.branch ??
    commitsState.data?.head ??
    repoState.data?.head.branch ??
    "HEAD";
  const canTree = repoState.status === "success" && !repoState.data?.head.unborn;

  /* ------------------------------- render ---------------------------------- */

  return (
    <div className="page page--graph">
      <div className="page__head graph-head">
        <div className="page__titles">
          <h1 className="page__title">
            <span className="page__title-icon" aria-hidden="true">
              <svg width="20" height="20" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6">
                <circle cx="8" cy="8" r="2.75" />
                <path d="M1.25 8h4M10.75 8h4" />
              </svg>
            </span>
            提交图
          </h1>
          <p className="page__subtitle">
            {repoState.data ? (
              <>
                <code className="repo-name">{repoState.data.name}</code>
                {headLabel ? (
                  <>
                    <span className="dot-sep" aria-hidden="true">
                      ·
                    </span>
                    <span className="muted">HEAD</span>{" "}
                    <code className="head-label" title={repoState.data.head.commit ?? undefined}>
                      {headLabel}
                    </code>
                  </>
                ) : null}
              </>
            ) : repoState.status === "error" ? (
              <span className="muted">仓库信息不可用</span>
            ) : (
              <span className="muted">正在读取仓库信息…</span>
            )}
          </p>
        </div>

        <div className="toolbar" role="group" aria-label="提交图筛选">
          <label className="field">
            <span className="field__label">分支</span>
            <select
              className="select"
              aria-label="选择分支"
              value={branch || (repoState.data?.head.branch ?? "")}
              onChange={(event) => onBranchChange(event.target.value)}
              disabled={branchOptions.length === 0}
              data-testid="branch-select"
            >
              {branchOptions.includes("HEAD") ? null : (
                <option value={repoState.data?.head.branch ?? "HEAD"}>
                  {repoState.data?.head.branch
                    ? `${repoState.data.head.branch}（HEAD）`
                    : "HEAD"}
                </option>
              )}
              {branchOptions.map((name) => {
                const info = repoState.data?.branches.find((b) => b.name === name);
                return (
                  <option key={name} value={name}>
                    {name}
                    {info?.is_head ? "（HEAD）" : ""}
                  </option>
                );
              })}
            </select>
          </label>

          <label className="field">
            <span className="field__label">显示数量</span>
            <select
              className="select"
              aria-label="提交数量上限"
              value={limit}
              onChange={(event) => onLimitChange(Number(event.target.value))}
              data-testid="limit-select"
            >
              {LIMITS.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </label>

          <Link
            to={treeHref(treeRev)}
            className={canTree ? "btn btn--ghost" : "btn btn--ghost btn--disabled"}
            aria-disabled={canTree ? undefined : true}
            tabIndex={canTree ? undefined : -1}
            title={canTree ? "在文件树中浏览当前查看目标（分支 / 标签 / 提交）的文件" : "仓库还没有提交，无法浏览文件树"}
          >
            浏览文件树
          </Link>
        </div>
      </div>

      {repoState.status === "error" ? (
        <ErrorState
          error={repoState.error}
          title="读取仓库信息失败"
          onRetry={repoState.reload}
        />
      ) : null}

      <div className="graph-layout">
        <main className="graph-main" aria-label="提交历史">
          {commitsState.status === "loading" ? (
            <div className="panel">
              <LoadingState label="正在加载提交历史…" />
            </div>
          ) : commitsState.status === "error" && commitsState.error ? (
            <div className="panel">
              {commitsState.error.isNotFound ? (
                <EmptyState
                  title={`找不到分支 “${branch}”`}
                  icon="⑂"
                >
                  <p>
                    后端返回：<code>{commitsState.error.message}</code>
                  </p>
                  <p>该分支/引用可能已被删除，或名称拼写有误。</p>
                  <button type="button" className="btn" onClick={() => setQuery({ branch: "", hash: null })}>
                    查看 HEAD 的提交图
                  </button>
                </EmptyState>
              ) : (
                <ErrorState
                  error={commitsState.error}
                  title="加载提交历史失败"
                  onRetry={commitsState.reload}
                />
              )}
            </div>
          ) : commitsState.data && commitsState.data.commits.length === 0 ? (
            <div className="panel">
              <EmptyState title="这个仓库还没有提交" icon="∅">
                <p>仓库为空（空仓库或未出生分支），先在终端里跑一遍最小闭环：</p>
                <pre className="codeblock">
                  <code>
                    {"mygit init\nmygit add README.md\nmygit commit -m \"init: first commit\""}
                  </code>
                </pre>
                <p>
                  完成后再回到这里，提交图就会显示出来。当前 HEAD：
                  <code>{repoState.data?.head.branch ?? "main"}</code>
                  ，提交总数 0。
                </p>
              </EmptyState>
            </div>
          ) : commitsState.data ? (
            <div className="panel graph-panel">
              <div className="graph-summary" data-testid="graph-summary">
                <span className="graph-summary__item">
                  <span className="muted">目标</span> <code>{heading}</code>
                </span>
                <span className="graph-summary__item">
                  <span className="muted">提交总数</span>{" "}
                  <strong data-testid="total-count">{commitsState.data.total}</strong>
                </span>
                <span className="graph-summary__item">
                  <span className="muted">已加载</span>{" "}
                  <strong data-testid="loaded-count">{commitsState.data.commits.length}</strong>
                </span>
                <span className="graph-summary__item">
                  <span className="muted">limit</span> <code>{commitsState.data.limit}</code>
                </span>
                {commitsState.data.has_more ? (
                  <span className="notice notice--warn" data-testid="has-more" role="status">
                    还有 {Math.max(0, commitsState.data.total - commitsState.data.commits.length)} 个更早的提交未显示（
                    has_more）。可调大显示数量，或从更早的提交继续查看。
                  </span>
                ) : (
                  <span className="notice notice--ok" data-testid="all-loaded">
                    已加载全部 {commitsState.data.total} 个提交
                  </span>
                )}
                <span className="graph-summary__spacer" />
                <Legend />
              </div>

              <div className="graph-body">
                <div className="graph-body__canvas" aria-hidden="true">
                  <GraphCanvas
                    layout={layout}
                    rowHeight={ROW_HEIGHT}
                    highlightHash={hoveredHash ?? (hashFromQuery || null)}
                    headHash={commitsState.data.head}
                  />
                </div>
                <ol
                  className="commit-list"
                  aria-label="提交列表"
                  onMouseLeave={() => setHoveredHash(null)}
                >
                  {commitsState.data.commits.map((commit, index) => (
                    <CommitRow
                      key={commit.hash}
                      commit={commit}
                      index={index}
                      branch={branch}
                      onMouseEnter={() => setHoveredHash(commit.hash)}
                    />
                  ))}
                </ol>
              </div>
            </div>
          ) : (
            <div className="panel">
              <LoadingState label="正在加载提交历史…" />
            </div>
          )}
        </main>

        <aside className="graph-aside" aria-label="仓库概览">
          {repoState.data ? (
            <RepoOverview repo={repoState.data} branch={branch} />
          ) : repoState.status === "loading" ? (
            <div className="panel">
              <LoadingState label="正在读取仓库信息…" />
            </div>
          ) : null}
        </aside>
      </div>
    </div>
  );
}

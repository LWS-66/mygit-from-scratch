import { useCallback, useEffect, useMemo } from "react";
import { fetchRepo } from "./api/client";
import type { RepoInfo } from "./api/types";
import { Brand, EmptyState, HeadBadge } from "./components/common";
import { useApi } from "./hooks/useApi";
import { shortHash } from "./lib/format";
import { treeHref } from "./lib/router";
import { CommitDetailPage } from "./pages/CommitDetailPage";
import { CommitGraphPage } from "./pages/CommitGraphPage";
import { TreePage } from "./pages/TreePage";
import { Link, useRouter } from "./router/context";

/* -------------------------------------------------------------------------- */
/* Top bar                                                                    */
/* -------------------------------------------------------------------------- */

function TopBar({ repoState }: { repoState: ReturnType<typeof useApi<RepoInfo>> }) {
  const { location, navigate } = useRouter();
  const repo = repoState.data;
  const route = location.route;
  const params = useMemo(() => new URLSearchParams(location.search), [location.search]);
  const activeBranch = route.name === "graph" ? params.get("branch") ?? "" : "";

  const headText = (() => {
    if (!repo) return null;
    const head = repo.head;
    if (head.detached) return `detached @ ${shortHash(head.commit)}`;
    if (head.unborn || !head.commit) return `${head.branch ?? "HEAD"}（未出生）`;
    return `${head.branch}@${shortHash(head.commit)}`;
  })();

  const treeRev = repo
    ? repo.head.detached || repo.head.unborn || !repo.head.branch
      ? "HEAD"
      : repo.head.branch
    : "HEAD";

  const onBranchChange = (value: string) => {
    // Navigating from a tree page switches the tree to the chosen branch;
    // elsewhere it filters the commit graph.
    if (route.name === "tree") {
      navigate(treeHref(value));
    } else {
      navigate(value ? `/?branch=${encodeURIComponent(value)}` : "/");
    }
  };

  const branchOptions = useMemo(() => {
    const list = repo?.branches.map((b) => b.name) ?? [];
    if (activeBranch && !list.includes(activeBranch)) return [activeBranch, ...list];
    return list;
  }, [repo, activeBranch]);

  const selectValue: string = (() => {
    if (route.name === "tree") {
      const rev = route.rev;
      if (branchOptions.includes(rev)) return rev;
      const headBranch = repo?.head.branch ?? "";
      return branchOptions.includes(headBranch) ? headBranch : (branchOptions[0] ?? "");
    }
    if (activeBranch) return activeBranch;
    return repo?.head.branch ?? branchOptions[0] ?? "";
  })();

  return (
    <header className="topbar">
      <Link to="/" className="topbar__brand" aria-label="mygit 首页">
        <Brand />
      </Link>

      <div className="topbar__repo">
        {repo ? (
          <>
            <span className="topbar__repo-name" title={repo.path} data-testid="repo-name">
              {repo.name}
            </span>
            {repo.is_bare ? <span className="badge badge--muted">bare</span> : null}
            <span className="topbar__head" data-testid="head-status" title={`HEAD: ${headText}`}>
              {repo.head.detached ? <HeadBadge detached /> : <HeadBadge />}
              <code className="head-label">{headText}</code>
            </span>
          </>
        ) : repoState.status === "error" ? (
          <span className="topbar__repo-name topbar__repo-name--error">仓库不可用</span>
        ) : (
          <span className="topbar__repo-name topbar__repo-name--loading">
            <span className="spinner spinner--small" aria-hidden="true" /> 读取仓库信息…
          </span>
        )}
      </div>

      <nav className="topbar__nav" aria-label="主导航">
        <Link
          to="/"
          className={route.name === "graph" ? "nav-link nav-link--active" : "nav-link"}
          aria-current={route.name === "graph" ? "page" : undefined}
        >
          <span className="nav-link__glyph" aria-hidden="true">
            <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6">
              <circle cx="8" cy="8" r="2.75" />
              <path d="M1.25 8h4M10.75 8h4" />
            </svg>
          </span>
          提交图
        </Link>
        <Link
          to={treeHref(treeRev)}
          className={route.name === "tree" ? "nav-link nav-link--active" : "nav-link"}
          aria-current={route.name === "tree" ? "page" : undefined}
        >
          <span className="nav-link__glyph" aria-hidden="true">
            <svg width="15" height="15" viewBox="0 0 16 16" fill="currentColor">
              <path d="M2 3.5a1 1 0 0 1 1-1h3.2l1.3 1.3H13a1 1 0 0 1 1 1v7.7a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V3.5Z" />
            </svg>
          </span>
          文件树
        </Link>
      </nav>

      <div className="topbar__tools">
        <label className="topbar__branch">
          <span className="sr-only">切换分支</span>
          <select
            className="select select--topbar"
            aria-label="切换分支"
            value={selectValue}
            onChange={(event) => onBranchChange(event.target.value)}
            disabled={branchOptions.length === 0}
            data-testid="topbar-branch-select"
          >
            {branchOptions.length === 0 ? (
              <option value="">{repo?.head.branch ? `${repo.head.branch}（HEAD）` : "无分支"}</option>
            ) : null}
            {branchOptions.map((name) => {
              const info = repo?.branches.find((b) => b.name === name);
              return (
                <option key={name} value={name}>
                  {name}
                  {info?.is_head ? "（HEAD）" : ""}
                </option>
              );
            })}
          </select>
        </label>
      </div>
    </header>
  );
}

/* -------------------------------------------------------------------------- */
/* Not found page                                                             */
/* -------------------------------------------------------------------------- */

function NotFoundPage() {
  return (
    <div className="page">
      <div className="panel not-found-panel">
        <EmptyState title="页面不存在" icon="404">
          <p>这个地址没有对应的页面。可用的页面：提交图（/）、提交详情（/commit/&lt;hash&gt;）、文件树（/tree/&lt;rev&gt;）。</p>
          <p>
            <Link to="/" className="btn btn--primary">
              返回提交图
            </Link>
          </p>
        </EmptyState>
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* App shell                                                                  */
/* -------------------------------------------------------------------------- */

export function App() {
  const { location } = useRouter();
  const repoState = useApi<RepoInfo>("repo", (signal) => fetchRepo({ signal }));

  // While `/api/repo` fails, the graph page still tries `/api/commits`; show a
  // compact banner above the page and let the page-level error do the rest.
  // Browser back/forward is handled by the router provider's popstate listener;
  // scroll to top on route changes so deep links behave like real pages.
  useEffect(() => {
    window.scrollTo({ top: 0 });
  }, [location.pathname]);

  const renderRoute = useCallback(() => {
    const route = location.route;
    if (route.name === "graph") return <CommitGraphPage />;
    if (route.name === "commit") return <CommitDetailPage hash={route.hash} />;
    if (route.name === "tree") return <TreePage rev={route.rev} rawPath={route.path} />;
    return <NotFoundPage />;
  }, [location.route]);

  return (
    <div className="app">
      <a className="skip-link" href="#main-content">
        跳到主要内容
      </a>
      <TopBar repoState={repoState} />
      <div id="main-content" className="app__main" tabIndex={-1}>
        {repoState.status === "error" && repoState.error ? (
          <div className="banner banner--error" data-testid="repo-error-banner">
            <div className="banner__body">
              <strong>读取仓库信息失败：</strong>
              <span>{repoState.error.message}</span>
            </div>
            <div className="banner__actions">
              <button type="button" className="btn btn--small btn--primary" onClick={repoState.reload}>
                重试
              </button>
            </div>
          </div>
        ) : null}
        {renderRoute()}
      </div>
      <footer className="app__footer">
        <span>
          mygit v0.1 · 只读浏览 · API 相对路径 <code>/api</code>
        </span>
        <span className="muted">
          <Link to="/" className="footer-link">
            提交图
          </Link>{" "}
          · <code>mygit web --repo &lt;path&gt;</code>
        </span>
      </footer>
    </div>
  );
}

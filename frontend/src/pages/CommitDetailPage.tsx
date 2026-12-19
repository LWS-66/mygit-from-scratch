import { useEffect, useMemo, useRef, useState } from "react";
import { fetchCommit, fetchCommitDiff } from "../api/client";
import type { CommitDetail, FileChange } from "../api/types";
import {
  DiffStat,
  EmptyState,
  ErrorState,
  HeadBadge,
  LoadingState,
  RefBadge,
} from "../components/common";
import { DiffView } from "../components/DiffView";
import { useApi } from "../hooks/useApi";
import { formatDateTimeSeconds, shortHash, statusLabel } from "../lib/format";
import { commitHref, treeHref } from "../lib/router";
import { Link } from "../router/context";

/* -------------------------------------------------------------------------- */
/* File change list item                                                      */
/* -------------------------------------------------------------------------- */

function ChangeStatusBadge({ status }: { status: FileChange["status"] }) {
  return (
    <span
      className={`badge badge--change badge--change-${status}`}
      title={`变更类型：${status}（${statusLabel(status)}）`}
    >
      {statusLabel(status)}
    </span>
  );
}

function FileRow({
  file,
  selected,
  onSelect,
}: {
  file: FileChange;
  selected: boolean;
  onSelect: (path: string) => void;
}) {
  return (
    <li>
      <button
        type="button"
        className={selected ? "file-row file-row--selected" : "file-row"}
        onClick={() => onSelect(file.path)}
        aria-pressed={selected}
        aria-current={selected ? "true" : undefined}
        data-testid={`file-row-${file.path}`}
        title={file.old_path ? `${file.old_path} → ${file.path}` : file.path}
      >
        <ChangeStatusBadge status={file.status} />
        <span className="file-row__path">
          {file.old_path ? (
            <>
              <span className="file-row__oldpath">{file.old_path}</span>
              <span className="file-row__arrow" aria-hidden="true">
                →
              </span>
            </>
          ) : null}
          <span className="file-row__name">{file.path}</span>
        </span>
        <span className="file-row__stat">
          {file.binary ? (
            <span className="badge badge--muted" title="二进制文件">
              bin
            </span>
          ) : (
            <DiffStat additions={file.additions} deletions={file.deletions} compact />
          )}
        </span>
      </button>
    </li>
  );
}

/* -------------------------------------------------------------------------- */
/* Commit header                                                              */
/* -------------------------------------------------------------------------- */

function CommitHeader({ commit }: { commit: CommitDetail }) {
  const detached = commit.parents.length === 0;
  return (
    <section className="panel commit-head" aria-labelledby="commit-title">
      <div className="commit-head__top">
        <div className="commit-head__titles">
          <h1 id="commit-title" className="commit-head__subject">
            {commit.subject || "（无提交说明）"}
          </h1>
          <p className="commit-head__hash-line">
            <code className="hash hash--full" data-testid="full-hash" title="完整 commit hash">
              {commit.hash}
            </code>
            <span className="badge badge--muted">commit</span>
            {commit.refs.map((refInfo) => (
              <RefBadge key={`${refInfo.type}:${refInfo.name}`} refInfo={refInfo} link={false} />
            ))}
            {commit.is_head ? <HeadBadge /> : null}
          </p>
        </div>
        <Link to={treeHref(commit.hash)} className="btn btn--primary" data-testid="browse-tree-link">
          浏览该提交文件树
          <span aria-hidden="true"> →</span>
        </Link>
      </div>

      {commit.message.includes("\n") ? (
        <pre className="commit-head__message" data-testid="commit-message">
          {commit.message}
        </pre>
      ) : (
        <p className="commit-head__message commit-head__message--single" data-testid="commit-message">
          {commit.message}
        </p>
      )}

      <dl className="meta-grid">
        <div className="meta-grid__item">
          <dt>作者</dt>
          <dd>
            {commit.author.name} <span className="muted">&lt;{commit.author.email}&gt;</span>
          </dd>
        </div>
        <div className="meta-grid__item">
          <dt>作者时间</dt>
          <dd>
            <time dateTime={commit.author_date}>{formatDateTimeSeconds(commit.author_date)}</time>
          </dd>
        </div>
        <div className="meta-grid__item">
          <dt>提交者</dt>
          <dd>
            {commit.committer.name} <span className="muted">&lt;{commit.committer.email}&gt;</span>
          </dd>
        </div>
        <div className="meta-grid__item">
          <dt>提交时间</dt>
          <dd>
            <time dateTime={commit.commit_date}>{formatDateTimeSeconds(commit.commit_date)}</time>
          </dd>
        </div>
        <div className="meta-grid__item">
          <dt>父提交</dt>
          <dd>
            {commit.parents.length === 0 ? (
              <span className="muted">无（根提交）</span>
            ) : (
              <ul className="parent-list">
                {commit.parents.map((parent, index) => (
                  <li key={parent}>
                    <Link
                      to={commitHref(parent)}
                      className="parent-link"
                      data-testid={`parent-link-${index}`}
                      title={`${parent}${index === 0 && commit.parents.length > 1 ? "（第一父提交）" : ""}`}
                    >
                      <code className="hash">{shortHash(parent)}</code>
                      {commit.parents.length > 1 ? (
                        <span className="parent-link__note">
                          {index === 0 ? "第一父" : `第 ${index + 1} 父`}
                        </span>
                      ) : null}
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </dd>
        </div>
        <div className="meta-grid__item">
          <dt>Tree</dt>
          <dd>
            <code className="hash" title={commit.tree}>
              {shortHash(commit.tree)}
            </code>
          </dd>
        </div>
        <div className="meta-grid__item">
          <dt>变更统计</dt>
          <dd data-testid="commit-stats">
            {commit.stats.files_changed} 个文件，
            <span className="diffstat__add">+{commit.stats.insertions}</span>{" "}
            <span className="diffstat__del">−{commit.stats.deletions}</span>
          </dd>
        </div>
      </dl>

      <p className="commit-head__hint muted small">
        {detached
          ? "根提交没有父提交；diff 基准为空树，因此所有文件都显示为「新增」。"
          : commit.parents.length > 1
            ? "合并提交的 diff 以第一父提交为基准。"
            : "diff 基准为唯一父提交。"}
      </p>
    </section>
  );
}

/* -------------------------------------------------------------------------- */
/* Page                                                                       */
/* -------------------------------------------------------------------------- */

export function CommitDetailPage({ hash }: { hash: string }) {
  const commitKey = `commit:${hash}`;
  const commitState = useApi<CommitDetail>(commitKey, (signal) =>
    fetchCommit(hash, { signal }),
  );

  const [selectedPath, setSelectedPath] = useState<string | null>(null);
  const lastCommitHashRef = useRef<string | null>(null);

  const files = commitState.data?.files ?? [];

  // Default-select the first file whenever a new commit loads (or the selected
  // path no longer exists in the fresh file list).
  useEffect(() => {
    const commit = commitState.data;
    if (!commit) return;
    const isNewCommit = lastCommitHashRef.current !== commit.hash;
    if (isNewCommit) {
      lastCommitHashRef.current = commit.hash;
      setSelectedPath(commit.files[0]?.path ?? null);
      return;
    }
    setSelectedPath((current) => {
      if (current && commit.files.some((file) => file.path === current)) return current;
      return commit.files[0]?.path ?? null;
    });
  }, [commitState.data]);

  const selectedFile = useMemo(
    () => files.find((file) => file.path === selectedPath) ?? null,
    [files, selectedPath],
  );

  // Request the diff for the selected file only once the commit has loaded.
  const diffKey =
    commitState.status === "success" && selectedPath !== null && selectedFile !== null
      ? `diff:${commitState.data!.hash}:${selectedPath}`
      : null;
  const diffState = useApi(diffKey, (signal) =>
    fetchCommitDiff(commitState.data!.hash, selectedPath!, { signal }),
  );

  // Reset the selected file when navigating to a different commit href (the
  // route parameter changes before the new commit data arrives).
  useEffect(() => {
    setSelectedPath(null);
    lastCommitHashRef.current = null;
  }, [hash]);

  /* --------------------------- commit-level states ------------------------- */

  if (commitState.status === "loading" || commitState.status === "idle") {
    return (
      <div className="page page--commit">
        <div className="panel">
          <LoadingState label={`正在加载提交 ${hash.slice(0, 12)}…`} />
        </div>
      </div>
    );
  }

  if (commitState.status === "error" && commitState.error) {
    const error = commitState.error;
    if (error.isNotFound) {
      return (
        <div className="page page--commit">
          <div className="panel not-found-panel">
            <EmptyState title="未找到提交" icon="∅">
              <p>
                找不到 hash 为 <code className="hash">{hash}</code> 的提交。
              </p>
              <p className="muted">后端返回：{error.message}</p>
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
    const isInvalid = error.code === "invalid_request";
    return (
      <div className="page page--commit">
        <div className="panel not-found-panel">
          <ErrorState
            error={error}
            title={isInvalid ? "无效的提交引用" : "加载提交失败"}
            onRetry={commitState.reload}
          />
          <p className="not-found-panel__back">
            <Link to="/" className="btn btn--ghost">
              ← 返回提交图
            </Link>
          </p>
        </div>
      </div>
    );
  }

  const commit = commitState.data!;

  /* ------------------------------- render ---------------------------------- */

  return (
    <div className="page page--commit">
      <nav className="breadcrumb" aria-label="面包屑">
        <Link to="/" className="breadcrumb__link">
          提交图
        </Link>
        <span className="breadcrumb__sep" aria-hidden="true">
          /
        </span>
        <span className="breadcrumb__current" aria-current="page">
          <code>{commit.short}</code>
        </span>
      </nav>

      <CommitHeader commit={commit} />

      <div className="commit-body">
        <section className="panel files-panel" aria-labelledby="files-title">
          <h2 id="files-title" className="panel__title">
            文件变更 <span className="count">{files.length}</span>
          </h2>
          {files.length === 0 ? (
            <EmptyState title="该提交没有文件变更" icon="∅" compact>
              <p>提交内容与基准树相同（例如空提交）。</p>
            </EmptyState>
          ) : (
            <ul className="file-list" role="listbox" aria-label="文件变更列表">
              {files.map((file) => (
                <FileRow
                  key={`${file.path}:${file.status}`}
                  file={file}
                  selected={file.path === selectedPath}
                  onSelect={(path) => setSelectedPath(path)}
                />
              ))}
            </ul>
          )}
        </section>

        <section className="panel diff-panel" aria-labelledby="diff-title">
          <h2 id="diff-title" className="panel__title">
            Diff
            {selectedFile ? (
              <span className="panel__title-note">
                <code>{selectedFile.path}</code>
              </span>
            ) : null}
          </h2>
          {selectedFile ? (
            <DiffView
              path={selectedFile.path}
              oldPath={selectedFile.old_path}
              status={selectedFile.status}
              diff={diffState.data}
              loading={
                diffState.status === "loading" ||
                (diffState.status === "idle" && diffKey !== null)
              }
              error={diffState.status === "error" ? diffState.error : null}
              onRetry={diffState.reload}
              binaryHint={selectedFile.binary}
            />
          ) : (
            <EmptyState title="选择一个文件查看 diff" icon="∅" compact>
              <p>左侧没有可显示的文件变更。</p>
            </EmptyState>
          )}
        </section>
      </div>
    </div>
  );
}

import { useEffect, useMemo, useRef, useState } from "react";
import { fetchObject, fetchTree } from "../api/client";
import type { ObjectResponse, TreeEntry, TreeResponse } from "../api/types";
import {
  EmptyState,
  ErrorState,
  Icon,
  LoadingState,
} from "../components/common";
import { ObjectView } from "../components/ObjectView";
import { useApi } from "../hooks/useApi";
import { formatSize } from "../lib/format";
import { treeHref } from "../lib/router";
import { Link, useRouter } from "../router/context";

/* -------------------------------------------------------------------------- */
/* Helpers                                                                    */
/* -------------------------------------------------------------------------- */

interface Crumb {
  name: string;
  /** Directory path from the repo root; "" for the root crumb itself. */
  path: string;
}

/** `frontend/src` → [{name:"frontend", path:"frontend"}, {name:"src", path:"frontend/src"}] */
export function pathToCrumbs(path: string): Crumb[] {
  if (!path) return [];
  const parts = path.split("/").filter(Boolean);
  const crumbs: Crumb[] = [];
  let acc = "";
  for (const part of parts) {
    acc = acc ? `${acc}/${part}` : part;
    crumbs.push({ name: part, path: acc });
  }
  return crumbs;
}

/** Parent directory of `path`; "" when already at the root. */
export function parentPath(path: string): string {
  const parts = path.split("/").filter(Boolean);
  parts.pop();
  return parts.join("/");
}

/* -------------------------------------------------------------------------- */
/* Entry table                                                                */
/* -------------------------------------------------------------------------- */

function EntryRow({
  entry,
  selected,
  onOpenDirectory,
  onOpenFile,
}: {
  entry: TreeEntry;
  selected: boolean;
  onOpenDirectory: (entry: TreeEntry) => void;
  onOpenFile: (entry: TreeEntry) => void;
}) {
  const isDir = entry.type === "tree";
  return (
    <div
      className={`tree-row${isDir ? " tree-row--dir" : " tree-row--file"}${
        selected ? " tree-row--selected" : ""
      }`}
      role="row"
      data-testid={`tree-row-${entry.name}`}
      data-type={entry.type}
    >
      <div className="tree-row__cell tree-row__cell--name" role="cell">
        {isDir ? (
          <button
            type="button"
            className="tree-entry tree-entry--dir"
            onClick={() => onOpenDirectory(entry)}
            title={`打开目录 ${entry.path}`}
          >
            <Icon name="folder" />
            <span className="tree-entry__name">{entry.name}</span>
            <span className="tree-entry__slash" aria-hidden="true">
              /
            </span>
          </button>
        ) : (
          <button
            type="button"
            className="tree-entry tree-entry--file"
            onClick={() => onOpenFile(entry)}
            aria-pressed={selected}
            title={`查看文件 ${entry.path}`}
          >
            <Icon name="file" />
            <span className="tree-entry__name">{entry.name}</span>
          </button>
        )}
      </div>
      <div className="tree-row__cell tree-row__cell--type" role="cell">
        {isDir ? (
          <span className="badge badge--type-tree">目录</span>
        ) : (
          <span className="badge badge--type-blob">文件</span>
        )}
      </div>
      <div className="tree-row__cell tree-row__cell--mode" role="cell">
        <code className="mode" title={`mode ${entry.mode}`}>
          {entry.mode}
        </code>
      </div>
      <div className="tree-row__cell tree-row__cell--hash" role="cell">
        <code className="hash" title={entry.hash}>
          {entry.short}
        </code>
      </div>
      <div className="tree-row__cell tree-row__cell--size" role="cell">
        {isDir ? <span className="muted">—</span> : <span title={`${entry.size ?? 0} 字节`}>{formatSize(entry.size)}</span>}
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Page                                                                       */
/* -------------------------------------------------------------------------- */

export function TreePage({
  rev,
  rawPath,
}: {
  /** Decoded rev from `/tree/:rev`. */
  rev: string;
  /** Decoded `?path=` from the URL. */
  rawPath: string;
}) {
  const { navigate } = useRouter();
  const path = rawPath.replace(/^\/+|\/+$/g, "");
  const treeKey = `tree:${rev}|${path}`;
  const treeState = useApi<TreeResponse>(treeKey, (signal) => fetchTree(rev, path, { signal }));

  // Resolved rev (full commit hash) once the first tree response arrives; used
  // as the base for directory/file links so the URL becomes stable.
  const resolvedRev = treeState.data?.rev ?? rev;

  const [selectedEntry, setSelectedEntry] = useState<TreeEntry | null>(null);
  const lastLocatorRef = useRef<string>("");

  // Clear the object viewer when the directory/rev changes.
  useEffect(() => {
    const locator = `${rev}|${path}`;
    if (lastLocatorRef.current !== locator) {
      lastLocatorRef.current = locator;
      setSelectedEntry(null);
    }
  }, [rev, path]);

  const goToDirectory = (dirPath: string) => {
    navigate(treeHref(resolvedRev === rev ? rev : resolvedRev, dirPath));
  };

  const objectKey = selectedEntry ? `object:${selectedEntry.hash}` : null;
  const objectState = useApi<ObjectResponse>(objectKey, (signal) =>
    fetchObject(selectedEntry!.hash, { signal }),
  );

  const crumbs = useMemo(() => pathToCrumbs(path), [path]);
  const entries = treeState.data?.entries ?? [];
  // The API already sorts directories first; keep that order but be defensive
  // if a server ever returns unsorted entries (stable partition).
  const orderedEntries = useMemo(() => {
    const dirs = entries.filter((entry) => entry.type === "tree");
    const blobs = entries.filter((entry) => entry.type !== "tree");
    return [...dirs, ...blobs];
  }, [entries]);

  const openEntry = (entry: TreeEntry) => {
    if (entry.type === "tree") {
      goToDirectory(entry.path);
    } else {
      setSelectedEntry(entry);
    }
  };

  /* ------------------------------- render ---------------------------------- */

  return (
    <div className="page page--tree">
      <nav className="breadcrumb" aria-label="面包屑">
        <Link to="/" className="breadcrumb__link">
          提交图
        </Link>
        <span className="breadcrumb__sep" aria-hidden="true">
          /
        </span>
        <Link to={treeHref(resolvedRev)} className="breadcrumb__link">
          文件树
        </Link>
        <span className="breadcrumb__sep" aria-hidden="true">
          /
        </span>
        <code className="breadcrumb__rev" title={`rev: ${rev}`}>
          {resolvedRev}
        </code>
        {crumbs.map((crumb) => (
          <span className="breadcrumb__group" key={crumb.path}>
            <span className="breadcrumb__sep" aria-hidden="true">
              /
            </span>
            {crumb.path === path ? (
              <span className="breadcrumb__current" aria-current="page">
                {crumb.name}
              </span>
            ) : (
              <Link to={treeHref(resolvedRev, crumb.path)} className="breadcrumb__link">
                {crumb.name}
              </Link>
            )}
          </span>
        ))}
      </nav>

      <div className="page__head tree-head">
        <div className="page__titles">
          <h1 className="page__title">
            <span className="page__title-icon" aria-hidden="true">
              <Icon name="tree" size={20} />
            </span>
            {path ? (
              <>
                文件树 <code className="tree-head__path">{path}</code>
              </>
            ) : (
              "文件树 · 根目录"
            )}
          </h1>
          <p className="page__subtitle">
            <span className="muted">rev</span>{" "}
            <code title={rev}>{rev}</code>
            {treeState.data ? (
              <>
                <span className="dot-sep" aria-hidden="true">
                  ·
                </span>
                <span className="muted">提交</span>{" "}
                <Link to={`/commit/${encodeURIComponent(treeState.data.rev)}`} className="inline-link">
                  <code>{treeState.data.rev.slice(0, 7)}</code>
                </Link>
                <span className="dot-sep" aria-hidden="true">
                  ·
                </span>
                <span className="muted">tree</span> <code>{treeState.data.hash.slice(0, 7)}</code>
              </>
            ) : null}
          </p>
        </div>
        <div className="toolbar">
          {path ? (
            <button type="button" className="btn btn--ghost" onClick={() => goToDirectory(parentPath(path))}>
              <Icon name="up" size={14} /> 上一级
            </button>
          ) : null}
          {treeState.data ? (
            <Link
              to={`/commit/${encodeURIComponent(treeState.data.rev)}`}
              className="btn btn--ghost"
              data-testid="view-commit-link"
            >
              查看该提交
            </Link>
          ) : null}
        </div>
      </div>

      <div className="tree-layout">
        <section className="panel tree-panel" aria-label="目录内容">
          {treeState.status === "loading" || treeState.status === "idle" ? (
            <LoadingState label="正在加载目录…" />
          ) : treeState.status === "error" && treeState.error ? (
            treeState.error.isNotFound ? (
              <EmptyState title="路径或提交不存在" icon="∅">
                <p>
                  rev <code>{rev}</code>
                  {path ? (
                    <>
                      {" "}
                      下的路径 <code>{path}</code>
                    </>
                  ) : null}{" "}
                  不存在。
                </p>
                <p className="muted">后端返回：{treeState.error.message}</p>
                <div className="state__actions">
                  <Link to="/" className="btn btn--primary">
                    返回提交图
                  </Link>
                  <button type="button" className="btn" onClick={treeState.reload}>
                    重试
                  </button>
                </div>
              </EmptyState>
            ) : (
              <ErrorState
                error={treeState.error}
                title={treeState.error.code === "invalid_request" ? "无法浏览该路径" : "加载目录失败"}
                onRetry={treeState.reload}
              />
            )
          ) : orderedEntries.length === 0 ? (
            <EmptyState title="空目录" icon="∅">
              <p>
                {path ? (
                  <>
                    目录 <code>{path}</code> 里没有任何条目（子模块在 v0.1 中不展示）。
                  </>
                ) : (
                  "这个提交的根目录是空的（空树）。"
                )}
              </p>
              {path ? (
                <button type="button" className="btn" onClick={() => goToDirectory(parentPath(path))}>
                  返回上一级
                </button>
              ) : null}
            </EmptyState>
          ) : (
            <>
              <div className="tree-table" role="table" aria-label={`${path || "/"} 的目录条目`}>
                <div className="tree-row tree-row--header" role="row">
                  <div className="tree-row__cell tree-row__cell--name" role="columnheader">
                    名称
                  </div>
                  <div className="tree-row__cell tree-row__cell--type" role="columnheader">
                    类型
                  </div>
                  <div className="tree-row__cell tree-row__cell--mode" role="columnheader">
                    mode
                  </div>
                  <div className="tree-row__cell tree-row__cell--hash" role="columnheader">
                    hash
                  </div>
                  <div className="tree-row__cell tree-row__cell--size" role="columnheader">
                    大小
                  </div>
                </div>
                {orderedEntries.map((entry) => (
                  <EntryRow
                    key={`${entry.type}:${entry.path}`}
                    entry={entry}
                    selected={selectedEntry?.hash === entry.hash && selectedEntry?.path === entry.path}
                    onOpenDirectory={openEntry}
                    onOpenFile={openEntry}
                  />
                ))}
              </div>
              <p className="tree-panel__foot muted small">
                共 {orderedEntries.length} 项（目录 {orderedEntries.filter((e) => e.type === "tree").length}，文件{" "}
                {orderedEntries.filter((e) => e.type !== "tree").length}）。点击目录进入，点击文件查看对象内容。
              </p>
            </>
          )}
        </section>

        <aside className="tree-aside" aria-label="对象浏览">
          {selectedEntry ? (
            <section className="panel object-panel">
              <ObjectView
                entryPath={selectedEntry.path}
                entryHash={selectedEntry.hash}
                object={objectState.data}
                loading={objectState.status === "loading" || objectState.status === "idle"}
                error={objectState.status === "error" ? objectState.error : null}
                onRetry={objectState.reload}
                onClose={() => setSelectedEntry(null)}
              />
            </section>
          ) : (
            <section className="panel object-panel object-panel--empty">
              <div className="state state--empty state--compact">
                <span className="state__icon state__icon--empty" aria-hidden="true">
                  <Icon name="file" size={22} />
                </span>
                <div className="state__body">
                  <p className="state__title">对象浏览</p>
                  <p className="state__msg">
                    在左侧点击一个文件，这里会显示它的对象信息（类型 / hash / 大小）与带行号的文本内容。
                  </p>
                </div>
              </div>
            </section>
          )}
        </aside>
      </div>
    </div>
  );
}

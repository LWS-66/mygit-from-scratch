import { useMemo } from "react";
import type { CommitDiffResponse } from "../api/types";
import { hunkLabel, parsePatch, type DiffLine } from "../lib/diff";
import { DiffStat, EmptyState, ErrorState, LoadingState } from "./common";
import type { ApiError } from "../api/client";

export interface DiffViewProps {
  /** The selected file path (used for labels when diff is unavailable). */
  path: string;
  oldPath?: string | null;
  status: string;
  diff: CommitDiffResponse | null;
  loading: boolean;
  error: ApiError | null;
  onRetry: () => void;
  /** Whether this is a binary file according to the commit's file list. */
  binaryHint?: boolean;
}

function LineNumber({ value }: { value: number | null }) {
  return <span className="diff__lineno">{value === null ? "" : value}</span>;
}

/**
 * Git's `\ No newline at end of file` note: the leading backslash is the row
 * marker (rendered in the marker gutter), the rest — including the separating
 * space — is the message. Stripping only the backslash keeps the full row
 * reading exactly like git's output, with a single "\".
 */
function noeolMessage(text: string): string {
  return text.replace(/^\\/, "");
}

/** Renders the parsed unified diff: file headers, hunk headers, +/−/context. */
function PatchBody({ patch }: { patch: string }) {
  const files = useMemo(() => parsePatch(patch), [patch]);

  if (files.length === 0) {
    return <p className="muted small diff__fallback">服务端返回的 patch 为空。</p>;
  }

  return (
    <div className="diff__patch">
      {files.map((file, fileIndex) => {
        let oldNo = 0;
        let newNo = 0;
        return (
          <div className="diff-file" key={`${file.header ?? "file"}-${fileIndex}`}>
            {file.header ? <div className="diff__fileheader">{file.header}</div> : null}
            {file.meta.map((line, index) => (
              <div className={`diff__line diff__line--meta${line.kind === "noeol" ? " diff__line--noeol" : ""}`} key={index}>
                <span className="diff__marker" aria-hidden="true">
                  {line.kind === "noeol" ? "\\" : " "}
                </span>
                <span className="diff__content">
                  {line.kind === "noeol" ? noeolMessage(line.text) : line.text}
                </span>
              </div>
            ))}
            {file.hunks.map((hunk, hunkIndex) => {
              // Start counters from the hunk's declared ranges so the line
              // numbers match the real file (not the patch position).
              const range = /^@@\s+-(\d+)(?:,\d+)?\s+\+(\d+)(?:,\d+)?\s+@@/.exec(hunk.header);
              oldNo = range ? Number.parseInt(range[1], 10) : 0;
              newNo = range ? Number.parseInt(range[2], 10) : 0;
              return (
                <div className="diff-hunk" key={hunkIndex}>
                  <div className="diff__hunkheader" title={hunk.header}>
                    <span className="diff__marker" aria-hidden="true">
                      @@
                    </span>
                    <span className="diff__content">{hunkLabel(hunk.header)}</span>
                  </div>
                  {hunk.lines.map((line: DiffLine, lineIndex) => {
                    if (line.kind === "hunk" || line.kind === "meta") {
                      return (
                        <div className="diff__line diff__line--meta" key={lineIndex}>
                          <span className="diff__marker" aria-hidden="true">
                            {line.kind === "hunk" ? "@@" : " "}
                          </span>
                          <span className="diff__content">{line.text}</span>
                        </div>
                      );
                    }
                    if (line.kind === "add") {
                      const current = newNo;
                      newNo += 1;
                      return (
                        <div className="diff__line diff__line--add" key={lineIndex} data-kind="add">
                          <LineNumber value={null} />
                          <LineNumber value={current} />
                          <span className="diff__marker" aria-hidden="true">
                            +
                          </span>
                          <span className="diff__content">{line.text}</span>
                        </div>
                      );
                    }
                    if (line.kind === "del") {
                      const current = oldNo;
                      oldNo += 1;
                      return (
                        <div className="diff__line diff__line--del" key={lineIndex} data-kind="del">
                          <LineNumber value={current} />
                          <LineNumber value={null} />
                          <span className="diff__marker" aria-hidden="true">
                            −
                          </span>
                          <span className="diff__content">{line.text}</span>
                        </div>
                      );
                    }
                    if (line.kind === "noeol") {
                      return (
                        <div className="diff__line diff__line--noeol" key={lineIndex}>
                          <span className="diff__marker" aria-hidden="true">
                            \
                          </span>
                          <span className="diff__content">{noeolMessage(line.text)}</span>
                        </div>
                      );
                    }
                    const currentOld = oldNo;
                    const currentNew = newNo;
                    oldNo += 1;
                    newNo += 1;
                    return (
                      <div className="diff__line diff__line--context" key={lineIndex} data-kind="context">
                        <LineNumber value={currentOld} />
                        <LineNumber value={currentNew} />
                        <span className="diff__marker" aria-hidden="true">
                          {" "}
                        </span>
                        <span className="diff__content">{line.text === "" ? " " : line.text}</span>
                      </div>
                    );
                  })}
                </div>
              );
            })}
          </div>
        );
      })}
    </div>
  );
}

export function DiffView({
  path,
  oldPath,
  status,
  diff,
  loading,
  error,
  onRetry,
  binaryHint = false,
}: DiffViewProps) {
  if (loading) {
    return (
      <div className="diff" aria-busy="true">
        <div className="diff__head">
          <span className="diff__path">
            <code>{path}</code>
          </span>
        </div>
        <LoadingState label="正在加载 diff…" />
      </div>
    );
  }

  if (error) {
    const notFound = error.isNotFound;
    return (
      <div className="diff">
        <div className="diff__head">
          <span className="diff__path">
            <code>{path}</code>
          </span>
        </div>
        {notFound ? (
          <EmptyState title="该文件在此提交中没有 diff" icon="∅" compact>
            <p>
              后端返回：<code>{error.message}</code>
            </p>
            <button type="button" className="btn" onClick={onRetry}>
              重试
            </button>
          </EmptyState>
        ) : (
          <ErrorState error={error} title="加载 diff 失败" onRetry={onRetry} compact />
        )}
      </div>
    );
  }

  if (!diff) {
    return (
      <div className="diff">
        <LoadingState label="正在加载 diff…" />
      </div>
    );
  }

  const isBinary = diff.binary || binaryHint;
  const emptyPatch = !diff.patch || diff.patch.trim() === "";

  return (
    <div className="diff" data-testid="diff-view">
      <div className="diff__head">
        <span className="diff__path" title={oldPath ? `${oldPath} → ${path}` : path}>
          {oldPath ? (
            <>
              <code>{oldPath}</code>
              <span className="diff__arrow" aria-hidden="true">
                →
              </span>
            </>
          ) : null}
          <code>{path}</code>
        </span>
        <span className="diff__meta">
          <span className={`badge badge--change-${status}`}>{status}</span>
          {isBinary ? (
            <span className="badge badge--muted">binary</span>
          ) : (
            <DiffStat additions={diff.additions} deletions={diff.deletions} />
          )}
        </span>
      </div>

      {diff.truncated ? (
        <div className="notice notice--warn diff__notice" role="status" data-testid="diff-truncated">
          patch 超过 200,000 字节，已截断；上方统计为完整值。完整内容请用 <code>mygit diff</code> 查看。
        </div>
      ) : null}

      {isBinary ? (
        <div className="diff__binary" data-testid="diff-binary">
          <span className="state__icon state__icon--empty" aria-hidden="true">
            ⬡
          </span>
          <div>
            <p className="state__title">二进制文件</p>
            <p className="state__msg">
              该文件是二进制内容，不生成 unified diff（大小时请到文件树中查看对象）。additions / deletions 均为 0。
            </p>
          </div>
        </div>
      ) : emptyPatch ? (
        <div className="diff__empty" data-testid="diff-empty">
          <EmptyState title="没有文本差异" icon="∅" compact>
            <p>
              这个文件在此提交中没有文本变更（空 patch）。可能是模式变更（mode change）或内容完全相同。
            </p>
          </EmptyState>
        </div>
      ) : (
        <PatchBody patch={diff.patch} />
      )}
    </div>
  );
}

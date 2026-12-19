import { useMemo } from "react";
import type { ApiError } from "../api/client";
import type { ObjectResponse } from "../api/types";
import { splitLines } from "../lib/diff";
import { formatSize } from "../lib/format";
import { EmptyState, ErrorState, LoadingState } from "./common";

export interface ObjectViewProps {
  /** The entry that was clicked (name/path/hash), shown even while loading. */
  entryPath: string;
  entryHash: string;
  object: ObjectResponse | null;
  loading: boolean;
  error: ApiError | null;
  onRetry: () => void;
  onClose: () => void;
}

const TYPE_LABELS: Record<string, string> = {
  blob: "blob（文件内容）",
  tree: "tree（目录清单）",
  commit: "commit（提交对象）",
  tag: "tag（标签对象）",
};

/** Text content with line numbers (no highlighting dependency). */
function NumberedText({ text, testId }: { text: string; testId: string }) {
  const lines = useMemo(() => splitLines(text), [text]);
  if (lines.length === 0) {
    return (
      <p className="muted small object-empty" data-testid={testId}>
        （空内容）
      </p>
    );
  }
  return (
    <div className="numbered" data-testid={testId} role="group" aria-label="对象内容">
      {lines.map((line, index) => (
        <div className="numbered__line" key={index}>
          <span className="numbered__no" aria-hidden="true">
            {index + 1}
          </span>
          <span className="numbered__text">{line === "" ? " " : line}</span>
        </div>
      ))}
    </div>
  );
}

export function ObjectView({
  entryPath,
  entryHash,
  object,
  loading,
  error,
  onRetry,
  onClose,
}: ObjectViewProps) {
  const header = (
    <div className="object-view__head">
      <div className="object-view__title">
        <span className="object-view__name" title={entryPath}>
          {entryPath}
        </span>
        <button type="button" className="btn btn--ghost btn--small" onClick={onClose}>
          关闭
        </button>
      </div>
      <div className="object-view__meta">
        <span className="meta-chip">
          <span className="meta-chip__k">hash</span>
          <code className="hash" title={entryHash}>
            {entryHash}
          </code>
        </span>
        {object ? (
          <>
            <span className="meta-chip">
              <span className="meta-chip__k">类型</span>
              <span>{TYPE_LABELS[object.type] ?? object.type}</span>
            </span>
            <span className="meta-chip">
              <span className="meta-chip__k">大小</span>
              <span>{formatSize(object.size)}</span>
            </span>
            <span className="meta-chip">
              <span className="meta-chip__k">对象 hash</span>
              <code className="hash" title={object.hash}>
                {object.short}
              </code>
            </span>
          </>
        ) : null}
      </div>
    </div>
  );

  if (loading) {
    return (
      <div className="object-view" aria-busy="true" data-testid="object-view">
        {header}
        <LoadingState label="正在读取对象内容…" />
      </div>
    );
  }

  if (error) {
    return (
      <div className="object-view" data-testid="object-view">
        {header}
        {error.isNotFound ? (
          <EmptyState title="对象不存在" icon="∅" compact>
            <p>
              找不到对象 <code>{entryHash}</code>。
            </p>
            <p className="muted">后端返回：{error.message}</p>
            <button type="button" className="btn" onClick={onRetry}>
              重试
            </button>
          </EmptyState>
        ) : (
          <ErrorState error={error} title="读取对象失败" onRetry={onRetry} compact />
        )}
      </div>
    );
  }

  if (!object) {
    return (
      <div className="object-view" data-testid="object-view">
        {header}
        <LoadingState label="正在读取对象内容…" />
      </div>
    );
  }

  return (
    <div className="object-view" data-testid="object-view">
      {header}

      {object.truncated ? (
        <div className="notice notice--warn object-view__notice" role="status" data-testid="object-truncated">
          内容超过 200,000 字节，已截断显示（原始大小 {formatSize(object.size)}）。
        </div>
      ) : null}

      {object.binary ? (
        <div className="obj-binary" data-testid="object-binary">
          <span className="state__icon state__icon--empty" aria-hidden="true">
            ⬡
          </span>
          <div>
            <p className="state__title">二进制文件</p>
            <p className="state__msg">
              该 blob 不是 UTF-8 文本（或包含 NUL 字节），无法按文本显示；大小 {formatSize(object.size)}。
            </p>
          </div>
        </div>
      ) : object.text === null ? (
        <EmptyState title="没有可显示的文本内容" icon="∅" compact>
          <p>服务端未返回 text 字段。</p>
        </EmptyState>
      ) : (
        <NumberedText text={object.text} testId="object-text" />
      )}
    </div>
  );
}

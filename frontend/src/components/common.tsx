import type { ReactNode } from "react";
import type { ApiError } from "../api/client";
import type { RefInfo } from "../api/types";
import { shortHash } from "../lib/format";

/* -------------------------------------------------------------------------- */
/* Brand                                                                      */
/* -------------------------------------------------------------------------- */

/**
 * mygit wordmark. The mark is inlined from docs/assets/mygit-mark.svg so the
 * header never depends on an external image or network request.
 */
export function Brand({ compact = false }: { compact?: boolean }) {
  return (
    <span className="brand" aria-label="mygit">
      <svg
        className="brand__mark"
        viewBox="0 0 128 128"
        width="28"
        height="28"
        aria-hidden="true"
        focusable="false"
      >
        <defs>
          <linearGradient id="brand-bg" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#0d1117" />
            <stop offset="1" stopColor="#1f2937" />
          </linearGradient>
          <linearGradient id="brand-accent" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#58a6ff" />
            <stop offset="1" stopColor="#3fb950" />
          </linearGradient>
        </defs>
        <rect width="128" height="128" rx="28" fill="url(#brand-bg)" />
        <rect x="1" y="1" width="126" height="126" rx="27" fill="none" stroke="#30363d" strokeWidth="2" />
        <path d="M42 98V34" stroke="#58a6ff" strokeWidth="9" strokeLinecap="round" />
        <path
          d="M42 66c20 0 28-8 36-20 7-11 12-16 21-17"
          stroke="url(#brand-accent)"
          strokeWidth="9"
          strokeLinecap="round"
          fill="none"
        />
        <circle cx="42" cy="32" r="11" fill="#58a6ff" />
        <circle cx="42" cy="99" r="11" fill="#58a6ff" />
        <circle cx="101" cy="29" r="11" fill="#3fb950" />
        <circle cx="42" cy="66" r="6" fill="#0d1117" stroke="#58a6ff" strokeWidth="4" />
      </svg>
      {!compact && (
        <span className="brand__text">
          <span className="brand__name">mygit</span>
          <span className="brand__tag">web</span>
        </span>
      )}
    </span>
  );
}

/* -------------------------------------------------------------------------- */
/* Loading / error / empty states                                             */
/* -------------------------------------------------------------------------- */

export function LoadingState({
  label = "加载中…",
  compact = false,
}: {
  label?: string;
  compact?: boolean;
}) {
  return (
    <div className={compact ? "state state--compact" : "state"} role="status" aria-live="polite">
      <span className="spinner" aria-hidden="true" />
      <span className="state__text">{label}</span>
    </div>
  );
}

export function ErrorState({
  error,
  title = "加载失败",
  onRetry,
  compact = false,
}: {
  error: ApiError | Error | null;
  title?: string;
  onRetry?: () => void;
  compact?: boolean;
}) {
  const message = error?.message || "发生未知错误，请稍后重试。";
  const code = (error as ApiError | null)?.code;
  const status = (error as ApiError | null)?.status;
  return (
    <div className={compact ? "state state--error state--compact" : "state state--error"} role="alert">
      <span className="state__icon" aria-hidden="true">
        !
      </span>
      <div className="state__body">
        <p className="state__title">{title}</p>
        <p className="state__msg">{message}</p>
        {code && code !== "not_found" ? (
          <p className="state__meta">
            错误码：<code>{code}</code>
            {status ? ` · HTTP ${status}` : ""}
          </p>
        ) : null}
        {onRetry ? (
          <button type="button" className="btn btn--primary" onClick={onRetry}>
            重试
          </button>
        ) : null}
      </div>
    </div>
  );
}

export function EmptyState({
  title,
  children,
  icon = "∅",
  compact = false,
}: {
  title: string;
  children?: ReactNode;
  icon?: ReactNode;
  compact?: boolean;
}) {
  return (
    <div className={compact ? "state state--empty state--compact" : "state state--empty"}>
      <span className="state__icon state__icon--empty" aria-hidden="true">
        {icon}
      </span>
      <div className="state__body">
        <p className="state__title">{title}</p>
        {children ? <div className="state__msg">{children}</div> : null}
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Badges                                                                     */
/* -------------------------------------------------------------------------- */

export function RefBadge({
  refInfo,
  link = true,
}: {
  refInfo: RefInfo;
  link?: boolean;
}) {
  const isBranch = refInfo.type === "branch";
  const className = `badge ${isBranch ? "badge--branch" : "badge--tag"}`;
  const label = isBranch ? "分支" : "标签";
  if (!link) {
    return (
      <span className={className} title={`${label} ${refInfo.name}`}>
        <span className="badge__glyph" aria-hidden="true">
          {isBranch ? "⑂" : "◆"}
        </span>
        {refInfo.name}
      </span>
    );
  }
  return (
    <a
      className={`${className} badge--link`}
      href={`/?branch=${encodeURIComponent(refInfo.name)}`}
      title={`${label} ${refInfo.name}（在提交图中查看）`}
    >
      <span className="badge__glyph" aria-hidden="true">
        {isBranch ? "⑂" : "◆"}
      </span>
      {refInfo.name}
    </a>
  );
}

export function HeadBadge({ detached = false }: { detached?: boolean }) {
  return (
    <span className="badge badge--head" title={detached ? "detached HEAD" : "当前 HEAD"}>
      <span className="badge__glyph" aria-hidden="true">
        ◉
      </span>
      HEAD
    </span>
  );
}

/** Short-hash chip rendered in monospace. */
export function HashChip({ hash, length = 7 }: { hash: string | null | undefined; length?: number }) {
  return (
    <code className="hash" title={hash ?? undefined}>
      {shortHash(hash, length)}
    </code>
  );
}

/** +/− counters with accessible labels. */
export function DiffStat({
  additions,
  deletions,
  compact = false,
}: {
  additions: number;
  deletions: number;
  compact?: boolean;
}) {
  return (
    <span
      className={compact ? "diffstat diffstat--compact" : "diffstat"}
      title={`+${additions} 行新增 / −${deletions} 行删除`}
    >
      <span className="diffstat__add" aria-label={`${additions} 行新增`}>
        +{additions}
      </span>
      <span className="diffstat__del" aria-label={`${deletions} 行删除`}>
        −{deletions}
      </span>
    </span>
  );
}

/* -------------------------------------------------------------------------- */
/* Misc                                                                       */
/* -------------------------------------------------------------------------- */

export function Legend() {
  return (
    <div className="legend" aria-label="图例">
      <span className="legend__item">
        <span className="legend__dot legend__dot--head" aria-hidden="true" />
        HEAD
      </span>
      <span className="legend__item">
        <span className="legend__dot legend__dot--branch" aria-hidden="true" />
        分支
      </span>
      <span className="legend__item">
        <span className="legend__dot legend__dot--tag" aria-hidden="true" />
        标签
      </span>
      <span className="legend__item">
        <span className="legend__line" aria-hidden="true" />
        提交 / 合并边
      </span>
    </div>
  );
}

/** Inline SVG icons (no icon font, no external assets). */
export function Icon({ name, size = 16 }: { name: "folder" | "file" | "commit" | "tree" | "arrow" | "branch" | "tag" | "binary" | "search" | "up" | "copy"; size?: number }) {
  const common = {
    width: size,
    height: size,
    viewBox: "0 0 16 16",
    "aria-hidden": true as const,
    focusable: "false" as const,
    className: `icon icon--${name}`,
  };
  switch (name) {
    case "folder":
      return (
        <svg {...common} fill="currentColor">
          <path d="M1.5 3.25A1.25 1.25 0 0 1 2.75 2h3.19c.33 0 .65.13.88.37L8.06 3.5h5.19A1.25 1.25 0 0 1 14.5 4.75v8A1.25 1.25 0 0 1 13.25 14h-10.5A1.25 1.25 0 0 1 1.5 12.75v-9.5Z" />
        </svg>
      );
    case "file":
      return (
        <svg {...common} fill="currentColor">
          <path d="M3 1.75C3 1.336 3.336 1 3.75 1h5.5L13 4.75v9.5c0 .414-.336.75-.75.75h-8.5A.75.75 0 0 1 3 14.25V1.75Zm6 .75V2.5h2.25L9 2.5ZM4.5 7.25a.75.75 0 0 0 0 1.5h7a.75.75 0 0 0 0-1.5h-7Zm0 3a.75.75 0 0 0 0 1.5h5a.75.75 0 0 0 0-1.5h-5Z" />
        </svg>
      );
    case "commit":
      return (
        <svg {...common} fill="none" stroke="currentColor" strokeWidth="1.6">
          <circle cx="8" cy="8" r="3" />
          <path d="M1 8h4M11 8h4" />
        </svg>
      );
    case "tree":
      return (
        <svg {...common} fill="currentColor">
          <path d="M2 3.5a1 1 0 0 1 1-1h3.2l1.3 1.3H13a1 1 0 0 1 1 1v7.7a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V3.5Z" />
        </svg>
      );
    case "arrow":
      return (
        <svg {...common} fill="none" stroke="currentColor" strokeWidth="1.6">
          <path d="M6 3.5 10.5 8 6 12.5" />
        </svg>
      );
    case "branch":
      return (
        <svg {...common} fill="none" stroke="currentColor" strokeWidth="1.6">
          <circle cx="4" cy="3.5" r="1.75" />
          <circle cx="4" cy="12.5" r="1.75" />
          <circle cx="12" cy="3.5" r="1.75" />
          <path d="M4 5.25v5.5M12 5.25c0 2.5-3 2.75-5.25 3.25" />
        </svg>
      );
    case "tag":
      return (
        <svg {...common} fill="currentColor">
          <path d="M2 2h5.2c.27 0 .52.1.71.29l5.8 5.8a1 1 0 0 1 0 1.42l-4.2 4.2a1 1 0 0 1-1.42 0l-5.8-5.8A1 1 0 0 1 2 7.2V2Zm2.25 2.25a.75.75 0 1 0 0 1.5.75.75 0 0 0 0-1.5Z" />
        </svg>
      );
    case "binary":
      return (
        <svg {...common} fill="none" stroke="currentColor" strokeWidth="1.5">
          <rect x="1.75" y="2.5" width="12.5" height="11" rx="1.5" />
          <path d="M5 6.25h.01M11 6.25h.01M8 6.25h.01M5 9.75h.01M11 9.75h.01M8 9.75h.01" strokeWidth="2.2" strokeLinecap="round" />
        </svg>
      );
    case "search":
      return (
        <svg {...common} fill="none" stroke="currentColor" strokeWidth="1.6">
          <circle cx="7" cy="7" r="4.25" />
          <path d="m10.25 10.25 3.25 3.25" />
        </svg>
      );
    case "up":
      return (
        <svg {...common} fill="none" stroke="currentColor" strokeWidth="1.6">
          <path d="M8 13V3M4 7l4-4 4 4" />
        </svg>
      );
    case "copy":
      return (
        <svg {...common} fill="currentColor">
          <path d="M5 1.75C5 1.336 5.336 1 5.75 1h6.5c.414 0 .75.336.75.75v8.5a.75.75 0 0 1-.75.75h-1.5v-1.5h.75V2.5h-5v.75H5V1.75ZM3 4.5h6.25c.414 0 .75.336.75.75v8.5a.75.75 0 0 1-.75.75H3a.75.75 0 0 1-.75-.75v-8.5c0-.414.336-.75.75-.75Zm.75 1.5v7h4.75V6H3.75Z" />
        </svg>
      );
  }
}

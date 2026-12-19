/**
 * Small pure formatting helpers shared by the UI. All date fields from the API
 * are ISO 8601 strings with an offset; `new Date(value)` parses them.
 */

export function isDateValid(iso: string | null | undefined): boolean {
  if (!iso) return false;
  const date = new Date(iso);
  return !Number.isNaN(date.getTime());
}

function pad2(value: number): string {
  return value < 10 ? `0${value}` : String(value);
}

/** `YYYY-MM-DD HH:mm` in the viewer's local timezone. */
export function formatDateTime(iso: string | null | undefined, fallback = "—"): string {
  if (!iso) return fallback;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return fallback;
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())} ${pad2(
    date.getHours(),
  )}:${pad2(date.getMinutes())}`;
}

/** `YYYY-MM-DD` in the viewer's local timezone. */
export function formatDate(iso: string | null | undefined, fallback = "—"): string {
  if (!iso) return fallback;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return fallback;
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`;
}

/** `YYYY-MM-DD HH:mm:ss` (used for the commit detail header). */
export function formatDateTimeSeconds(iso: string | null | undefined, fallback = "—"): string {
  if (!iso) return fallback;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return fallback;
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())} ${pad2(
    date.getHours(),
  )}:${pad2(date.getMinutes())}:${pad2(date.getSeconds())}`;
}

/** Relative time for the commit list, e.g. `3 天前`; falls back to a date. */
export function formatRelative(iso: string | null | undefined, now: number = Date.now()): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  const diffMs = now - date.getTime();
  const future = diffMs < 0;
  const abs = Math.abs(diffMs);
  const seconds = Math.floor(abs / 1000);
  if (seconds < 60) return future ? "即将" : "刚刚";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} 分钟${future ? "后" : "前"}`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} 小时${future ? "后" : "前"}`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days} 天${future ? "后" : "前"}`;
  const months = Math.floor(days / 30);
  if (months < 12) return `${months} 个月${future ? "后" : "前"}`;
  const years = Math.floor(days / 365);
  return `${years} 年${future ? "后" : "前"}`;
}

/** Human readable byte size (`512 B`, `5.0 KB`, `1.2 MB`). */
export function formatSize(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || Number.isNaN(bytes)) return "—";
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(kb < 10 ? 1 : 0)} KB`;
  const mb = kb / 1024;
  if (mb < 1024) return `${mb.toFixed(1)} MB`;
  return `${(mb / 1024).toFixed(2)} GB`;
}

/** Short 7-char hash display; tolerates missing values. */
export function shortHash(hash: string | null | undefined, length = 7): string {
  if (!hash) return "—";
  return hash.length <= length ? hash : hash.slice(0, length);
}

export const STATUS_LABELS: Record<string, string> = {
  added: "新增",
  modified: "修改",
  deleted: "删除",
  renamed: "重命名",
  copied: "复制",
  typechange: "类型变更",
};

export function statusLabel(status: string): string {
  return STATUS_LABELS[status] ?? status;
}

/** `+12 −3` style summary for a file change. */
export function formatChangeCounts(additions: number, deletions: number): string {
  return `+${additions} −${deletions}`;
}

/** Detects whether a commit-ish only looks like a full/partial hex hash. */
export function looksLikeHash(value: string): boolean {
  return /^[0-9a-fA-F]{4,40}$/.test(value);
}

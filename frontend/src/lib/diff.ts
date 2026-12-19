/**
 * Pure parser for unified diffs as defined by `GET /api/commits/{rev}/diff`.
 *
 * The contract says `patch` is a standard unified diff with `diff --git`,
 * `---`/`+++`, `@@` hunk headers and `+`/`-`/` ` lines (index lines are not
 * required, `\ No newline at end of file` may appear). Unknown lines are kept
 * as `meta` so nothing is ever lost.
 */

export type DiffLineKind = "add" | "del" | "context" | "hunk" | "meta" | "noeol";

export interface DiffLine {
  kind: DiffLineKind;
  /** Line content WITHOUT the leading marker, except for hunk/meta lines. */
  text: string;
}

export interface DiffHunk {
  header: string;
  lines: DiffLine[];
}

export interface FilePatch {
  /** `diff --git ...` header line (if present). */
  header: string | null;
  /** Meta lines before the first hunk (index, ---/+++, new file mode, ...). */
  meta: DiffLine[];
  hunks: DiffHunk[];
}

/**
 * Parses a unified diff patch into file sections + hunks + classified lines.
 * Never throws; an empty/whitespace-only patch yields `[]`.
 */
export function parsePatch(patch: string): FilePatch[] {
  if (!patch || patch.trim() === "") return [];
  const rawLines = patch.replace(/\r\n/g, "\n").split("\n");
  // A trailing newline yields one empty trailing element; drop it.
  if (rawLines.length > 0 && rawLines[rawLines.length - 1] === "") rawLines.pop();

  const files: FilePatch[] = [];
  let current: FilePatch | null = null;
  let currentHunk: DiffHunk | null = null;

  const ensureFile = (): FilePatch => {
    if (!current) {
      current = { header: null, meta: [], hunks: [] };
      files.push(current);
    }
    return current;
  };

  for (const line of rawLines) {
    if (line.startsWith("diff --git ")) {
      current = { header: line, meta: [], hunks: [] };
      files.push(current);
      currentHunk = null;
      continue;
    }
    if (line.startsWith("@@")) {
      const file = ensureFile();
      currentHunk = { header: line, lines: [] };
      file.hunks.push(currentHunk);
      continue;
    }
    if (line.startsWith("\\")) {
      // "\ No newline at end of file" (and similar backslash notes).
      if (currentHunk) {
        currentHunk.lines.push({ kind: "noeol", text: line });
      } else {
        ensureFile().meta.push({ kind: "noeol", text: line });
      }
      continue;
    }
    if (currentHunk) {
      if (line.startsWith("+")) {
        currentHunk.lines.push({ kind: "add", text: line.slice(1) });
      } else if (line.startsWith("-")) {
        currentHunk.lines.push({ kind: "del", text: line.slice(1) });
      } else if (line.startsWith(" ")) {
        currentHunk.lines.push({ kind: "context", text: line.slice(1) });
      } else if (line === "") {
        // Some generators emit empty context lines without the leading space.
        currentHunk.lines.push({ kind: "context", text: "" });
      } else {
        currentHunk.lines.push({ kind: "meta", text: line });
      }
      continue;
    }
    const file = ensureFile();
    file.meta.push({ kind: "meta", text: line });
  }

  return files;
}

export interface PatchStats {
  files: number;
  hunks: number;
  additions: number;
  deletions: number;
}

/** Counts add/del lines in a parsed patch (used for tests + sanity display). */
export function patchStats(files: readonly FilePatch[]): PatchStats {
  let hunks = 0;
  let additions = 0;
  let deletions = 0;
  for (const file of files) {
    hunks += file.hunks.length;
    for (const hunk of file.hunks) {
      for (const line of hunk.lines) {
        if (line.kind === "add") additions += 1;
        else if (line.kind === "del") deletions += 1;
      }
    }
  }
  return { files: files.length, hunks, additions, deletions };
}

/** Human readable label for a hunk header like `@@ -1,3 +1,4 @@ fn main()`. */
export function hunkLabel(header: string): string {
  const match = /^@@\s+([^@]+?)\s+@@(.*)$/.exec(header);
  if (!match) return header;
  const range = match[1].trim();
  const trailing = match[2].trim();
  return trailing ? `${range} ${trailing}` : range;
}

/**
 * Splits text content into lines preserving a trailing empty line only when
 * the text actually ends with a newline (for line-numbered content views).
 */
export function splitLines(text: string): string[] {
  if (text === "") return [];
  const normalized = text.replace(/\r\n/g, "\n");
  const lines = normalized.split("\n");
  if (lines.length > 0 && lines[lines.length - 1] === "") lines.pop();
  return lines;
}

import { describe, expect, it } from "vitest";
import { hunkLabel, parsePatch, patchStats, splitLines } from "./diff";

const SAMPLE = [
  "diff --git a/README.md b/README.md",
  "index 1111111..2222222 100644",
  "--- a/README.md",
  "+++ b/README.md",
  "@@ -1,4 +1,5 @@ # mygit",
  " # mygit",
  "-old line",
  "+new line",
  "+another new line",
  " context line",
  "\\ No newline at end of file",
  "diff --git a/new.md b/new.md",
  "new file mode 100644",
  "--- /dev/null",
  "+++ b/new.md",
  "@@ -0,0 +1,2 @@",
  "+first",
  "+second",
  "",
].join("\n");

describe("parsePatch", () => {
  it("把 patch 拆成文件段、hunk 与带类型的行", () => {
    const files = parsePatch(SAMPLE);
    expect(files).toHaveLength(2);
    expect(files[0].header).toBe("diff --git a/README.md b/README.md");
    expect(files[0].meta.map((m) => m.text)).toContain("index 1111111..2222222 100644");
    expect(files[0].hunks).toHaveLength(1);
    const lines = files[0].hunks[0].lines;
    expect(lines.map((line) => line.kind)).toEqual([
      "context",
      "del",
      "add",
      "add",
      "context",
      "noeol",
    ]);
    expect(lines[0].text).toBe("# mygit");
    expect(lines[1].text).toBe("old line");
    expect(lines[2].text).toBe("new line");
    expect(lines[5].text).toBe("\\ No newline at end of file");
    expect(files[1].hunks[0].lines.map((line) => line.kind)).toEqual(["add", "add"]);
  });

  it("空 patch 返回空数组", () => {
    expect(parsePatch("")).toEqual([]);
    expect(parsePatch("\n")).toEqual([]);
  });

  it("没有 diff --git 头的 patch 也会归入一个文件段", () => {
    const files = parsePatch("--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n");
    expect(files).toHaveLength(1);
    expect(files[0].header).toBeNull();
    expect(files[0].meta).toHaveLength(2);
    expect(files[0].hunks[0].lines.map((line) => line.kind)).toEqual(["del", "add"]);
  });

  it("统计新增/删除行数", () => {
    const stats = patchStats(parsePatch(SAMPLE));
    expect(stats.files).toBe(2);
    expect(stats.hunks).toBe(2);
    expect(stats.additions).toBe(4);
    expect(stats.deletions).toBe(1);
  });
});

describe("hunkLabel", () => {
  it("去掉 @@ 并保留尾部的函数上下文", () => {
    expect(hunkLabel("@@ -1,4 +1,5 @@ # mygit")).toBe("-1,4 +1,5 # mygit");
    expect(hunkLabel("@@ -0,0 +1,2 @@")).toBe("-0,0 +1,2");
  });

  it("无法解析时原样返回", () => {
    expect(hunkLabel("not a hunk")).toBe("not a hunk");
  });
});

describe("splitLines", () => {
  it("去掉末尾换行产生的一个空行，保留中间空行", () => {
    expect(splitLines("a\n\nb\n")).toEqual(["a", "", "b"]);
    expect(splitLines("a\n\nb")).toEqual(["a", "", "b"]);
    expect(splitLines("single")).toEqual(["single"]);
    expect(splitLines("")).toEqual([]);
  });
});

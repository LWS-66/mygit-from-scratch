import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ApiError } from "../api/client";
import type { CommitDiffResponse } from "../api/types";
import { DiffView } from "./DiffView";
import {
  makeDiff,
  makeModeAndContentDiff,
  makeModeOnlyDiff,
  makeModifiedDiff,
  makeNoeolDiff,
  makeOldNoeolDiff,
} from "../test/fixtures";

function renderDiff(overrides: Partial<Parameters<typeof DiffView>[0]> = {}) {
  return render(
    <DiffView
      path="README.md"
      status="modified"
      diff={makeModifiedDiff()}
      loading={false}
      error={null}
      onRetry={() => {}}
      {...overrides}
    />,
  );
}

describe("DiffView 组件", () => {
  it("渲染 unified diff：文件头、hunk 头、新增/删除/上下文行分类与 +/− 统计", () => {
    const { container } = renderDiff();
    const view = screen.getByTestId("diff-view");
    expect(view).toHaveTextContent("README.md");
    expect(view).toHaveTextContent("+2");
    expect(view).toHaveTextContent("−1");
    // 文件头与 hunk 头
    expect(container.querySelector(".diff__fileheader")).toHaveTextContent("diff --git a/README.md b/README.md");
    expect(container.querySelector(".diff__hunkheader")).toHaveTextContent("-1,4 +1,5 # mygit");
    // 行分类
    const adds = container.querySelectorAll('[data-kind="add"]');
    const dels = container.querySelectorAll('[data-kind="del"]');
    const ctx = container.querySelectorAll('[data-kind="context"]');
    expect(adds).toHaveLength(2);
    expect(dels).toHaveLength(1);
    expect(ctx).toHaveLength(2);
    expect(adds[0]).toHaveTextContent("new line");
    expect(adds[1]).toHaveTextContent("another new line");
    expect(dels[0]).toHaveTextContent("old line");
    // 行号：hunk 从 @@ -1,4 +1,5 @@ 开始
    expect(dels[0].querySelectorAll(".diff__lineno")[0]).toHaveTextContent("2");
    expect(adds[0].querySelectorAll(".diff__lineno")[1]).toHaveTextContent("2");
    // \ No newline 行
    expect(container.querySelector(".diff__line--noeol")).toHaveTextContent("No newline at end of file");
    // 元信息行（index / --- / +++）
    expect(container.querySelector(".diff__line--meta")).toHaveTextContent("index 1111111..2222222 100644");
  });

  it("加载中显示加载态（aria-busy）", () => {
    renderDiff({ loading: true, diff: null });
    expect(screen.getByRole("status")).toHaveTextContent("正在加载 diff");
    expect(screen.getByText("README.md")).toBeInTheDocument();
  });

  it("binary diff：显示二进制提示，不显示 patch", () => {
    const binary: CommitDiffResponse = {
      ...makeDiff(),
      path: "logo.png",
      binary: true,
      additions: 0,
      deletions: 0,
      patch: "",
    };
    renderDiff({ path: "logo.png", status: "added", diff: binary, binaryHint: true });
    expect(screen.getByTestId("diff-binary")).toHaveTextContent("二进制文件");
    expect(screen.queryByText(/diff --git/)).not.toBeInTheDocument();
    // 二进制不显示 +/- 统计，显示 binary 徽标
    expect(screen.getByTestId("diff-view")).toHaveTextContent("binary");
  });

  it("空 patch：显示「没有文本差异」提示", () => {
    const empty: CommitDiffResponse = { ...makeDiff(), patch: "", additions: 0, deletions: 0 };
    renderDiff({ diff: empty });
    expect(screen.getByTestId("diff-empty")).toHaveTextContent("没有文本差异");
    expect(screen.queryByTestId("diff-binary")).not.toBeInTheDocument();
  });

  it("truncated：显示截断提示并保留已返回的 patch", () => {
    renderDiff({ diff: { ...makeModifiedDiff(), truncated: true } });
    expect(screen.getByTestId("diff-truncated")).toHaveTextContent("200,000");
    expect(screen.getByTestId("diff-view")).toHaveTextContent("new line");
  });

  it("错误态：展示 error.message 与重试按钮", () => {
    const error = new ApiError("Patch exploded", 500, "internal_error");
    let retried = 0;
    renderDiff({ error, diff: null, onRetry: () => { retried += 1; } });
    expect(screen.getByText("加载 diff 失败")).toBeInTheDocument();
    expect(screen.getByText("Patch exploded")).toBeInTheDocument();
    screen.getByRole("button", { name: "重试" }).click();
    expect(retried).toBe(1);
  });

  it("404（文件无变更）：显示「该文件在此提交中没有 diff」空态", () => {
    const error = new ApiError("Path 'x' not in commit", 404, "not_found");
    renderDiff({ error, diff: null });
    expect(screen.getByText("该文件在此提交中没有 diff")).toBeInTheDocument();
    expect(screen.getByText(/Path 'x' not in commit/)).toBeInTheDocument();
  });

  it("mode-only diff：展示 old mode / new mode 与 0/0 统计，无 +/− 行、不当作空 patch", () => {
    const { container } = renderDiff({
      path: "scripts/run.sh",
      status: "modified",
      diff: makeModeOnlyDiff(),
    });
    const view = screen.getByTestId("diff-view");
    // 0/0 统计仍显示，且不会落入「没有文本差异」空态。
    expect(view).toHaveTextContent("+0");
    expect(view).toHaveTextContent("−0");
    expect(screen.queryByTestId("diff-empty")).not.toBeInTheDocument();
    expect(screen.queryByTestId("diff-binary")).not.toBeInTheDocument();

    // 文件头 + 两行 mode 元信息。
    expect(container.querySelector(".diff__fileheader")).toHaveTextContent(
      "diff --git a/scripts/run.sh b/scripts/run.sh",
    );
    const metaLines = Array.from(container.querySelectorAll(".diff__line--meta"));
    expect(
      metaLines.map((line) => line.querySelector(".diff__content")?.textContent),
    ).toEqual(["old mode 100644", "new mode 100755"]);

    // 没有 hunk header，也没有任何 +/−/上下文行。
    expect(container.querySelector(".diff__hunkheader")).toBeNull();
    expect(
      container.querySelectorAll('[data-kind="add"], [data-kind="del"], [data-kind="context"]'),
    ).toHaveLength(0);
  });

  it("mode 变化 + 内容变化：old/new mode 与 hunk 同时展示，统计正确", () => {
    const { container } = renderDiff({
      path: "scripts/run.sh",
      status: "modified",
      diff: makeModeAndContentDiff(),
    });
    const view = screen.getByTestId("diff-view");
    expect(view).toHaveTextContent("+1");
    expect(view).toHaveTextContent("−1");
    const meta = Array.from(container.querySelectorAll(".diff__line--meta")).map(
      (line) => line.querySelector(".diff__content")?.textContent,
    );
    expect(meta).toEqual([
      "old mode 100644",
      "new mode 100755",
      "--- a/scripts/run.sh",
      "+++ b/scripts/run.sh",
    ]);
    // hunk 正常渲染，模式行不占 hunk 内容。
    expect(container.querySelector(".diff__hunkheader")).toHaveTextContent("-1,2 +1,2");
    expect(container.querySelector('[data-kind="del"]')).toHaveTextContent("echo old");
    expect(container.querySelector('[data-kind="add"]')).toHaveTextContent("echo new");
    expect(container.querySelectorAll('[data-kind="context"]')).toHaveLength(1);
  });

  it("末尾无换行（new 侧）：noeol 行紧跟 + 行，不占行号、不改变统计", () => {
    const { container } = renderDiff({
      path: "notes.txt",
      status: "modified",
      diff: makeNoeolDiff(),
    });
    const view = screen.getByTestId("diff-view");
    expect(view).toHaveTextContent("+1");
    expect(view).toHaveTextContent("−1");

    // 行顺序：---/+++ 元信息 → context → del → add → noeol。
    const rows = Array.from(container.querySelectorAll(".diff__line"));
    expect(
      rows.map((row) => {
        if (row.classList.contains("diff__line--noeol")) return "noeol";
        if (row.classList.contains("diff__line--meta")) return "meta";
        return row.getAttribute("data-kind");
      }),
    ).toEqual(["meta", "meta", "context", "del", "add", "noeol"]);

    const noeol = container.querySelector(".diff__line--noeol")!;
    expect(noeol).toHaveTextContent("No newline at end of file");
    // 整行恰好一个反斜杠（与 git 原文一致）：marker 已承担 "\"，内容不再重复。
    expect(noeol.textContent).toBe("\\ No newline at end of file");
    expect(noeol.textContent?.match(/\\/g)).toHaveLength(1);
    // noeol 是提示行，不占编号列。
    expect(noeol.querySelectorAll(".diff__lineno")).toHaveLength(0);
    // +/− 行号仍按 hunk 起点（-1,2 +1,2）正确递增。
    const del = container.querySelector('[data-kind="del"]')!;
    const add = container.querySelector('[data-kind="add"]')!;
    expect(del.querySelectorAll(".diff__lineno")[0]).toHaveTextContent("2");
    expect(add.querySelectorAll(".diff__lineno")[1]).toHaveTextContent("2");
  });

  it("末尾无换行（old 侧）：noeol 行紧跟 - 行，位于 + 行之前", () => {
    const { container } = renderDiff({
      path: "notes.txt",
      status: "modified",
      diff: makeOldNoeolDiff(),
    });
    const view = screen.getByTestId("diff-view");
    expect(view).toHaveTextContent("+1");
    expect(view).toHaveTextContent("−1");

    // 行顺序：---/+++ 元信息 → context → del → noeol → add。
    const rows = Array.from(container.querySelectorAll(".diff__line"));
    expect(
      rows.map((row) => {
        if (row.classList.contains("diff__line--noeol")) return "noeol";
        if (row.classList.contains("diff__line--meta")) return "meta";
        return row.getAttribute("data-kind");
      }),
    ).toEqual(["meta", "meta", "context", "del", "noeol", "add"]);

    const noeol = container.querySelector(".diff__line--noeol")!;
    expect(noeol).toHaveTextContent("No newline at end of file");
    expect(noeol.textContent).toBe("\\ No newline at end of file");
    expect(noeol.textContent?.match(/\\/g)).toHaveLength(1);
    expect(noeol.querySelectorAll(".diff__lineno")).toHaveLength(0);
  });

  it("noeol 提示出现在 hunk 之前（meta 位置）时也保持单个反斜杠", () => {
    const { container } = renderDiff({
      diff: {
        ...makeDiff(),
        additions: 0,
        deletions: 0,
        patch: [
          "diff --git a/x.txt b/x.txt",
          "\\ No newline at end of file",
          "",
        ].join("\n"),
      },
    });
    const noeol = container.querySelector(".diff__line--noeol")!;
    expect(noeol.classList.contains("diff__line--meta")).toBe(true);
    expect(noeol.textContent).toBe("\\ No newline at end of file");
    expect(noeol.textContent?.match(/\\/g)).toHaveLength(1);
    expect(container.querySelector(".diff__hunkheader")).toBeNull();
  });

  it("renamed 文件：同时显示旧路径与新路径", () => {
    const renamed: CommitDiffResponse = {
      ...makeModifiedDiff(),
      path: "docs/new-name.md",
      old_path: "docs/old-name.md",
      status: "renamed",
    };
    renderDiff({ path: "docs/new-name.md", oldPath: "docs/old-name.md", status: "renamed", diff: renamed });
    const view = screen.getByTestId("diff-view");
    expect(view).toHaveTextContent("docs/old-name.md");
    expect(view).toHaveTextContent("docs/new-name.md");
    expect(view).toHaveTextContent("renamed");
  });
});

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  Brand,
  DiffStat,
  EmptyState,
  ErrorState,
  HeadBadge,
  HashChip,
  Legend,
  LoadingState,
  RefBadge,
} from "./common";
import { ApiError } from "../api/client";

describe("common 组件", () => {
  it("Brand 渲染内联 SVG 品牌标识且有无障碍名称", () => {
    render(<Brand />);
    const brand = screen.getByLabelText("mygit");
    expect(brand).toBeInTheDocument();
    expect(brand.querySelector("svg")).not.toBeNull();
    expect(brand).toHaveTextContent("mygit");
  });

  it("LoadingState 有 role=status 与文案", () => {
    render(<LoadingState label="正在加载提交历史…" />);
    const status = screen.getByRole("status");
    expect(status).toHaveTextContent("正在加载提交历史…");
  });

  it("ErrorState 展示 error.message 与重试按钮，点击触发 onRetry", () => {
    let retries = 0;
    const error = new ApiError("Commit 'deadbeef' not found", 404, "not_found");
    render(<ErrorState error={error} title="加载提交失败" onRetry={() => { retries += 1; }} />);
    expect(screen.getByRole("alert")).toHaveTextContent("加载提交失败");
    expect(screen.getByText("Commit 'deadbeef' not found")).toBeInTheDocument();
    // 错误码展示（not_found 时省略，避免噪音）
    expect(screen.queryByText(/错误码/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "重试" }));
    expect(retries).toBe(1);
  });

  it("ErrorState 对非 not_found 错误展示 code 与 HTTP 状态", () => {
    const error = new ApiError("boom", 500, "internal_error");
    render(<ErrorState error={error} onRetry={() => {}} />);
    expect(screen.getByText("boom")).toBeInTheDocument();
    expect(screen.getByText(/internal_error/)).toBeInTheDocument();
    expect(screen.getByText(/HTTP 500/)).toBeInTheDocument();
  });

  it("EmptyState 展示标题与 children", () => {
    render(
      <EmptyState title="这个仓库还没有提交" icon="∅">
        <p>引导文案</p>
      </EmptyState>,
    );
    expect(screen.getByText("这个仓库还没有提交")).toBeInTheDocument();
    expect(screen.getByText("引导文案")).toBeInTheDocument();
  });

  it("RefBadge：分支/标签徽标内容正确；非链接模式不渲染 anchor", () => {
    const { rerender } = render(<RefBadge refInfo={{ type: "branch", name: "main" }} link={false} />);
    expect(screen.getByText("main")).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    rerender(<RefBadge refInfo={{ type: "tag", name: "v0.1.0" }} link={false} />);
    expect(screen.getByText("v0.1.0")).toBeInTheDocument();
  });

  it("HeadBadge 显示 HEAD；HashChip 截断展示并在 title 保留完整 hash", () => {
    render(
      <>
        <HeadBadge />
        <HashChip hash={"abcdef1234567890abcdef1234567890abcdef12"} />
      </>,
    );
    expect(screen.getByText("HEAD")).toBeInTheDocument();
    const chip = screen.getByText("abcdef1");
    expect(chip).toHaveAttribute("title", "abcdef1234567890abcdef1234567890abcdef12");
  });

  it("DiffStat 有可访问的增删行数标签", () => {
    render(<DiffStat additions={12} deletions={3} />);
    expect(screen.getByLabelText("12 行新增")).toHaveTextContent("+12");
    expect(screen.getByLabelText("3 行删除")).toHaveTextContent("−3");
  });

  it("Legend 展示 HEAD / 分支 / 标签图例", () => {
    render(<Legend />);
    expect(screen.getByLabelText("图例")).toHaveTextContent("HEAD");
    expect(screen.getByLabelText("图例")).toHaveTextContent("分支");
    expect(screen.getByLabelText("图例")).toHaveTextContent("标签");
  });
});

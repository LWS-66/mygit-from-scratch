import { describe, expect, it } from "vitest";
import { buildHref, commitHref, parseLocation, treeHref } from "./router";

describe("parseLocation — 路由解析", () => {
  it("/ 映射到提交图", () => {
    expect(parseLocation("/", "").route).toEqual({ name: "graph" });
    expect(parseLocation("/", "?branch=main").route).toEqual({ name: "graph" });
  });

  it("/commit/:hash 解码 hash", () => {
    const route = parseLocation(`/commit/${"a".repeat(40)}`, "").route;
    expect(route).toEqual({ name: "commit", hash: "a".repeat(40) });
  });

  it("/tree/:rev 解码 rev 与 ?path=", () => {
    const route = parseLocation("/tree/feature%2Fgraph", "?path=docs%2F%E4%B8%AD%E6%96%87").route;
    expect(route).toEqual({ name: "tree", rev: "feature/graph", path: "docs/中文" });
  });

  it("/tree/HEAD 无 path 时 path 为空串", () => {
    expect(parseLocation("/tree/HEAD", "").route).toEqual({ name: "tree", rev: "HEAD", path: "" });
    expect(parseLocation("/tree/HEAD?path=", "").route).toEqual({ name: "tree", rev: "HEAD", path: "" });
  });

  it("未知路由返回 not_found", () => {
    expect(parseLocation("/nope", "").route.name).toBe("not_found");
    expect(parseLocation("/commit/a/b", "").route.name).toBe("not_found");
  });

  it("畸形百分号编码不抛异常", () => {
    expect(() => parseLocation("/commit/%E0%A4%A", "")).not.toThrow();
    expect(parseLocation("/commit/%E0%A4%A", "").route.name).toBe("commit");
  });
});

describe("链接构造", () => {
  it("commitHref 对 hash 编码", () => {
    expect(commitHref("abc123")).toBe("/commit/abc123");
    expect(commitHref("a/b c")).toBe("/commit/a%2Fb%20c");
  });

  it("treeHref 对 rev 与中文/空格路径编码", () => {
    expect(treeHref("HEAD")).toBe("/tree/HEAD");
    expect(treeHref("feature/graph")).toBe("/tree/feature%2Fgraph");
    expect(treeHref("HEAD", "docs/中文 目录")).toBe(
      "/tree/HEAD?path=docs%2F%E4%B8%AD%E6%96%87%20%E7%9B%AE%E5%BD%95",
    );
  });

  it("treeHref 的 path 经过 encodeURIComponent（# 与 ? 也编码）", () => {
    const href = treeHref("HEAD", "weird#name?x");
    expect(href).toBe("/tree/HEAD?path=weird%23name%3Fx");
    // 并且能够被 parsePathQuery 还原
    const search = href.slice(href.indexOf("?"));
    expect(parseLocation("/tree/HEAD", search).route).toEqual({
      name: "tree",
      rev: "HEAD",
      path: "weird#name?x",
    });
  });

  it("buildHref 跳过空值", () => {
    expect(buildHref("/", { branch: "main", limit: null })).toBe("/?branch=main");
    expect(buildHref("/", { branch: null, limit: undefined })).toBe("/");
    expect(buildHref("/", { branch: "a/b" })).toBe("/?branch=a%2Fb");
  });
});

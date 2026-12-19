"""Command line interface for mygit."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__
from .errors import MyGitError
from .objects import CommitData, object_hash, parse_tree
from .repo import Repository, short_hash

STATUS_LABELS = {
    "added": "new file:  ",
    "modified": "modified:  ",
    "deleted": "deleted:   ",
}


def _setup_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError, OSError):
            pass


def _write_text(text: str) -> None:
    sys.stdout.write(text)


def _cmd_init(args: argparse.Namespace) -> int:
    repo = Repository.init(args.path)
    print(f"Initialized empty Git repository in {repo.git_dir}")
    return 0


def _cmd_hash_object(args: argparse.Namespace) -> int:
    path = Path(args.file)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise MyGitError(f"cannot read '{args.file}': {exc}") from exc
    if args.write:
        repo = Repository.discover()
        sha = repo.store.write_object("blob", data)
    else:
        sha = object_hash("blob", data)
    print(sha)
    return 0


def _cmd_cat_file(args: argparse.Namespace) -> int:
    from .objects import is_hex

    repo = Repository.discover()
    target = args.object.strip()
    if is_hex(target) and 4 <= len(target) <= 40:
        # Full hashes and >=4-char prefixes always address objects directly.
        sha = repo.store.resolve_prefix(target)
    elif is_hex(target):
        # Too-short hex: keep the historical "refs first, then hash error"
        # order so a branch named e.g. "abc" still resolves and bad prefixes
        # report the object-hash error.
        try:
            sha = repo.refs.resolve_ref_object(target)
        except MyGitError:
            sha = repo.store.resolve_prefix(target)
    else:
        # Convenience: accept HEAD / branch / tag / refs/... names.  This
        # returns the ref's direct target, so annotated tags show the tag
        # object itself (matching `git cat-file`), while `log`/`diff`/`web`
        # keep using resolve_commit() which peels to a commit.
        sha = repo.refs.resolve_ref_object(target)
    obj_type, data = repo.store.read_object(sha)
    if args.mode == "type":
        print(obj_type)
        return 0
    if args.mode == "size":
        print(len(data))
        return 0
    # pretty
    if obj_type == "tree":
        lines = []
        for entry in parse_tree(data):
            # `git ls-tree` zero-pads tree modes to six digits.
            mode = "040000" if entry.is_tree else entry.display_mode
            lines.append(f"{mode} {entry.type} {entry.hash}\t{entry.name}\n")
        sys.stdout.buffer.write("".join(lines).encode("utf-8"))
    else:
        sys.stdout.buffer.write(data)
        if data and not data.endswith(b"\n"):
            sys.stdout.buffer.write(b"\n")
    sys.stdout.buffer.flush()
    return 0


def _cmd_add(args: argparse.Namespace) -> int:
    repo = Repository.discover()
    repo.add(args.paths)
    return 0


def _format_status(info: dict) -> str:
    head = info["head"]
    lines: list[str] = []
    if head["detached"]:
        commit = head["commit"] or ""
        lines.append(f"HEAD detached at {short_hash(commit)}" if commit else "HEAD detached")
    elif head["branch"]:
        lines.append(f"On branch {head['branch']}")
    else:
        lines.append("HEAD detached")
    if head["unborn"]:
        lines.append("")
        lines.append("No commits yet")
    if info["staged"]:
        lines.append("")
        lines.append("Changes to be committed:")
        for item in info["staged"]:
            lines.append(f"  {STATUS_LABELS.get(item['status'], item['status'] + ':')} {item['path']}")
    if info["unstaged"]:
        lines.append("")
        lines.append("Changes not staged for commit:")
        for item in info["unstaged"]:
            label = "modified:  " if item["status"] == "modified" else "deleted:   "
            lines.append(f"  {label} {item['path']}")
    if info["untracked"]:
        lines.append("")
        lines.append("Untracked files:")
        for path in info["untracked"]:
            lines.append(f"  {path}")
    if info["clean"]:
        lines.append("")
        lines.append("nothing to commit, working tree clean")
    elif info["untracked"] and not info["staged"] and not info["unstaged"]:
        lines.append("")
        lines.append('nothing added to commit but untracked files present (use "mygit add" to track)')
    return "\n".join(lines) + "\n"


def _cmd_status(args: argparse.Namespace) -> int:
    repo = Repository.discover()
    _write_text(_format_status(repo.status()))
    return 0


def _cmd_commit(args: argparse.Namespace) -> int:
    repo = Repository.discover()
    message = "\n\n".join(args.message) if len(args.message) > 1 else args.message[0]
    result = repo.commit(message, allow_empty=args.allow_empty)
    label = result["branch"] if result["branch"] else "detached HEAD"
    root_marker = " (root-commit)" if result["is_root"] else ""
    print(f"[{label}{root_marker} {result['short']}] {result['subject']}")
    return 0


def _graph_prefixes(entries: list[tuple[str, CommitData]]) -> list[str]:
    """Very small lane tracker so ``--graph`` shows merge structure."""
    active: list[str | None] = []
    prefixes: list[str] = []
    for sha, data in entries:
        if sha in active:
            lane = active.index(sha)
        else:
            if None in active:
                lane = active.index(None)
            else:
                lane = len(active)
                active.append(None)
            active[lane] = sha
        prefix = "".join("| " if item is not None else "  " for item in active[:lane]) + "* "
        prefixes.append(prefix)
        parents = data.parents
        if parents:
            active[lane] = parents[0]
            for extra in parents[1:]:
                if extra in active:
                    continue
                if None in active:
                    active[active.index(None)] = extra
                else:
                    active.append(extra)
        else:
            active[lane] = None
        while active and active[-1] is None:
            active.pop()
    return prefixes


def _cmd_log(args: argparse.Namespace) -> int:
    repo = Repository.discover()
    entries = repo.log_entries(limit=args.max_count)
    if not entries:
        print("mygit: your current branch does not have any commits yet", file=sys.stderr)
        return 1
    prefixes = _graph_prefixes(entries) if args.graph else None
    chunks: list[str] = []
    for index, (sha, data) in enumerate(entries):
        prefix = prefixes[index] if prefixes else ""
        if args.oneline:
            chunks.append(f"{prefix}{short_hash(sha)} {data.subject}")
            continue
        lines = [
            f"commit {sha}",
            f"Author: {data.author.name} <{data.author.email}>",
            f"Date:   {data.author_date}",
            "",
        ]
        for message_line in data.message.split("\n"):
            lines.append(f"    {message_line}".rstrip())
        if prefix:
            lines[0] = prefix + lines[0]
            padding = " " * len(prefix)
            lines[1:] = [padding + line if line else "" for line in lines[1:]]
        chunks.append("\n".join(lines))
    if args.oneline:
        _write_text("\n".join(chunks) + "\n")
    else:
        _write_text("\n\n".join(chunks) + "\n")
    return 0


def _cmd_branch(args: argparse.Namespace) -> int:
    repo = Repository.discover()
    if args.name:
        result = repo.create_branch(args.name)
        print(f"Created branch '{result['name']}' at {result['short']}")
        return 0
    for branch in repo.branch_list():
        marker = "* " if branch["is_head"] else "  "
        print(f"{marker}{branch['name']}")
    return 0


def _cmd_checkout(args: argparse.Namespace) -> int:
    repo = Repository.discover()
    result = repo.checkout(args.target, create=args.create)
    if result.get("already"):
        print(f"Already on '{result['target']}'")
        return 0
    if result["branch"] is not None:
        if args.create:
            print(f"Switched to a new branch '{result['branch']}'")
        else:
            print(f"Switched to branch '{result['branch']}'")
    else:
        print(f"Note: switching to '{result['target']}'.")
        print(f"HEAD is now at {result['short']} {result['subject']}")
    return 0


def _cmd_diff(args: argparse.Namespace) -> int:
    if args.staged and args.rev:
        raise MyGitError("cannot combine --staged with a revision")
    repo = Repository.discover()
    text = repo.diff(rev=args.rev, staged=args.staged)
    _write_text(text)
    return 0


def _cmd_web(args: argparse.Namespace) -> int:
    from . import web as web_mod

    if args.repo:
        repo = Repository.open(args.repo, search_parents=False)
    else:
        repo = Repository.discover()
    return web_mod.serve(
        repo,
        host=args.host,
        port=args.port,
        frontend_dir=args.frontend,
        open_browser=not args.no_open,
        quiet=args.quiet,
        allow_origins=args.allow_origin,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mygit",
        description="mygit — 从零实现的迷你 Git（对象/引用与真实 Git 兼容），附本地可视化。",
    )
    parser.add_argument("--version", action="version", version=f"mygit {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    p = sub.add_parser("init", help="初始化仓库")
    p.add_argument("path", nargs="?", default=".", help="仓库目录（默认当前目录）")
    p.set_defaults(func=_cmd_init)

    p = sub.add_parser("hash-object", help="计算（并可选写入）blob 哈希")
    p.add_argument("-w", dest="write", action="store_true", help="把对象写入 .git/objects")
    p.add_argument("file", help="文件路径")
    p.set_defaults(func=_cmd_hash_object)

    p = sub.add_parser("cat-file", help="查看对象")
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("-t", dest="mode", action="store_const", const="type", help="显示对象类型")
    group.add_argument("-p", dest="mode", action="store_const", const="pretty", help="显示对象内容")
    group.add_argument("-s", dest="mode", action="store_const", const="size", help="显示对象大小")
    p.add_argument("object", help="对象 hash（可用唯一前缀）")
    p.set_defaults(func=_cmd_cat_file)

    p = sub.add_parser("add", help="把文件加入暂存区")
    p.add_argument("paths", nargs="+", help="文件或目录")
    p.set_defaults(func=_cmd_add)

    p = sub.add_parser("status", help="查看工作区状态")
    p.set_defaults(func=_cmd_status)

    p = sub.add_parser("commit", help="提交暂存区")
    p.add_argument("-m", "--message", action="append", required=True, help="提交说明（可多次传入）")
    p.add_argument("--allow-empty", action="store_true", help="允许空提交")
    p.set_defaults(func=_cmd_commit)

    p = sub.add_parser("log", help="查看提交历史")
    p.add_argument("--oneline", action="store_true", help="每个提交一行")
    p.add_argument("--graph", action="store_true", help="用 ASCII 图显示分支/合并")
    p.add_argument("-n", "--max-count", type=int, default=None, help="最多显示 N 个提交")
    p.set_defaults(func=_cmd_log)

    p = sub.add_parser("branch", help="列出或创建分支")
    p.add_argument("name", nargs="?", help="要创建的分支名")
    p.set_defaults(func=_cmd_branch)

    p = sub.add_parser("checkout", help="切换分支或提交")
    p.add_argument("-b", "--create", action="store_true", help="创建并切换到新分支")
    p.add_argument("target", help="分支名或 commit hash")
    p.set_defaults(func=_cmd_checkout)

    p = sub.add_parser("diff", help="查看差异")
    p.add_argument("--staged", "--cached", dest="staged", action="store_true", help="比较暂存区与 HEAD")
    p.add_argument("rev", nargs="?", help="与指定提交比较（默认工作区 vs 暂存区）")
    p.set_defaults(func=_cmd_diff)

    p = sub.add_parser("web", help="启动本地 Web 可视化（只读）")
    p.add_argument("--repo", help="仓库路径（默认向上查找当前目录）")
    p.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    p.add_argument("--port", type=int, default=8765, help="监听端口（默认 8765）")
    p.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    p.add_argument("--frontend", help="前端 dist 目录（默认 frontend/dist 或 MYGIT_FRONTEND_DIR）")
    p.add_argument(
        "--allow-origin",
        dest="allow_origin",
        action="append",
        default=None,
        metavar="ORIGIN",
        help=(
            "允许跨域读取的精确来源，可重复（默认不允许跨域；"
            "未指定时可用环境变量 MYGIT_CORS_ORIGINS，逗号分隔）"
        ),
    )
    p.add_argument("--quiet", action="store_true", help="不打印请求日志")
    p.set_defaults(func=_cmd_web)
    return parser


def main(argv: list[str] | None = None) -> int:
    _setup_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("\nmygit: interrupted", file=sys.stderr)
        return 130
    except MyGitError as exc:
        print(f"mygit: error: {exc.message}", file=sys.stderr)
        return 1
    except BrokenPipeError:
        return 0
    except OSError as exc:
        print(f"mygit: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

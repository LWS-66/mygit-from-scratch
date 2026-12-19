# mygit

> 从零实现的迷你 Git + 本地可视化。写完它，你会真正理解 commit、分支和对象模型。

<p align="center">
  <img src="docs/assets/mygit-mark.svg" width="112" alt="mygit logo">
</p>

> 🚧 v0.1 正在开发中：后端（Git 核心 + Web API）与前端（Vite + React 可视化）并行实现中。
> 需求见 [docs/requirements.md](docs/requirements.md)，接口契约见 [docs/api-contract.md](docs/api-contract.md)。

## 它会是什么

- `mygit` 命令行：`init` / `hash-object` / `cat-file` / `add` / `status` / `commit` / `log` / `branch` / `checkout` / `diff` / `web`
- 对象、引用与真实 Git 兼容：用 `mygit` 创建的仓库可被 `git log`、`git cat-file`、`git fsck` 读懂
- `mygit web`：本地只读 Web 服务，浏览器查看提交图、提交详情与 diff、文件树与对象内容

（README 将在集成完成后补全快速开始、架构、演示与验收说明。）

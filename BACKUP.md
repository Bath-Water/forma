# 把 Forma 备份到 GitHub（在你自己的终端里执行）

当前环境的网络**无法访问 github.com**（沙箱内外均被重置，也没有可用代理），
所以推送这一步需要在你那边完成。仓库已经建好并提交，只差一个远端。

## 方式一：本机有 GitHub 访问权限时（推荐）

1. 在 GitHub 网页上新建一个**空仓库**（不要勾选 README / .gitignore / license）。
2. 在 `cad-format/` 目录里执行：

```powershell
.\scripts\push.ps1 -RepoUrl https://github.com/<你的账号>/forma.git
```

脚本会：设置 origin → 切到 `main` → 推送并建立 upstream。
若提示输入凭据，用 Git Credential Manager 登录一次即可（不要用密码，用 Personal Access Token 或浏览器授权）。

## 方式二：这台机器完全连不上 GitHub

用一个单文件把仓库搬到能连网的机器上：

```powershell
# 在能访问 GitHub 的机器上
git clone forma-0.1.bundle forma
cd forma
git remote add origin https://github.com/<你的账号>/forma.git
git push -u origin main
```

`forma-0.1.bundle` 在上一级目录（`default-workspace/forma-0.1.bundle`），
是完整的仓库历史，不含任何工作区临时文件。

## 方式三：只想要一个 zip

```powershell
git archive --format=zip -o forma-0.1.zip HEAD
```

## 仓库里有什么 / 没有什么

入库（51 个文件，约 0.9 MB）：源码、规范与文档、示例零件、测试、benchmark 结果、预览图。

不入库（都能由源码重建）：

| 路径 | 原因 | 如何生成 |
|---|---|---|
| `out/*.stl` `out/*.3mf` `out/*.obj` | 派生网格，体积大 | `forma build` |
| `out/*.fma` | 容器，内含几何缓存 | `forma pack` |
| `out/*.svg` | 工程图矢量，单张可达 8 MB | `forma draw` |
| `vendor/` | manifold3d wheel 与扩展 | `pip install manifold3d` |
| `rust/target/` | Rust 构建产物 | `cargo build --release` |

已验证：把仓库导出成干净目录后，`tests/conformance.py` 仍是 12/12，
`forma check` / `forma build` 均可直接运行（缺 `vendor/` 时自动回落到 voxel 后端）。

## 之后怎么继续提交

```powershell
git add -A
git commit -m "说明这次改了什么"
git push
```

建议把 `user.name` / `user.email` 改成你自己的：

```powershell
git config user.name "你的名字"
git config user.email "you@example.com"
git commit --amend --reset-author --no-edit   # 修正第一次提交的作者
```

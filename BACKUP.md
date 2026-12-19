# 把 Forma 备份到 GitHub

**仓库地址**：https://github.com/Bath-Water/forma （私有）

已经配置好并推送成功。本机的情况比较特殊，记录如下以免以后重踩：

| 通道 | 结果 |
|---|---|
| HTTPS 网页 | 可用 |
| HTTPS API（api.github.com） | **被劫持**，`301 → github.com/user` |
| `git push` over HTTPS | **Connection reset**（Git 协议请求被 RST） |
| **SSH over 443** | ✅ 可用，当前走的就是这条路 |

## 本机：日常提交（已配好，直接用）

```powershell
git add -A
git commit -m "说明这次改了什么"
git push
```

远端与密钥已写入仓库本地配置：

- `remote.origin.url` = `ssh://git@ssh.github.com:443/Bath-Water/forma.git`
- `core.sshCommand` 指向 `<工作区>/.keys/forma_ed25519`（在仓库之外，不会被提交）

## 换一台机器：方式一（HTTPS，最省事）

1. 在 GitHub 网页上新建一个**空仓库**（不要勾选 README / .gitignore / license）。
2. 在 `cad-format/` 目录里执行：

```powershell
.\scripts\push.ps1 -RepoUrl https://github.com/<你的账号>/forma.git
```

脚本会：设置 origin → 切到 `main` → 推送并建立 upstream。
若提示输入凭据，用 Git Credential Manager 登录一次即可（不要用密码，用 Personal Access Token 或浏览器授权）。

## 换一台机器：方式二（SSH over 443，网络受限时用这个）

```powershell
ssh-keygen -t ed25519 -f $HOME\.ssh\forma -N ""

# 把 $HOME\.ssh\forma.pub 的内容加到 https://github.com/settings/ssh/new

git remote add origin ssh://git@ssh.github.com:443/Bath-Water/forma.git
git config core.sshCommand "ssh -i $HOME/.ssh/forma -o IdentitiesOnly=yes"
git push -u origin main
```

注意 `core.sshCommand` 里的路径**用正斜杠**：git 会把反斜杠当转义吃掉，
变成 `C:Usersbambo...` 这种错误路径。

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

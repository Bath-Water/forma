# 把本仓库推到远端（GitHub / Gitee / 自建都可）。
# 用法：.\scripts\push.ps1 -RepoUrl https://github.com/<账号>/<仓库>.git

param(
    [Parameter(Mandatory = $true)][string]$RepoUrl,
    [string]$Branch = "main"
)

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

if (-not (Test-Path ".git")) {
    throw "这里不是 git 仓库：$root"
}

# 网络可达性检查，失败时给明确提示而不是干等
$host_ = ([uri]$RepoUrl).Host
Write-Host "检查到 $host_ 的连通性 ..."
$ok = Test-NetConnection -ComputerName $host_ -Port 443 -InformationLevel Quiet -WarningAction SilentlyContinue
if (-not $ok) {
    Write-Warning "$host_:443 不可达。若你在中国大陆，可能需要代理；也可以改用 BACKUP.md 的方式二（git bundle 搬到别的机器）。"
}

$existing = git remote get-url origin 2>$null
if ($LASTEXITCODE -eq 0 -and $existing) {
    git remote set-url origin $RepoUrl
} else {
    git remote add origin $RepoUrl
}

git branch -M $Branch
Write-Host "推送到 $RepoUrl ($Branch) ..."
git push -u origin $Branch

if ($LASTEXITCODE -eq 0) {
    Write-Host "完成：$RepoUrl" -ForegroundColor Green
} else {
    Write-Warning "推送失败。常见原因：仓库非空、分支名冲突、凭据未授权。"
}

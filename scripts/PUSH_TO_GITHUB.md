# 推送到 GitHub（已实测可用）

> 仓库：https://github.com/lyuqy29/muse-toutiao
> 结论先行：**在沙箱终端里也能推**，关键是 `GIT_SSH` 指向 `.ssh\ssh-github.cmd` 这个 cmd 包装器；
> 不能用 `GIT_SSH_COMMAND`——那会让 git 走 msys 的 `sh.exe`，而 sh 创建信号管道会被沙箱拒
> （`couldn't create signal pipe, Win32 error 5`）。

## 日常推送（三条）

```powershell
$git = 'D:\deepseek_harness\tools\mingit\cmd\git.exe'
cd D:\deepseek_harness\muse-toutiao
$env:GIT_SSH = 'D:\deepseek_harness\.ssh\ssh-github.cmd'; $env:GIT_SSH_VARIANT = 'ssh'

& $git add -A
& $git commit -m "改了什么"
& $git push
```

## 为什么是这个写法

| 写法 | 结果 |
|---|---|
| `GIT_SSH = ...\ssh-github.cmd` | ✅ 通。git 直接 CreateProcess 这个 cmd，cmd 再调 OpenSSH |
| `GIT_SSH_COMMAND = "ssh.exe -i ..."` | ❌ 挂起/失败。git 会用 sh 解析这条命令，sh 的管道被沙箱拒绝 |
| HTTPS + PAT | ❌ `github.com:443` 在本机不通（`api.github.com` 通，22 端口通） |
| `HOME` 重定向 + 原生 ssh | ⚠️ Windows OpenSSH 读 `USERPROFILE` 不读 `HOME`，容易踩 host key 校验失败 |

## 密钥与身份

- 密钥：`D:\deepseek_harness\.ssh\github_ed25519`（公钥在 `github_ed25519_pub.txt`，已加到 GitHub）
- 提交身份：`lyuqy29 <lyuqy29@users.noreply.github.com>`（用 noreply 邮箱，不泄露真实邮箱）
- 认证自检：

```powershell
& 'C:\WINDOWS\System32\OpenSSH\ssh.exe' -o BatchMode=yes -o IdentitiesOnly=yes `
  -o UserKnownHostsFile=D:/deepseek_harness/.ssh/known_hosts `
  -i D:/deepseek_harness/.ssh/github_ed25519 -T git@github.com
# 期望：Hi lyuqy29! You've successfully authenticated...
```

## 首次推送的记录（已完成）

```
e448f0e  refs/heads/main
* [new branch]      main -> main
branch 'main' set up to track 'origin/main'.
```

## 常见报错

| 报错 | 原因 | 处理 |
|---|---|---|
| `couldn't create signal pipe` | 用了 `GIT_SSH_COMMAND` | 改成 `GIT_SSH` 指向 `ssh-github.cmd` |
| `Repository not found` | 仓库名不对，或密钥没权限 | 确认 `lyuqy29/muse-toutiao` 存在；`ssh -T` 看身份 |
| `Permission denied (publickey)` | 密钥没配对 | 把 `github_ed25519_pub.txt` 的内容加到 GitHub → Settings → SSH keys |
| `Host key verification failed` | known_hosts 不匹配 | 用上面那条 `ssh -T` 命令（带 `UserKnownHostsFile`）先跑一次 |
| `src refspec main does not match` | 分支名不是 main | `& $git branch -M main` |
| `Updates were rejected` | 远端已有内容 | `& $git pull --rebase origin main` 后重推 |

## 提交前自查

```powershell
& $git ls-files | Select-String -Pattern 'chrome-profile|jobs.db|\.mp4|\.key'
```

应该没有任何输出。`.gitignore` 已排除登录态、台账、成片与大文件；
`.gitattributes` 强制 `*.sh` 用 LF（否则 macOS 上跑脚本会报 `\r: command not found`）。

# 推送到 GitHub（在**普通 PowerShell** 里跑，不要用带沙箱的终端）

> 为什么不在我这边推：git 走 SSH 需要 msys 的 `sh.exe`，沙箱禁止它创建信号管道
> （`couldn't create signal pipe, Win32 error 5`）；直连 OpenSSH 也会挂起。
> 这一步在你的普通终端里是通的。

## 前提：先在 GitHub 上建好仓库

打开 https://github.com/new

- Repository name：`muse-toutiao`
- 可见性：**Private**（内容策略属于商业资产，建议私有）
- **不要**勾 "Add a README"、"Add .gitignore"、"Choose a license"（会跟本地冲突）

## 然后跑这一段

```powershell
$git = 'D:\deepseek_harness\tools\mingit\cmd\git.exe'
cd D:\deepseek_harness\muse-toutiao

# 让 git 用工作区那把密钥，别去读 ~/.ssh
$env:GIT_SSH_COMMAND = 'C:/WINDOWS/System32/OpenSSH/ssh.exe -o BatchMode=yes -o IdentitiesOnly=yes -o UserKnownHostsFile=D:/deepseek_harness/.ssh/known_hosts -i D:/deepseek_harness/.ssh/github_ed25519'

& $git remote remove origin 2>$null
& $git remote add origin git@github.com:lyuqy29/muse-toutiao.git
& $git push -u origin main
```

成功会看到：

```
Enumerating objects: 40, done.
...
To github.com:lyuqy29/muse-toutiao.git
 * [new branch]      main -> main
branch 'main' set up to track 'origin/main'.
```

## 验证

```powershell
& $git ls-remote --heads origin
& $git log --oneline -1
```

或直接打开 https://github.com/lyuqy29/muse-toutiao

## 常见报错

| 报错 | 原因 | 处理 |
|---|---|---|
| `Repository not found` | 仓库没建，或建的不是这个名字 | 回第 1 步确认名字完全一致 |
| `Permission denied (publickey)` | 密钥没配对 | 确认 `GIT_SSH_COMMAND` 那行完整；或把 `D:\deepseek_harness\.ssh\github_ed25519_pub.txt` 的公钥加到 GitHub → Settings → SSH keys |
| `couldn't create signal pipe` | 你在沙箱终端里 | 换普通 PowerShell（开始菜单搜） |
| `src refspec main does not match` | 分支名不是 main | `& $git branch -M main` 后重推 |
| `Updates were rejected` | 远端已有内容（可能建仓库时勾了 README） | `& $git pull --rebase origin main` 再推 |

## 备注：提交身份

本地已设为：
```
user.name  = lyuqy29
user.email = lyuqy29@users.noreply.github.com
```

用 GitHub 的 noreply 邮箱，避免把真实邮箱写进提交历史。
想改：`& $git config user.email "你的邮箱"`

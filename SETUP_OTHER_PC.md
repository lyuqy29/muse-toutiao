# 换电脑怎么办

> 一句话：**代码是纯 Python，搬过去就行；登录态搬不走，到那边扫码一次。**
> 整个包压缩后 **0.1 MB**，一条微信发过去都能收。

---

## 一、先明确什么能带走、什么不能

| 东西 | 能不能带走 | 原因 |
|---|---|---|
| 代码、配置、分镜 JSON、文档 | ✅ 全带走 | 纯文本，0.1 MB |
| 成片 mp4 | ⚠️ 默认不带 | 体积大，新机器重新渲染更快 |
| `data\jobs.db` 发布台账 | ⚠️ 可选 | 记录了"哪条发过"，想防重发就带（`--with-ledger`） |
| **`.chrome-profile` 登录态** | ❌ **带不走** | Chrome 的 Cookie 由本机 DPAPI + App-Bound 加密，换机解不开；而且属于敏感数据，不该到处拷 |

所以换机后只有一件事必须重做：**在浏览器里扫码登录一次**（1 分钟）。

---

## 二、打包（在你现在这台机器上）

```powershell
$py = 'C:\Users\qyliu\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe'
cd D:\deepseek_harness\muse-toutiao
& $py scripts\pack.py
```

产出：`dist\muse-toutiao-portable-20261214.zip`（29 个文件 / 0.1 MB）

想连发布台账一起带：

```powershell
& $py scripts\pack.py --with-ledger
```

---

## 三、在新电脑上（3 步）

### 第 1 步：装 Python

装 **Python 3.12**（3.10 以上都行）：https://www.python.org/downloads/
安装时**勾上 "Add python.exe to PATH"**。

装完验证：

```powershell
python --version
```

如果报 `Python was not found`，说明 PATH 没配好，重装并勾那个选项。

### 第 2 步：解压 + 装依赖

把 zip 解压到任意目录（例如 `D:\muse-toutiao`），然后：

```powershell
cd D:\muse-toutiao
python -m pip install -r requirements.txt
```

依赖只有三个：`Pillow`、`edge-tts`、`imageio-ffmpeg`（自带 ffmpeg，不用另装）。

### 第 3 步：自检

```powershell
python scripts\bootstrap.py
```

它会逐项检查：Python 版本 / 三个依赖 / ffmpeg / 中文字体 / 目录结构 / 登录态。
全部 ✓ 才会告诉你"这台机器可以直接出片"。

看到这条是正常的（还没登录）：

```
! 无登录态（发布前需在浏览器里登录一次，扫码）
```

---

## 四、出片 + 发布

### 出片（不需要登录，随时能跑）

```powershell
python scripts\run_pipeline.py --senior --script data\script_tomorrow.json
```

输出：`out\final.mp4` + `publish_pkg\<账号>_<job>\`

### 发布（需要登录一次）

```powershell
python scripts\publish_helper.py --pkg publish_pkg\<包名>
```

浏览器会打开头条号后台，你在那儿登录（手机验证码或抖音扫码），然后按提示粘贴、勾选、发布。

> 想用半自动填表（`publish_ui.py`）的话，另外装：
> `python -m pip install playwright` —— 但脚本默认走零依赖路径，不装也能发。

---

## 五、两台机器同时用会怎样

| 情况 | 结果 |
|---|---|
| 两台都出片 | 没问题，各自渲染各自的 |
| 两台都发布同一条 | 会重复发布 → 流量作弊风险 |
| 一台发完，另一台的台账不知道 | **靠 `--with-ledger` 同步 `data\jobs.db`**，或者人工记住 |

**建议**：固定用一台出片+发布，另一台只做备份/预览；或者每次换机前把 `data\jobs.db` 拷过来。

---

## 六、如果新电脑不是 Windows

代码里有两处 Windows 假设，需要改：

| 位置 | 现在 | 改成 |
|---|---|---|
| `engine\compose.py` 的 `FONT_R` / `FONT_B` | `C:\Windows\Fonts\msyh.ttc` | macOS: `/System/Library/Fonts/PingFang.ttc`；Linux: 装 `fonts-noto-cjk` 后指到 Noto Sans CJK |
| `edge-tts` | 跨平台，但需能访问微软 TTS 服务 | 公司网络可能需要代理 |

其余（Pillow / ffmpeg / 发布助手）都是跨平台的。

---

## 七、常见问题

| 症状 | 原因 | 处理 |
|---|---|---|
| `python: command not found` | 安装没勾 PATH | 重装勾选，或用 `py -3.12` |
| `bootstrap.py` 报缺依赖 | 没装 / 装到别的解释器 | `python -m pip install -r requirements.txt` 后重跑 |
| ffmpeg 找不到 | 依赖没装成功 | `python -m pip install imageio-ffmpeg`，或设 `$env:COMPOSE_FFMPEG="C:\path\ffmpeg.exe"` |
| 中文字幕变方块 | 字体路径不对 | 改 `compose.py` 的 `FONT_R`/`FONT_B` |
| 发布时提示未登录 | 登录态没带过来 | 这是预期，扫码一次即可 |

# Mac 上怎么跑（那台也装了 DSH）

> 最简单的方法：**不要在 Mac 上手敲命令，把活交给 Mac 上的那个 DSH。**
> 你只需要做两件事：传一个文件、粘一段话。

---

## 第 1 步：在 Windows 上打包（1 分钟）

```powershell
$py = 'C:\Users\qyliu\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe'
cd D:\deepseek_harness\muse-toutiao
& $py scripts\pack.py
```

产出 `dist\muse-toutiao-portable-20261214.zip`（约 80 KB，纯代码，不带视频和登录态）。

---

## 第 2 步：传到 Mac

微信/钉钉发给自己、AirDrop、iCloud 都行。**80 KB，不用考虑体积。**

在 Mac 上解压到一个固定位置，例如：

```
~/Documents/muse-toutiao
```

---

## 第 3 步：打开 Mac 上的 DSH，粘这段话

把下面整段复制给 Mac 上的 DSH（记得把路径改成你实际的解压位置）：

```
项目已解压到 ~/Documents/muse-toutiao。请按顺序执行，每步失败就停下报告，不要自己改代码：

1) cd ~/Documents/muse-toutiao && bash -n setup_mac.sh
   （只检查语法；如果报错就先告诉我）

2) bash setup_mac.sh
   （会创建 .venv、安装 Pillow/edge-tts/imageio-ffmpeg、然后跑 bootstrap 自检）

3) ./.venv/bin/python scripts/run_pipeline.py --senior --script data/script_tomorrow.json

4) ./.venv/bin/python scripts/measure_sub.py --video out/final.mp4
   如果它提示字幕系数偏了，按提示 export COMPOSE_ASS_FS_RATIO=<建议值>，然后重跑第 3 步

5) 报告给我：成片路径、时长、分辨率、字幕实测字号 vs 目标字号
```

---

## 为什么这样最省事

| 你在 Mac 上要做的 | 谁做 |
|---|---|
| 装 Python 依赖 | `setup_mac.sh`（用 venv，绕开 Homebrew 的 PEP 668 限制） |
| 判断环境对不对 | `bootstrap.py` 自动检查并给提示 |
| 字体 | 自动识别（Mac 用 `/System/Library/Fonts/PingFang.ttc`） |
| 字幕大小 | `measure_sub.py` 实测后告诉你系数 |
| 出片 | `run_pipeline.py` 一条命令 |

---

## Mac 特有的三个坑（已在代码里处理，但你该知道）

### 1. 字体名是两套系统

- 信息卡用 **PIL + 字体文件路径** → Mac 自动找 PingFang.ttc
- 烧进视频的字幕用 **libass + 字体族名** → Mac 用 `PingFang SC`

两边不一致就会出现"卡片字正常、字幕变方块"。代码已按 `sys.platform` 分别处理，也可用
`COMPOSE_FONT` / `COMPOSE_ASS_FONT` 覆盖。

放不下心就把字体丢进 `assets/fonts/`（推荐 Noto Sans SC，OFL 授权），代码会优先用它。

### 2. 字幕字号系数可能不同（最隐蔽）

Windows 上 libass 把 `Fontsize` 当 pt，pt→px 系数实测 **0.75**，所以代码里写了 ×4/3。
**macOS 的 ffmpeg/libass 常见系数是 1.0** —— 直接沿用会让字幕大一整圈。

所以换机后必须跑一次：

```bash
./.venv/bin/python scripts/measure_sub.py --video out/final.mp4
```

它会量出实际字高，告诉你该设多少：

```bash
export COMPOSE_ASS_FS_RATIO=1.000
./.venv/bin/python scripts/run_pipeline.py --senior --script data/script_tomorrow.json
./.venv/bin/python scripts/measure_sub.py --video out/final.mp4   # 复查，落在 ±8% 内即可
```

### 3. 登录态不能拷

Chrome 的 Cookie 由本机 DPAPI / Keychain 加密，换机解不开。Mac 上第一次发布：

```bash
./.venv/bin/python scripts/publish_helper.py --pkg publish_pkg/<包名>
```

浏览器里扫码登录一次，之后就一直有效（存在 `~/.chrome-profile` 之类的位置，按平台不同）。

---

## 常见问题

| 症状 | 处理 |
|---|---|
| `setup_mac.sh: Permission denied` | `bash setup_mac.sh`（前面带 bash，不需要 chmod） |
| `python3: command not found` | 装 python.org 的 3.12，或 `brew install python` |
| pip 报 `externally-managed-environment` | 已经用 venv 规避了；如果你手动装，就先 `python3 -m venv .venv` |
| 字幕变方块 | 设 `COMPOSE_ASS_FONT="PingFang SC"`，或把 Noto Sans SC 丢进 `assets/fonts/` |
| 字幕太大/太小 | 跑 `measure_sub.py`，按提示设 `COMPOSE_ASS_FS_RATIO` |
| edge-tts 报网络错误 | 需要能访问微软 TTS；公司网络可能要代理 |
| 出片没声音 | 检查 `out/final.mp4` 是否真渲染完；看 `--keep` 留下的中间产物 |

---

## 诚实说明

`setup_mac.sh` 是我在 Windows 上写的，**这台机器没有 macOS/bash 环境可以实跑**
（WSL 也被沙箱拒了），所以我只做了静态审查。因此第 1 步特意保留了 `bash -n` 语法检查，
第 2 步的自检会逐项打印。如果哪一步报错，把完整输出发我，我按真实报错改。

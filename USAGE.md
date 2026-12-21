# 怎么用这套东西（USAGE）

> 一句话：**选题、成片、校验、发布包 —— 全自动；勾声明、传封面、点发布 —— 永远是你。**
> 账号：`金鱼粑粑的杂七杂八`　赛道：老年向（反诈 / 养老 / 民生 / 健康生活）

---

## 0. 三十秒看懂结构

```
你给方向 ──► 我这边（DSH）：热榜 → 选题 → 改写 → 过闸门 → 渲染 → 发布包
                                              │
                                              └─► 你：粘贴 / 勾选 / 传封面 / 点发布 / 回来登记
```

三个"必须人做"的动作和原因：

| 动作 | 为什么不能自动化 |
|---|---|
| 勾"原创/首发" | 这是你以创作者身份做的法律承诺，AI 代勾等于代你担责 |
| 上传封面 | 入口在弹窗里，误点风险高，人工两下更稳 |
| 点"发布" | 不可逆的公开动作，出错要删要申诉 |

---

## 1. 一次性准备（5 分钟）

每条命令都在 **PowerShell** 里跑。先设一次解释器变量（这个窗口内有效）：

```powershell
$py = 'C:\Users\qyliu\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe'
cd D:\deepseek_harness\muse-toutiao
```

⚠️ 不要用 `python`——这台机器上它是 Microsoft Store 假别名，一调就报错。

体检（不启动浏览器，安全）：

```powershell
& $py scripts\publish_ui.py --selftest
& $py scripts\selftest.py
```

第一条看环境（playwright / Chrome / 临时目录），第二条验证"去重闸门真的会拦人"（应输出 `结果：全部通过`）。

**关于终端限制**：浏览器自动化需要「执行 node.exe + 命名管道 + 可写临时目录」，沙箱终端里三样都会被拦。
所以默认走**零依赖路径**（见下），不要一上来折腾 `--login`。

---

## 2. 今天：把第一条发出去（3 分钟）

```powershell
& $py scripts\publish_helper.py --pkg publish_pkg\金鱼粑粑的杂七杂八_20261214_019a
```

它会：打开头条号后台 → 把标题/简介/话题**逐项复制到剪贴板**（每项按一次回车）→ 打印人工清单。

你在网页上做四件事：

1. 「**主页 · 创作 · 视频**」上传 `publish_pkg\<当前包>\final.mp4`（竖横入口已合并，按宽高比自动归类）
2. 粘标题、粘简介、加话题
3. **原创不勾 / AI 声明勾上 / 封面传 `cover.jpg` / 首发勾上（若有）**
4. 核对后点发布

发完回来登记：

```powershell
& $py scripts\s6_publish.py --mark toutiao
```

不登记，72 小时独家保护就是空的。

---

## 3. 每天：10 分钟日常

### 3.1 出片（一条命令）

```powershell
# 今天用第 1 条选题（0 = 分数最高）
& $py scripts\run_pipeline.py --senior --index 0

# 明天换第 2 条
& $py scripts\run_pipeline.py --senior --index 1
```

`--index` 是**每天必须变的那个数字**，不然会生成同一条视频（重复发布＝流量作弊，会被扣分）。

跑完看最后一行，会打印新包路径，例如：
`发布包 → publish_pkg\金鱼粑粑的杂七杂八_20261214_1e66`

### 3.2 检查成片（30 秒）

看 `out\contact_sheet.jpg`：标题有没有被截断、字幕有没有出安全区、画面是不是空的。
不满意就改 `data\script.json` 里的文案，重跑：

```powershell
& $py engine\compose.py --script data\script.json --out out\final.mp4 --rate "+0%" --font-scale 1.12
```

### 3.3 发布

```powershell
& $py scripts\publish_helper.py --pkg publish_pkg\<新包名>
```

网页上：上传视频 → 粘标题/简介/话题 → **原创不勾、AI 声明勾上、传封面、首发勾上（若有）** → 点发布。

### 3.4 登记

```powershell
& $py scripts\s6_publish.py --mark toutiao
```

**登记哪一条？** 按优先级自动判断，并打印结果：

1. `--script data\script_xxx.json` —— 明确指定
2. `--id 20261220_chengche` —— 按 job_id
3. 都不给 → **取 `out/archive/` 里最新渲染的那条**

交互式终端会让你按 `y` 确认；脚本或非交互环境必须加 `--yes`。

> 旧版本的坑：`--mark` 曾默认读 `data/script.json`，而那只有 `run_pipeline` 会写。
> 直接用 `compose.py` 渲染它不更新，于是会静默登记到几天前的旧片（实测把 12/20 记成了 12/15）。

登记后同一 job 再出包会被拦（防重发）：

```
ERROR 这条已经发过：20261214_019a（今日头条@2026-12-14 16:36）
ERROR 重复发布会被判流量作弊。确要再发请加 --force，或换一条选题（--index）。
```

### 3.5 选题从哪来（重要）

当前环境**没有可调用的 LLM 端点**（模型走 harness 内部路由，凭据不对外），所以默认用下面第一条：

| 办法 | 怎么做 | 适合 |
|---|---|---|
| **我写脚本（默认）** | 你给我方向或选题，我写成 `data\script_xxx.json`，你跑 `--script` 出片 | 日常 |
| **接 LLM** | 有任意 OpenAI 兼容端点就设 `DSH_LLM_ENDPOINT`/`DSH_LLM_KEY`/`DSH_LLM_MODEL`，`s2_rewrite.py` 自动切 llm 后端 | 想完全无人值守时 |
| **模板模式** | `--index 0/1/2`，只有 3 条固定文案 | 只验证流程 |

我写脚本时的出片命令（跳过选题与改写，直接渲染 + 打包）：

```powershell
& $py scripts\run_pipeline.py --senior --script data\script_tomorrow.json
```

**每天只盯两个数**：展现量、完播率。连续 3 条展现 <1000 → 停发 48 小时，换开头模板。

---

## 3.6 网页端 vs 手机端（结论：用网页端发）

| 维度 | 网页端（头条号后台） | 手机端 App |
|---|---|---|
| 入口 | **主页 · 创作 · 视频**（竖横已合并） | 首页「+」→ 视频 |
| 格式 | mp4/wmv/avi/mov/mkv/ts 等 20+ 种 | 安卓仅 mp4/flv/mov/mpeg |
| 大小 | 头条号后台 ≤32G | 西瓜 App ≤4G |
| 精细控制 | 标题/封面/原创/收益开关/定时（2h~7天） | 更简，部分版本原创入口更深 |
| 适合 | 批量、精确、稳定 | 现场拍摄、随拍随发 |

**关键事实**：竖版=小视频（流量），横版=视频（创作收益）。官方视频创作收益页写“平台鼓励优质原创横版视频内容”。
所以双轨不是我们编的，是平台规则决定的。

网上“电脑端发布冷启动推荐更高”的说法**没有官方依据**，官方图文帮助里明确“分类不影响推荐”。别为玄学改工作流。

## 3.7 接自己的实拍素材（已接通）

引擎现在读每个场景的 `visual` 字段：

```json
"visual": { "source": "card",      "path": null }                 // 画信息卡（默认）
"visual": { "source": "self_shot", "path": "clips/hand_01.mp4" }  // 你的实拍
"visual": { "source": "muse_clip", "path": "clips/muse_01.mp4" }  // MUSE 生成的片段
```

- 拍好的视频丢进 `clips/`，把 `path` 填上，重跑 `--script` 即可
- `self_shot` 路径写错会**直接报错**（不让它静默回退），`muse_clip` 缺失只告警回退
- 素材自动缩放裁切到画幅、短了循环、长了裁切、原声丢弃（口播用 TTS）
- 拍摄要求见 [`clips/README.md`](clips/README.md)：竖版、≥1080×1920、单段 3~15 秒、不露脸

实测（2026-12-15）：一条 4 场景测试片里，素材场亮度均值 127、卡片场 30——确实换成了真实画面。

## 3.8 每天 10 秒：录数据回流

没有完播率，"哪种开头有效"就只能靠猜。这套录入压到一条命令：

```powershell
# 1) 看哪些已发布但还没录数据
& $py scripts\stats.py --pending

# 2) 录一条（完播率用小数：28% 写成 0.28）
& $py scripts\stats.py --id 20261221_gongan --views 3200 --finish 0.28 --likes 12 --income 1.6

# 3) 看趋势
& $py scripts\stats.py --report --days 14
```

报告会打平均完播率、最好/最差，并在数据够 5 条时给判断口径：
**连续 3 条低于均值 50% → 换开头模板，别硬发。**

数据存在 `data/jobs.db` 的 `stats` 表，和发布台账同一个库。

## 4. 每周：横版分成轨（30 分钟）
分成轨要"自主拍摄及创作"，所以必须有你自己的画面。现在的横版成片（`out\final_landscape.mp4`，77.9s）
**画面里全是信息卡，没有实拍**，所以还不能发。

两步：

1. **你拍**：手机录屏走一遍养老金资格认证，15~30 秒，不露脸
   → 存成 `muse-toutiao\clips\hand_phone_01.mp4`
2. **我改**：把 `self_shot` 场景接进引擎（`build_segment()` 一处改动），重渲染 → 出三端清单

拍完告诉我，我来接。

---

## 5. 我能做什么 / 不能做什么

| 我能 | 我不能 |
|---|---|
| 跑热榜、选题打分、写脚本、过校验 | 登录你的账号（没凭据，也不该经手密码） |
| 渲染成片、出发布包、做三端清单 | 替你做"原创/首发"声明 |
| 改代码、修护栏、重渲染 | 在你的账号上点发布 |
| 分析数据、调参、写复盘 | 绕过平台规则或沙箱限制 |

一句话：**我做 90% 的重复劳动，你把关不可逆的那 10%。**

---

## 6. 出问题对照表

| 症状 | 原因 | 动作 |
|---|---|---|
| `Python was not found` | 用了假别名 | 用 `$py`，别用 `python` |
| `mkdtemp ... EPERM` | 临时目录被沙箱限制 | 已自动重定向；仍失败就走零依赖路径 |
| `node.exe Access is denied` / 命名管道 | 沙箱终端 | 换普通 PowerShell（开始菜单搜），或直接走零依赖路径 |
| `策略冲突：owned_footage 指向的文件不存在` | 没实拍就勾原创 | 拍素材后重出包，别绕过 |
| `违反 72h 独家` | 同一条在 72h 内发了别的平台 | 立即停发并告知我，别再发 |
| `4-gram 重合 > 30%` | 改写不够 | 回炉重写，不要放宽阈值 |
| 找不到"首发"选项 | 视频类可能不适用 | 告诉我，我把 `policy.py` 的 `declare_first` 改成 False |
| `--whoami` 说没 profile，但你确实扫码登了 | Chrome 96+ 把 Cookie 库搬到了 `Default\Network\Cookies` | 已修，两处都会查 |
| `--whoami --deep` 解不出昵称 | Chrome 用 App-Bound Encryption 加密了 Cookie 值 | 正常，看浏览器右上角账号名 |
| 封面是别的视频的图 | 旧版复制共享 `out/cover.jpg`（已修，2026-12-16） | 现在每个包从自己的成片抽帧；重跑 `s6_publish.py --script <脚本>` 即重建 |
| 封面带字幕 | compose 会把字幕烧进成片，抽帧封面就带字（已修 2026-12-21） | 现在优先用**首场景分镜卡**（`out/archive/<id>.cover.jpg`），无字幕无 AI 标识 |
| 重建旧包时混进了最新视频 | 旧版取全局 `out/final.mp4`（已修） | 现在优先用 `out/archive/<job_id>.mp4` |

---

## 7. 当前状态（2026-12-14）

| 项 | 值 |
|---|---|
| 待发 ①（今天） | `publish_pkg\金鱼粑粑的杂七杂八_20261214_019a\final.mp4`　30.70s / 5.03MB<br>反诈：免费领鸡蛋的讲座，为什么总挑早上八点 |
| 待发 ② | `publish_pkg\金鱼粑粑的杂七杂八_20261214_1e66\final.mp4`　26.83s / 4.17MB<br>养老：养老金资格认证，手机上就能办完 |
| 待发 ③ | `publish_pkg\金鱼粑粑的杂七杂八_20261215_senior02\final.mp4`　44.47s / 7.41MB<br>生活实用：手机字调到最大还是看不清？三步调回来 |
| 轨道策略 | 只发头条 / 勾首发 / 不勾原创 |
| 横版 | `out\final_landscape.mp4` 77.9s，**待实拍后重渲染** |
| 登录态 | `.chrome-profile` 已有 28 条头条 Cookie（`--whoami` 可查） |
| 闸门自测 | 10 项全过（换皮搬运 52% 被拦） |
| 未完成 | 实拍素材、接 LLM 做长期选题、三条横版冲分成 |

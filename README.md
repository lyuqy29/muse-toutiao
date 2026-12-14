# muse-toutiao · 头条热点二创流水线（骨架 + 可运行成片引擎）

配套方案：[`outputs/MUSE_头条全托管方案_20261214.html`](../outputs/MUSE_头条全托管方案_20261214.html)

这条流水线只做一件事：**把一条热点，稳定变成一条能发的竖版视频 + 一个发布包**。
"稳定"比"聪明"重要——所以每个环节都有确定性闸门，过不了就停，而不是硬发。

```
S0 hotlist → S1 pick → S2 rewrite → [闸门] → S4 compose → S6 package
  热榜        选题打分      二创脚本      规则校验     本地渲染      发布包
```

## 快速开始

本机 `python` 是 Store 假别名，用真实解释器（下称 `$py`）：

```powershell
$py = 'C:\Users\qyliu\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe'
cd D:\deepseek_harness\muse-toutiao\scripts

& $py selftest.py              # 先验证闸门真的会拦人
& $py s0_hotlist.py --mock     # 热榜（本机出网受限，走内置数据）
& $py s1_pick.py --top 3       # 选题打分
& $py s2_rewrite.py            # 二创脚本 + 过闸门
& $py run_pipeline.py --mock --senior   # 一条龙（老年模式：语速 +0%、字号 ×1.12）
```

> 当前配置：老年向号（反诈 / 养老 / 民生 / 健康生活），账号名 `金鱼粑粑的杂七杂八`。
> 换垂类只需改 `scripts/s0_hotlist.py` 的 `VERTICAL_MAP`、`scripts/s1_pick.py` 的 `ACCOUNT_VERTICALS`/`BLACKLIST_WORDS`、`scripts/s2_rewrite.py` 的 `BANK`。

产物：

| 路径 | 内容 |
|---|---|
| `data/hot_items.json` | S0 热榜原始条目（真实接口或 mock） |
| `data/picks.json` | S1 打分后的选题（含打分理由，便于复盘） |
| `data/script.json` | S2 **唯一契约**，直接喂给引擎 |
| `out/final.mp4` / `out/cover.jpg` | 成片与封面 |
| `out/contact_sheet.jpg` | 关键帧联系表（4 帧拼图，人工目检用） |
| `publish_pkg/<账号>_<job>/` | 标题、简介、话题、`checklist.md`、`meta.json` |
| `data/jobs.db` | 状态机（jobs / stats 两张表），可重入重跑 |

## 实测状态（2026-12-14 本机）

| 项 | 结果 |
|---|---|
| 端到端跑通 | `run_pipeline.py --mock --senior` exit 0，产出 `out/final.mp4` 30.70s（老年向：反诈选题） |
| 规格 | 1080×1920 / 30fps / h264 yuv420p / aac 48kHz stereo 152kb/s |
| 音频 | mean −28.0 dB / max −6.4 dB（非静音） |
| 字幕 | 真汉字（连通域宽度 4~61px、填充率 0.16~1.00；豆腐块会等宽等高） |
| 横版 | `compose.py --ratio 16:9` 同样跑通（1920×1080） |
| 真实热榜 | 头条接口可用（50 条 JSON）；微博 403；20 条热榜仅 1 条命中垂类 |
| 闸门自测 | `selftest.py` 10 项全过：换皮搬运 52% 被拦、改写稿 0% 放行 |

## 目录

```
engine/         成片引擎：分镜 JSON → 1080×1920 MP4（信息卡 + TTS + ASS 字幕 + AI 标识）
scripts/        S0/S1/S2/S6 + 规则闸门 + 状态机
  common.py       路径、日志、ffmpeg 定位、SQLite 台账
  checks.py       4-gram 重合、新增占比、dHash、标题规则、总闸门
  s0_hotlist.py   热榜采集（在线失败自动回落 mock）
  s1_pick.py      选题打分 + 垂类/黑名单过滤
  s2_rewrite.py   二创改写（llm / template 双后端）+ 重写重试
  s6_publish.py   发布包 + 给 MUSE 的 10 步清单
  run_pipeline.py 一条龙
  selftest.py     闸门自测（证明规则会拦人）
data/ out/ publish_pkg/   运行产物
```

## 成片引擎怎么调

```powershell
& $py engine\compose.py --script data\script.json --out out\final.mp4
& $py engine\compose.py --script engine\script.sample.json --ratio 16:9 --out out\demo_16x9.mp4
& $py engine\compose.py --script data\script.json --verify --dump-frames out\scenes
```

- `--ratio 9:16|16:9`：竖版 1080×1920 / 横版 1920×1080（**分成轨必须横版 ≥1 分钟**）
- `--dump-frames <dir>`：每个场景导出一张合成整帧 PNG，便于排版审查
- `--verify`：渲染后自检并打印验收指标
- `--voice` / `--rate`：换音色与语速（同一条号内不要频繁换，音色也是账号识别特征）
- 说话人声压 −16 LUFS 附近，BGM 若加要压到 −24dB 作背景

**已知 8 条限制见 [`engine/NOTES.md`](engine/NOTES.md)**，其中两条最容易踩：libass 把 ASS `Fontsize` 当 pt 渲染（实测 ×0.75，写字号要 ×4/3）；推镜 1.00→1.05 会裁掉最外 ~2.5%，贴边元素会被吃掉。

## 分发策略（已写进代码，不靠记）

| 轨道 | 平台 | 首发激励 | 原创声明 |
|---|---|---|---|
| `vertical` 竖版流量 | 只发今日头条 | **勾选**（72h 独家） | 不勾（AI 改编不满足自有版权） |
| `landscape` 横版分成 | 头条 + 西瓜 + 抖音 | **不勾**（勾了自相矛盾） | **勾选**（须含自有实拍） |

理由：首发要 72 小时独家，中视频伙伴计划要三端播放合计——两者互斥，所以按轨道固定。
`scripts/policy.py` 里是策略本体，`distributions` 表是台账，`s6_publish.py` 每次出包前都会校验。

```powershell
& $py s6_publish.py                                  # 竖版：1 个平台清单
& $py s6_publish.py --script ..\data\script_landscape.json   # 横版：3 个平台清单 + PUBLISH_ORDER.md
& $py s6_publish.py --mark toutiao                   # 发完登记，触发冲突复查
```

冲突会让它 `exit 3` 并停止，例如把竖版那条登记到抖音：
`违反 72h 独家：抖音 已在 0 小时前发布`。

## 三个设计决定（都是有代价的选择）

**1. 只用一份契约 `script.json`。**
换模型、换剪辑器、换发布方式都不影响上下游。这是让"流水线"能和"方案"分开演进的前提。

**2. 闸门不接模型，全是硬规则。**
4-gram 重合 >30%、新增内容 <30%、标题超 30 字符、缺 AI 标识——这些必须确定性判断。
`selftest.py` 里 `换皮搬运 实测 52%` 被拦、`改写稿 0%` 放行，就是这套规则在工作。

**3. 默认不自动发布。**
头条个人号没有发布 API（个人主体无法申请抖音开放平台的头条发布能力），只能浏览器自动化；
而登录态、IP、发布频率是封号主因。所以 `s6_publish.py` 默认只产出发布包 + 一份
10 步 checklist，`--live` 需要 `TOUTIAO_PUBLISH=1` + playwright，且刻意停在"人工确认页"。

> 尤其是：**不要用 MUSE 的境外云 VM 登录头条后台**。IP 跳变 + 异地登录是社区实测里最常见的封号诱因。
> MUSE 用在"只读取数"和"生成素材"上，登录态的事留在本机固定 IP 的浏览器里。

## 已知限制

- MUSE 相关环节（热榜解析的真实 DOM 选择器、生图/生视频调用）留的是适配位：`s0_hotlist.py` 的解析、
  `s2_rewrite.py` 的 `visual.prompt` 字段。接 MUSE 时不用改契约，只填实现。
- `s2_rewrite.py` 默认走 `template` 后端（离线可跑、产出稳定但套路化）。生产请配
  `DSH_LLM_ENDPOINT` / `DSH_LLM_KEY` / `DSH_LLM_MODEL` 走真模型，改写质量差距很大。
- 引擎当前主输出 9:16；横版 16:9 走 `--ratio`（中视频分成只认横屏 ≥1 分钟，见方案事实④）。
- **响度归一化未做**：实测 mean −28.0 dB / max −6.4 dB，偏小。上线前在成片阶段补 `-af loudnorm=I=-16:TP=-1.5:LRA=11`，并复测。
- 单条素材配比里 `visual.source = muse_clip` 目前由引擎降级为"信息卡 + 推镜"，接上 MUSE 片段后自动替换。

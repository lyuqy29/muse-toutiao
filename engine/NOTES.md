# compose.py — 分镜 JSON → 竖版/横版成片

## 怎么跑

本机 `python` 是 Microsoft Store 假别名（直接调用报 "Python was not found"），必须用真实解释器：

```powershell
$PY = "C:\Users\qyliu\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
cd D:\deepseek_harness\muse-toutiao
& $PY engine\compose.py --script engine\script.sample.json --out out\demo.mp4 `
    --work .tmp --keep --verify --cover out\demo_cover.jpg --shots 0,12,24 `
    --shots-dir out --dump-frames out\scenes
```

产物：`out/demo.mp4` 1080x1920 / 30fps / h264 yuv420p crf23 / AAC 实测 ≈152kbps 48kHz stereo（不是 192k）。
横版加 `--ratio 16:9`（1920x1080，字号与 MarginV 按 4/3 比例另配一组，同一套代码）。

## 参数

| 参数 | 说明 |
|---|---|
| `--script` | 分镜 JSON（必填），契约见 `script.sample.json` |
| `--out` | 成片 mp4，默认 `out/demo.mp4` |
| `--work` | 中间产物目录，默认 `.tmp`（实际落在 `<work>/<脚本id>/`） |
| `--keep` | 保留中间产物；不加则渲染完删除，配音缓存也一并清掉 |
| `--ratio` | `9:16`（默认，1080x1920）/ `16:9`（1920x1080） |
| `--voice` / `--rate` | edge-tts 音色 / 语速，默认 `zh-CN-YunxiNeural` / `+6%` |
| `--force` | 忽略配音缓存重新合成 |
| `--verify` | 渲染后自检（分辨率/帧率/时长/音轨/字幕位置/字形宽度/中段非死区），不通过非零退出 |
| `--cover` `--shots` `--shots-dir` | 额外导出封面与关键帧 jpg |
| `--dump-frames` | 每个场景导出一张合成整帧 PNG（`s1.png … s4.png`） |

## 结构

`信息卡 PNG(2x) → edge-tts 配音+词级时间戳 → 每场景 mp4(zoompan 1.00→1.05) → concat demuxer → 烧 ASS 字幕+AI 标识 → 成品`。
字幕：按词级时间戳切句，单屏 ≤2 行、每行 ≤15 汉字（契约上限 18），标点从原文还原（edge-tts 的 WordBoundary 不含标点）。
版式：内容块（kicker+标题+短线+正文）在画面 12%~76% 区间垂直居中，底部 300px（横版 160px）留字幕安全区，背景竖向微渐变 + ±3 灰阶噪点。

## 已修（2026-12-15）

- **响度归一化**：`burn()` 阶段加 `loudnorm=I=-16:TP=-1.5:LRA=11`（可用 `COMPOSE_LUFS` 覆盖）。
  实测 TTS 原样输出 mean −27.5dB / −5.2dB peak → 归一化后 mean −21.4dB / −1.5dB peak / **整体 −16.8 LUFS**。
  `--verify` 新增响度检查（目标 ±3 LUFS）。
- **静默截断**：`fit_text(strict=True)` 在字号降到下限仍放不下时抛 `ComposeError`，
  不再偷偷 `[:maxlines]` 切掉。实测 80 字正文原本丢 20 字，现在直接报错。
- **时长校验随画幅**：竖版 25~90s、横版 60~300s（原来写死 25~60，横版分成轨必挂）。

## 已修（2026-12-21）

- **封面带字幕**：以前封面从成片抽帧，而字幕是烧进画面的——封面底部带着口播文字，右下角还有 AI 标识。
  现在 compose 直接用**首场景的分镜卡**（2 倍超采样下采样到 1080×1920）生成 `out/final.cover.jpg`，
  并随成片归档为 `out/archive/<id>.cover.jpg`；`s6_publish` 优先用它，抽帧只作兜底。
  实测：字幕带边缘密度 **10.16 → 1.98**，右下角（AI 标识区）**0.21**，体积 123KB → 345KB（quality 92 无子采样，字更锐）。

## 已修（2026-12-16）

- **封面错配**（严重，静默）：`s6_publish` 以前无条件复制共享的 `out/cover.jpg`，
  于是"烧炭取暖""防跌倒"两个包拿到了快递那条的封面。现在 `make_cover()` 从**本条成片**
  抽 1.0s 帧（太暗自动换 1.6/2.2/0.4s），并校验亮度 >18。实测 5 个包封面指纹互不相同。
- **成片错配**：`s6_publish` 以前取全局 `out/final.mp4`，重建旧包会抓到最新那条视频。
  现在 compose 渲染完自动归档到 `out/archive/<job_id>.mp4`，发布包优先用归档。
- **工作区临时目录**：`make_cover` 原来用 `tempfile.mkdtemp()`（系统 temp 在受限环境不可写），
  已改为 `out/.cover_tmp/`。

## 已知限制
1. 本机**没有 ffprobe**（imageio-ffmpeg 只带 ffmpeg），`probe()` 用 `ffmpeg -i` 的 stderr 解析时长/流信息，等价但非 ffprobe。
2. `python` 是 Store 假别名，必须按上面的解释器路径运行；脚本内已把 `D:\deepseek_harness\.pylibs` 加进 `sys.path` 取 edge_tts。
3. edge-tts 是联网服务，实测偶发 `NoAudioReceived`（同样参数时好时坏），已做 5 次退避重试 + `<work>/<id>/tts/*.mp3` 缓存。
4. libass 把 ASS 的 `Fontsize` 当 pt 渲染（实测 ×0.75，与画布/PlayRes 无关），所以写 ASS 的字号 = 目标 px × 4/3（`ASS_FS_RATIO`）；换别的 ffmpeg 构建要先重测这个系数，否则字会小一圈。
5. 推镜 1.00→1.05 会裁掉最外 ~2.5%，所以贴边元素（底部进度条、左侧边条）已移除，内容区固定留 12% 上下余量。
6. 竖版 `MarginV=190` 与"字幕安全区 300px"在双行字幕时天然冲突（双行块高约 145px）：字幕顶端会高出安全带约 40px，但不与卡片内容重叠（内容区底 1460，字幕顶 1578）。
7. 标题按 `\n` 分段、其余自动折行；>3 行或正文超长会降字号，仍放不下才截断并打 WARN。
8. 换 MUSE 生成的视频素材替换静帧推镜：把 `build_segment()` 里的 `-loop 1 -framerate 30 -i <card.png>` 换成 `-i <clip.mp4>`，并去掉 `zoompan` 滤镜（保留 `scale/crop` 到目标画幅即可），其余流水线不动。
   **已完成**：新增 `resolve_clip()` + `build_segment_clip()`，读 `scene.visual.source/path`。
   `self_shot` 声明了路径但文件不存在 → 硬失败；`muse_clip` 缺失 → 回退信息卡并告警；只写 source 不写 path → 回退并提示。
   素材会等比放大后居中裁切到画幅，短于配音自动循环、长于配音自动裁切，原声丢弃。

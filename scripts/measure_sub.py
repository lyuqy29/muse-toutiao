"""测字幕实际字号，算出该用多大的 ASS_FS_RATIO。

背景：libass 把 ASS 的 Fontsize 当 pt 渲染，pt→px 的系数随 ffmpeg 构建而变
（本机 Windows 是 0.75，macOS 的 Homebrew ffmpeg 常见是 1.0）。
写死系数会让字幕在换机器后大一圈或小一圈，所以：渲染一条 → 量一下 → 设环境变量。

用法：
    python scripts\\measure_sub.py --video out\\final.mp4
    python scripts\\measure_sub.py --video out\\final.mp4 --fs-sub 62 --font-scale 1.12
"""
from __future__ import annotations

import argparse
import re
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from PIL import Image, ImageStat  # noqa: E402

from common import ffmpeg_exe  # noqa: E402


def probe_duration(video: Path) -> float:
    p = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(video)], capture_output=True)
    txt = (p.stdout or b"").decode("utf-8", "replace") + (p.stderr or b"").decode("utf-8", "replace")
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", txt)
    if not m:
        return 0.0
    h, mi, s = m.groups()
    return int(h) * 3600 + int(mi) * 60 + float(s)


def line_heights(img: Image.Image, y0: float = 0.70, y1: float = 0.97) -> list[int]:
    """在字幕带里找「有墨的行」，返回每一条连续文字行的高度（像素）。"""
    g = img.convert("L")
    w, h = g.size
    top, bottom = int(h * y0), int(h * y1)
    band = g.crop((0, top, w, bottom))
    px = band.load()
    bw, bh = band.size
    ink_rows = []
    for y in range(bh):
        cnt = 0
        for x in range(0, bw, 3):          # 隔点采样，够用且快
            if px[x, y] > 205:
                cnt += 1
        ink_rows.append(cnt > 2)

    runs, cur = [], 0
    for v in ink_rows:
        if v:
            cur += 1
        elif cur:
            runs.append(cur)
            cur = 0
    if cur:
        runs.append(cur)
    # 单行字高通常在 30~110px；两行会被行距切开，取最大的那条
    return [r for r in runs if 20 <= r <= 200]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", default=str(ROOT / "out" / "final.mp4"))
    ap.add_argument("--fs-sub", type=float, default=62, help="分镜设计里的 fs_sub（默认 62）")
    ap.add_argument("--font-scale", type=float, default=1.12, help="--font-scale 实际用的值")
    ap.add_argument("--used-ratio", type=float, default=4 / 3, help="当前生效的 ASS_FS_RATIO")
    args = ap.parse_args()

    video = Path(args.video)
    if not video.exists():
        print(f"找不到视频：{video}")
        return 2

    expect = args.fs_sub * args.font_scale
    dur = probe_duration(video)
    print(f"视频：{video.name}　时长 {dur:.1f}s")
    print(f"目标字幕字号：{expect:.1f}px　当前系数：{args.used_ratio:.3f}\n")

    tmp = ROOT / ".tmp" / "sub-measure"      # 不用系统 temp：受限环境里可能不可写
    tmp.mkdir(parents=True, exist_ok=True)
    heights: list[int] = []
    for t in [i for i in range(1, int(min(dur, 24)), 1)]:
        f = tmp / f"f{t}.jpg"
        subprocess.run([ffmpeg_exe(), "-y", "-ss", str(t), "-i", str(video),
                        "-frames:v", "1", "-q:v", "2", "-update", "1", str(f)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not f.exists():
            continue
        hs = line_heights(Image.open(f))
        if hs:
            heights.append(max(hs))

    if not heights:
        print("没量到字幕行。可能这一条没有字幕，或字幕带位置变了。")
        return 3

    measured = statistics.median(heights)
    m = measured / expect
    needed = args.used_ratio / m
    print(f"量到 {len(heights)} 帧有字幕行，字高中位数 {measured:.0f}px（范围 {min(heights)}~{max(heights)}）")
    print(f"实测/目标 = {m:.3f}")
    print()
    if abs(m - 1.0) <= 0.08:
        print(f"结论：当前系数合适，不用改。字幕 {measured:.0f}px ≈ 目标 {expect:.0f}px。")
    else:
        print(f"结论：偏了 {(m-1)*100:+.0f}%。请设环境变量后用同一条分镜重渲染：")
        print(f"  export COMPOSE_ASS_FS_RATIO={needed:.3f}      # macOS / Linux")
        print(f"  $env:COMPOSE_ASS_FS_RATIO=\"{needed:.3f}\"    # Windows PowerShell")
        print("\n（改完重跑 compose.py，再测一遍确认落在 ±8% 内）")

    for p in tmp.glob("*"):
        p.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

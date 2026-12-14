"""一条龙串起来：S0 → S1 → S2 → 闸门 → S4 成片 → S6 发布包。

用法：
    python run_pipeline.py                # 全跑（需要引擎已就位）
    python run_pipeline.py --no-render    # 只跑到 script.json + 发布包
    python run_pipeline.py --top 3        # 选题取前 3 条里分数最高的
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from common import DATA, OUT, ffmpeg_exe, log, read_json, upsert_job  # noqa: E402


def run(script: str, *args: str) -> int:
    cmd = [sys.executable, str(HERE / script), *args]
    log.info("▶ %s %s", script, " ".join(args))
    rc = subprocess.call(cmd)
    if rc != 0:
        log.error("✗ %s 失败（exit %d）—— 流程在此中断，不进下一步", script, rc)
    return rc


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-render", action="store_true")
    ap.add_argument("--mock", action="store_true", help="用内置演示选题池（离线可跑）")
    ap.add_argument("--senior", action="store_true",
                    help="老年受众模式：语速 0%%、字号 ×1.12（默认开，--senior 保留以便显式声明）")
    ap.add_argument("--top", type=int, default=3)
    ap.add_argument("--index", type=int, default=0,
                    help="用 picks.json 里第几条选题（0=分数最高）；每天换一个，避免重发同一条")
    ap.add_argument("--script", default=None,
                    help="直接指定分镜 JSON（跳过 S0~S2 的选题与改写；由外部/人工写好）")
    args = ap.parse_args()

    if args.script:
        src = Path(args.script)
        if not src.exists():
            log.error("找不到分镜：%s", src)
            return 1
        shutil.copy2(src, DATA / "script.json")
        log.info("跳过 S0~S2，直接使用外部脚本：%s", src.name)
    else:
        if run("s0_hotlist.py", *(["--mock"] if args.mock else [])) != 0:
            return 1
        if run("s1_pick.py", "--top", str(args.top)) != 0:
            return 2
        if run("s2_rewrite.py", "--index", str(args.index)) != 0:
            return 3

    script = read_json(DATA / "script.json")
    upsert_job(script["id"], script["account"], "s2", "pass",
               track=script.get("track", "vertical"),
               payload={"title": script["title"]})

    if args.no_render:
        log.info("--no-render：停在 script.json（未渲染，不出发布包）")
        return 0

    engine = Path(__file__).resolve().parent.parent / "engine" / "compose.py"
    if not engine.exists():
        log.error("引擎缺失：%s", engine)
        return 4
    # 老年受众默认值：语速降到 +0%（默认 +6% 对 60+ 太快；edge-tts 要求带符号）、字号放大 12%
    senior = ["--rate", "+0%", "--font-scale", "1.12"] if args.senior else []
    rc = subprocess.call([sys.executable, str(engine),
                          "--script", str(DATA / "script.json"),
                          "--out", str(OUT / "final.mp4"), *senior])
    if rc != 0:
        log.error("成片失败，停在上一步（不发布半成品）")
        return 4
    subprocess.call([ffmpeg_exe(), "-y", "-i", str(OUT / "final.mp4"),
                     "-frames:v", "1", "-update", "1", "-q:v", "3", str(OUT / "cover.jpg")])

    if run("s6_publish.py") != 0:
        return 5

    log.info("✓ 一条龙完成：成片 + 发布包就绪，等人工按 checklist 确认")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""打一个可搬运的 zip（换电脑用）。

默认排除：
  .chrome-profile   登录态（换机后失效，且属于敏感数据）
  .tmp / __pycache__ 中间产物
  out/*.mp4         成品视频（体积大，新机器会重新渲染）
  data/jobs.db      分发台账（用 --with-ledger 才带）

用法：
  python scripts\\pack.py                 # → dist\\muse-toutiao-portable-YYYYMMDD.zip
  python scripts\\pack.py --with-ledger   # 连台账一起带走（保持"哪条发过"的记录）
"""
from __future__ import annotations

import argparse
import sys
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

EXCLUDE_DIRS = {".chrome-profile", ".tmp", "__pycache__", "dist", ".git", "publish_pkg", "out"}
EXCLUDE_SUFFIX = {".mp4", ".mp3", ".wav", ".pyc"}
KEEP_JSON = {"script.json", "script_tomorrow.json", "script_landscape.json"}
DROP_FILES = {"jobs.db"}


def keep(path: Path, with_ledger: bool) -> bool:
    rel = path.relative_to(ROOT)
    if any(part in EXCLUDE_DIRS for part in rel.parts):
        return False
    if path.suffix.lower() in EXCLUDE_SUFFIX:
        # publish_pkg 里的成片也不带；data 里的分镜 json 保留
        return False
    if path.name in DROP_FILES and not with_ledger:
        return False
    if rel.parts and rel.parts[0] == "out":
        return False
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--with-ledger", action="store_true", help="带上 data/jobs.db 分发台账")
    args = ap.parse_args()

    DIST.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d")
    out = DIST / f"muse-toutiao-portable-{stamp}.zip"

    files = [p for p in ROOT.rglob("*") if p.is_file() and keep(p, args.with_ledger)]
    total = sum(p.stat().st_size for p in files)

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in files:
            z.write(p, Path("muse-toutiao") / p.relative_to(ROOT))

    print(f"打包完成：{out}")
    print(f"  文件 {len(files)} 个，原始 {total/1024/1024:.1f} MB，压缩后 {out.stat().st_size/1024/1024:.1f} MB")
    print("\n包含：")
    groups: dict[str, int] = {}
    for p in files:
        top = p.relative_to(ROOT).parts[0]
        groups[top] = groups.get(top, 0) + 1
    for k, v in sorted(groups.items(), key=lambda x: -x[1]):
        print(f"  {k:20} {v} 个")
    print("\n排除：.chrome-profile（登录态）/ .tmp / __pycache__ / out 下成品 / *.mp4/mp3")
    if not args.with_ledger:
        print("      data/jobs.db（要带加 --with-ledger）")

    print("\n" + "=" * 66)
    print("把这句发给 Mac 上的 DSH（文件先传过去并解压）：")
    print("=" * 66)
    print(
        f"我把 {out.name} 解压到了 ~/Documents/muse-toutiao。"
        "请按目录里的 SETUP_MAC.md 把我装好并跑通一条成片，"
        "然后告诉我：成片路径、时长、分辨率、字幕实测字号 vs 目标字号。"
        "遇到报错先诊断再修，改代码前先说明改哪里。"
    )
    print("=" * 66)
    return 0


if __name__ == "__main__":
    sys.exit(main())

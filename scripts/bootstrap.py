"""换电脑自检：确认这台机器能不能跑出片流程。

用法：
    python scripts\\bootstrap.py            # 只检查，不动系统
    python scripts\\bootstrap.py --install  # 缺依赖就 pip install -r requirements.txt

检查项：Python 版本 / Pillow / edge-tts / imageio-ffmpeg 或系统 ffmpeg / 中文字体 / 目录结构
"""
from __future__ import annotations

import argparse
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

# 这台机器的依赖装在 workspace 的 .pylibs 里；换机器时它们会在 site-packages。
# 两条路径都看一眼，才不会误报"缺依赖"。
for _cand in (ROOT.parent / ".pylibs",):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

OK, BAD, WARN = "✓", "✗", "!"


def has(mod: str) -> bool:
    return importlib.util.find_spec(mod) is not None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--install", action="store_true", help="缺依赖时自动 pip install")
    args = ap.parse_args()

    problems: list[str] = []
    print(f"Python {sys.version.split()[0]}  ({sys.executable})")
    if sys.version_info < (3, 10):
        print(f"{BAD} 需要 Python 3.10+（edge-tts 的依赖要求）")
        problems.append("python版本")
    else:
        print(f"{OK} 版本够用")

    missing = [m for m in ("PIL", "edge_tts", "imageio_ffmpeg") if not has(m)]
    for m in ("PIL", "edge_tts", "imageio_ffmpeg"):
        print(f"{OK if m not in missing else BAD} {m}")
    if missing:
        problems.append("缺依赖: " + ", ".join(missing))
        if args.install:
            req = ROOT / "requirements.txt"
            print(f"\n尝试安装：{req}")
            rc = subprocess.call([sys.executable, "-m", "pip", "install", "-r", str(req)])
            print("安装返回码:", rc, "" if rc == 0 else "（失败请手动 pip install）")

    # ffmpeg：环境变量 > PATH > imageio 自带
    try:
        from common import ffmpeg_exe  # noqa: E402

        exe = ffmpeg_exe()
        exists = Path(exe).exists() or shutil.which(exe)
        print(f"{OK if exists else BAD} ffmpeg: {exe}")
        if not exists:
            problems.append("ffmpeg")
    except Exception as e:
        print(f"{BAD} ffmpeg 定位失败：{e}")
        problems.append("ffmpeg")

    # 中文字体：按平台挑，和 compose.py 的候选保持一致
    if sys.platform.startswith("win"):
        font_cands = [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf"]
        hint = "Windows 一般自带微软雅黑"
    elif sys.platform == "darwin":
        font_cands = ["/System/Library/Fonts/PingFang.ttc",
                      "/System/Library/Fonts/Hiragino Sans GB.ttc",
                      "/Library/Fonts/Arial Unicode.ttf"]
        hint = "macOS 一般自带苹方；找不到就 brew install --cask font-noto-sans-sc"
    else:
        font_cands = ["/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                      "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf"]
        hint = "Linux: sudo apt install fonts-noto-cjk"

    font = next((Path(p) for p in font_cands if Path(p).exists()), None)
    local_dir = ROOT / "assets" / "fonts"
    local_font = next(iter(sorted(local_dir.glob("*.tt*"))), None) if local_dir.is_dir() else None
    if font or local_font:
        print(f"{OK} 中文字体 {font or local_font}")
    else:
        print(f"{BAD} 找不到中文字体（{hint}）")
        problems.append("中文字体")

    # 目录结构
    need = ["engine/compose.py", "scripts/run_pipeline.py", "data/script_tomorrow.json"]
    for rel in need:
        p = ROOT / rel
        print(f"{OK if p.exists() else BAD} {rel}")
        if not p.exists():
            problems.append(rel)

    profile = ROOT / ".chrome-profile"
    if profile.exists():
        print(f"{WARN} .chrome-profile 存在——换机器后登录态通常失效，需要重新 --login")
    else:
        print(f"{WARN} 无登录态（发布前需在浏览器里登录一次，扫码）")

    print()
    if problems:
        print("结论：还不能跑。待解决：" + "；".join(problems))
        if any("依赖" in p for p in problems) and not args.install:
            print("提示：加 --install 自动装。")
        return 2
    print("结论：这台机器可以直接出片。下一步跑：")
    print(f"  {sys.executable} scripts\\run_pipeline.py --senior --script data\\script_tomorrow.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())

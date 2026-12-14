"""零依赖发布助手：开页面 + 逐项复制到剪贴板。

不需要 playwright、不需要命名管道、不需要任何驱动——在受限终端里也能用。
适用场景：浏览器自动化被沙箱拦住，但你想少抄几遍字。

用法：
  python publish_helper.py --pkg publish_pkg\\金鱼粑粑的杂七杂八_20261214_019a
  python publish_helper.py --pkg <目录> --no-open     # 不自动开浏览器
"""
from __future__ import annotations

import argparse
import base64
import platform
import subprocess
import sys
import webbrowser
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")


def copy_to_clipboard(text: str) -> bool:
    """跨平台写剪贴板：macOS pbcopy / Windows Set-Clipboard / Linux wl-copy|xclip。"""
    sysname = platform.system()
    try:
        if sysname == "Darwin":
            p = subprocess.run(["pbcopy"], input=text.encode("utf-8"), timeout=15)
            return p.returncode == 0

        if sysname == "Windows":
            b64 = base64.b64encode(text.encode("utf-8")).decode()
            cmd = (f"$t=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{b64}'));"
                   "Set-Clipboard -Value $t")
            p = subprocess.run(["powershell", "-NoProfile", "-Command", cmd],
                               capture_output=True, timeout=20)
            return p.returncode == 0

        for cmd in (["wl-copy"], ["xclip", "-selection", "clipboard"],
                    ["xsel", "--clipboard", "--input"]):
            p = subprocess.run(cmd, input=text.encode("utf-8"), timeout=15)
            if p.returncode == 0:
                return True
        return False
    except Exception:
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pkg", required=True, help="发布包目录")
    ap.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    args = ap.parse_args()

    pkg = Path(args.pkg)
    if not pkg.is_absolute():
        pkg = (Path(__file__).resolve().parent.parent / pkg).resolve()
    if not pkg.exists():
        print(f"发布包不存在：{pkg}")
        return 2

    title = (pkg / "title.txt").read_text(encoding="utf-8").strip()
    desc = (pkg / "desc.txt").read_text(encoding="utf-8").strip()
    tags = (pkg / "tags.txt").read_text(encoding="utf-8").strip() if (pkg / "tags.txt").exists() else ""
    video = pkg / "final.mp4"
    cover = pkg / "cover.jpg"

    print("=" * 68)
    print(f"发布包：{pkg.name}")
    print(f"视频　：{video}")
    print(f"封面　：{cover}  {'（存在）' if cover.exists() else '（缺失）'}")
    print(f"标题　：{title}  （{len(title)} 字符）")
    print("=" * 68)

    if not args.no_open:
        webbrowser.open("https://mp.toutiao.com/")
        print("已在默认浏览器打开头条号后台。\n")

    steps = [
        ("① 标题", title),
        ("② 简介", desc),
        ("③ 话题", tags),
    ]
    for label, text in steps:
        print(f"\n{label} 内容：")
        print("-" * 68)
        print(text)
        print("-" * 68)
        if not sys.stdin.isatty():
            print("（非交互式环境，跳过剪贴板）")
            continue
        try:
            input(f"按回车把「{label[2:]}」复制到剪贴板 > ")
        except EOFError:
            print("（没有交互输入，跳过剪贴板）")
            continue
        print("已复制。" if copy_to_clipboard(text) else "复制失败，请手动选中上面的文字复制。")

    print("\n" + "=" * 68)
    print("接下来你做四件事（脚本不能代替）：")
    print("  1. 上传视频：" + video.name)
    print("  2. 原创声明：**不勾**（AI 改编不满足自有版权）")
    print("  3. AI 内容声明：**勾选**「内容由 AI 生成」")
    print("  4. 封面上传 " + cover.name + "，首发勾选（若有），核对后点发布")
    print("=" * 68)
    print("发完登记：")
    print(f"  & $py scripts\\s6_publish.py --mark toutiao")
    return 0


if __name__ == "__main__":
    sys.exit(main())

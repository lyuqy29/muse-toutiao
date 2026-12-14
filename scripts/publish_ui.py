"""半自动发布器：人工导航 + 脚本填表，最后一步永远留给人。

设计前提（重要）：
  · 头条后台 DOM 会变，所以所有定位都走「配置 + 启发式」，找不到就报告，不瞎点。
  · **绝不点击任何含"发布/提交/下一步"的按钮**——这是硬编码的保护，不是疏忽。
  · 需要你在自己的终端里跑（沙箱环境禁止浏览器管道通信），并且先在浏览器里扫码登录。

用法：
  python publish_ui.py --selftest                      # 检查环境与文件
  python publish_ui.py --login                         # 打开后台，扫码登录一次（会话存到 .chrome-profile）
  python publish_ui.py --inspect                       # 打开后台，导出可交互元素 → dom_dump.json（发给我迭代选择器）
  python publish_ui.py --fill --pkg <发布包目录> [--track vertical|landscape]

  --fill 的流程：
    1) 打开创作后台，等你手动进入"视频/小视频发布页"并按回车；
    2) 自动选文件上传 → 等转码；
    3) 自动填标题、简介、话题；
    4) 打印每个字段的处理结果 + 截图；
    5) **停下**，由你自己检查并点发布。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYLIBS = ROOT.parent / ".pylibs"
if str(PYLIBS) not in sys.path:
    sys.path.insert(0, str(PYLIBS))

# Playwright 启动时会在 TEMP 下 mkdtemp；很多沙箱/受限账户对这个目录没有写权限
# （典型报错 EPERM: operation not permitted, mkdtemp ...playwright-artifacts-XXXX）。
# 于是在导入 playwright 之前，先把临时目录改到工作区内。
TMP = ROOT / ".tmp" / "pw-temp"
TMP.mkdir(parents=True, exist_ok=True)
for _k in ("TMPDIR", "TEMP", "TMP"):
    os.environ[_k] = str(TMP)
tempfile.tempdir = str(TMP)

for _s in (sys.stdout, sys.stderr):          # Windows 控制台默认 cp1252，中文会直接抛错
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

PROFILE = ROOT / ".chrome-profile"
OUTDIR = ROOT / "out"
SELECTORS = ROOT / "config" / "selectors.json"

# Chrome 从 96 起把 Cookie 库搬到了 Default\Network\Cookies；
# 老路径 Default\Cookies 只剩空壳甚至不存在。两个都要看。
COOKIE_PATHS = (
    PROFILE / "Default" / "Network" / "Cookies",
    PROFILE / "Default" / "Cookies",
)


def cookie_db() -> Path | None:
    for p in COOKIE_PATHS:
        if p.exists() and p.stat().st_size > 0:
            return p
    return None

URLS = {
    "home": "https://mp.toutiao.com/",
    "xigua": "https://studio.ixigua.com/",
}

# 出现这些词就认为还在处理，不能往下填
BUSY_WORDS = ("上传中", "转码中", "处理中", "正在上传", "视频处理", "上传失败")
# 绝对不点的按钮
FORBIDDEN = ("发布", "提交", "下一步", "完成发布", "确认发布")


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


# ---------------------------------------------------------------- 环境
def whoami(deep: bool = False) -> int:
    """检查 .chrome-profile 里有没有头条系的登录 Cookie。

    不需要启动浏览器，也不打印 Cookie 值（只列名字），可安全在任何终端跑。
    """
    cookie = cookie_db()
    if not cookie:
        log(f"没找到 Cookie 库（已查：{'、'.join(str(p) for p in COOKIE_PATHS)}）")
        log("→ 你还没用脚本登录过，或上次启动失败没留下数据。若只在日常 Chrome 里发，不需要这一步。")
        return 2

    import shutil
    import sqlite3

    snap = TMP / "cookies_snapshot.db"
    try:
        shutil.copy2(cookie, snap)          # 浏览器可能锁着库，先拷一份
    except Exception as e:
        log(f"复制 Cookie 库失败（Chrome 可能正开着这个 profile）：{e}")
        return 3

    try:
        conn = sqlite3.connect(snap)
        rows = conn.execute(
            "SELECT host_key, name FROM cookies WHERE host_key LIKE '%toutiao%' "
            "OR host_key LIKE '%douyin%' ORDER BY host_key"
        ).fetchall()
        conn.close()
    except Exception as e:
        log(f"读取 Cookie 库失败：{e}")
        return 3
    finally:
        snap.unlink(missing_ok=True)

    if not rows:
        log("profile 里没有头条系 Cookie → 没登录（或在登录页就退出了）")
        log("→ 重跑 --login，扫码后等后台首页真正加载出来再按回车。")
        return 1

    hosts = sorted({r[0] for r in rows})
    names = sorted({r[1] for r in rows})
    log(f"发现 {len(rows)} 条头条/抖音相关 Cookie，涉及域名：")
    for h in hosts:
        log(f"  - {h}")
    log(f"Cookie 名称：{'、'.join(names[:12])}{' …' if len(names) > 12 else ''}")

    if deep:
        from urllib.parse import unquote

        try:
            conn = sqlite3.connect(str(cookie))
            pairs = conn.execute(
                "SELECT name, value, length(encrypted_value) FROM cookies "
                "WHERE host_key LIKE '%toutiao%'").fetchall()
            conn.close()
        except Exception:
            pairs = []
        plain = {n: v for n, v, _ in pairs if v}
        encrypted_only = all(not v and enc for _, v, enc in pairs) if pairs else False

        nick = plain.get("n_mh") or ""
        if nick:
            try:
                nick = unquote(nick)
            except Exception:
                pass
            log(f"登录昵称（来自 n_mh）：{nick}")
        elif encrypted_only:
            log("Cookie 值被 Chrome 加密（App-Bound Encryption），脚本解不出昵称。")
            log("→ 请直接看那个浏览器窗口右上角的账号名，确认是「金鱼粑粑的杂七杂八」。")
        else:
            log("Cookie 里没有 n_mh，昵称以后台页面右上角为准。")

    log("→ 大概率已登录。以实际打开后台右上角昵称为准（脚本不读取账号身份）。")
    return 0


def selftest() -> int:
    ok = True
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
        log("playwright: 已装")
    except Exception as e:
        log(f"playwright: 未装或不可用 → {e}")
        ok = False

    for name, path in (("Chrome", r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
                       ("Edge", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")):
        log(f"{name}: {'有' if Path(path).exists() else '没有'}  {path}")

    cookie = cookie_db()
    if not PROFILE.exists():
        state = "不存在（首次需要 --login）"
    elif cookie:
        state = f"已存在，Cookie 库 {cookie.relative_to(PROFILE)} {cookie.stat().st_size // 1024} KB"
    else:
        state = "已存在但没有 Cookie 库（上次启动失败留下的空目录，仍需 --login）"
    log(f"profile 目录: {PROFILE}  {state}")
    log(f"临时目录: {TMP}  {'可写' if os.access(TMP, os.W_OK) else '不可写！'}")
    if SELECTORS.exists():
        log(f"选择器配置: {SELECTORS}")
    else:
        log("选择器配置: 未找到，将用内置默认值")
    return 0 if ok else 2


def diagnose() -> int:
    """逐步定位：临时目录 → 启动浏览器 → 打开空白页。哪步挂了一眼能看出来。"""
    log("=== 1/3 临时目录 ===")
    log(f"TEMP 指向 {os.environ.get('TEMP')}")
    try:
        d = tempfile.mkdtemp(prefix="mkdtemp-probe-")
        log(f"mkdtemp 成功 → {d}")
    except Exception as e:
        log(f"mkdtemp 失败：{e}")
        log("→ 临时目录不可写，脚本已尝试重定向到工作区；仍失败说明工作区也被限制")
        return 2

    log("=== 2/3 启动 Chrome（headless）===")
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            b = p.chromium.launch(channel="chrome", headless=True)
            log("Chrome 启动成功")
            log("=== 3/3 打开页面 ===")
            pg = b.new_page()
            pg.goto("https://mp.toutiao.com/", timeout=30000, wait_until="domcontentloaded")
            log(f"打开成功：{pg.title()[:40]!r}")
            b.close()
    except Exception as e:
        msg = str(e)
        log(f"失败：{msg[:300]}")
        low = msg.lower()
        if "node.js executable" in low or ("access is denied" in low and "node.exe" in low):
            log("→ 当前终端禁止执行 .pylibs 里的 node.exe（Playwright 的驱动）。")
            log("  这说明你在沙箱终端里。请换普通 Windows PowerShell 再跑：")
            log("  开始菜单 → 输入 PowerShell → 打开（不要用 DSH / IDE 里的终端）。")
        elif "pipe" in low or "createprocess" in low or "winerror 5" in low:
            log("→ 当前终端禁止子进程命名管道，浏览器自动化跑不起来。")
            log("  请换普通 Windows PowerShell 再跑。")
        elif "mkdtemp" in low or "eperm" in low:
            log("→ 仍是临时目录问题，把上面完整报错发我。")
        log("\n如果换不到干净终端：用零依赖的 scripts\\publish_helper.py，不需要这些权限。")
        return 3

    log("\n全部通过。可以跑 --login 了。")
    return 0


# ---------------------------------------------------------------- 定位器
DEFAULT_FIELDS = {
    "title": [r"placeholder.*标题", r"aria-label.*标题", r"标题"],
    "desc": [r"placeholder.*(简介|描述|正文|说点什么)", r"aria-label.*(简介|描述)"],
    "ai": [r"内容由\s*AI\s*生成", r"AI\s*生成", r"人工智能"],
    "original": [r"原创"],
    "first": [r"首发"],
}


def load_fields() -> dict:
    if SELECTORS.exists():
        try:
            return {**DEFAULT_FIELDS, **json.loads(SELECTORS.read_text(encoding="utf-8"))}
        except Exception as e:
            log(f"选择器配置读取失败，用默认值：{e}")
    return DEFAULT_FIELDS


def describe(el) -> dict:
    try:
        return el.evaluate("""e => ({
            tag: e.tagName, type: e.type||'', name: e.name||'', id: e.id||'',
            placeholder: e.placeholder||'', aria: e.getAttribute('aria-label')||'',
            maxlength: e.getAttribute('maxlength')||'',
            accept: e.getAttribute('accept')||'',
            cls: (e.className||'').toString().slice(0,80),
            text: (e.innerText||'').trim().slice(0,40)
        })""")
    except Exception:
        return {"tag": "?"}


def dump_interactive(page, tag: str) -> Path:
    """把所有可能相关的元素导出，用于迭代选择器。"""
    data = []
    for sel in ("input", "textarea", "[contenteditable=true]", "button", "label", "[role=checkbox]"):
        try:
            loc = page.locator(sel)
            for i in range(min(loc.count(), 80)):
                d = describe(loc.nth(i))
                d["selector"] = sel
                d["visible"] = loc.nth(i).is_visible()
                data.append(d)
        except Exception:
            continue
    out = OUTDIR / f"dom_dump_{tag}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"已导出 {len(data)} 个元素 → {out}")
    return out


def find_input(page, patterns: list[str]):
    """按 placeholder / aria-label / 邻近文本找输入框。"""
    for pat in patterns:
        rx = re.compile(pat, re.I)
        # 先看 placeholder / aria-label
        for attr in ("placeholder", "aria-label"):
            try:
                loc = page.locator(f"input[{attr}], textarea[{attr}]")
                for i in range(min(loc.count(), 40)):
                    el = loc.nth(i)
                    val = el.get_attribute(attr) or ""
                    if rx.search(val):
                        return el, f"{attr}={val!r}"
            except Exception:
                pass
        # 再看周边文本（label 包裹）
        try:
            loc = page.get_by_text(rx).first
            box = loc.locator("xpath=ancestor::*[self::div or self::label][1]//input | "
                              "ancestor::*[self::div or self::label][1]//textarea")
            if box.count():
                return box.first, f"near_text={pat}"
        except Exception:
            pass
    return None, ""

def find_checkbox(page, patterns: list[str]):
    """先按角色找，再按文本点 label。返回 (element, 说明) 或 (None, "")。"""
    for pat in patterns:
        rx = re.compile(pat, re.I)
        try:
            cb = page.get_by_role("checkbox", name=rx).first
            if cb.count():
                return cb, f"role=checkbox name~{pat}"
        except Exception:
            pass
        try:
            el = page.get_by_text(rx).first
            if el.count():
                return el, f"text~{pat}"
        except Exception:
            pass
    return None, ""


def wait_upload(page, timeout: int = 600, poll: float = 5.0) -> bool:
    """等上传/转码结束：以页面正文里的忙碌词与百分比为准。"""
    t0 = time.time()
    idle = 0
    last = ""
    while time.time() - t0 < timeout:
        try:
            txt = page.inner_text("body")
        except Exception:
            txt = ""
        busy = [w for w in BUSY_WORDS if w in txt]
        pct = re.findall(r"(\d{1,3})\s*%", txt)
        state = f"忙碌={busy or '-'} 进度={pct[-1] + '%' if pct else '-'}"
        if state != last:
            log("  " + state)
            last = state
        if busy or (pct and pct[-1] != "100"):
            idle = 0
        else:
            idle += 1
            if idle >= 3:
                return True
        time.sleep(poll)
    return False


def safe_click(el, label: str) -> None:
    """点之前检查元素文本，含禁词一律不点。"""
    try:
        text = (el.inner_text() or "")[:40]
    except Exception:
        text = ""
    if any(w in text for w in FORBIDDEN):
        raise RuntimeError(f"拒绝点击含禁词的按钮：{text!r}（{label}）")
    el.click()


def fill_text(el, text: str) -> str:
    """普通 input 用 fill；contenteditable 用键入。"""
    tag = el.evaluate("e => e.tagName.toLowerCase()")
    editable = el.evaluate("e => e.isContentEditable === true")
    if tag == "input" or tag == "textarea":
        el.fill(text)
        return f"fill({len(text)} 字)"
    if editable:
        el.click()
        el.page.keyboard.insert_text(text)
        return f"insert_text({len(text)} 字)"
    el.click()
    el.page.keyboard.insert_text(text)
    return "click+type"


def run_fill(pkg: Path, track: str, url: str | None = None) -> int:
    from playwright.sync_api import sync_playwright

    pkg = pkg.resolve()
    video = pkg / "final.mp4"
    title = (pkg / "title.txt").read_text(encoding="utf-8").strip()
    desc = (pkg / "desc.txt").read_text(encoding="utf-8").strip()
    tags = (pkg / "tags.txt").read_text(encoding="utf-8").strip()
    cover = pkg / "cover.jpg"

    for need in (video, pkg / "title.txt", pkg / "desc.txt"):
        if not need.exists():
            log(f"缺少文件：{need}")
            return 2
    if len(title) > 30:
        log(f"标题 {len(title)} 字符，超过 30，先改文案再发")
        return 2

    fields = load_fields()
    shots = OUTDIR / "publish_shots"
    shots.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(PROFILE), channel="chrome", headless=False,
            viewport={"width": 1440, "height": 960},
            args=["--start-maximized", "--disable-blink-features=AutomationControlled"],
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(url or URLS["home"], wait_until="domcontentloaded", timeout=60000)

        if url:
            log(f"已直接打开：{url}")
            page.wait_for_timeout(3000)
        else:
            print("\n" + "=" * 66)
            print("现在请在这个 Chrome 窗口里：")
            print("  1) 登录（如需扫码）")
            print("  2) 进入【发布 → 视频 / 小视频】的新建发布页")
            print("  3) 页面能看到上传按钮后，回到这里按回车")
            print("  提示：下次可用 --url <发布页地址> 跳过这一步")
            print("=" * 66)
            input("按回车继续 > ")

        # 1) 上传
        fi = None
        for sel in ("input[type=file][accept*=video]", "input[type=file]"):
            try:
                loc = page.locator(sel)
                if loc.count():
                    fi = loc.first
                    break
            except Exception:
                continue
        if fi is None:
            log("找不到文件输入框。请确认已进入发布页；随后我会导出 DOM 供迭代。")
            dump_interactive(page, "no_file_input")
            page.screenshot(path=str(shots / "no_file_input.png"), full_page=False)
            input("按回车关闭浏览器…")
            ctx.close()
            return 3
        fi.set_input_files(str(video))
        log(f"已提交文件：{video.name}（{video.stat().st_size/1024/1024:.1f} MB）")

        if not wait_upload(page):
            log("等待上传/转码超时。可能仍在上传，请人工确认后再手动填表。")
            dump_interactive(page, "upload_timeout")
            page.screenshot(path=str(shots / "upload_timeout.png"))
            input("按回车关闭浏览器…")
            ctx.close()
            return 4
        log("上传/转码：完成或已空闲，继续填表")
        page.screenshot(path=str(shots / "1_uploaded.png"))

        # 2) 标题
        el, how = find_input(page, fields["title"])
        if el:
            log(f"标题：{fill_text(el, title)}  via {how}")
        else:
            log("标题：未定位到输入框（记录后用 --inspect 结果迭代）")
        page.screenshot(path=str(shots / "2_title.png"))

        # 3) 简介 + 话题
        el, how = find_input(page, fields["desc"])
        if el:
            body = desc + ("\n\n" + tags if tags else "")
            log(f"简介：{fill_text(el, body)}  via {how}")
        else:
            log("简介：未定位到输入框")
        page.screenshot(path=str(shots / "3_desc.png"))

        # 4) 声明：AI 必勾；原创/首发按轨道，且**只报告不代勾**
        for key, label in (("ai", "AI 内容声明"), ("original", "原创声明"), ("first", "首发")):
            el, how = find_checkbox(page, fields[key])
            if not el:
                log(f"{label}：未找到（{key}）")
                continue
            log(f"{label}：已找到（{how}），**未自动勾选**，请人工确认")
        page.screenshot(path=str(shots / "4_checks.png"))

        log(f"封面文件：{cover}  {'存在' if cover.exists() else '缺失'}（请手动上传）")
        dump_interactive(page, "after_fill")

        print("\n" + "=" * 66)
        print("填表完成。已跳过：原创/首发勾选、封面上传、发布按钮。")
        print("请人工核对后自己点发布。截图目录：" + str(shots))
        print("=" * 66)
        input("按回车关闭浏览器 > ")
        ctx.close()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true", help="检查环境")
    ap.add_argument("--diag", action="store_true", help="逐步定位：临时目录/启动浏览器/打开页面")
    ap.add_argument("--whoami", action="store_true", help="检查 profile 里有没有头条登录 Cookie")
    ap.add_argument("--deep", action="store_true", help="配合 --whoami：解出登录昵称（只在本机打印）")
    ap.add_argument("--login", action="store_true", help="打开后台扫码登录")
    ap.add_argument("--inspect", action="store_true", help="导出可交互元素供迭代")
    ap.add_argument("--fill", action="store_true", help="上传并填表（不点发布）")
    ap.add_argument("--pkg", default=None, help="发布包目录")
    ap.add_argument("--url", default=None, help="直接打开该发布页地址（跳过手动导航）")
    ap.add_argument("--track", default="vertical", choices=["vertical", "landscape"])
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    if args.diag:
        return diagnose()

    if args.whoami:
        return whoami(deep=args.deep)

    if args.login or args.inspect:
        from playwright.sync_api import sync_playwright

        PROFILE.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                str(PROFILE), channel="chrome", headless=False,
                viewport={"width": 1440, "height": 960}, args=["--start-maximized"])
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(URLS["home"], wait_until="domcontentloaded", timeout=60000)
            if args.login:
                print("浏览器已打开。请扫码登录；登录后回到这里按回车（会话保存在 "
                      f"{PROFILE}）")
                input("按回车结束 > ")
            else:
                input("请先进入要填表的那一页，然后按回车导出元素 > ")
                dump_interactive(page, "inspect")
                page.screenshot(path=str(OUTDIR / "inspect.png"))
            ctx.close()
        return 0

    if args.fill:
        if not args.pkg:
            log("--fill 需要 --pkg <发布包目录>")
            return 2
        return run_fill(Path(args.pkg), args.track, args.url)

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())


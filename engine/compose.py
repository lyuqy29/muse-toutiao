#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""compose.py — 分镜 JSON → 竖版/横版成片（单文件 CLI）

用法:
    python compose.py --script script.sample.json --out out/demo.mp4 \
                      [--work .tmp] [--keep] [--ratio 9:16|16:9] [--verify]

流水线:
    分镜 JSON → PIL 信息卡 (2x 超采样) → edge-tts 配音 + 词级时间戳
    → 每场景 mp4 (zoompan 1.00→1.05 推镜) → concat → 烧 ASS 字幕 + AI 标识 → 成片

输出: 1080x1920 / 1920x1080, 30fps, libx264 yuv420p crf23, AAC 192k。
"""

import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

# ---------------------------------------------------------------- 环境引导 --
# 本机 python 可能是 Store 假别名/缺包；优先用工作区 .pylibs 里的 edge_tts。
_HERE = Path(__file__).resolve().parent
for _p in (os.environ.get("COMPOSE_PYLIBS"), r"D:\deepseek_harness\.pylibs"):
    if _p and Path(_p).is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

# 控制台可能是 cp1252/cp936，中文日志会直接抛 UnicodeEncodeError
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

_ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # pragma: no cover
    sys.exit(
        "[FATAL] 缺少 Pillow。请用带 Pillow 的解释器运行，例如:\n"
        r"  C:\Users\qyliu\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
    )

FPS = 30
MARGIN_SS = 2                 # 卡片超采样倍数（防推镜抖动 + 文字抗锯齿）
END_DUR = 1.5                 # 片尾卡时长
AUDIO_TAIL = 0.35             # 每场景音频后余量
ZOOM_MAX = 1.05               # 推镜终点
CRF = 23
AUDIO_BITRATE = "192k"
ABR = 48000
# 目标响度：TTS 原样输出约 -28dB，手机外放偏小；短视频常见目标 -14~-16 LUFS
AUDIO_TARGET_LUFS = float(os.environ.get("COMPOSE_LUFS", -16))
# libass 把 style 的 Fontsize 当成 pt 渲染（实测 82 ≈ 62px，比例恒为 0.75，
# 与画布尺寸/PlayRes 无关）。要让屏幕上得到 N px，赋值需 N*4/3。
# 但这个 0.75 是**本机 ffmpeg/libass 构建**的实测值，换平台可能不同（macOS 的
# Homebrew ffmpeg 常见比例是 1.0）。所以允许用环境变量覆盖；
# 换机器后先跑 scripts\measure_sub.py 测一下真实比例。
ASS_FS_RATIO = float(os.environ.get("COMPOSE_ASS_FS_RATIO", 4.0 / 3.0))

# ---------------------------------------------------------------- 配色 -------
BG_TOP = (27, 31, 39)      # #1b1f27
BG_BOT = (15, 18, 24)      # #0f1218（与顶部差 ~12 个亮度级）
BAND = (9, 11, 16)
INK = (243, 246, 250)
INK2 = (168, 182, 198)
INK3 = (118, 132, 150)
ACCENT = (235, 161, 60)
ACCENT2 = (108, 205, 184)
LINE = (44, 56, 72)


def _font_candidates() -> tuple[list[str], list[str]]:
    """按平台给出 (常规, 粗体) 候选字体，供 PIL 逐个尝试。

    优先级：环境变量 > 项目内 assets/fonts > 系统自带。
    项目内放字体是跨平台最稳的做法（例如 Noto Sans SC，OFL 授权）。
    """
    local = _HERE.parent / "assets" / "fonts"

    def local_fonts(*patterns):
        if not local.is_dir():
            return []
        found: list[str] = []
        for pat in patterns:
            found += [str(p) for p in sorted(local.glob(pat))]
        return found

    env_r = [p for p in (os.environ.get("COMPOSE_FONT"),) if p]
    env_b = [p for p in (os.environ.get("COMPOSE_FONT_BOLD"),) if p]

    if sys.platform.startswith("win"):
        sys_r = [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf"]
        sys_b = [r"C:\Windows\Fonts\msyhbd.ttc"]
    elif sys.platform == "darwin":
        sys_r = ["/System/Library/Fonts/PingFang.ttc",
                 "/System/Library/Fonts/Hiragino Sans GB.ttc",
                 "/Library/Fonts/Arial Unicode.ttf"]
        # 苹方没有独立的 bold 文件，粗体靠 .ttc 里的索引；这里退回常规文件
        sys_b = ["/System/Library/Fonts/STHeiti Medium.ttc",
                 "/System/Library/Fonts/PingFang.ttc"]
    else:
        sys_r = ["/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                 "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
                 "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf"]
        sys_b = ["/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
                 "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Bold.otf"]

    regular = env_r + local_fonts("*.ttc") + local_fonts("*.ttf") + local_fonts("*.otf") + sys_r
    bold = env_b + local_fonts("*Bold*.ttf", "*Bold*.otf", "*bold*.ttf") + sys_b + regular
    return regular, bold


def _pick_font(cands: list[str]) -> str | None:
    for c in cands:
        if c and "*" not in c and Path(c).is_file():
            return c
    return None


_FONT_R = _FONT_RB = None
try:
    _cand_r, _cand_b = _font_candidates()
    _FONT_R = _pick_font(_cand_r)
    _FONT_RB = _pick_font(_cand_b)
except Exception:                    # pragma: no cover - 极端环境
    pass

if not _FONT_R:
    sys.exit(
        "[FATAL] 找不到中文字体。三种解法任选：\n"
        "  1) 设环境变量 COMPOSE_FONT=<字体路径>（可再加 COMPOSE_FONT_BOLD）\n"
        "  2) 把一个 .ttf/.ttc/.otf 丢进 assets/fonts/（推荐 Noto Sans SC，OFL 授权）\n"
        "  3) macOS 一般自带 /System/Library/Fonts/PingFang.ttc，Linux 装 fonts-noto-cjk"
    )

def _ass_fontname() -> str:
    """ASS 里的 Fontname 必须能被目标机的 libass 解析到，否则中文会变方块。

    注意：这个和 PIL 画信息卡用的字体是**两套**——卡片用字体文件路径，
    字幕用字体「族名」，由 libass 走 fontconfig/DirectWrite 解析。
    """
    env = os.environ.get("COMPOSE_ASS_FONT")
    if env:
        return env
    if sys.platform.startswith("win"):
        return "Microsoft YaHei"
    if sys.platform == "darwin":
        return "PingFang SC"
    return "Noto Sans CJK SC"


ASS_FONT = _ass_fontname()

# PIL 画信息卡用的字体文件（自动按平台挑；可用 COMPOSE_FONT / COMPOSE_FONT_BOLD 覆盖）
FONT_R = _FONT_R
FONT_B = _FONT_RB or _FONT_R


# ---------------------------------------------------------------- 版式 -------
# 所有数值都是「设计像素」，渲染时再乘 MARGIN_SS。
DESIGNS = {
    "9:16": dict(
        W=1080, H=1920, margin=84, header_h=150,
        region=(0.12, 0.76), c_top=230, c_bottom=1460, band=300,
        fs_head=38, fs_kicker=34, fs_title=118, fs_body=58, fs_mark=26,
        fs_sub=62, sub_lr=56, sub_v=190, sub_lines=2, sub_chars=18, cue_max=26,
        lh_title=1.28, lh_body=1.45, title_maxlines=3, noise=7,
    ),
    "16:9": dict(
        W=1920, H=1080, margin=118, header_h=104,
        region=(0.12, 0.76), c_top=130, c_bottom=821, band=160,
        fs_head=30, fs_kicker=27, fs_title=84, fs_body=44, fs_mark=23,
        fs_sub=54, sub_lr=80, sub_v=110, sub_lines=2, sub_chars=26, cue_max=40,
        lh_title=1.26, lh_body=1.45, title_maxlines=3, noise=7,
    ),
}


class ComposeError(RuntimeError):
    """流水线里可预期的失败，统一非零退出。"""


def log(msg, level="INFO"):
    print("[%s] %-5s %s" % (time.strftime("%H:%M:%S"), level, msg), flush=True)


# ---------------------------------------------------------------- ffmpeg ----
def find_ffmpeg():
    cands = [os.environ.get("COMPOSE_FFMPEG"), os.environ.get("FFMPEG_BINARY")]
    try:
        import imageio_ffmpeg  # noqa
        cands.append(imageio_ffmpeg.get_ffmpeg_exe())
    except Exception:
        pass
    cands += [
        r"D:\deepseek_harness\.pylibs\imageio_ffmpeg\binaries\ffmpeg-win-x86_64-v9.0.2.exe",
        "ffmpeg",
    ]
    for c in cands:
        if not c:
            continue
        p = shutil.which(c)
        if not p and Path(c).is_file():
            p = str(Path(c).resolve())
        if p:
            return p
    raise ComposeError("找不到 ffmpeg；可用 -- 设置环境变量 COMPOSE_FFMPEG")


FF = find_ffmpeg()

RE_DUR = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
RE_VID = re.compile(r"Stream #\d+:\d+.*?: Video: (\w+)")
RE_RES = re.compile(r",\s*(\d{2,5})x(\d{2,5})")
RE_FPS = re.compile(r"([\d.]+)\s+fps")
RE_AUD = re.compile(r"Stream #\d+:\d+.*?: Audio: (\w+)")


def probe(path):
    """ffmpeg -i 解析元数据（本机没有 ffprobe，用等价实现）。"""
    r = subprocess.run([FF, "-hide_banner", "-i", str(path)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    txt = r.stderr or ""
    m = RE_DUR.search(txt)
    if not m:
        raise ComposeError("无法读取时长: %s\n%s" % (path, txt[-400:]))
    dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    info = {"duration": dur, "video": None, "audio": None}
    for line in txt.splitlines():
        line = line.strip()
        if info["video"] is None and ": Video:" in line:
            vm, rm, fm = RE_VID.search(line), RE_RES.search(line), RE_FPS.search(line)
            if vm and rm:
                info["video"] = {
                    "codec": vm.group(1),
                    "width": int(rm.group(1)), "height": int(rm.group(2)),
                    "fps": float(fm.group(1)) if fm else 0.0,
                }
        elif info["audio"] is None and ": Audio:" in line:
            am = RE_AUD.search(line)
            info["audio"] = {"codec": am.group(1) if am else "?"}
    return info


def run(cmd, what, cwd=None):
    r = subprocess.run([str(c) for c in cmd], cwd=str(cwd) if cwd else None,
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=_ENV)
    if r.returncode != 0:
        raise ComposeError("%s 失败 (rc=%d)\n%s" % (what, r.returncode, (r.stderr or "")[-900:]))
    return r


# ---------------------------------------------------------------- 文本工具 ---
def font(size, bold=False):
    for p in ((FONT_B if bold else FONT_R), FONT_R):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, int(size))
            except Exception:
                pass
    return ImageFont.load_default()


def wrap(dr, text, f, maxw):
    """按像素宽度折行，保留显式 \\n。"""
    lines, cur = [], ""
    for ch in text:
        if ch == "\n":
            lines.append(cur)
            cur = ""
            continue
        if dr.textlength(cur + ch, font=f) <= maxw:
            cur += ch
        else:
            lines.append(cur)
            cur = ch.lstrip()
    if cur or not lines:
        lines.append(cur)
    return lines


def fit_text(dr, text, start, minimum, maxw, maxlines, bold=False, strict=True):
    """从 start 往下试字号，直到行数 <= maxlines。

    strict=True 时，字号降到 minimum 仍放不下就抛错——**不允许静默截断**。
    截断的成片会出现"话说一半"，从日志里看不出来，只有观众能看到。
    """
    size = int(start)
    while size > minimum:
        f = font(size, bold)
        lines = wrap(dr, text, f, maxw)
        if len(lines) <= maxlines:
            return f, lines, size
        size -= 4
    f = font(minimum, bold)
    full = wrap(dr, text, f, maxw)
    if strict and len(full) > maxlines:
        raise ComposeError(
            "文本溢出：字号降到 %d 仍需 %d 行，上限 %d 行\n"
            "  内容：%s%s"
            % (minimum, len(full), maxlines, text[:36], "…" if len(text) > 36 else ""))
    return f, full[:maxlines], minimum


def rebalance(dr, lines, f, maxw):
    """末行过短时从上一行搬字下来，让两行接近；不切断数字/英文词。"""
    if len(lines) < 2:
        return lines
    prev, last = lines[-2], lines[-1]
    if not prev:
        return lines
    w_prev, w_last = dr.textlength(prev, font=f), dr.textlength(last, font=f)
    if w_last >= 0.45 * max(w_prev, w_last):
        return lines
    for take in range(1, len(prev)):
        cut = len(prev) - take
        if (prev[cut - 1].isascii() and prev[cut].isascii()
                and prev[cut - 1].isalnum() and prev[cut].isalnum()):
            continue                      # 别把 "30" 拆到两行
        a, b = prev[:cut].rstrip(), prev[cut:] + last
        if not a.strip():
            break
        wa, wb = dr.textlength(a, font=f), dr.textlength(b, font=f)
        if wa <= maxw and wb <= maxw and wb >= 0.45 * wa:
            return lines[:-2] + [a, b]
    return lines


def fit_title(dr, text, start, minimum, maxw, maxlines):
    """标题排版：显式换行按段成行（不再二次折行），否则自动折行并收敛孤字。"""
    segs = [s.strip() for s in text.split("\n") if s.strip()]
    if len(segs) > 1:
        size = int(start)
        while size > minimum:
            f = font(size, True)
            if len(segs) <= maxlines and all(dr.textlength(s, font=f) <= maxw for s in segs):
                return f, segs, size
            size -= 2
        return font(minimum, True), segs[:maxlines], minimum
    f, lines, size = fit_text(dr, text, start, minimum, maxw, maxlines, bold=True)
    # 只要缩到 0.82 倍还能单行放下，就单行（比 7+1 的孤字更像正经排版）
    if len(lines) > 1:
        one = int(start * 0.82)
        if dr.textlength(text, font=font(one, True)) <= maxw:
            return font(one, True), [text], one
    return f, rebalance(dr, lines, f, maxw), size


# ---------------------------------------------------------------- 信息卡 ----
def _gradient(w, h, top=None, bot=None):
    top, bot = top or BG_TOP, bot or BG_BOT
    g = Image.new("RGB", (1, h))
    px = g.load()
    for y in range(h):
        t = y / max(h - 1, 1)
        px[0, y] = tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3))
    return g.resize((w, h), Image.BILINEAR)


def _round_pill(dr, xy, text, f, fill, outline, text_fill, padx, h, radius=None):
    x, y = xy
    tw = dr.textlength(text, font=f)
    w = tw + padx * 2
    radius = radius if radius is not None else h // 2
    dr.rounded_rectangle([x, y, x + w, y + h], radius, fill=fill, outline=outline, width=2)
    # 垂直居中
    bb = f.getbbox(text)
    ty = y + (h - (bb[3] - bb[1])) / 2 - bb[1]
    dr.text((x + padx, ty), text, font=f, fill=text_fill)
    return w


def _add_noise(img, amp, seed):
    """极轻噪点：打散大面积纯色（2x 生成，下采样到 1x 后约 ±3 灰阶）。"""
    try:
        import numpy as np
    except ImportError:
        return img
    a = np.asarray(img).astype(np.int16)
    rng = np.random.default_rng(seed)
    n = rng.integers(-amp, amp + 1, (a.shape[0], a.shape[1], 1), dtype=np.int16)
    return Image.fromarray(np.clip(a + n, 0, 255).astype(np.uint8), "RGB")


def draw_card(scene, idx, total, cfg, d, out_png):
    """把一场分镜画成 2x 信息卡 PNG。"""
    ss = MARGIN_SS
    W, H = d["W"] * ss, d["H"] * ss
    S = lambda v: int(round(v * ss))
    margin = S(d["margin"])
    cw = W - margin * 2

    img = _gradient(W, H)
    img = _add_noise(img, d.get("noise", 7), 1000 + idx)   # 背景竖向微渐变 + 轻噪点

    # 右边缘刻度尺：本场高亮（在推镜裁剪线内侧，避免被 zoom 吃掉）
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    tick_x = W - S(90)
    top_y, bot_y = S(d["c_top"]), S(d["c_bottom"]) - S(40)
    for i in range(total):
        y = top_y + (bot_y - top_y) * (i / max(total - 1, 1))
        on = (i + 1) == idx
        od.rectangle([tick_x, y - S(2), tick_x + S(26 if on else 13), y + S(2)],
                     fill=(ACCENT if on else LINE) + ((205 if on else 110),))

    img = Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")
    dr = ImageDraw.Draw(img)

    # --- 顶栏：账号 + 序号 ---
    hh = S(d["header_h"])
    dr.rectangle([margin, S(64), margin + S(16), S(80)], fill=ACCENT)
    dr.text((margin + S(34), S(52)), cfg["account"],
            font=font(S(d["fs_head"]), True), fill=INK)
    seq = "%02d / %02d" % (idx, total)
    f_seq = font(S(int(d["fs_head"] * 0.82)))
    sw = dr.textlength(seq, font=f_seq)
    dr.text((W - margin - sw, S(58)), seq, font=f_seq, fill=INK3)
    dr.line([(margin, hh), (W - margin, hh)], fill=LINE, width=S(2))

    kind = scene.get("kind", "point")

    # --- 内容块在 region（默认 12%~76%）内垂直居中 ---
    rt, rb = int(d["region"][0] * H), int(d["region"][1] * H)
    maxw = cw - S(10)
    title = str(scene.get("title") or "").strip()
    body = str(scene.get("body") or "").strip()
    kicker = str(scene.get("kicker") or "").strip()

    f_t, tlines, tsize = fit_title(dr, title, S(d["fs_title"]), S(46), maxw,
                                   d["title_maxlines"])
    if len("".join(tlines).replace(" ", "")) < len(title.replace("\n", "").replace(" ", "")):
        log("标题被截断（%s），建议缩短标题" % scene.get("id"), "WARN")
    lh_t = tsize * d["lh_title"]

    blines, f_b, bsize, blh = [], None, 0, 0
    if body:
        txt = ("— " + body) if kind == "quote" else body
        cap = max(1, int((rb - rt) * 0.42 / (d["fs_body"] * d["lh_body"])))
        f_b, blines, bsize = fit_text(dr, txt, S(d["fs_body"]),
                                      S(int(d["fs_body"] * 0.76)), maxw, cap,
                                      bold=(kind == "hook"))
        blines = rebalance(dr, blines, f_b, maxw)
        blh = bsize * d["lh_body"]

    kh = S(64) if kicker else 0
    gap_k = S(52) if kicker else 0
    gap_t, gap_b, rule_h = S(48), S(46), S(6)
    block = kh + gap_k + len(tlines) * lh_t + gap_t + rule_h
    if blines:
        block += gap_b + len(blines) * blh
    y0 = rt + max(0, int((rb - rt - block) / 2))
    y0 = min(y0, max(rt, rb - block))

    # kicker 徽标
    y = y0
    if kicker:
        _round_pill(dr, (margin, y), kicker, font(S(d["fs_kicker"]), True),
                    (32, 23, 13), ACCENT, ACCENT, S(26), kh, radius=S(8))
        y += kh + gap_k

    # 标题
    for i, ln in enumerate(tlines):
        color = ACCENT if (kind in ("hook", "cta") and i == len(tlines) - 1) else INK
        dr.text((margin, y), ln, font=f_t, fill=color)
        y += lh_t

    # 左轨：贯穿 kicker + 标题
    dr.rectangle([margin - S(34), y0, margin - S(28), y - S(10)], fill=ACCENT)

    # 强调短线
    rule_y = y + gap_t
    dr.rectangle([margin, rule_y, margin + S(96), rule_y + rule_h], fill=ACCENT)

    # 正文
    if blines:
        by = rule_y + rule_h + gap_b
        bfill = ACCENT if kind in ("hook", "quote") else INK2
        for i, ln in enumerate(blines):
            dr.text((margin, by + i * blh), ln, font=f_b, fill=bfill)

    # --- 底部字幕安全区（>76% 保持干净；推镜会裁掉最外 2.5%，不放贴边元素）---
    bt = H - S(d["band"])
    dr.rectangle([0, bt, W, H], fill=BAND)
    dr.line([(0, bt), (W, bt)], fill=(28, 34, 44), width=S(2))

    img.save(out_png, "PNG")
    return out_png


def draw_end_card(cfg, d, out_png):
    ss = MARGIN_SS
    W, H = d["W"] * ss, d["H"] * ss
    S = lambda v: int(round(v * ss))
    img = _gradient(W, H, (13, 16, 21), (6, 8, 12))
    img = _add_noise(img, d.get("noise", 7), 999)
    dr = ImageDraw.Draw(img)

    f_name = font(S(110), True)
    name = cfg["account"]
    tw = dr.textlength(name, font=f_name)
    dr.text(((W - tw) / 2, H * 0.36), name, font=f_name, fill=INK)

    rw = S(140)
    dr.rectangle([(W - rw) / 2, H * 0.36 + S(160), (W + rw) / 2, H * 0.36 + S(168)], fill=ACCENT)

    f_sub = font(S(52))
    sub = "关注不迷路 · 下期见"
    sw = dr.textlength(sub, font=f_sub)
    dr.text(((W - sw) / 2, H * 0.36 + S(220)), sub, font=f_sub, fill=INK2)

    if cfg.get("ai_disclosure", True):
        f_m = font(S(d["fs_mark"]))
        mt = "内容由AI辅助生成"
        mw = dr.textlength(mt, font=f_m)
        dr.text((W - S(46) - mw, H - S(58) - S(d["fs_mark"])), mt, font=f_m, fill=(70, 78, 92))

    img.save(out_png, "PNG")
    return out_png


# ---------------------------------------------------------------- 配音 ------
PUNCT = "，。、；：！？,;:!?）)」』”’"


def _tts_worker(text, voice, rate, mp3_path):
    """在线合成 + 词级时间戳；返回 [(offset, duration, word), ...]。"""
    import edge_tts

    async def go():
        comm = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
        buf, words = bytearray(), []
        async for ch in comm.stream():
            if ch["type"] == "audio":
                buf.extend(ch["data"])
            elif ch["type"] == "WordBoundary":
                words.append((ch["offset"] / 1e7, ch["duration"] / 1e7, ch["text"]))
        if len(buf) < 2000:
            raise RuntimeError("audio too small: %d bytes" % len(buf))
        Path(mp3_path).write_bytes(bytes(buf))
        return words

    return asyncio.run(go())


def tts(text, voice, rate, mp3, words_json, force=False):
    if not force and mp3.exists() and mp3.stat().st_size > 3000 and words_json.exists():
        try:
            words = [tuple(w) for w in json.loads(words_json.read_text(encoding="utf-8"))]
            log("TTS 命中缓存 %s（%d 词）" % (mp3.name, len(words)))
            return words
        except Exception:
            pass
    last = ""
    for attempt in range(1, 6):
        try:
            words = _tts_worker(text, voice, rate, mp3)
            words_json.write_text(json.dumps([[round(a, 4), round(b, 4), c] for a, b, c in words],
                                             ensure_ascii=False), encoding="utf-8")
            log("TTS ok %s（%d 词）" % (mp3.name, len(words)))
            return words
        except Exception as e:  # 网络/服务端偶发 NoAudioReceived
            last = "%s: %s" % (type(e).__name__, e)
            if attempt < 5:
                time.sleep(2 * attempt)
                log("TTS 重试 %d/5 %s" % (attempt, last), "WARN")
    raise ComposeError("edge-tts 合成失败（%s）：%s" % (mp3.name, last))


def to_wav(mp3, wav):
    """统一成 48k 立体声，同时拿到精确时长（mp3 时长是估算值）。"""
    run([FF, "-y", "-hide_banner", "-loglevel", "error", "-i", mp3,
         "-ar", ABR, "-ac", 2, "-c:a", "pcm_s16le", wav], "音频转码 %s" % Path(mp3).name)


# ---------------------------------------------------------------- 字幕 ------
def build_cues(words, dur, max_cue, text=""):
    """词级时间戳 → 单屏 <=2 行、每行 <=18 汉字的字幕条。

    edge_tts 的 WordBoundary 只给念出来的词，标点会丢；把词映射回原文
    区间取值，字幕就能保留「，。」。
    """
    spans = []
    if text:
        pos = 0
        for (_o, _d, w) in words:
            i = text.find(w, pos)
            if i < 0:
                spans = []
                break
            spans.append((i, i + len(w)))
            pos = i + len(w)

    cues, idxs, n = [], [], 0

    def flush():
        nonlocal n
        if not idxs:
            return
        s, e = idxs[0], idxs[-1]
        t = text[spans[s][0]:spans[e][1]] if spans else "".join(words[i][2] for i in idxs)
        t = t.strip()
        if t:
            cues.append([words[s][0], words[e][0] + words[e][1], t])
        idxs.clear()
        n = 0

    for k, w in enumerate(words):
        idxs.append(k)
        n += len(w[2])
        # 断句看「还原了标点的原文」里紧跟在词后的那个字符
        if spans:
            e = spans[k][1]
            tail = text[e] if e < len(text) else ""
        else:
            tail = w[2][-1:]
        if n >= max_cue or (tail in PUNCT and n >= max(10, max_cue * 0.42)):
            flush()
    flush()

    if not cues:  # 兜底：按字数均分
        return proportional_cues(text or "".join(w[2] for w in words), dur, max_cue)

    out = []
    for i, (a, b, t) in enumerate(cues):
        a = max(0.0, a)
        if i + 1 < len(cues):
            b = min(cues[i + 1][0], dur)
        else:
            b = min(dur - 0.05, b + 0.6)
        out.append([a, max(b, a + 0.55), t])
    return out


def proportional_cues(text, dur, max_cue):
    """没有词级时间戳时按字数比例切分。"""
    chars = [c for c in text if c.strip()]
    if not chars:
        return []
    per = dur / len(chars)
    cues, i = [], 0
    while i < len(chars):
        n = min(max_cue, len(chars) - i)
        seg = "".join(chars[i:i + n])
        cuts = [j for j, c in enumerate(seg) if c in PUNCT]
        if 0 < n < len(chars) - i and cuts and 8 <= cuts[-1] <= n - 4:
            n = cuts[-1] + 1
            seg = seg[:n]
        cues.append([i * per, min(dur, (i + n) * per), seg])
        i += n
    return cues


def split_lines(txt, maxlen):
    """把一条字幕切成 <=2 行：两行都不超 maxlen、长度尽量接近、优先落在标点后。"""
    txt = txt.strip().strip("，,、；; ")
    if len(txt) <= maxlen:
        return [txt]
    n = len(txt)
    lo, hi = max(1, n - maxlen), min(n, maxlen)
    if lo > hi:          # 单行太长，放不下 → 硬切
        lo = hi = max(1, (n + 1) // 2)
    cands = []
    for i in range(lo, hi + 1):
        a, b = i, n - i
        if min(a, b) / float(max(a, b)) < 0.55:      # 避免 4 字 + 13 字这种
            continue
        score = (abs(i - n / 2.0)
                 + (0.0 if txt[i - 1] in PUNCT else 4.0)   # 切口前是标点
                 + (4.0 if txt[i] in PUNCT else 0.0))      # 标点别落到行首
        cands.append((score, i))
    cut = min(cands)[1] if cands else max(1, (n + 1) // 2)
    return [txt[:cut], txt[cut:]]


def ass_time(t):
    cs = max(int(round(t * 100)), 0)
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return "%d:%02d:%02d.%02d" % (h, m, s, cs)


def ass_esc(s):
    return s.replace("\\", "").replace("{", "（").replace("}", "）")


def ass_fs(px):
    return max(12, int(round(px * ASS_FS_RATIO)))


ASS_HEAD = """[Script Info]
ScriptType: v4.00+
PlayResX: %(W)d
PlayResY: %(H)d
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,%(ass_font)s,%(fs_sub)d,&H00FFFFFF,&H00FFFFFF,&H00000000,&H99000000,0,0,0,0,100,100,0.2,0,1,4,2,2,%(lr)d,%(lr)d,%(mv)d,1
Style: Mark,%(ass_font)s,%(fs_mark)d,&H78FFFFFF,&H00FFFFFF,&H00000000,&H78000000,0,0,0,0,100,100,0,0,1,0,1,3,40,%(mr)d,%(mv_mark)d,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def build_ass(cfg, d, cues, total):
    """cues: [(绝对开始, 绝对结束, 文本)] → ASS 文本。"""
    avail = d["W"] - d["sub_lr"] * 2
    head = ASS_HEAD % dict(W=d["W"], H=d["H"], fs_sub=ass_fs(d["fs_sub"]),
                           lr=d["sub_lr"], mv=d["sub_v"], fs_mark=ass_fs(d["fs_mark"]),
                           mr=int(d["margin"] * 0.55), mv_mark=58, ass_font=ASS_FONT)
    ev = []
    if cfg.get("ai_disclosure", True):
        ev.append("Dialogue: 0,%s,%s,Mark,,0,0,0,,内容由AI辅助生成\n"
                  % (ass_time(0), ass_time(total)))
    for a, b, txt in cues:
        lines = split_lines(ass_esc(txt), d["line_chars"])
        longest = max(len(l) for l in lines)
        fs = min(d["fs_sub"], int(avail / max(longest, 1)))
        fs = max(fs, int(d["fs_sub"] * 0.78))
        ov = "{\\fs%d}" % ass_fs(fs) if fs != d["fs_sub"] else ""
        body = "\\N".join(lines)
        ev.append("Dialogue: 0,%s,%s,Sub,,0,0,0,,{\\fad(70,70)}%s%s\n"
                  % (ass_time(a), ass_time(b), ov, body))
    return head + "".join(ev)


# ---------------------------------------------------------------- 视频 ------
CLIP_SOURCES = {"self_shot", "muse_clip"}      # 这两种场景要接真实素材，不走信息卡


def resolve_clip(scene, script_dir=None):
    """按 visual 字段找素材文件。

    返回 (路径或 None, source, 原始 path 字符串)。
    · source 不是 clip 类型 → 全是 None
    · 声明了路径但文件不存在 → 路径 None，raw 非空（调用方据此硬失败）
    · 只写了 source 没写 path → raw 为空（调用方回退卡片并告警）
    """
    v = scene.get("visual") or {}
    src = v.get("source")
    if src not in CLIP_SOURCES:
        return None, src, None
    raw = v.get("path")
    if not raw:
        return None, src, None
    p = Path(raw)
    cands = [p] if p.is_absolute() else [_HERE.parent / p, Path.cwd() / p]
    if script_dir:
        cands.append(Path(script_dir) / p)
    for c in cands:
        if c.is_file():
            return c, src, raw
    return None, src, raw


def build_segment_clip(clip, audio, dur, out_mp4, d, fade_out=None):
    """真实素材 + 配音 → 单场景 mp4。

    素材短于配音就循环，长于配音就裁掉；统一缩放到画幅（等比放大后居中裁切），
    素材原声丢弃（口播由 TTS 提供）。
    """
    vf = ("scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,"
          "setsar=1,fps=%d" % (d["W"], d["H"], d["W"], d["H"], FPS))
    if fade_out:
        vf += ",fade=t=out:st=%.3f:d=%.3f" % (max(dur - fade_out, 0.1), fade_out)
    vf += ",format=yuv420p"
    run([FF, "-y", "-hide_banner", "-loglevel", "error",
         "-stream_loop", "-1", "-i", str(clip),
         "-i", audio,
         "-filter_complex", "[0:v]%s[v];[1:a]apad[a]" % vf,
         "-map", "[v]", "-map", "[a]",
         "-t", "%.3f" % dur,
         "-c:v", "libx264", "-preset", "medium", "-crf", str(CRF),
         "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", AUDIO_BITRATE, "-ar", ABR, "-ac", 2,
         "-movflags", "+faststart",
         out_mp4], "编码素材片段 %s" % Path(out_mp4).name)
    return out_mp4


def build_segment(card_png, audio, dur, out_mp4, d, fade_out=None):
    """静帧 + 中心推镜 1.00→1.05 + 音频补静音 → 单场景 mp4。"""
    frames = max(2, int(round(dur * FPS)))
    vf = ("zoompan=z='min(1+%.6f*on\\,%f)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
          ":d=1:s=%dx%d:fps=%d" % ((ZOOM_MAX - 1.0) / frames, ZOOM_MAX, d["W"], d["H"], FPS))
    if fade_out:
        vf += ",fade=t=out:st=%.3f:d=%.3f" % (max(dur - fade_out, 0.1), fade_out)
    vf += ",format=yuv420p"
    run([FF, "-y", "-hide_banner", "-loglevel", "error",
         "-loop", "1", "-framerate", str(FPS), "-i", card_png,
         "-i", audio,
         "-filter_complex", "[0:v]%s[v];[1:a]apad[a]" % vf,
         "-map", "[v]", "-map", "[a]",
         "-t", "%.3f" % dur,
         "-c:v", "libx264", "-preset", "medium", "-crf", str(CRF),
         "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", AUDIO_BITRATE, "-ar", ABR, "-ac", 2,
         "-movflags", "+faststart",
         out_mp4], "编码片段 %s" % Path(out_mp4).name)
    return out_mp4


def concat(parts, out_mp4, work):
    lst = Path(work) / "concat.txt"
    lst.write_text("".join("file '%s'\n" % Path(p).resolve().as_posix() for p in parts),
                   encoding="utf-8")
    run([FF, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
         "-i", lst, "-c", "copy", out_mp4], "concat 拼接")


def burn(base, ass_name, out_mp4, work):
    """在 work 目录里跑，避免 Windows 盘符把 ass= 滤镜路径搞坏。

    这里同时做响度归一化：TTS 原样输出只有 -28dB 左右，老年受众手机外放听不清。
    目标 -16 LUFS（可用 COMPOSE_LUFS 覆盖）。
    """
    af = "loudnorm=I=%.1f:TP=-1.5:LRA=11" % AUDIO_TARGET_LUFS
    run([FF, "-y", "-hide_banner", "-loglevel", "error", "-i", Path(base).name,
         "-vf", "ass=%s" % ass_name,
         "-af", af,
         "-c:v", "libx264", "-preset", "medium", "-crf", str(CRF),
         "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", AUDIO_BITRATE, "-ar", ABR, "-ac", 2,
         "-movflags", "+faststart", str(Path(out_mp4).resolve())],
        "烧录字幕 + 响度归一化", cwd=work)


def grab(mp4, t, out_jpg):
    out = Path(out_jpg)
    q = ["-q:v", "2"] if out.suffix.lower() in (".jpg", ".jpeg") else ["-compression_level", "4"]
    run([FF, "-y", "-hide_banner", "-loglevel", "error", "-ss", "%.2f" % t,
         "-i", mp4, "-frames:v", "1"] + q + [str(out)], "抽帧 %.2fs" % t)


# ---------------------------------------------------------------- 校验 ------
def measure_lufs(mp4) -> float | None:
    """用 ebur128 量整体响度（LUFS）。没有 ffprobe 也能做。"""
    p = subprocess.run([FF, "-hide_banner", "-nostats", "-i", str(mp4),
                        "-af", "ebur128=framelog=quiet", "-f", "null", os.devnull],
                       capture_output=True)
    txt = (p.stdout or b"").decode("utf-8", "replace") + (p.stderr or b"").decode("utf-8", "replace")
    m = re.findall(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", txt)
    return float(m[-1]) if m else None


def verify(mp4, d, dur_expect, cues, cfg):
    """验收：分辨率/帧率/时长/音轨 + 抽帧量化检查（无 ffprobe、无视觉）。"""
    import numpy as np

    ok = True

    def chk(name, cond, detail):
        nonlocal ok
        ok = ok and bool(cond)
        log("%s %s | %s" % ("PASS" if cond else "FAIL", name, detail), "CHECK")

    p = probe(mp4)
    v = p["video"] or {}
    chk("video 流", p["video"] is not None, "%s" % (v.get("codec")))
    chk("resolution", v.get("width") == d["W"] and v.get("height") == d["H"],
        "%sx%s (期望 %dx%d)" % (v.get("width"), v.get("height"), d["W"], d["H"]))
    chk("fps", abs((v.get("fps") or 0) - FPS) < 0.05, "%.3f" % (v.get("fps") or 0))
    # 时长区间随画幅走：竖版小视频 25~90s；横版分成轨要求 ≥60s（中视频门槛）
    portrait = d["H"] > d["W"]
    lo, hi = (25, 90) if portrait else (60, 300)
    chk("duration", lo <= p["duration"] <= hi,
        "%.2fs (期望 %.2fs, %d~%ds)" % (p["duration"], dur_expect, lo, hi))
    chk("audio 流", p["audio"] is not None, "%s" % ((p["audio"] or {}).get("codec")))

    # --- 响度：TTS 原样输出偏小，老年受众听不清 ---
    lufs = measure_lufs(mp4)
    chk("响度", lufs is not None and abs(lufs - AUDIO_TARGET_LUFS) <= 3.0,
        "%s LUFS (目标 %.0f ±3)" % ("%.1f" % lufs if lufs is not None else "测不到",
                                   AUDIO_TARGET_LUFS))

    # --- 抽帧量化：字幕带、标题区、边缘裁切 ---
    work = Path(mp4).parent / "_verify"
    work.mkdir(exist_ok=True)
    samples = [p["duration"] * f for f in (0.06, 0.34, 0.62, 0.88)]
    band_top = d["H"] - d["band"]
    sub_y0 = max(0, band_top - 140)      # 双行字幕可能略微上探出安全区
    x_lo, x_hi = 24, d["W"] - 24
    subs, fills, dead = [], [], []
    for i, t in enumerate(samples):
        jpg = work / ("v%d.jpg" % i)
        grab(mp4, t, jpg)
        a = np.asarray(Image.open(jpg).convert("L")).astype(np.int16)
        ink = a > 96
        sub = ink[sub_y0:d["H"] - 80, x_lo:x_hi]              # 排除最底部水印
        rows = sub.sum(axis=1)
        bands, inb, s = [], False, 0
        for y, val in enumerate(rows):
            if val > 6 and not inb:
                s, inb = y, True
            elif val <= 6 and inb:
                bands.append((s, y - 1))
                inb = False
        if inb:
            bands.append((s, len(rows) - 1))
        txt_bands = [b for b in bands if (b[1] - b[0]) >= 24]
        if txt_bands:
            y0 = sub_y0 + txt_bands[0][0]
            y1 = sub_y0 + txt_bands[-1][1]
            block = sub[txt_bands[0][0]:txt_bands[-1][1] + 1, :]
            xs = np.nonzero(block.any(axis=0))[0]
            x0, x1 = x_lo + int(xs.min()), x_lo + int(xs.max())
        else:
            y0 = y1 = x0 = x1 = -1
        subs.append((round(t, 2), int(sub.sum()), (y0, y1), (x0, x1), len(txt_bands)))
        body_region = ink[:sub_y0, :]
        fills.append(round(100.0 * body_region.mean(), 2))
        # 40%~80% 纵向区间：不应是纯色死区
        dead.append(round(float(a[int(d["H"] * .4):int(d["H"] * .8)].std()), 2))

    shown = [s for s in subs if s[4] >= 1]
    chk("字幕存在", len(shown) >= 3, "4 帧中 %d 帧检出字幕行" % len(shown))
    chk("字幕不与卡片内容重叠",
        bool(shown) and all(s[2][0] >= d["c_bottom"] for s in shown),
        "内容区底 y=%d，字幕顶端 %s" % (d["c_bottom"], [s[2][0] for s in shown]))
    chk("字幕不被底边裁切",
        bool(shown) and all(d["H"] - s[2][1] >= d["sub_v"] - 20 for s in shown),
        "字幕底端 %s，MarginV=%d，画布高 %d"
        % ([(s[2][1], d["H"] - s[2][1]) for s in shown], d["sub_v"], d["H"]))
    chk("无左右裁切",
        bool(shown) and all(s[3][0] > 6 and s[3][1] < d["W"] - 7 for s in shown),
        "字幕墨迹 x 范围 %s (画布宽 %d)" % ([s[3] for s in shown], d["W"]))
    chk("画面非空", all(f > 1.0 for f in fills), "正文区墨迹占比 %s%%" % fills)
    chk("中段非死区（40~80%%）", all(v >= 2.0 for v in dead),
        "纵向亮度 std %s（要求 >=2）" % dead)

    # 字形一致性：字幕行宽度 vs PIL 同字号渲染。字体回退/tofu 会让比值明显偏离。
    for s, t in zip(subs, samples):
        if not s[4]:
            continue
        cue = max((c for c in cues if c[0] <= t <= c[1]), key=lambda c: c[1] - c[0], default=None)
        if not cue:
            continue
        lines = split_lines(ass_esc(cue[2]), d["line_chars"])
        fs = min(d["fs_sub"], int((d["W"] - d["sub_lr"] * 2) / max(len(l) for l in lines)))
        fs = max(fs, int(d["fs_sub"] * 0.78))
        f_ref = font(fs * MARGIN_SS)
        want = max(f_ref.getlength(l) for l in lines) / MARGIN_SS
        got = s[3][1] - s[3][0] + 1
        ratio = got / want if want else 0
        chk("字形宽度比 %.2f" % ratio, 0.86 <= ratio <= 1.20,
            "字幕 %.0fpx / PIL 预期 %.0fpx | %s" % (got, want, lines[0]))
        break
    shutil.rmtree(work, ignore_errors=True)
    return ok


# ---------------------------------------------------------------- 主流程 ----
def load_script(path):
    p = Path(path)
    if not p.is_file():
        raise ComposeError("分镜文件不存在: %s" % p)
    try:
        cfg = json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception as e:
        raise ComposeError("分镜 JSON 解析失败: %s" % e)
    for k in ("id", "account"):
        if not cfg.get(k):
            raise ComposeError("分镜缺少字段 %s" % k)
    scenes = cfg.get("scenes") or []
    if not scenes:
        raise ComposeError("分镜 scenes 为空")
    ids = set()
    for i, sc in enumerate(scenes, 1):
        for k in ("id", "title", "voice"):
            if not str(sc.get(k) or "").strip():
                raise ComposeError("第 %d 个场景缺少 %s" % (i, k))
        if sc["id"] in ids:
            raise ComposeError("场景 id 重复: %s" % sc["id"])
        ids.add(sc["id"])
        sc.setdefault("kind", "point")
        sc.setdefault("kicker", "")
        sc.setdefault("body", "")
    return cfg


def compose(args):
    t0 = time.time()
    cfg = load_script(args.script)
    d = dict(DESIGNS[args.ratio])
    # 字号整体缩放：老年受众要看大字（建议 1.10~1.15）；>1.2 时标题会被压到 2 行以内
    scale = float(getattr(args, "font_scale", 1.0) or 1.0)
    if abs(scale - 1.0) > 1e-6:
        for k in ("fs_head", "fs_kicker", "fs_title", "fs_body", "fs_sub"):
            d[k] = int(round(d[k] * scale))
    # 每行实际能放几个汉字（受字号与左右留白约束，且不超过契约的 18 字）
    d["line_chars"] = max(10, min(d["sub_chars"],
                                  int((d["W"] - 2 * d["sub_lr"]) / d["fs_sub"])))
    scenes = cfg["scenes"]
    total = len(scenes)

    out = Path(args.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    work = Path(args.work).resolve() / cfg["id"]
    (work / "tts").mkdir(parents=True, exist_ok=True)

    log("脚本 %s | 账号 %s | %d 场 | %s %dx%d" %
        (cfg["id"], cfg["account"], total, args.ratio, d["W"], d["H"]))
    log("ffmpeg %s" % FF)
    log("voice %s rate %s" % (args.voice, args.rate))

    # 1) 配音 + 精确时长
    plan = []
    for i, sc in enumerate(scenes, 1):
        mp3 = work / "tts" / ("%s.mp3" % sc["id"])
        wjson = work / "tts" / ("%s.words.json" % sc["id"])
        words = tts(sc["voice"], args.voice, args.rate, mp3, wjson, force=args.force)
        wav = work / "tts" / ("%s.wav" % sc["id"])
        if args.force or not wav.exists():
            to_wav(mp3, wav)
        dur = probe(wav)["duration"]
        sdur = round(dur + AUDIO_TAIL, 3)
        plan.append(dict(scene=sc, idx=i, words=words, audio=wav, voice_dur=dur, dur=sdur))
        log("[%d/%d] %s %-5s 配音 %.2fs → 场景 %.2fs" %
            (i, total, sc["id"], sc["kind"], dur, sdur))

    # 2) 信息卡
    for p in plan:
        p["card"] = draw_card(p["scene"], p["idx"], total, cfg, d,
                              work / ("card_%s.png" % p["scene"]["id"]))
    end_png = draw_end_card(cfg, d, work / "card_end.png")
    log("信息卡 %d 张 + 片尾卡" % total)

    # 2.1) 封面：直接用首场景的分镜卡（比抽帧干净——没有字幕、没有 AI 标识、没有推镜裁切）
    # 卡片是 2 倍超采样渲染的，下采样到目标尺寸比抽帧更锐。
    cover_side = out.with_suffix(".cover.jpg")
    try:
        im = Image.open(plan[0]["card"]).convert("RGB")
        im = im.resize((d["W"], d["H"]), Image.LANCZOS)
        im.save(cover_side, quality=92, subsampling=0)
        log("封面（分镜卡，无字幕）%s" % cover_side.name)
    except Exception as e:                      # 封面失败不该阻塞出片
        log("封面生成失败：%s" % e, "WARN")

    # 2.5) 素材解析：哪些场景接真实片段（self_shot / muse_clip）
    script_dir = Path(args.script).resolve().parent
    n_card = n_clip = 0
    for p in plan:
        clip, src, raw = resolve_clip(p["scene"], script_dir)
        if clip:
            p["clip"] = clip
            n_clip += 1
            log("素材 %-6s %-9s → %s" % (p["scene"]["id"], src, clip.name))
        elif raw:
            raise ComposeError(
                "场景 %s 声明了素材但文件不存在：%s\n"
                "  相对路径按 项目根目录 / 当前目录 / 分镜所在目录 依次查找。"
                % (p["scene"]["id"], raw))
        elif src in CLIP_SOURCES:
            n_card += 1
            # D-001（2026-12-21）：暂不做实拍，self_shot/muse_clip 一律降级为信息卡，属正常状态
            log("素材 %-6s %-9s → 信息卡（未提供素材，按纯卡片模式渲染）"
                % (p["scene"]["id"], src), "INFO")
        else:
            n_card += 1
    if n_clip:
        log("素材构成：真实片段 %d 段 / 信息卡 %d 张" % (n_clip, n_card))

    # 3) 场景片段
    parts = []
    for p in plan:
        seg = work / ("seg_%s.mp4" % p["scene"]["id"])
        if p.get("clip"):
            build_segment_clip(p["clip"], p["audio"], p["dur"], seg, d)
        else:
            build_segment(p["card"], p["audio"], p["dur"], seg, d)
        parts.append(seg)
        log("片段 %s %.2fs / %d 帧%s" % (seg.name, p["dur"], int(round(p["dur"] * FPS)),
                                       "（素材）" if p.get("clip") else ""))

    end_wav = work / "end.wav"
    if not end_wav.exists():
        run([FF, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
             "-i", "anullsrc=channel_layout=stereo:sample_rate=%d" % ABR,
             "-t", "%.3f" % END_DUR, "-c:a", "pcm_s16le", end_wav], "生成片尾静音")
    seg_end = work / "seg_end.mp4"
    build_segment(end_png, end_wav, END_DUR, seg_end, d, fade_out=0.6)
    parts.append(seg_end)
    log("片段 seg_end %.2fs（淡出）" % END_DUR)

    # 4) 拼接
    base = work / "base.mp4"
    concat(parts, base, work)
    total_dur = round(sum(p["dur"] for p in plan) + END_DUR, 3)
    log("拼接完成 %.2fs" % total_dur)

    # 5) 字幕
    max_cue = d["cue_max"]
    cues, t = [], 0.0
    for p in plan:
        local = build_cues(p["words"], p["voice_dur"], max_cue, p["scene"]["voice"])
        for a, b, txt in local:
            cues.append((round(t + a, 3), round(t + min(b, p["dur"] - 0.05), 3), txt))
        p["cues"] = local
        t += p["dur"]
    (work / "subs.ass").write_text(build_ass(cfg, d, cues, total_dur), encoding="utf-8-sig")
    log("字幕 %d 条（每行 <=%d 字，单屏 <=%d 行）" % (len(cues), d["sub_chars"], d["sub_lines"]))

    # 6) 烧录 + 成品
    burn(base, "subs.ass", out, work)
    size_mb = out.stat().st_size / 1048576
    log("成片 %s  %.2f MB  %.2fs" % (out, size_mb, total_dur))

    # 6.5) 归档：out/archive/<job_id>.mp4
    # 下游（发布包）按 archive 取片，避免"重建旧包时抓到最新那条视频"的错配。
    try:
        arch = out.parent / "archive"
        arch.mkdir(parents=True, exist_ok=True)
        shutil.copy2(out, arch / ("%s.mp4" % cfg["id"]))
        if cover_side.exists():
            shutil.copy2(cover_side, arch / ("%s.cover.jpg" % cfg["id"]))
        log("归档 out/archive/%s.mp4" % cfg["id"])
    except Exception as e:                      # 归档失败不该阻塞出片
        log("归档失败（不影响成片）：%s" % e, "WARN")

    # 7) 封面 / 关键帧
    if args.cover:
        grab(out, min(plan[0]["dur"] * 0.35, 6.0), Path(args.cover).resolve())
        log("封面 %s" % Path(args.cover).resolve())
    if args.shots:
        sdir = Path(args.shots_dir).resolve() if args.shots_dir else out.parent
        sdir.mkdir(parents=True, exist_ok=True)
        for sec in [float(x) for x in args.shots.split(",") if x.strip()]:
            if sec >= total_dur:
                log("跳过 %.1fs（超出片长）" % sec, "WARN")
                continue
            grab(out, sec, sdir / ("frame_%02d.jpg" % int(sec)))
        log("关键帧 → %s" % sdir)
    if args.dump_frames:
        fdir = Path(args.dump_frames).resolve()
        fdir.mkdir(parents=True, exist_ok=True)
        t = 0.0
        for p in plan:
            grab(out, t + p["dur"] * 0.62, fdir / ("%s.png" % p["scene"]["id"]))
            t += p["dur"]
        log("场景整帧 → %s" % fdir)

    # 8) 自检
    if args.verify:
        log("开始验收自检…")
        if not verify(out, d, total_dur, cues, cfg):
            raise ComposeError("自检未通过")

    if not args.keep:
        shutil.rmtree(work, ignore_errors=True)
        log("清理中间产物 %s（--keep 可保留）" % work)
    log("完成，用时 %.1fs" % (time.time() - t0))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="分镜 JSON → 竖版/横版信息卡成片",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="示例: python compose.py --script script.sample.json --out out/demo.mp4 --keep --verify")
    ap.add_argument("--script", required=True, help="分镜 JSON")
    ap.add_argument("--out", default="out/demo.mp4", help="成片 mp4（默认 out/demo.mp4）")
    ap.add_argument("--work", default=".tmp", help="中间产物目录（默认 .tmp）")
    ap.add_argument("--keep", action="store_true", help="保留中间产物")
    ap.add_argument("--force", action="store_true", help="忽略配音缓存重新合成")
    ap.add_argument("--ratio", default="9:16", choices=["9:16", "16:9"],
                    help="画幅：9:16=1080x1920（默认）/ 16:9=1920x1080")
    ap.add_argument("--voice", default="zh-CN-YunxiNeural", help="edge-tts 音色")
    ap.add_argument("--rate", default="+6%", help="语速，默认 +6%%")
    ap.add_argument("--font-scale", type=float, default=1.0,
                    help="字号整体缩放，默认 1.0；老年受众建议 1.12（配 --rate 0%%）")
    ap.add_argument("--cover", default=None, help="额外导出封面 jpg")
    ap.add_argument("--shots", default=None, help="额外抽帧秒数，如 0,12,24")
    ap.add_argument("--shots-dir", default=None, help="抽帧输出目录（默认与 --out 同目录）")
    ap.add_argument("--dump-frames", default=None, help="每个场景导出一张合成整帧 PNG 到该目录")
    ap.add_argument("--verify", action="store_true", help="渲染后自检并打印验收指标")
    args = ap.parse_args(argv)

    try:
        compose(args)
        return 0
    except ComposeError as e:
        print("[FATAL] %s" % e, file=sys.stderr, flush=True)
        return 1
    except KeyboardInterrupt:
        print("[FATAL] 用户中断", file=sys.stderr, flush=True)
        return 130
    except Exception as e:  # 未预期异常也要非零退出
        import traceback
        traceback.print_exc()
        print("[FATAL] 未预期异常: %s: %s" % (type(e).__name__, e), file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())

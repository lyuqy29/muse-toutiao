"""去重 / 合规硬校验：n-gram 重合、新增内容占比、dHash 画面指纹、标题规则。

这几条是"发不发"的闸门，全是确定性规则，不接模型。
阈值依据方案第 5、6 节，改动前先想清楚代价。
"""
from __future__ import annotations

import re
from pathlib import Path

# ---------------------------------------------------------------- 文本指纹
def _norm(text: str) -> str:
    """只保留中文/字母/数字，去掉标点与空白，避免标点差异绕过比对。"""
    return re.sub(r"[^\u4e00-\u9fa5a-zA-Z0-9]", "", text or "")


def ngrams(text: str, n: int = 4) -> set[str]:
    s = _norm(text)
    return {s[i:i + n] for i in range(len(s) - n + 1)} if len(s) >= n else set()


def ngram_overlap(src: str, out: str, n: int = 4) -> float:
    """输出文本里有多少比例的 n-gram 能在原文中找到（0..1）。越低越好。"""
    g_out = ngrams(out, n)
    if not g_out:
        return 0.0
    return len(g_out & ngrams(src, n)) / len(g_out)


def novelty_ratio(src: str, out: str, n: int = 4) -> float:
    """输出里"原文没有的"内容占比（0..1），方案要求 ≥ 0.30。"""
    g_out = ngrams(out, n)
    if not g_out:
        return 1.0
    return 1.0 - len(g_out & ngrams(src, n)) / len(g_out)


# ---------------------------------------------------------------- 画面指纹（dHash）
def dhash(path: str | Path, size: int = 8) -> int:
    from PIL import Image

    img = Image.open(path).convert("L").resize((size + 1, size), Image.LANCZOS)
    px = list(img.getdata())
    bits = 0
    for row in range(size):
        for col in range(size):
            left = px[row * (size + 1) + col]
            right = px[row * (size + 1) + col + 1]
            bits = (bits << 1) | (1 if left > right else 0)
    return bits


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


# ---------------------------------------------------------------- 标题规则
BANNED_WORDS = [
    # 标题党 / 低质
    "震惊", "惊呆", "速看", "删前", "太可怕", "全网疯传", "不看后悔", "万万没想到",
    # 时政 / 荐股 / 医疗绝对化（垂类黑名单，按需扩充）
    "内幕消息", "稳赚", "必涨", "包治", "根治", "央视曝光",
]
TITLE_MAX = 30          # 官方口径：视频标题不要超过 30 个字符


def check_title(title: str) -> list[str]:
    problems = []
    if not title or not title.strip():
        problems.append("标题为空")
    if len(title) > TITLE_MAX:
        problems.append(f"标题 {len(title)} 字符，超过上限 {TITLE_MAX}")
    if title.count("！") + title.count("!") >= 2:
        problems.append("感叹号 ≥2，属标题夸张特征")
    hit = [w for w in BANNED_WORDS if w in title]
    if hit:
        problems.append(f"命中违禁/夸张词: {'、'.join(hit)}")
    if re.search(r"(震惊|惊呆|速看)[，,：:]?", title):
        problems.append("开头即标题党句式")
    return problems


# ---------------------------------------------------------------- 汇总闸门
def content_text(script: dict) -> str:
    """只取"要被平台消重的东西"：标题 + 钩子 + 所有场景文案（不含 JSON 键名）。"""
    return " ".join(
        [script.get("title", ""), script.get("hook", "")]
        + [f"{s.get('title','')}{s.get('body','')}{s.get('voice','')}" for s in script.get("scenes", [])]
    )


def gate(src_text: str, script: dict) -> tuple[bool, list[str]]:
    """发布前总闸门。返回 (是否通过, 问题列表)。"""
    problems: list[str] = []
    body = content_text(script)

    ov = ngram_overlap(src_text, body, 4)
    nov = novelty_ratio(src_text, body, 4)
    if ov > 0.30:
        problems.append(f"4-gram 重合 {ov:.0%} > 30%，判低质二创")
    if nov < 0.30:
        problems.append(f"新增内容 {nov:.0%} < 30%，信息增量不足")

    problems += check_title(script.get("title", ""))

    if not script.get("ai_disclosure"):
        problems.append("缺少 ai_disclosure=true（AI 生成内容必须标识）")

    scenes = script.get("scenes") or []
    if len(scenes) < 3:
        problems.append(f"场景数 {len(scenes)} < 3，信息密度过低")
    if not any(s.get("kind") == "hook" for s in scenes):
        problems.append("缺少 hook 开头（前 3 秒没有钩子）")

    return (not problems), problems

"""分发策略：哪个轨道发哪些平台、勾什么声明、有没有独家期。

这是 2026-12-14 定下的策略，写死在代码里，因为两条规则会互相打架：
  · 首发激励：声明首发后 72 小时内只能发头条；非原创非首发每篇扣 5 分（30 天上限 50 分）
  · 中视频伙伴计划：按"三平台总播放"结算，必须同时发抖音/西瓜

策略：
  vertical  竖版流量轨 → 只发头条，勾首发；不声明原创（AI 改编内容不满足自有版权）
  landscape 横版分成轨 → 头条+西瓜+抖音，**不勾首发**；声明原创（须含自有实拍）
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

CHANNEL_NAMES = {
    "toutiao": "今日头条",
    "xigua": "西瓜视频",
    "douyin": "抖音",
}

POLICY = {
    "vertical": dict(
        channels=["toutiao"],
        declare_first=True,
        declare_original=False,
        exclusive_hours=72,
        why="流量轨只吃头条推荐 + 首发扶持；不声明原创，因为 AI 改编内容不满足'自有版权'要求。",
    ),
    "landscape": dict(
        channels=["toutiao", "xigua", "douyin"],
        declare_first=False,
        declare_original=True,
        exclusive_hours=0,
        why="分成轨要凑中视频伙伴计划的'三平台总播放 ≥17000'，因此必须三端分发，"
            "而三端分发与首发激励的 72 小时独家天然冲突——所以明确放弃首发。",
    ),
}


def _hours_since(ts: str) -> float:
    try:
        t = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return 0.0
    return (datetime.now() - t).total_seconds() / 3600.0


def plan(script: dict) -> dict:
    """按轨道返回该作品的分发计划（渠道、声明、顺序说明）。"""
    track = script.get("track", "vertical")
    p = dict(POLICY.get(track, POLICY["vertical"]))
    p["track"] = track
    p["order"] = _order_hint(p["channels"])
    return p


def _order_hint(channels: list[str]) -> list[str]:
    """发布顺序：先头条（拿评论种子）→ 西瓜 → 抖音。同日发布也可，但别拖超过 24 小时。"""
    prefer = ["toutiao", "xigua", "douyin"]
    return [c for c in prefer if c in channels] + [c for c in channels if c not in prefer]


def check(script: dict, dists: list[dict] | None = None) -> list[str]:
    """分流前 / 发布后的硬校验。返回问题列表，非空就不许发。"""
    problems: list[str] = []
    track = script.get("track", "vertical")
    if track not in POLICY:
        return [f"未知轨道 {track!r}，只支持 vertical / landscape"]

    p = POLICY[track]
    dists = dists or []

    # 1) 渠道越界：策略说只发头条的，就不许出现在别的平台
    allowed = set(p["channels"])
    for d in dists:
        if d["channel"] not in allowed:
            problems.append(
                f"{CHANNEL_NAMES.get(d['channel'], d['channel'])} 不在 {track} 轨的分发范围内"
                f"（允许：{'、'.join(CHANNEL_NAMES[c] for c in p['channels'])}）")

    # 2) 独家期：首发轨在任何其他平台的发布记录，72 小时内都算冲突
    if p["exclusive_hours"]:
        for d in dists:
            if d["channel"] in allowed:
                continue
            age = _hours_since(d.get("published_at", ""))
            if age < p["exclusive_hours"]:
                problems.append(
                    f"违反 {p['exclusive_hours']}h 独家：{CHANNEL_NAMES.get(d['channel'], d['channel'])}"
                    f" 已在 {age:.0f} 小时前发布")

    # 3) 首发的反向约束：三端分发的作品绝不能勾首发
    if not p["declare_first"]:
        bad = [d for d in dists if d.get("declared_first")]
        if bad:
            problems.append(
                f"{CHANNEL_NAMES.get(bad[0]['channel'], bad[0]['channel'])} 勾了首发，"
                f"但 {track} 轨是三端分发，勾首发会与计划要求冲突")

    # 4) 原创声明的实质条件：必须有自有实拍，且文件真的存在
    if p["declare_original"]:
        foot = script.get("owned_footage") or []
        if not foot:
            problems.append(
                "声明原创但 owned_footage 为空——头条要求原创须有自有版权，"
                "没有自己拍的素材不要勾原创")
        else:
            root = Path(__file__).resolve().parent.parent
            missing = []
            too_small = []
            for f in foot:
                cand = Path(f)
                if not cand.is_absolute():
                    cand = root / f
                if not cand.exists():
                    missing.append(f)
                elif cand.stat().st_size < 100 * 1024:
                    too_small.append(f)
            if missing:
                problems.append(
                    f"owned_footage 指向的文件不存在：{'、'.join(missing)}"
                    "——勾原创属虚假声明，会扣分")
            if too_small:
                problems.append(
                    f"owned_footage 文件过小（<100KB，可能是占位文件）：{'、'.join(too_small)}")

    # 5) 横版时长门槛（中视频伙伴计划：≥1 分钟）
    if track == "landscape":
        dur = script.get("duration")
        if isinstance(dur, (int, float)) and dur < 60:
            problems.append(f"横版时长 {dur:.0f}s < 60s，不满足中视频伙伴计划的时长门槛")

    return problems


def summary_lines(script: dict) -> list[str]:
    """给 checklist 用的人话说明。"""
    p = plan(script)
    lines = [
        f"分发渠道：{'、'.join(CHANNEL_NAMES[c] for c in p['order'])}",
        f"首发激励：{'勾选（72 小时内只发头条）' if p['declare_first'] else '不勾选（三端分发，勾了会冲突）'}",
        f"原创声明：{'勾选（须含自有实拍）' if p['declare_original'] else '不勾选（AI 改编内容不满足自有版权）'}",
        f"策略依据：{p['why']}",
    ]
    return lines

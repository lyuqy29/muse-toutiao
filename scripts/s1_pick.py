"""S1 选题打分。

分数 = 热度分位*0.35 + 垂类相关*0.30 + 二创空间*0.20 + 安全分*0.15 − 撞车惩罚
黑名单命中 = 直接淘汰（返回 0 分）。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DATA, log, read_json, write_json  # noqa: E402

ACCOUNT = "金鱼粑粑的杂七杂八"
ACCOUNT_VERTICALS = {"反诈", "养老", "民生", "健康生活"}

# 垂类黑名单：与老年向账号无关、或不可控
BLACKLIST_VERTICAL = {"时政", "娱乐", "体育"}
# 品牌安全 + 涉老高风险：灾难不借势；医疗功效、保健品、投资理财一律不碰
BLACKLIST_WORDS = [
    "地震", "伤亡", "遇难", "身亡", "溺亡", "车祸", "火灾", "坠楼", "猝死", "遗体",
    # 医疗/养生红线（老年赛道最容易踩，一次就可能扣到失去收益资格）
    "包治", "根治", "偏方", "神效", "药到病除", "特效药", "祖传", "确诊",
    # 投资理财红线
    "稳赚", "必涨", "高息", "内部消息", "开奖", "收藏升值",
]


def score_item(item: dict, max_heat: int) -> tuple[float, list[str]]:
    reasons: list[str] = []
    text = item.get("title", "") + " " + item.get("summary", "")

    if item.get("vertical") in BLACKLIST_VERTICAL:
        return 0.0, ["垂类黑名单"]
    hit = [w for w in BLACKLIST_WORDS if w in text]
    if hit:
        return 0.0, [f"词黑名单: {'、'.join(hit)}"]

    heat_ratio = item.get("heat", 0) / max(max_heat, 1)
    heat = 0.35 * heat_ratio
    reasons.append(f"热度 {heat_ratio:.2f}")

    vert = item.get("vertical")
    if not vert:
        return 0.0, ["垂类未命中（账号标签会被打散）"]
    if vert not in ACCOUNT_VERTICALS:
        return 0.0, [f"非本账号垂类（{vert}），不给流量、还可能带歪标签"]
    vertical_score = 0.30
    reasons.append(f"垂类 {vert}")

    # 二创空间：有摘要/细节才讲得开；只有一句话标题的，做出来必然空
    has_detail = len(item.get("summary", "")) >= 30
    creativity = 0.20 if has_detail else 0.05
    reasons.append(f"二创空间 {creativity:.2f}{'' if has_detail else '（缺摘要）'}")

    safety = 0.15
    total = heat + vertical_score + creativity + safety
    return round(total, 4), reasons


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=3)
    ap.add_argument("--min-score", type=float, default=0.55)
    args = ap.parse_args()

    hot = read_json(DATA / "hot_items.json", {"items": []})
    items = hot.get("items", [])
    max_heat = max((i.get("heat", 0) for i in items), default=1)
    log.info("候选 %d 条（来源 %s）", len(items), hot.get("source", "?"))

    scored, dropped = [], 0
    for it in items:
        s, reasons = score_item(it, max_heat)
        if s <= 0:
            dropped += 1
            continue
        scored.append({**it, "score": s, "reasons": reasons})

    scored.sort(key=lambda x: -x["score"])
    picks = [x for x in scored if x["score"] >= args.min_score][: args.top]

    for p in picks:
        log.info("选中 %-30s %.3f  %s", p["title"][:30], p["score"], "；".join(p["reasons"]))
    if dropped:
        log.info("淘汰 %d 条（黑名单/垂类不符）", dropped)

    write_json(DATA / "picks.json", {"account": ACCOUNT, "picks": picks,
                                     "source": hot.get("source")})
    if not picks:
        log.warning("S1 无合格选题——闸门在正常工作。今天这条号不发，比发一条垃圾安全。")
        return 1
    log.info("S1 完成 → picks.json（%d 条）", len(picks))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

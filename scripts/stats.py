"""数据回流：把每条的播放/完播录进来，再看趋势。

为什么需要它：没有完播率，"哪种开头有效"就永远只能靠猜。
目标是把成本压到**一条命令 10 秒**。

用法：
    python scripts\\stats.py --pending                     # 列出已发布但还没录数据的
    python scripts\\stats.py --id 20261221_gongan --views 3200 --finish 0.28
    python scripts\\stats.py --id 20261221_gongan --views 3200 --finish 0.28 --likes 12 --comments 3 --income 1.6
    python scripts\\stats.py --report                      # 看最近 14 天
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from common import DATA, db, log, read_json  # noqa: E402


def title_of(job_id: str) -> str:
    for p in sorted(DATA.glob("script*.json")):
        try:
            d = read_json(p)
        except Exception:
            continue
        if d and d.get("id") == job_id:
            return d.get("title", "")
    return ""


def cmd_pending() -> int:
    with db() as conn:
        rows = conn.execute(
            """SELECT d.id, d.published_at FROM distributions d
               LEFT JOIN stats s ON s.id = d.id
               WHERE s.id IS NULL ORDER BY d.published_at"""
        ).fetchall()
    if not rows:
        log.info("全部已录入，没有待办的")
        return 0
    log.info("已发布但还没录数据：%d 条", len(rows))
    for r in rows:
        log.info("  %s  %s  %s", r["published_at"][:16], r["id"], title_of(r["id"]))
    print("\n录一条：\n  python scripts\\stats.py --id %s --views 3200 --finish 0.28" % rows[0]["id"])
    return 0


def cmd_record(a) -> int:
    if a.finish is not None and not (0 <= a.finish <= 1.5):
        log.error("finish 应该是 0~1 的小数（完播率 28%% 写成 0.28）")
        return 2
    day = a.day or datetime.now().strftime("%Y-%m-%d")
    with db() as conn:
        conn.execute(
            """INSERT INTO stats (id, day, views, plays, finish, likes, comments, fans, income)
               VALUES (?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id, day) DO UPDATE SET views=excluded.views, plays=excluded.plays,
                   finish=excluded.finish, likes=excluded.likes, comments=excluded.comments,
                   fans=excluded.fans, income=excluded.income""",
            (a.id, day, a.views or 0, a.plays or 0, a.finish or 0,
             a.likes or 0, a.comments or 0, a.fans or 0, a.income or 0))
    log.info("已录入：%s @ %s｜播放 %s 完播 %.0f%% 收益 %s",
             a.id, day, a.views, (a.finish or 0) * 100, a.income)
    return 0


def cmd_report(days: int) -> int:
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    with db() as conn:
        rows = conn.execute(
            """SELECT s.*, d.published_at FROM stats s
               LEFT JOIN distributions d ON d.id = s.id
               WHERE s.day >= ? ORDER BY s.day, s.id""", (since,)).fetchall()
    if not rows:
        log.info("最近 %d 天没有数据。先跑 --pending 看看有哪些要录。", days)
        return 0

    print(f"\n最近 {days} 天（{len(rows)} 条）\n" + "-" * 74)
    print(f"{'发布日期':<12}{'标题':<22}{'播放':>7}{'完播':>7}{'点赞':>6}{'收益':>7}")
    print("-" * 74)
    for r in rows:
        t = title_of(r["id"]) or r["id"]
        if len(t) > 20:
            t = t[:19] + "…"
        print(f"{r['day']:<12}{t:<22}{r['views']:>7}{r['finish']*100:>6.0f}%"
              f"{r['likes']:>6}{r['income']:>7.2f}")
    print("-" * 74)

    fins = [r["finish"] for r in rows if r["finish"]]
    views = [r["views"] for r in rows if r["views"]]
    if fins:
        avg = sum(fins) / len(fins)
        print(f"平均完播率 {avg*100:.1f}%　总播放 {sum(views)}　总收益 {sum(r['income'] for r in rows):.2f}")
        best = max(rows, key=lambda r: r["finish"])
        worst = min(rows, key=lambda r: r["finish"])
        print(f"最好：{best['id']}（{best['finish']*100:.0f}%）　最差：{worst['id']}（{worst['finish']*100:.0f}%）")
        if len(fins) >= 5:
            print(f"\n判断口径：连续 3 条低于均值 50%（<{avg*0.5*100:.0f}%）→ 换开头模板，别硬发。")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", help="job_id（和发布台账里的一致）")
    ap.add_argument("--views", type=int, default=0, help="展现/播放量")
    ap.add_argument("--plays", type=int, default=0, help="有效播放（可选）")
    ap.add_argument("--finish", type=float, default=None, help="完播率，0~1 的小数，如 0.28")
    ap.add_argument("--likes", type=int, default=0)
    ap.add_argument("--comments", type=int, default=0)
    ap.add_argument("--fans", type=int, default=0, help="涨粉")
    ap.add_argument("--income", type=float, default=0, help="收益（元）")
    ap.add_argument("--day", help="日期 YYYY-MM-DD，默认今天")
    ap.add_argument("--pending", action="store_true", help="列出还没录数据的已发布作品")
    ap.add_argument("--report", action="store_true", help="看最近 N 天")
    ap.add_argument("--days", type=int, default=14)
    a = ap.parse_args()

    if a.pending:
        return cmd_pending()
    if a.report:
        return cmd_report(a.days)
    if not a.id:
        ap.print_help()
        return 0
    return cmd_record(a)


if __name__ == "__main__":
    sys.exit(main())

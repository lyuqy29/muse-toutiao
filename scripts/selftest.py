"""闸门自测：证明这套规则真的会拦人，而不是"总是通过"。

用法：python selftest.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checks import check_title, gate, ngram_overlap, novelty_ratio  # noqa: E402

for _s in (sys.stdout, sys.stderr):          # 控制台默认 cp1252，中文会直接抛错
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # pragma: no cover
        pass

SRC = ("机构数据显示多个重点城市二手房挂牌量同比上升，部分业主为成交主动下调报价，"
       "成交周期拉长，买家议价空间扩大。")

COPY = {  # 换皮搬运：结构没变、句子照抄
    "title": "多城二手房挂牌量创新高，业主开始主动降价",
    "hook": "机构数据显示多个重点城市二手房挂牌量同比上升。",
    "ai_disclosure": True,
    "scenes": [
        {"kind": "hook", "title": "多个重点城市二手房挂牌量同比上升",
         "body": "部分业主为成交主动下调报价", "voice": "成交周期拉长，买家议价空间扩大。"},
        {"kind": "point", "title": "挂牌量上升", "body": "业主主动降价", "voice": "同上。"},
        {"kind": "cta", "title": "关注我", "body": "更多楼市数据", "voice": "关注我。"},
    ],
}

REWRITE = {  # 真改写：换结构、换案例、加观点
    "title": "同一小区差47万，中介不会先告诉你",
    "hook": "同一个小区，两套房子，挂牌价差了47万。",
    "ai_disclosure": True,
    "scenes": [
        {"kind": "hook", "title": "同一小区差47万", "body": "这不是个例",
         "voice": "同一个小区，两套房子，挂牌价差了四十七万。"},
        {"kind": "point", "title": "先查它降过几次价", "body": "调价记录比口头报价有用",
         "voice": "第一步，别问现在多少钱，先查它降过几次价。"},
        {"kind": "point", "title": "再看同户型近30天成交", "body": "成交价才是市场",
         "voice": "第二步，看同户型近三十天的真实成交。"},
        {"kind": "cta", "title": "评论区留小区名", "body": "我帮你算差价",
         "voice": "把你的小区名字留在评论区。"},
    ],
}

FAILS = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global FAILS
    mark = "PASS" if cond else "FAIL"
    if not cond:
        FAILS += 1
    print(f"[{mark}] {name}" + (f"  {detail}" if detail else ""))


def main() -> int:
    print("—— 文案指纹 ——")
    ov = ngram_overlap(SRC, COPY["title"] + COPY["hook"] + "".join(
        s["title"] + s["body"] + s["voice"] for s in COPY["scenes"]))
    check("换皮搬运应被识别（重合 >30%）", ov > 0.30, f"实测 {ov:.0%}")
    ok, problems = gate(SRC, COPY)
    check("搬运稿不能过闸门", not ok, "；".join(problems[:2]))

    ov2 = ngram_overlap(SRC, REWRITE["title"] + REWRITE["hook"] + "".join(
        s["title"] + s["body"] + s["voice"] for s in REWRITE["scenes"]))
    check("改写稿重合率应 <30%", ov2 < 0.30, f"实测 {ov2:.0%}")
    nov = novelty_ratio(SRC, REWRITE["title"] + REWRITE["hook"] + "".join(
        s["title"] + s["body"] + s["voice"] for s in REWRITE["scenes"]))
    check("改写稿新增内容应 ≥30%", nov >= 0.30, f"实测 {nov:.0%}")
    ok2, problems2 = gate(SRC, REWRITE)
    check("改写稿应过闸门", ok2, "；".join(problems2))

    print("—— 标题规则 ——")
    check("超 30 字符被拦", bool(check_title("这是一个非常非常长的标题" * 3)))
    check("标题党被拦", bool(check_title("震惊！房价竟然这样了！！")))
    check("正常标题放行", not check_title("同一小区差47万，中介不会先告诉你"))
    check("空标题被拦", bool(check_title("")))

    print("—— AI 标识 ——")
    no_flag = {**REWRITE, "ai_disclosure": False}
    ok3, problems3 = gate(SRC, no_flag)
    check("缺 AI 标识不能过", not ok3, "；".join(problems3))

    print()
    print(f"结果：{'全部通过' if FAILS == 0 else f'{FAILS} 项未通过'}")
    return 0 if FAILS == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

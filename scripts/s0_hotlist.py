"""S0 热榜采集。

真实链路已验证可用：头条热榜接口返回 JSON（50 条，含 Title / HotValue / Url）。
微博热搜对无 cookie 请求返回 403 —— 这正是"单源失败不阻塞"要处理的情况。

用法：
    python s0_hotlist.py            # 在线抓真数据（失败逐源回落 mock）
    python s0_hotlist.py --mock     # 直接用内置演示数据（离线/跑 demo 用）
    python s0_hotlist.py --limit 20
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DATA, log, now, write_json  # noqa: E402

TOUTIAO = "https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/122 Safari/537.36"}

# 垂类关键词：老年向账号的内容边界（映射不上的记 None，S1 会淘汰）
VERTICAL_MAP = {
    "反诈": ["诈骗", "反诈", "骗", "电话", "转账", "短信链接", "保健品", "听课", "免费领"],
    "养老": ["养老金", "退休", "养老", "社保", "医保", "高龄", "护理", "独居", "老年"],
    "民生": ["新规", "收费", "水电", "供暖", "公交", "老年卡", "办事", "窗口", "社区"],
    "健康生活": ["饮食", "睡眠", "走路", "锻炼", "作息", "护眼", "牙齿", "冬季", "三高"],
}

MOCK = {
    "items": [
        {"platform": "toutiao", "rank": 1, "title": "免费领鸡蛋的讲座，为什么总挑早上八点",
         "heat": 982000,
         "summary": "多地社区出现以免费礼品吸引老年人参加讲座的情况，讲座后往往转向推销保健品或所谓投资项目；警方提示此类活动存在诈骗风险，建议子女关注老人动向。",
         "url": "https://www.toutiao.com/", "vertical": "反诈", "src": "mock"},
        {"platform": "toutiao", "rank": 2, "title": "养老金资格认证不用跑大厅，手机上就能办",
         "heat": 761000,
         "summary": "多地人社部门开通线上领取养老金资格认证渠道，可通过当地人社 APP 或小程序完成人脸识别认证，行动不便的老人可申请上门服务。",
         "url": "https://www.toutiao.com/", "vertical": "养老", "src": "mock"},
        {"platform": "weibo", "rank": 3, "title": "社区食堂对老年人打折，怎么办卡",
         "heat": 640000,
         "summary": "部分城市社区食堂面向 60 岁以上老人提供助餐优惠，凭身份证或老年卡在社区登记即可办理，行动不便可申请送餐。",
         "url": "https://weibo.com/", "vertical": "民生", "src": "mock"},
    ],
    "fetched_at": "mock",
}


def infer_vertical(title: str) -> str | None:
    for vert, keys in VERTICAL_MAP.items():
        if any(k in title for k in keys):
            return vert
    return None


def fetch_json(url: str, timeout: float = 8.0) -> dict:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def parse_toutiao(payload: dict, limit: int) -> list[dict]:
    out = []
    for rank, it in enumerate(payload.get("data", [])[:limit], start=1):
        title = (it.get("Title") or "").strip()
        if not title:
            continue
        heat = it.get("HotValue") or it.get("HotValueNum") or 0
        try:
            heat = int(heat)
        except (TypeError, ValueError):
            heat = 0
        out.append({
            "platform": "toutiao",
            "rank": rank,
            "title": title,
            "heat": heat,
            "url": it.get("Url", ""),
            "label": it.get("Label"),
            "vertical": infer_vertical(title),
            "summary": "",              # 摘要需二次打开正文，交给 S1/人工或后续 article 抓取
            "src": "live",
        })
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mock", action="store_true", help="跳过网络，用内置演示数据")
    ap.add_argument("--limit", type=int, default=20)
    args = ap.parse_args()

    items: list[dict] = []
    source = "mock"
    if not args.mock:
        try:
            items = parse_toutiao(fetch_json(TOUTIAO), args.limit)
            source = "live"
            log.info("头条热榜拉取成功：%d 条（垂类可匹配 %d 条）", len(items),
                     sum(1 for i in items if i["vertical"]))
        except Exception as exc:                     # 单源失败不阻塞
            log.warning("头条热榜拉取失败：%s", str(exc)[:100])

    if not items:
        items = MOCK["items"]
        log.warning("回落内置演示数据（%d 条）——真实环境下应检查出口网络或换用 MUSE 云浏览器抓取", len(items))

    data = {"source": source, "fetched_at": now(), "items": items}
    path = write_json(DATA / "hot_items.json", data)
    dist: dict[str, int] = {}
    for i in items:
        dist[i["vertical"] or "其他"] = dist.get(i["vertical"] or "其他", 0) + 1
    log.info("S0 完成 → %s（%d 条，分布：%s）", path.name, len(items),
             "、".join(f"{k}{v}" for k, v in sorted(dist.items(), key=lambda x: -x[1])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

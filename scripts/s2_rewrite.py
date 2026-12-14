"""S2 二创脚本改写 → script.json（全流程唯一契约）。

改写四板斧：换结构、换视角、换论据、加观点。
本文件自带两个后端：
  1) llm   —— 配了 DSH_LLM_ENDPOINT / DSH_LLM_KEY 时走 OpenAI 兼容接口（生产用）
  2) template —— 确定性模板（默认，离线可跑，产出可直接进引擎）

无论哪个后端，产出都要过 checks.gate()，不过就重写（最多 --retries 次）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checks import content_text, gate, ngram_overlap, novelty_ratio  # noqa: E402
from common import DATA, log, now, read_json, write_json  # noqa: E402

SYSTEM = """你是今日头条的内容编辑。把一条资讯改写成 40 秒竖版口播脚本。
硬要求：
1) 不照抄原文句子，4-gram 重合必须 <30%，新增自己的观点与判断 ≥30%；
2) 结构：钩子(反常识) → 要点1 → 要点2 → 行动号召；
3) 口播用短句，单句不超过 20 字，适合 TTS 朗读；
4) 标题不超过 30 字符，不用夸张句式，不用感叹号结尾；
5) 只输出 JSON，字段：title, hook, scenes[{kind,kicker,title,body,voice}], tags。"""


def _post(endpoint: str, key: str, payload: dict) -> dict:
    req = urllib.request.Request(
        endpoint.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read())


def rewrite_with_llm(item: dict) -> dict:
    endpoint = os.environ["DSH_LLM_ENDPOINT"]
    key = os.environ.get("DSH_LLM_KEY", "")
    model = os.environ.get("DSH_LLM_MODEL", "deepseek-chat")
    user = json.dumps(
        {"标题": item["title"], "原文": item.get("summary", ""), "垂类": item.get("vertical")},
        ensure_ascii=False,
    )
    body = _post(endpoint, key, {
        "model": model,
        "temperature": 0.7,
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
        "response_format": {"type": "json_object"},
    })
    return json.loads(body["choices"][0]["message"]["content"])


# ------------------------------------------------------------ 确定性模板（离线）
# 老年向话术要点：称呼"您"、句子短、数字具体、不玩网络梗、结尾给"转发给家里人"这样的低门槛动作。
BANK = {
    "反诈": {
        "title": "免费领鸡蛋的讲座，为什么总挑早上八点",
        "hook": "免费领鸡蛋，还送盆送毛巾。这事儿为啥总在早上八点？",
        "points": [
            ("01", "先把你留下来",
             "送东西是让你不好意思走",
             "第一步，先把你留住。东西一送，您坐下了，后头的话就不好意思不听。"),
            ("02", "再让你登记电话",
             "电话一留，后面就是上门和推销",
             "第二步，让您登记电话。电话一留，后头就是没完没了的上门和推销。"),
        ],
        "cta": "转给爸妈看一眼",
        "cta_body": "他们可能正被这样请去听课",
        "cta_voice": "把这条转到家里人那个群里。爸妈可能正在被这样请去听课。",
        "opinion": "凡是先送东西再让您坐下的，八成不是好心",
    },
    "养老": {
        "title": "养老金资格认证，手机上就能办完",
        "hook": "养老金资格认证，不用再往大厅跑了。",
        "points": [
            ("01", "找对入口",
             "当地人社的 APP 或小程序，别在搜索里乱点",
             "第一步，找对入口。当地人社的 APP 或者小程序，别在搜索框里乱点。"),
            ("02", "人脸识别别戴帽子",
             "屋里亮一点，一次就能过",
             "第二步，人脸识别的时候别戴帽子，屋里亮一点，一次就能过。"),
        ],
        "cta": "办不下来的留言",
        "cta_body": "说说卡在哪一步，我帮您看",
        "cta_voice": "要是您那儿办不下来，在评论区说一声，说说卡在哪一步。",
        "opinion": "能自己在手机上办的事，别让别人拿您的身份证去办",
    },
    "民生": {
        "title": "社区食堂的老年价，怎么办卡",
        "hook": "社区食堂对六十岁以上有优惠，您办卡了吗？",
        "points": [
            ("01", "带身份证去社区登记",
             "不用托人，也不用交押金",
             "第一步，带上身份证去社区登记，不用托人，也不用交押金。"),
            ("02", "行动不便可申请送餐",
             "打个电话问社区就行",
             "第二步，行动不方便的，可以打电话问社区申请送餐。"),
        ],
        "cta": "问问你们社区有没有",
        "cta_body": "每个城市不一样，先问清楚再办",
        "cta_voice": "您先问问自己社区有没有这个政策，每个城市不一样。",
        "opinion": "政策在哪都能查，难的是有人肯替您跑一趟",
    },
    "健康生活": {
        "title": "冬天走路，这三件事别硬撑",
        "hook": "冬天出门走路，有三件事真别硬撑。",
        "points": [
            ("01", "别在天没亮就出门",
             "光线暗、路面滑，摔一下不值",
             "第一件，别天没亮就出门。光线暗，路面滑，摔一下不值当。"),
            ("02", "别空腹快走",
             "先喝口热水，慢慢走",
             "第二件，别空着肚子快走。先喝口热水，慢慢走。"),
        ],
        "cta": "转给老伴一起看",
        "cta_body": "两个人一起改，才改得动",
        "cta_voice": "转给老伴一起看，两个人一起改，才改得动。",
        "opinion": "养生不是加项目，是少犯错",
    },
}


def rewrite_with_template(item: dict) -> dict:
    vert = item.get("vertical") or "反诈"
    bank = BANK.get(vert, BANK["反诈"])
    scenes = [{
        "id": "s1", "kind": "hook", "kicker": "开场",
        "title": bank["hook"],
        "body": "身边这样的事不少，不止您一个人遇上",
        "voice": bank["hook"] + "身边这样的事不少。",
        "visual": {"source": "card", "prompt": None, "path": None},
    }]
    for idx, (kicker, t, b, v) in enumerate(bank["points"], start=2):
        scenes.append({
            "id": f"s{idx}", "kind": "point", "kicker": kicker, "title": t, "body": b,
            "voice": v,
            "visual": {"source": "muse_clip",
                       "prompt": f"{t}，晚年生活纪实空镜，自然光，室内暖调，无文字无真人正脸",
                       "path": None},
        })
    scenes.append({
        "id": f"s{len(scenes)+1}", "kind": "cta", "kicker": "结尾",
        "title": bank["cta"], "body": bank["cta_body"], "voice": bank["cta_voice"],
        "visual": {"source": "card", "prompt": None, "path": None},
    })
    return {
        "title": bank["title"],
        "hook": bank["hook"],
        "scenes": scenes,
        "tags": [f"#{vert}", "#老年生活", "#转给爸妈"],
        "opinion": bank["opinion"],
    }


def build(item: dict, retries: int = 3) -> dict | None:
    src = item["title"] + "。" + item.get("summary", "")
    job_id = "20261214_" + hashlib.md5(src.encode("utf-8")).hexdigest()[:4]
    mode = "llm" if os.environ.get("DSH_LLM_ENDPOINT") else "template"

    for attempt in range(1, retries + 1):
        raw = rewrite_with_llm(item) if mode == "llm" else rewrite_with_template(item)
        script = {
            "id": job_id,
            "account": "金鱼粑粑的杂七杂八",
            "track": "vertical",
            "audience": "senior",
            "title": raw["title"],
            "hook": raw["hook"],
            "opinion": raw.get("opinion", ""),
            "ai_disclosure": True,
            "scenes": raw["scenes"],
            "tags": raw["tags"],
            "source": {"title": item["title"], "summary": item.get("summary", "")},
            "rewrite_mode": mode,
            "generated_at": now(),
        }
        ok, problems = gate(src, script)
        body = content_text(script)
        log.info("S2 第 %d 次改写：4-gram 重合 %.0f%%，新增 %.0f%% → %s",
                 attempt, ngram_overlap(src, body) * 100,
                 novelty_ratio(src, body) * 100,
                 "通过" if ok else "打回")
        if ok:
            script["gate"] = {"passed": True, "problems": []}
            return script
        log.warning("  打回原因：%s", "；".join(problems))
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", type=int, default=0, help="用 picks.json 里的第几条")
    ap.add_argument("--retries", type=int, default=3)
    args = ap.parse_args()

    picks = read_json(DATA / "picks.json", {"picks": []})["picks"]
    if not picks:
        log.error("没有选题，先跑 s0_hotlist.py / s1_pick.py")
        return 1
    item = picks[min(args.index, len(picks) - 1)]

    script = build(item, args.retries)
    if not script:
        log.error("S2 三次改写仍未过闸门，丢弃该选题（别为产量放宽阈值）")
        return 3

    path = write_json(DATA / f"script_{script['id']}.json", script)
    write_json(DATA / "script.json", script)
    log.info("S2 完成 → %s（%d 场景，标题 %d 字符）", path.name, len(script["scenes"]), len(script["title"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

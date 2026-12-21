"""S6 发布：按分发策略生成多平台发布包 + 清单，并做独特性/声明校验。

策略见 policy.py：
  竖版流量轨 → 只发头条、勾首发、不声明原创
  横版分成轨 → 头条+西瓜+抖音、不勾首发、声明原创

用法：
  python s6_publish.py                       # 出发布包（默认读 data/script.json）
  python s6_publish.py --script data/script_landscape.json
  python s6_publish.py --mark toutiao        # 人工发完后登记，触发冲突复查
  python s6_publish.py --live                # 保留给真自动化，当前刻意不实装
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import policy  # noqa: E402
from common import (DATA, OUT, PKG, distributions_of, ffmpeg_exe, log, now,  # noqa: E402
                    read_json, record_distribution, upsert_job, write_json)


def probe_duration(path: Path) -> float | None:
    """实测成片时长——策略里的'横版 ≥60 秒'要按真片子算，不能信 JSON 字段。"""
    if not path.exists():
        return None
    p = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(path)],
                       capture_output=True, text=True)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", p.stderr)
    if not m:
        return None
    h, mi, s = m.groups()
    return int(h) * 3600 + int(mi) * 60 + float(s)

BASE_STEPS = [
    ("1", "打开创作后台，确认登录态是**本账号本人**、右上角昵称正确", "无异地登录/安全验证", "截图"),
    ("2", "上传 `final.mp4`", "显示文件名 + 转码进度", "截图"),
    ("3", "等转码 100% 再填表，不提前操作", "无转码失败", "截图"),
    ("4", "标题框粘贴 `title.txt`——**先确认框里不是文件名**", "字数 {title_len}，≤30 字符", "截图"),
    ("5", "简介/描述：粘贴 `desc.txt`（**若页面没有简介框，跳过这步**）",
     "头条号后台的视频页经常没有简介字段；没有就跳过，别卡住", "截图"),
    ("5b", "话题：用页面的话题/分类控件加 `tags.txt` 里的标签；没有控件就发完到评论区置顶",
     "3~5 个且与内容相关（带无关话题词扣 10 分）", "截图"),
]
TAIL_STEPS = [
    ("9", "封面：上传 `cover.jpg`（首帧即封面，别用黑帧）", "无拉伸变形", "截图"),
    ("10", "定时：{schedule}", "时间在未来且避开 0:00–6:00", "截图"),
    ("11", "**停在确认页**，回传截图等人工点头", "—", "截图"),
]

CHANNEL_STEPS = {
    "toutiao": [
        ("6", "原创声明：**{original}**", "{original_note}", "截图"),
        ("7", "AI 内容声明：勾选“内容由 AI 生成”类选项", "已勾选", "截图"),
        ("8", "首发激励：**{first}**", "{first_note}", "截图"),
    ],
    "xigua": [
        ("6", "确认视频为**横版**且时长 ≥60 秒（中视频计划要求）", "播放页显示横屏", "截图"),
        ("7", "原创声明：**{original}**", "西瓜与头条同主体，声明口径一致", "截图"),
        ("8", "AI 内容声明：勾选对应选项", "已勾选", "截图"),
    ],
    "douyin": [
        ("6", "标题 + 话题，确认没有引导站外联系的表述", "话题 3~5 个", "截图"),
        ("7", "AI 内容声明：勾选“内容由 AI 生成”", "已勾选", "截图"),
        ("8", "发布设置：允许评论、关闭“保存本地”可选（防搬运）", "设置符合预期", "截图"),
    ],
}

ORDER_DOC = """# 发布顺序与冲突说明

本作品的分发计划：

{plan}

## 为什么是这个顺序
- **先头条**：推荐量起得最早，评论区种子也在这儿，后两个平台可以复用已验证的标题。
- **再西瓜**：三端里最看重"横版 + 时长"，是分成主战场。
- **最后抖音**：审核最快，留到最后补发，避免三端同时出问题。

## 三条不要做
1. **不要勾首发**（本作品三端分发）——首发要求 72 小时内只在头条发布，勾了就是自相矛盾，
   非原创非首发每篇扣 5 分，30 天内上限 50 分。
2. **不要在 72 小时内把同一条内容发到计划外的第四个平台**（视频号、小红书、B 站）。
3. **不要三端用同一个标题字不改**——同一主体同一素材，标题完全一致会被判重复分发；改开头 5 个字即可。

## 发布后
回来执行一次登记，让台账知道这条已经出街：

```powershell
python s6_publish.py --script {script} --mark toutiao
python s6_publish.py --script {script} --mark xigua
python s6_publish.py --script {script} --mark douyin
```
"""


def render_checklist(script: dict, p: dict, channel: str) -> str:
    declare_first = p["declare_first"]
    original = "勾选（须含自有实拍）" if p["declare_original"] else "不勾选（AI 改编内容不满足自有版权）"
    original_note = (
        "先确认这条片子里真的有你自己拍的镜头；没有实拍就取消勾选，否则是虚假声明。"
        if p["declare_original"] else
        "AI 改编内容不满足'自有版权/授权/独家授权'，勾原创属于虚假声明，会扣分。"
    )
    first_note = (
        "勾选后 72 小时内不得在其他平台发布本条。"
        if declare_first else
        "三端分发，勾首发会与中视频伙伴计划冲突，务必不勾。"
    )
    rows = BASE_STEPS + CHANNEL_STEPS[channel] + TAIL_STEPS
    kw = dict(
        title_len=len(script.get("title", "")),
        schedule="次日 07:30（±40 分钟抖动）",
        original=original, original_note=original_note,
        first="勾选" if declare_first else "不勾选", first_note=first_note,
    )
    body = "\n".join(
        "| {} | {} | {} | {} |".format(
            n, text.format(**kw), expect.format(**kw), proof)
        for n, text, expect, proof in rows)

    return f"""# 发布清单 · {policy.CHANNEL_NAMES[channel]}

> 账号：{script['account']}　job：{script['id']}　轨道：{script.get('track')}
> 铁律：**任何一步与预期不符，立即停止并转人工。不要重试超过 2 次。**

| # | 动作 | 预期结果 | 自证 |
|---|------|----------|------|
{body}

## 声明口径
{chr(10).join('- ' + l for l in policy.summary_lines(script))}

## 异常处理
- 出现滑块/短信验证 → 停，人工处理，**不要**尝试绕过。
- 上传后长时间无进度 → 刷新一次即止，别连续刷新。
- 提示"内容重复/低质" → 停发，回 S2 换选题或重写，不要改标题硬发。
"""


def video_for(script: dict) -> tuple[Path, Path]:
    """按轨道取成片。

    优先用归档 `out/archive/<job_id>.mp4`——那是这条片子渲染时的副本，
    不会被下一次渲染覆盖。没有归档时退回 out/final.mp4 并告警（它可能是别的内容）。
    """
    archived = OUT / "archive" / f"{script['id']}.mp4"
    if archived.exists():
        return archived, Path("")
    if script.get("track") == "landscape":
        v = OUT / "final_landscape.mp4"
        if v.exists():
            return v, Path("")
    v = OUT / "final.mp4"
    log.warning("没有归档 out/archive/%s.mp4，回退用 %s（请确认它就是这条片子）",
                script["id"], v.name)
    return v, Path("")


def make_cover(video: Path, dst: Path, at: float = 1.0, job_id: str | None = None) -> Path:
    """确定封面。优先级：

    1) 归档旁的分镜卡封面 `out/archive/<id>.cover.jpg` —— 无字幕、无水印、2 倍下采样，最干净
    2) 成片同目录的同名 `.cover.jpg`（compose 直接产出时）
    3) 从成片抽帧兜底（老片子没有分镜卡封面时走这条）

    历史坑：更早的版本直接复制共享的 out/cover.jpg，导致多个包共用一张封面。
    """
    import uuid

    from PIL import Image, ImageStat

    # 1) / 2) 分镜卡封面
    cands = []
    if job_id:
        cands.append(OUT / "archive" / f"{job_id}.cover.jpg")
    cands.append(video.with_suffix(".cover.jpg"))
    for c in cands:
        if c.exists() and c.stat().st_size > 1024:
            shutil.copy2(c, dst)
            log.info("封面：分镜卡（无字幕）%s", c.name)
            return dst

    # 3) 抽帧兜底
    tmpdir = OUT / ".cover_tmp"
    tmpdir.mkdir(parents=True, exist_ok=True)
    for t in (at, at + 0.6, at + 1.2, 0.4):
        tmp = tmpdir / ("%s.jpg" % uuid.uuid4().hex[:8])
        r = subprocess.run([ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error",
                            "-ss", "%.2f" % t, "-i", str(video), "-frames:v", "1",
                            "-update", "1", "-q:v", "3", str(tmp)],
                           capture_output=True)
        if r.returncode == 0 and tmp.exists():
            mean = ImageStat.Stat(Image.open(tmp).convert("L")).mean[0]
            if mean > 18:                      # 太暗（淡入/过渡帧）就换个时间点
                shutil.copy2(tmp, dst)
                tmp.unlink(missing_ok=True)
                log.info("封面：抽帧 %.1fs（亮度 %.0f，无分镜卡封面）", t, mean)
                return dst
            tmp.unlink(missing_ok=True)
    log.warning("封面：抽帧失败，沿用旧文件（如果有）")
    return dst


def build(script: dict) -> Path:
    p = policy.plan(script)
    video, _cover = video_for(script)
    if not video.exists():
        raise FileNotFoundError(f"缺少成片 {video}，先跑 engine/compose.py")

    dst = PKG / f"{script['account']}_{script['id']}"
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(video, dst / "final.mp4")
    make_cover(video, dst / "cover.jpg", job_id=script["id"])   # 分镜卡优先，抽帧兜底
    (dst / "title.txt").write_text(script["title"], encoding="utf-8")
    (dst / "desc.txt").write_text(
        (script.get("hook") or "") + "\n\n" + (script.get("opinion") or "") + "\n\n内容由 AI 辅助生成。",
        encoding="utf-8")
    (dst / "tags.txt").write_text(" ".join(script.get("tags", [])), encoding="utf-8")

    for ch in p["order"]:
        d = dst / f"channel_{ch}"
        d.mkdir(exist_ok=True)
        (d / "checklist.md").write_text(render_checklist(script, p, ch), encoding="utf-8")

    (dst / "PUBLISH_ORDER.md").write_text(
        ORDER_DOC.format(
            plan="\n".join("- " + l for l in policy.summary_lines(script)),
            script=f"data/script_{script['id']}.json"),
        encoding="utf-8")

    write_json(dst / "meta.json", {
        "job_id": script["id"], "account": script["account"],
        "track": script.get("track"), "channels": p["order"],
        "declare_first": p["declare_first"], "declare_original": p["declare_original"],
        "ai_disclosure": script.get("ai_disclosure", False),
        "owned_footage": script.get("owned_footage", []),
        "title": script["title"], "tags": script.get("tags", []),
    })
    return dst


def resolve_mark_target(args):
    """登记时到底记哪一条？

    优先级：--script > --id > 最新渲染的归档。
    以前默认读 data/script.json，那是 run_pipeline 才会写的文件；
    直接调 compose 渲染时它不会更新，于是 --mark 会静默登记到几天前的旧片上。
    """
    if args.script:
        p = Path(args.script)
        return read_json(p), f"--script {p.name}"

    if args.id:
        for p in sorted(DATA.glob("script*.json")):
            d = read_json(p)
            if d and d.get("id") == args.id:
                return d, f"--id 命中 {p.name}"
        return {"id": args.id, "track": "vertical", "title": "（台账直登，无对应分镜）"}, "--id"

    arch = sorted((OUT / "archive").glob("*.mp4"), key=lambda x: x.stat().st_mtime)
    if not arch:
        return None, ""
    jid = arch[-1].stem
    for p in sorted(DATA.glob("script*.json")):
        d = read_json(p)
        if d and d.get("id") == jid:
            return d, f"最新渲染 {arch[-1].name} → {p.name}"
    return {"id": jid, "track": "vertical", "title": "（未找到对应分镜）"}, \
        f"最新渲染 {arch[-1].name}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", default=None, help="分镜 JSON（默认 data/script.json）")
    ap.add_argument("--live", action="store_true", help="真正提交（默认只出发布包）")
    ap.add_argument("--mark", default=None,
                    help="登记某平台已发布：toutiao|xigua|douyin（会触发冲突复查）")
    ap.add_argument("--force", action="store_true", help="无视重复发布检测（慎用）")
    ap.add_argument("--first", dest="declared_first", action="store_true", default=None,
                    help="登记时注明：勾了首发")
    ap.add_argument("--no-first", dest="declared_first", action="store_false",
                    help="登记时注明：没勾首发")
    ap.add_argument("--original", dest="declared_original", action="store_true", default=None,
                    help="登记时注明：勾了原创")
    ap.add_argument("--no-original", dest="declared_original", action="store_false",
                    help="登记时注明：没勾原创")
    ap.add_argument("--at", default=None,
                    help="登记时指定真实发布时间 'YYYY-MM-DD HH:MM:SS'（72h 独家按它算）")
    ap.add_argument("--id", default=None, help="按 job_id 登记（--mark 时用）")
    ap.add_argument("--yes", action="store_true", help="跳过登记确认（非交互环境必加）")
    args = ap.parse_args()

    script = None
    if args.mark:
        script, source = resolve_mark_target(args)
        if script is None:
            log.error("要登记哪一条？自动识别失败。请加 --script <分镜> 或 --id <job_id>")
            return 2
        log.info("登记对象：%s《%s》　来源：%s",
                 script["id"], script.get("title", ""), source)
        if not args.yes and sys.stdin.isatty():
            if input("确认这条已经发布到头条？输入 y 继续 > ").strip().lower() != "y":
                log.info("已取消，未写入台账")
                return 1
        elif not args.yes:
            log.warning("非交互环境且没加 --yes，跳过确认直接登记")

    if script is None:
        script = read_json(Path(args.script) if args.script else DATA / "script.json")
    if not script:
        log.error("没有 script.json，先跑 s2_rewrite.py")
        return 1

    # 用实测时长覆盖（策略里的 60 秒门槛必须按真片子判）
    dur = probe_duration(video_for(script)[0])
    if dur:
        script["duration"] = round(dur, 2)

    # 登记模式：只更新台账，顺便复查冲突
    if args.mark:
        ch = args.mark
        p = policy.plan(script)
        # 没显式指定就按策略默认值记（竖版：勾首发、不勾原创；横版：反之）
        first = p["declare_first"] if args.declared_first is None else args.declared_first
        original = p["declare_original"] if args.declared_original is None else args.declared_original
        # 重复登记时保留首次发布时间（72h 独家要从真正的发布时刻算），除非显式 --at
        existing = {d["channel"]: d for d in distributions_of(script["id"])}
        stamp = args.at or existing.get(ch, {}).get("published_at") or now()
        record_distribution(script["id"], ch, published_at=stamp,
                            declared_first=first, declared_original=original)
        dists = distributions_of(script["id"])
        problems = policy.check(script, dists)
        if existing.get(ch):
            log.warning("这条 %s 之前已登记过，本次只更新声明字段（发布时间保留 %s）",
                        script["id"], stamp)
        log.info("已登记：%s @ %s（累计 %d 个平台）｜首发=%s 原创=%s",
                 script["id"], policy.CHANNEL_NAMES.get(ch, ch), len(dists),
                 "勾" if first else "未勾", "勾" if original else "未勾")
        if problems:
            for x in problems:
                log.error("冲突：%s", x)
            upsert_job(script["id"], script["account"], "s6", "blocked",
                       track=script.get("track", "vertical"), fail_reason="; ".join(problems))
            return 3
        log.info("复查通过，无冲突")
        return 0

    # 重复发布防护：这条已经登记过发布记录，就不许再出包（重复发布＝流量作弊）
    history = distributions_of(script["id"])
    if history and not args.force:
        log.error("这条已经发过：%s（%s）", script["id"],
                  "、".join(f"{policy.CHANNEL_NAMES.get(d['channel'], d['channel'])}@{d['published_at']}"
                            for d in history))
        log.error("重复发布会被判流量作弊。确要再发请加 --force，或换一条选题（--index）。")
        return 4

    # 发布前校验
    problems = policy.check(script, history)
    if problems:
        for x in problems:
            log.error("策略冲突：%s", x)
        upsert_job(script["id"], script["account"], "s6", "blocked",
                   track=script.get("track", "vertical"), fail_reason="; ".join(problems))
        return 3

    dst = build(script)
    p = policy.plan(script)
    log.info("发布包 → %s", dst)
    for line in policy.summary_lines(script):
        log.info("  %s", line)

    if args.live:
        import os
        if os.environ.get("TOUTIAO_PUBLISH") != "1":
            log.error("拒绝执行：未设置 TOUTIAO_PUBLISH=1")
            return 2
        try:
            import playwright  # noqa: F401
        except ImportError:
            log.error("拒绝执行：未安装 playwright；且必须用本机固定 IP 的 profile，"
                      "不要用境外云浏览器登录头条后台")
            return 2
        log.error("live 模式未实装——请把 channel_*/checklist.md 翻成 playwright 步骤，"
                  "并在最后一步保留人工确认。")
        return 2

    log.info("S6 完成（dry-run）：%d 个平台的清单已就绪，按 PUBLISH_ORDER.md 的顺序执行",
             len(p["order"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

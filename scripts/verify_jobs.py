#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""机器核验（由本站脚本自动执行，非人工、非招聘方确认）：
打开岗位原文链接，实际读取正文，核对 HTTP 状态 / 官方域名 / 岗位名命中 /
正文中出现的发布日期和截止日期。读不到的字段一律不作为核验通过。

写回 jobs.json 每个岗位的 verify 字段（保留原始 verification 来源标记不改）：
  verify.result: verified | unverified | not-checked
  verify.at: 核验日期
  verify.evidence: 证据 URL（最终跳转地址）
  verify.host / verify.http / verify.titleHit
  verify.deadlinesInBody / verify.publishedInBody / verify.deadlineConfirmed
  verify.reason: 未通过原因

用法：
  python scripts/verify_jobs.py            # 核验所有"有截止日"或"官方已核对"的岗位
  python scripts/verify_jobs.py --all      # 核验全部有 URL 的岗位（耗时较长）
  python scripts/verify_jobs.py --limit N  # 本轮最多核验 N 条（分批，配合增量）
"""
import html, json, os, re, ssl, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CST = timezone(timedelta(hours=8))
JOBS = os.path.join(BASE, "data", "jobs.json")
OUT = os.path.join(BASE, "data", "verify-report.json")
CTX = ssl.create_default_context(); CTX.check_hostname = False; CTX.verify_mode = ssl.CERT_NONE
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=CTX))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

DATE = re.compile(r"(20\d{2})[-年./](\d{1,2})[-月./](\d{1,2})")
DEADLINE_KW = re.compile(r"(?:截[止至]|报名(?:时间|截止)|截止时间|报名截止|受理截止)[^\n。；]{0,30}?(20\d{2})[-年./](\d{1,2})[-月./](\d{1,2})")


def now(): return datetime.now(CST).strftime("%Y-%m-%d")
def stamp(): return datetime.now(CST).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def fetch(url, timeout=18, limit=1500000):
    with OPENER.open(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        raw = r.read(limit)
        enc = "utf-8"
        m = re.search(rb'charset=["\']?([\w-]+)', raw[:3000], re.I)
        if m:
            enc = m.group(1).decode("ascii", "ignore")
        try: text = raw.decode(enc, "ignore")
        except LookupError: text = raw.decode("utf-8", "ignore")
        return r.status, r.geturl(), raw, text


def strip_tags(s):
    s = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", s, flags=re.I)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def official_host(url):
    host = urllib.parse.urlsplit(url).hostname or ""
    h = host.lower()
    edu = h.endswith(".edu.cn") or h.endswith(".edu") or h.endswith(".ac.cn")
    gov = h.endswith(".gov.cn") or h.endswith(".gov")
    org = h.endswith(".org.cn") or h.endswith(".org")
    return (edu or gov or org), host


def verify_one(j):
    url = j.get("url") or j.get("link") or ""
    title = j.get("title") or ""
    v = {"at": stamp(), "result": "unverified", "evidence": url, "reason": ""}
    if not url:
        v["result"] = "not-checked"; v["reason"] = "无原文链接"; return v
    ok_host, host = official_host(url)
    v["host"] = host; v["officialHost"] = ok_host
    try:
        st, final, raw, page = fetch(url)
        v["http"] = st; v["evidence"] = final
        if st != 200:
            v["reason"] = "HTTP %s" % st; return v
        body = strip_tags(page)
        v["bodyLen"] = len(body)
        core = re.split(r"[·（(]", title)[0].strip()
        core = re.sub(r"\s+", "", core)
        hit = bool(core) and (core in re.sub(r"\s+", "", body))
        v["titleHit"] = hit
        dls = sorted(set("%04d-%02d-%02d" % (int(a), int(b), int(c))
                         for a, b, c in DEADLINE_KW.findall(body)))
        dates = sorted(set("%04d-%02d-%02d" % (int(a), int(b), int(c))
                           for a, b, c in DATE.findall(body)))
        v["deadlinesInBody"] = dls[:10]
        v["publishedInBody"] = dates[:10]
        claimed = j.get("deadline") or ""
        v["deadlineConfirmed"] = bool(claimed and claimed in dls)
        # 只有正文出现"截止"类明确表述才采信截止日期；否则不采信（原文没写就不编）
        if dls:
            v["verifiedDeadline"] = dls[-1]  # 取最晚的明确截止日
        # 发布日期只在正文有"发布/发表时间"明确表述时采信，不用任意日期猜测
        PUB_KW = re.compile(r"(?:发布(?:日期|时间)?|发表(?:日期|时间)?|发布时间)[：:\s]{0,4}(20\d{2})[-年./](\d{1,2})[-月./](\d{1,2})")
        pub = sorted(set("%04d-%02d-%02d" % (int(a), int(b), int(c)) for a, b, c in PUB_KW.findall(body)))
        if pub:
            v["verifiedPublished"] = pub[0]
        v["pubCandidateDates"] = dates[:10]  # 仅供人工参考，不作为发布日期写入
        if ok_host and hit:
            v["result"] = "verified"
            v["reason"] = "官网原文命中岗位名"
        else:
            bits = []
            if not ok_host: bits.append("非官方域名")
            if not hit: bits.append("正文未命中岗位名")
            v["reason"] = "、".join(bits)
    except Exception as e:
        v["reason"] = type(e).__name__ + ":" + str(e)[:100]
    return v


def main():
    args = sys.argv[1:]
    all_mode = "--all" in args
    limit = 0
    if "--limit" in args:
        try: limit = int(args[args.index("--limit") + 1])
        except Exception: limit = 0

    jobs = json.load(open(JOBS, encoding="utf-8"))
    for j in jobs:
        j.setdefault("verify", {"result": "not-checked", "reason": "本轮未纳入核验"})
    if all_mode:
        targets = [j for j in jobs if j.get("url") or j.get("link")]
    else:
        # 默认：有截止日（影响在招判断）或标称官方已核对的岗位
        targets = [j for j in jobs if j.get("deadline") or j.get("verification") == "官方已核对"]
    # 默认只核验尚未核验过的（增量）；--all 强制重核验全部（用于周期性刷新）
    if all_mode:
        # 全量模式按上次核验时间升序，最久未核验的优先，配合 --limit 实现轮转覆盖
        todo = sorted(targets, key=lambda j: (j.get("verify") or {}).get("at") or "")
    else:
        todo = [j for j in targets if (j.get("verify") or {}).get("result") in (None, "not-checked")]
    if limit: todo = todo[:limit]
    print("待核验 %d 条 / 目标 %d 条 / 全库 %d 条" % (len(todo), len(targets), len(jobs)))

    t0 = time.time(); done = 0
    results = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(verify_one, j): j for j in todo}
        for fut in as_completed(futs):
            j = futs[fut]
            try: v = fut.result()
            except Exception as e: v = {"result": "unverified", "reason": "线程异常:" + str(e)[:60], "at": stamp()}
            j["verify"] = v
            results.append({"id": j.get("id"), "title": j.get("title"), "url": j.get("url") or j.get("link"),
                            "claimedDeadline": j.get("deadline"), **v})
            done += 1
            if done % 50 == 0 or done == len(todo):
                print("  已核验 %d/%d 用时 %.0fs" % (done, len(todo), time.time() - t0))

    verified = [r for r in results if r["result"] == "verified"]
    dl_conf = [r for r in results if r.get("deadlineConfirmed")]
    print("本轮核验通过 %d / %d；截止日期正文确认 %d" % (len(verified), len(results), len(dl_conf)))

    # 写回岗位库：保留 verification 来源标记，只更新 verify 字段与正文确认的日期
    for j in jobs:
        v = j.get("verify") or {}
        if v.get("result") != "verified":
            continue  # 未核验通过的岗位不动其日期，避免误改
        if v.get("verifiedDeadline"):
            j["deadlineVerified"] = v["verifiedDeadline"]
            j["deadline"] = v["verifiedDeadline"]
            j["deadlineSource"] = "官网原文明确截止日期"
        else:
            # 核验通过但原文没写明确截止日期：清空无依据的旧日期，不编造
            if j.get("deadline"):
                j["deadlineClearedReason"] = "原文未写明截止日期，原值无依据已清空"
            j["deadline"] = ""
            j["deadlineSource"] = "原文未写明截止日期"
        if v.get("verifiedPublished"):
            j["published"] = v["verifiedPublished"]
            j["publishedVerified"] = v["verifiedPublished"]
    json.dump(jobs, open(JOBS, "w", encoding="utf-8"), ensure_ascii=False)
    prev = {}
    if os.path.exists(OUT):
        try: prev = json.load(open(OUT, encoding="utf-8"))
        except Exception: prev = {}
    all_results = prev.get("items", []) + results
    json.dump({"updated": stamp(), "lastRunChecked": len(results), "verifiedRun": len(verified),
               "deadlineConfirmedRun": len(dl_conf), "totalVerified": sum(1 for j in jobs if (j.get("verify") or {}).get("result") == "verified"),
               "items": all_results[-20000:]},
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False)
    print("用时 %.0fs" % (time.time() - t0))


if __name__ == "__main__":
    main()

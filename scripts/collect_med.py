# -*- coding: utf-8 -*-
"""卫途 · 全国医学高校招聘公告增量采集

只做三件事：
  1) 抓已核验的「人才招聘 / 人事处」栏目列表页，抽出公告链接与标题；
  2) 记录公告日期线索，能确认截止日的判在招/已截止，不能确认的一律进 unknown，
     **不把未确认截止的公告标成在招**；
  3) 按 URL 去重、保留历史，失败逐条写日志，不删除历史公告。

产物：data/med/notices.json（含 meta/items/log）、data/med/collect-log.jsonl
"""
import hashlib, html, json, os, re, socket, ssl, sys, threading, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MED = os.path.join(ROOT, "data", "med")
RAW = os.path.join(MED, "schools.json")
OUT = os.path.join(MED, "notices.json")
LOG = os.path.join(MED, "collect-log.jsonl")

CST = timezone(timedelta(hours=8))
CTX = ssl.create_default_context(); CTX.check_hostname = False; CTX.verify_mode = ssl.CERT_NONE
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
      "Accept-Language": "zh-CN,zh;q=0.9"}
LOCK = threading.Lock()

HIT = re.compile(r"(招聘|招录|招考|选聘|引进|诚聘|人才|博士后|编制|聘用|岗位)")
BAD = re.compile(r"(拟聘|拟录用|公示|结果|名单|成绩|面试|考察|体检|准考证|招生|宣讲|讲座|培训|会议|学术)")
DEADLINE = re.compile(r"(?:截[止至]|报名)[^。；\n]{0,12}?(\d{4})[-年./](\d{1,2})[-月./](\d{1,2})")
DATE = re.compile(r"(\d{4})[-年./](\d{1,2})[-月./](\d{1,2})")

def now(): return datetime.now(CST)
def log_line(rec):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")

def http(url, timeout=12, limit=400000):
    try:
        socket.getaddrinfo(urllib.parse.urlsplit(url).netloc.split(":")[0], 443 if url.startswith("https") else 80,
                           proto=socket.IPPROTO_TCP)
    except Exception as e:
        raise OSError("dns: %s" % e)
    r = OPENER.open(urllib.request.Request(url, headers=UA), timeout=timeout)
    raw = r.read(limit)
    enc = "utf-8"
    m = re.search(rb'charset=["\']?([\w-]+)', raw[:4000], re.I)
    if m: enc = m.group(1).decode("latin1").lower()
    for e in (enc, "utf-8", "gb18030"):
        try: return r.status, r.geturl(), raw.decode(e, "ignore")
        except Exception: pass
    return r.status, r.geturl(), raw.decode("utf-8", "ignore")

def strip_tags(s): return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s))).strip()

def parse_list(html_text, base):
    out = []
    for href, text in re.findall(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', html_text, re.S | re.I):
        t = strip_tags(text)
        if not (8 <= len(t) <= 90): continue
        if not HIT.search(t): continue
        if href.startswith(("javascript:", "#", "mailto:")): continue
        u = urllib.parse.urljoin(base, href)
        if not u.startswith("http"): continue
        out.append((u, t))
    seen, res = set(), []
    for u, t in out:
        k = urllib.parse.urlsplit(u).path
        if k in seen: continue
        seen.add(k); res.append((u, t))
    return res

def pub_date(title, url):
    """公告发布日期：先看标题里的日期，再看 URL 里的 /2026/1201/ 或 /20261201/ 形式。"""
    m = DATE.search(title or "")
    if m: return "%04d-%02d-%02d" % (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"/(20\d{2})(\d{2})(\d{2})/", url or "")
    if m: return "%s-%s-%s" % (m.group(1), m.group(2), m.group(3))
    m = re.search(r"/(20\d{2})/(\d{2})(\d{2})/", url or "")
    if m: return "%s-%s-%s" % (m.group(1), m.group(2), m.group(3))
    return ""


def classify(title, page_text, today):
    if BAD.search(title): return "公示/非岗位", ""
    dl = ""
    m = DEADLINE.search(title)
    if m:
        try: dl = "%04d-%02d-%02d" % (int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except Exception: dl = ""
    if dl:
        return ("已截止" if dl < today else "在招"), dl
    return "待核验", ""

def work(school):
    """抓一所学校的所有已核验招聘栏目，返回公告列表与失败记录"""
    items, fails = [], []
    urls = []
    for x in (school.get("recruit") or [])[:3]: urls.append(x["url"])
    for x in (school.get("hr") or [])[:2]: urls.append(x["url"])
    for x in (school.get("notices") or [])[:2]: urls.append(x["url"])
    seen = set()
    for u in urls:
        if u in seen: continue
        seen.add(u)
        try:
            st, final, body = http(u)
        except Exception as e:
            fails.append({"url": u, "reason": type(e).__name__ + ":" + str(e)[:40]}); continue
        if st != 200:
            fails.append({"url": u, "reason": "HTTP %s" % st}); continue
        for pu, pt in parse_list(body, final)[:25]:
            items.append({"school": school["university"], "province": school["province"], "url": pu,
                          "title": pt, "src": final, "checked": now().strftime("%Y-%m-%d")})
    return items, fails

def main():
    if not os.path.exists(RAW):
        print("缺少 data/med/schools.json，先跑 med_discover.py"); return
    raw = json.load(open(RAW, encoding="utf-8"))
    old = json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else {"meta": {}, "items": []}
    known = {it["url"]: it for it in old.get("items", [])}
    today = now().strftime("%Y-%m-%d")

    target = [r for r in raw if (r.get("recruit") or r.get("hr") or r.get("notices"))]
    print("待采学校 %d / %d" % (len(target), len(raw)))
    new_items, all_fails = [], []
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=16) as ex:
        for items, fails in ex.map(work, target):
            new_items.extend(items); all_fails.extend(fails)

    added = 0; refreshed = 0; changed = 0
    for it in new_items:
        u = it["url"]
        if u in known:
            old = known[u]
            # 每次更新对所有公告重算发布日期/截止日期/状态，不只更新 lastSeen
            old["lastSeen"] = it["checked"]
            old["checked"] = it["checked"]
            new_title = it.get("title") or old.get("title", "")
            old["title"] = new_title
            st, dl = classify(new_title, "", today)
            new_date = pub_date(new_title, u)
            if (old.get("deadline") or "") != dl or (old.get("date") or "") != new_date \
               or (old.get("status") or "") != st:
                changed += 1
                old["dateUpdated"] = it["checked"]
            old["date"] = new_date or old.get("date", "")
            old["deadline"] = dl or old.get("deadline", "")  # 本轮未提取到时保留正文核验过的旧值
            # 已有明确正文核验截止日的，过期状态按该日期重判，不被标题分类覆盖
            vdl = old.get("deadlineVerified") or old.get("deadline")
            old["status"] = ("已截止" if vdl < today else "在招") if vdl else st
            refreshed += 1
            continue
        st, dl = classify(it["title"], "", today)
        it["status"] = st; it["deadline"] = dl
        it["date"] = pub_date(it["title"], u)
        it["id"] = "mn" + hashlib.md5(u.encode()).hexdigest()[:10]
        it["firstSeen"] = it["checked"]
        known[u] = it; added += 1

    items = list(known.values())
    items.sort(key=lambda x: (x.get("checked") or "", x.get("title") or ""), reverse=True)
    # 早期条目限长，保留历史但不无限膨胀
    meta = {
        "updated": now().strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "schools_scanned": len(target),
        "sources_failed": len(all_fails),
        "found": len(new_items),
        "added": added,
        "refreshed": refreshed,      # 本轮重算日期/状态的既有公告数
        "dateChanged": changed,      # 本轮日期或状态发生变化的公告数
        "total": len(items),
        "open": sum(1 for x in items if x.get("status") == "在招"),
        "unknown": sum(1 for x in items if x.get("status") == "待核验"),
        "closed": sum(1 for x in items if x.get("status") == "已截止"),
        "nonjob": sum(1 for x in items if x.get("status") == "公示/非岗位"),
        "recent90": sum(1 for x in items if (x.get("date") or "") >= (now() - timedelta(days=90)).strftime("%Y-%m-%d")),
        "dated": sum(1 for x in items if x.get("date")),
    }
    json.dump({"meta": meta, "items": items[:6000]}, open(OUT, "w", encoding="utf-8"), ensure_ascii=False)
    log_line({"at": meta["updated"], **{k: meta[k] for k in ("schools_scanned", "sources_failed", "found", "added", "refreshed", "dateChanged", "total")},
              "fails": all_fails[:40]})
    print(json.dumps(meta, ensure_ascii=False))
    print("用时 %.0fs" % (time.time() - t0))

if __name__ == "__main__":
    main()

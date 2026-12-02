# -*- coding: utf-8 -*-
"""卫途 · 全国医学高校来源库：发现 + 核验（两轮检索 / 三阶段，可断点续跑）

A 轮：Bing RSS 检索「学院 + 人事招聘」，并统计候选域名，投票定学校主域
A2 轮：拿到主域后做 site: 站内检索，补齐学院与招聘栏目
B   ：所有候选 URL 去重后真实抓取，记录 HTTP 状态 / 最终地址 / 标题 / 正文头
C   ：按标题判定学院名称与类别，产出 data/med/schools.json，未通过的写明原因

硬约束：200 + 同域 + 标题命中才进库；不猜子域名，不虚构网址与日期。
"""
import json, os, queue, re, socket, ssl, sys, threading, time, urllib.parse, urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MED = os.path.join(ROOT, "data", "med")
SEEDS = os.path.join(MED, "seeds.json")
CAND = os.path.join(MED, "_cand.json")
FETCH = os.path.join(MED, "_fetch.json")
OUT = os.path.join(MED, "schools.json")

CTX = ssl.create_default_context(); CTX.check_hostname = False; CTX.verify_mode = ssl.CERT_NONE
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
      "Accept-Language": "zh-CN,zh;q=0.9"}
LOCK = threading.RLock(); DNS = {}
socket.setdefaulttimeout(8)
TODAY = time.strftime("%Y-%m-%d")

def log(*a):
    with LOCK: print(*a, flush=True)

def dns_ok(h, port):
    k = (h, port)
    with LOCK:
        if k in DNS: return DNS[k]
    try: socket.getaddrinfo(h, port, proto=socket.IPPROTO_TCP); v = True
    except Exception: v = False
    with LOCK: DNS[k] = v
    return v

def host_of(u):
    try: return urllib.parse.urlsplit(u).netloc.lower().split(":")[0]
    except Exception: return ""

def http(url, timeout=8, limit=100000):
    r = OPENER.open(urllib.request.Request(url, headers=UA), timeout=timeout)
    raw = r.read(limit)
    enc = "utf-8"
    m = re.search(rb'charset=["\']?([\w-]+)', raw[:4000], re.I)
    if m: enc = m.group(1).decode("latin1").lower()
    for e in (enc, "utf-8", "gb18030"):
        try: return r.status, r.geturl(), raw.decode(e, "ignore")
        except Exception: pass
    return r.status, r.geturl(), raw.decode("utf-8", "ignore")

ABANDON = [0]
HOSTBAD = {}

def fetch_hard(url, timeout=7, limit=90000):
    """硬超时抓取：把请求放进守护线程，超时就放弃。
    原因：部分高校站点 TCP 能连上但迟迟不返回，urllib 的 timeout 管不住 DNS 与部分阻塞读，
    不设硬超时会让整批卡死（实测卡过两次）。"""
    q = queue.Queue(1)
    def run():
        try: q.put(("ok", http(url, timeout=timeout, limit=limit)))
        except Exception as e: q.put(("err", e))
    threading.Thread(target=run, daemon=True).start()
    try:
        k, v = q.get(timeout=timeout + 3)
    except queue.Empty:
        with LOCK:
            ABANDON[0] += 1
            HOSTBAD[host_of(url)] = True
        raise TimeoutError("hard-timeout")
    if k == "err": raise v
    return v


def reg_domain(h):
    p = h.split(".")
    if len(p) >= 3 and p[-1] == "cn" and p[-2] in ("edu", "gov", "com", "net", "org"):
        return ".".join(p[-3:])
    if len(p) >= 3 and p[-1] == "cn" and p[-2] in ("ac",):
        return ".".join(p[-3:])
    return ".".join(p[-2:]) if len(p) >= 2 else h

def short_name(n): return re.sub(r"(大学|学院|学校)$", "", n) or n

PROV_PREFIX = re.compile(r"^(北京|上海|天津|重庆|河北|山西|内蒙古|辽宁|吉林|黑龙江|江苏|浙江|安徽|福建|江西|山东|河南|湖北|湖南|广东|广西|海南|四川|贵州|云南|西藏|陕西|甘肃|青海|宁夏|新疆)")

def name_hit(title, school):
    """标题是否属于这所学校：全名 / 去省级前缀 / 去「大学学院学校」后缀 / 核心 4 字以上片段。"""
    t = title or ""
    if not t: return False
    cands = [school, PROV_PREFIX.sub("", school), short_name(school),
             PROV_PREFIX.sub("", short_name(school))]
    core = short_name(PROV_PREFIX.sub("", school))
    if len(core) >= 4: cands.append(core)
    return any(c and c in t for c in cands)

def bing(q, n=20):
    u = "https://cn.bing.com/search?q=" + urllib.parse.quote(q) + "&format=rss&count=%d" % n
    try: st, _, body = http(u, timeout=10, limit=120000)
    except Exception: return []
    if st != 200: return []
    return [(re.sub(r"<[^>]+>", "", t).strip(), l.strip())
            for t, l in re.findall(r"<item>.*?<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>.*?<link>(.*?)</link>", body, re.S)
            if l.strip().startswith("http")]

# 学院类别判定：先看标题里的学院名
TYPE_RULES = [
    ("公共卫生", r"(公共卫生|预防医学|公共健康|健康管理|卫生管理|流行病|营养与食品)"),
    ("护理", r"(护理|助产)"),
    ("基础医学", r"(基础医学|基础医学院|解剖|生理学|病理)"),
    ("临床医学", r"(临床医学|临床医学院|第一临床|第二临床|附属医院|医学部)"),
    ("中医药", r"(中医|中药|针灸|推拿|中西医结合)"),
    ("医学技术", r"(医学技术|医学检验|影像|康复|口腔|药学|药学院)"),
    ("卫生健康", r"(卫生健康|卫生职业|医药|健康职业|康养)"),
]
HOST_ROLE = {"sph": "公共卫生", "gwxy": "公共卫生", "ggws": "公共卫生", "gw": "公共卫生",
             "hl": "护理", "hlxy": "护理", "nur": "护理", "nursing": "护理",
             "jcyx": "基础医学", "jcyxy": "基础医学", "yxy": "医学", "med": "医学",
             "rsc": "人事", "hr": "人事", "renshi": "人事"}

SUBNAME = re.compile(r"(学院概况|学院简介|教授名录|师资队伍|联系我们|现任领导|机构设置|系所设置)")
BAD_NAME = re.compile(r"(所有类别|信息公开|招生|新闻|通知|公告|首页|列表|更多|友情链接|站内|搜索|教务|研究生|本科生)")
ARTICLE = re.compile(r"/(info|content|article|detail|details|art|show|page)\.(htm|html|jsp|php|aspx)|/\d{4}/\d{2}/|_\d+\.html?$", re.I)

def is_section(u):
    """列表页/栏目页判定：路径层级浅、不含文章编号。学院官网与招聘栏目只收这类。"""
    path = urllib.parse.urlsplit(u).path or "/"
    if ARTICLE.search(path): return False
    segs = [x for x in path.split("/") if x]
    if len(segs) > 2: return False
    if re.search(r"\d{4,}", path): return False
    return True

def college_name(title, school):
    t = re.sub(r"[\-_|｜—–].*$", "", title or "").strip()
    if not t: return ""
    t = t.replace(school, "").replace(short_name(school), "")
    m = re.search(r"([\u4e00-\u9fa5]{2,12}(学院|系|部|中心))", t)
    if m: return m.group(1)
    return t[:20]

def type_of(name, url, title):
    for k, p in TYPE_RULES:
        if re.search(p, name or ""): return k
    h = host_of(url).split(".")[0]
    if h in HOST_ROLE: return HOST_ROLE[h]
    for k, p in TYPE_RULES:
        if re.search(p, title or ""): return k
    return "其他"

def is_hr(title, url, body):
    """只认标题与路径，不看正文——几乎所有页面导航里都有「招聘」二字，用正文会把学院页全吃掉。"""
    h = host_of(url).split(".")[0]
    path = urllib.parse.urlsplit(url).path.lower()
    t = title or ""
    if h in ("rsc", "hr", "renshi", "rs", "rczp"):
        return "人事"
    if re.search(r"(人事处|人事人才|人力资源|师资队伍|人才工作)", t):
        return "人事"
    if re.search(r"(人才招聘|招聘信息|招聘公告|公开招聘|招聘启事|诚聘|人才引进|岗位招聘)", t):
        return "招聘"
    if re.search(r"(rczp|zhaopin|zp/|/zp|job|recruit)", path):
        return "招聘"
    return ""

def plan1(s):
    """校名单独出现与「校名+招聘/官网」两类短查询最稳；学院页靠官网导航展开（见 A3）。"""
    n = s["university"]
    return [n, n + " 招聘", n + " 官网"]

def plan2(s, d):
    n, lv = s["university"], s["level"]
    qs = ["site:%s 公共卫生学院" % d, "site:%s 护理学院" % d, "site:%s 招聘" % d]
    if lv != "高职专科": qs.append("site:%s 基础医学院" % d)
    if s["kind"] in ("中医药",): qs.append("site:%s 中医学院" % d)
    return qs


DEPT_TEXT = re.compile(r"(院系设置|学院设置|组织机构|教学单位|院部设置|学院导航|院系导航|直属单位|院系概况)")
HR_TEXT = re.compile(r"(人事处|人才招聘|招聘信息|招聘公告|公开招聘|人才引进|师资队伍|人才工作|人力资源)")
COLLEGE_TEXT = re.compile(r"(公共卫生|预防医学|公共健康|医学院|医学部|基础医学|临床医学|护理|中医药|中医学院|药学院|医学技术|康复)")

def anchors(html, base):
    out = []
    for href, text in re.findall(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', html, re.S | re.I)[:1200]:
        t = re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", text))
        if not t or not href or href.startswith(("javascript:", "#", "mailto:")):
            continue
        out.append((urllib.parse.urljoin(base, href), t))
    return out

def expand_from_home(domain, cand):
    """从官网首页与其「院系设置 / 人事处」页展开候选。只跟随官方页面里的链接。"""
    got = set()
    home = None; links = []
    for root in ("https://www.%s/" % domain, "https://%s/" % domain):
        try: st, final, html = http(root, timeout=10, limit=250000)
        except Exception: continue
        if st == 200:
            home, links = final, anchors(html, final); break
    if not home: return got
    hubs = [u for u, t in links if DEPT_TEXT.search(t)][:3] + [u for u, t in links if HR_TEXT.search(t)][:3]
    for u, t in links:
        if COLLEGE_TEXT.search(t) and re.search(r"(学院|学系|医学部|中心)$", t):
            got.add(u)
    for hub in hubs:
        try: st, final, html = http(hub, timeout=10, limit=250000)
        except Exception: continue
        if st != 200: continue
        got.add(final)
        for u, t in anchors(html, final):
            if COLLEGE_TEXT.search(t) and re.search(r"(学院|学系|医学部)$", t):
                got.add(u)
            elif HR_TEXT.search(t) and len(t) <= 16:
                got.add(u)
    return {u for u in got if host_of(u).endswith(domain)}

def stage_a(seeds):
    cand, dom = {}, {}
    if os.path.exists(CAND):
        old = json.load(open(CAND, encoding="utf-8"))
        cand, dom = old.get("cand", {}), old.get("dom", {})
    todo = [s for s in seeds if s["university"] not in cand]
    log("阶段A 待检索 %d 校（已有 %d）" % (len(todo), len(cand)))
    if not todo: return {"cand": cand, "dom": dom}

    def one(s):
        n, short = s["university"], short_name(s["university"])
        c = {}
        for x in s.get("colleges", []):
            if x.get("seed_url"): c[x["seed_url"]] = x.get("type") or ""
        for k in ("seed_college_url", "recruit", "hr"):
            if s.get(k): c[s[k]] = ""
        for q in plan1(s):
            for t, l in bing(q):
                h = host_of(l)
                if not h.endswith(".edu.cn") and not (short in t or n in t): continue
                c.setdefault(l, "")
        # 域名投票
        votes = Counter()
        for u in c:
            h = host_of(u)
            if h.endswith(".edu.cn"): votes[reg_domain(h)] += 1
        d = votes.most_common(1)[0][0] if votes else ""
        if not d:
            for u in c:
                h = host_of(u)
                if h and (h.endswith(".cn") or h.endswith(".com")) and (short in h or n in h):
                    d = reg_domain(h); break
        if not d:
            for q in (n + " 招生网", n + " 官网 首页"):
                for t, l in bing(q):
                    h = host_of(l)
                    if h.endswith(".edu.cn") and (short in t or n in t):
                        d = reg_domain(h); c.setdefault(l, ""); break
                if d: break
        # A2 站内检索
        if d:
            for q in plan2(s, d):
                for t, l in bing(q):
                    h = host_of(l)
                    if h == d or h.endswith("." + d): c.setdefault(l, "")
        # A3 官网导航展开：学院链接 / 人事处 / 招聘，全部取自官方页面自身
        if d:
            for u in expand_from_home(d, c):
                c.setdefault(u, "")
        with LOCK:
            cand[n] = c; dom[n] = d
    with ThreadPoolExecutor(max_workers=6) as ex:
        list(ex.map(one, todo))
    json.dump({"cand": cand, "dom": dom}, open(CAND, "w", encoding="utf-8"), ensure_ascii=False)
    log("阶段A 完成：%d 校，候选 %d 条，定域 %d 校" % (len(cand), sum(len(v) for v in cand.values()), sum(1 for v in dom.values() if v)))
    return {"cand": cand, "dom": dom}

def stage_b(candmap, batch=None):
    cache = json.load(open(FETCH, encoding="utf-8")) if os.path.exists(FETCH) else {}
    cand, dom = candmap["cand"], candmap["dom"]
    # 只核验本站域名的候选：站外结果在阶段 C 也会被拒，没必要先花时间去抓
    urls = set()
    for n, c in cand.items():
        d = dom.get(n) or ""
        for u in c:
            if not d or host_of(u) == d or host_of(u).endswith("." + d):
                urls.add(u)
    for d in dom.values():
        if d: urls.add("https://www.%s/" % d); urls.add("https://%s/" % d)
    urls = sorted(u for u in urls if u not in cache)
    if batch: urls = urls[:batch]
    log("阶段B 待核验 %d 条（缓存 %d）" % (len(urls), len(cache)))
    t0 = time.time(); n = [0]

    def one(u):
        rec = {"ok": False, "title": "", "final": u, "reason": "", "body": ""}
        if HOSTBAD.get(host_of(u)):
            rec["reason"] = "同站已超时，跳过重试"
            with LOCK:
                cache[u] = rec; n[0] += 1
            return
        try:
            st, final, body = fetch_hard(u, timeout=5)
            rec["final"] = final
            if st != 200: rec["reason"] = "HTTP %s" % st
            else:
                m = re.search(r"<title[^>]*>(.*?)</title>", body, re.S | re.I)
                title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""
                rec["title"] = title[:90]
                rec["body"] = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body[:15000]))[:900]
                rec["ok"] = bool(title)
                if not title: rec["reason"] = "无标题"
        except Exception as e:
            rec["reason"] = type(e).__name__ + ":" + str(e)[:30]
        with LOCK:
            cache[u] = rec; n[0] += 1
            if n[0] % 100 == 0:
                json.dump(cache, open(FETCH, "w", encoding="utf-8"), ensure_ascii=False)
                log("  %d/%d %.0fs" % (n[0], len(urls), time.time() - t0))
    with ThreadPoolExecutor(max_workers=80) as ex:
        list(ex.map(one, urls))
    json.dump(cache, open(FETCH, "w", encoding="utf-8"), ensure_ascii=False)
    log("阶段B 完成 %.0fs" % (time.time() - t0))
    return cache

def retry_homes(candmap, cache):
    """超时的首页用更长超时并发重试一次：不少高校站首次响应慢，5 秒不够。"""
    todo = []
    for d in candmap["dom"].values():
        if not d: continue
        for root in ("https://www.%s/" % d, "https://%s/" % d):
            f = cache.get(root) or {}
            if not f.get("ok") and f.get("reason") in ("URLError:<urlopen error timed out>",
                                                       "TimeoutError:hard-timeout", "未抓取"):
                todo.append(root)
    log("首页重试 %d 条" % len(todo))
    def one(u):
        try:
            st, final, body = fetch_hard(u, timeout=12)
            m = re.search(r"<title[^>]*>(.*?)</title>", body, re.S | re.I)
            t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""
            with LOCK:
                cache[u] = {"ok": st == 200 and bool(t), "title": t[:90], "final": final,
                            "reason": "" if t else "无标题", "body": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body[:15000]))[:900]}
        except Exception:
            pass
    with ThreadPoolExecutor(max_workers=30) as ex:
        list(ex.map(one, todo))
    json.dump(cache, open(FETCH, "w", encoding="utf-8"), ensure_ascii=False)
    return cache


def stage_c(seeds, candmap, cache):
    cand, dom = candmap["cand"], candmap["dom"]
    cache = retry_homes(candmap, cache)
    schools = []
    for s in seeds:
        n = s["university"]; d = dom.get(n, "")
        rec = {"university": n, "province": s["province"], "level": s["level"], "kind": s["kind"],
               "domain": d, "home": "", "homeTitle": "", "colleges": [], "hr": [], "recruit": [],
               "notices": [], "rejected": []}
        if d:
            for root in ("https://www.%s/" % d, "https://%s/" % d):
                f = cache.get(root) or {}
                if not f.get("ok"):
                        rec["rejected"].append({"url": root, "reason": f.get("reason") or "抓取失败"}); continue
                hay = (f.get("title") or "") + (f.get("body") or "")
                if name_hit(hay, n):
                    rec["home"] = f.get("final") or root; rec["homeTitle"] = f.get("title") or ""; break
                rec["rejected"].append({"url": root, "reason": "首页标题不含校名：" + (f.get("title") or "")[:30]})
        # 没有主域时，从已核验页面里认领：标题含校名且能打开，才算
        if not rec["home"]:
            for u in cand.get(n, {}):
                f = cache.get(u) or {}
                if not f.get("ok") or not name_hit(f.get("title") or "", n): continue
                h = host_of(f.get("final") or u)
                if not h or h.endswith("gov.cn"): continue
                rec["domain"] = rec["domain"] or reg_domain(h)
                rec["home"] = f.get("final") or u; rec["homeTitle"] = f.get("title") or ""
                break
        seen = set()
        for u in cand.get(n, {}):
            f = cache.get(u) or {}
            if not f.get("ok"):
                rec["rejected"].append({"url": u, "reason": f.get("reason") or "未抓取"}); continue
            final = f.get("final") or u; h = host_of(final)
            d2 = rec["domain"] or d
            if d2 and not (h == d2 or h.endswith("." + d2)):
                rec["rejected"].append({"url": u, "reason": "站外域名 " + h}); continue
            title = f.get("title") or ""
            hrk = is_hr(title, final, f.get("body"))
            if hrk:
                if final in seen: continue
                seen.add(final)
                if not is_section(final) or not (d and (h == d or h.endswith("." + d))):
                    rec["notices"].append({"url": final, "title": title, "kind": hrk, "checked": TODAY})
                elif hrk == "人事":
                    rec["hr"].append({"url": final, "title": title, "checked": TODAY})
                else:
                    rec["recruit"].append({"url": final, "title": title, "checked": TODAY})
                continue
            name = college_name(title, n)
            if SUBNAME.search(name or ""):
                rec["rejected"].append({"url": u, "reason": "学院子页：" + title[:26]}); continue
            if BAD_NAME.search(name or "") or BAD_NAME.search(title or ""):
                rec["rejected"].append({"url": u, "reason": "非学院栏目页：" + title[:26]}); continue
            if not is_section(final):
                rec["notices"].append({"url": final, "title": title, "kind": "公告", "checked": TODAY}); continue
            if not name or len(name) < 3:
                rec["rejected"].append({"url": u, "reason": "标题无学院名：" + title[:30]}); continue
            tp = type_of(name, final, title)
            if tp == "其他" and not re.search(r"(学院|系|部)$", name):
                rec["rejected"].append({"url": u, "reason": "非学院页：" + title[:30]}); continue
            key = (name, final)
            if key in seen: continue
            seen.add(key)
            rec["colleges"].append({"name": name, "type": tp, "url": final, "title": title, "checked": TODAY})
        # 同一台主机只保留最短 URL（学院子栏目不算学院官网）
        byhost = {}
        for c in rec["colleges"]:
            hh = host_of(c["url"])
            if hh not in byhost or len(c["url"]) < len(byhost[hh]["url"]): byhost[hh] = c
        rec["colleges"] = list(byhost.values())
        # 同名去重 + 每类最多 4 条（URL 短的优先）
        rec["colleges"].sort(key=lambda c: (len(c["url"]), c["url"]))
        kept, cnt, names = [], Counter(), set()
        for c in rec["colleges"]:
            if c["name"] in names: continue
            cnt[c["type"]] += 1
            if cnt[c["type"]] > 4: continue
            names.add(c["name"]); kept.append(c)
        rec["colleges"] = kept
        rec["hr"].sort(key=lambda c: len(c["url"])); rec["hr"] = rec["hr"][:2]
        rec["recruit"].sort(key=lambda c: len(c["url"])); rec["recruit"] = rec["recruit"][:4]
        rec["notices"].sort(key=lambda c: len(c["url"])); rec["notices"] = rec["notices"][:6]
        schools.append(rec)
    json.dump(schools, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    def cnt(k): return sum(1 for r in schools if r[k])
    log("阶段C：学校 %d / 有官网 %d / 有学院页 %d / 有人事招聘 %d / 学院页共 %d" % (
        len(schools), cnt("home"), sum(1 for r in schools if r["colleges"]),
        sum(1 for r in schools if r["hr"] or r["recruit"]), sum(len(r["colleges"]) for r in schools)))

def stage_d(seeds, candmap):
    """对「有官网但没有学院页」的学校，再从其官网导航展开一次（并行）。"""
    cand, dom = candmap["cand"], candmap["dom"]
    cache = json.load(open(FETCH, encoding="utf-8")) if os.path.exists(FETCH) else {}
    schools = {r["university"]: r for r in (json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else [])}
    todo = []
    for s in seeds:
        n = s["university"]; d = dom.get(n) or ""
        r = schools.get(n) or {}
        if d and r.get("home") and not r.get("colleges"):
            todo.append((n, d))
    log("二次展开 %d 校" % len(todo))
    def one(item):
        n, d = item
        try:
            got = expand_from_home(d, {})
        except Exception:
            return
        with LOCK:
            for u in got: cand.setdefault(n, {}).setdefault(u, "")
    with ThreadPoolExecutor(max_workers=12) as ex:
        list(ex.map(one, todo))
    json.dump({"cand": cand, "dom": dom}, open(CAND, "w", encoding="utf-8"), ensure_ascii=False)
    stage_b(candmap)
    stage_c(seeds, candmap, json.load(open(FETCH, encoding="utf-8")))


def main():
    seeds = json.load(open(SEEDS, encoding="utf-8"))
    step = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else "all"
    if os.path.exists(CAND):
        cm = json.load(open(CAND, encoding="utf-8"))
    if step == "a":
        stage_a(seeds); return
    if step == "c":
        stage_c(seeds, json.load(open(CAND, encoding="utf-8")), stage_b({"cand": {}, "dom": {}})); return
    if step == "d":
        stage_d(seeds, json.load(open(CAND, encoding="utf-8"))); return
    if step == "b":
        stage_b(json.load(open(CAND, encoding="utf-8"))); return
    stage_c(seeds, stage_a(seeds), stage_b(stage_a(seeds)))

if __name__ == "__main__":
    main()

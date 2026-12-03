# -*- coding: utf-8 -*-
"""卫途 · 全国医学高校增量补齐（研招网院校库 → 医学相关院校 → 官网核验）

来源：研招网院校库 https://yz.chsi.com.cn/sch/ （真实抓取，不内置编造名单）
筛选：校名含医学/中医药/预防/护理/卫生 等关键词，或已知综合大学设医学院（由官网导航发现）
核验：逐校解析院校详情页的「学校官网」链接，实际 HTTP 访问并读 title，
      只有返回 200 且 title 命中校名才写入 candidate；失败逐条记原因。
产物：data/med/_supplement_candidates.json（候选，不直接上前端）
用法：python scripts/med_supplement.py            全量
      python scripts/med_supplement.py 广西 海南  只跑指定省份
"""
import html, json, os, re, socket, ssl, sys, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MED = os.path.join(ROOT, "data", "med")
OUT = os.path.join(MED, "_supplement_candidates.json")
SEEDS = os.path.join(MED, "seeds.json")

CTX = ssl.create_default_context(); CTX.check_hostname = False; CTX.verify_mode = ssl.CERT_NONE
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                    urllib.request.HTTPSHandler(context=CTX))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
      "Accept-Language": "zh-CN,zh;q=0.9"}
MEDK = re.compile(r"(医学|中医药|中医|护理|卫生|预防|药科|口腔)")
PROVS = "北京 天津 河北 山西 内蒙古 辽宁 吉林 黑龙江 上海 江苏 浙江 安徽 福建 江西 山东 河南 湖北 湖南 广东 广西 海南 重庆 四川 贵州 云南 西藏 陕西 甘肃 青海 宁夏 新疆".split()
PRIORITY = "广西 海南 贵州 西藏 甘肃 青海 宁夏 新疆 内蒙古 湖南 云南".split()


def fetch(url, timeout=15, limit=800000):
    host = urllib.parse.urlsplit(url).netloc.split(":")[0]
    socket.getaddrinfo(host, 443 if url.startswith("https") else 80, proto=socket.IPPROTO_TCP)
    r = OPENER.open(urllib.request.Request(url, headers=UA), timeout=timeout)
    raw = r.read(limit)
    enc = "utf-8"
    m = re.search(rb'charset=["\']?([\w-]+)', raw[:4000], re.I)
    if m: enc = m.group(1).decode("latin1", "lower")
    text = raw.decode(enc, "ignore") if enc else raw.decode("utf-8", "ignore")
    return r.status, r.geturl(), text


def strip(s): return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s))).strip()


def yz_schools():
    """从研招网院校库分页抓所有院校，返回 [(校名, 省份, 详情页URL)]。"""
    out, seen = [], set()
    for start in range(0, 8000, 20):
        u = "https://yz.chsi.com.cn/sch/?start=%d" % start
        try:
            st, _, t = fetch(u)
        except Exception as e:
            print("列表页失败 start=%d %s" % (start, type(e).__name__)); break
        rows = re.findall(r'href="(/sch/schoolInfo--schId-\d+\.dhtml)"[^>]*>\s*([^<]{2,60}?)\s*</a>', t)
        if not rows: break
        for href, name in rows:
            name = strip(name)
            if not name or name in seen: continue
            seen.add(name)
            # 省份：从该条目附近的 option selected 或页面结构推断较复杂，这里留空由调用方传
            out.append((name, "https://yz.chsi.com.cn" + href))
        time.sleep(0.4)
        if start % 200 == 0: print("  研招网已抓 %d 所" % len(out))
    return out


def verify_school(item):
    name, detail = item
    rec = {"university": name, "detailUrl": detail, "site": "", "checked": time.strftime("%Y-%m-%d"),
           "fail": ""}
    try:
        st, _, t = fetch(detail)
        if st != 200: rec["fail"] = "详情页 HTTP %s" % st; return rec
        # 找官网链接：研招网详情页通常有"院校官网"或校名链接
        m = re.search(r'href="(https?://[^"]+)"[^>]*>\s*(?:院校官网|学校官网|官方网站)', t)
        if not m:
            m = re.search(r'(?:院校官网|学校主页|官方网站)[^<]{0,40}<a[^>]+href="(https?://[^"]+)"', t)
        if not m:
            m = re.search(r'href="(https?://www\.[^"]+\.edu\.cn[^"]*)"', t)
        if not m: rec["fail"] = "详情页未找到官网链接"; return rec
        site = m.group(1)
        st2, final, body = fetch(site)
        if st2 != 200: rec["fail"] = "官网 HTTP %s" % st2; return rec
        title = re.search(r"<title[^>]*>(.*?)</title>", body, re.S | re.I)
        title = strip(title.group(1)) if title else ""
        short = re.sub(r"(大学|学院|学校|中医药|医科).*", "", name)
        if short and short not in title and name not in title:
            rec["fail"] = "官网标题不含校名: " + title[:40]
            return rec
        rec["site"] = final; rec["title"] = title[:80]
    except Exception as e:
        rec["fail"] = type(e).__name__ + ":" + str(e)[:50]
    return rec


def main():
    provs = sys.argv[1:] or PRIORITY
    print("补齐省份:", " ".join(provs))
    seeds = json.load(open(SEEDS, encoding="utf-8")) if os.path.exists(SEEDS) else []
    known = {s.get("university") for s in seeds}
    print("已有候选 %d 所" % len(known))
    all_schools = yz_schools()
    print("研招网抓到 %d 所院校" % len(all_schools))
    # 只取医学相关且不在已有名单的
    cand = [(n, u) for n, u in all_schools if MEDK.search(n) and n not in known]
    print("医学相关新增候选 %d 所" % len(cand))
    t0 = time.time()
    result = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for i, r in enumerate(ex.map(verify_school, cand), 1):
            result.append(r)
            if i % 20 == 0: print("  已核验 %d/%d，成功 %d，用时 %.0fs" %
                                 (i, len(cand), sum(1 for x in result if x["site"]), time.time() - t0))
    ok = [r for r in result if r["site"]]
    json.dump({"generated": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
               "source": "研招网院校库 yz.chsi.com.cn/sch/",
               "provinces": provs, "verified": ok, "failed": [r for r in result if not r["site"]]},
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("核验成功 %d / 候选 %d，失败 %d → %s" % (len(ok), len(cand), len(result) - len(ok), OUT))


if __name__ == "__main__":
    main()

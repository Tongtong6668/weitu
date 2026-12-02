# -*- coding: utf-8 -*-
"""按省份补检索医学类高职/护理/卫生健康院校，把新校名追加进种子队列。
只从检索结果标题里认校名，且必须能给出 edu.cn/.cn 域名的结果才收；
新校名是否真的存在、入口是否有效，仍由 med_discover.py 实际抓取决定。
"""
import json, os, re, ssl, sys, threading, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MED = os.path.join(ROOT, "data", "med")
SEEDS = os.path.join(MED, "seeds.json")
CTX = ssl.create_default_context(); CTX.check_hostname = False; CTX.verify_mode = ssl.CERT_NONE
OP = urllib.request.build_opener(urllib.request.ProxyHandler({}))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"}
LOCK = threading.Lock()

PROVS = "北京 天津 河北 山西 内蒙古 辽宁 吉林 黑龙江 上海 江苏 浙江 安徽 福建 江西 山东 河南 湖北 湖南 广东 广西 海南 重庆 四川 贵州 云南 西藏 陕西 甘肃 青海 宁夏 新疆".split()
NAME = re.compile(r"([\u4e00-\u9fa5]{2,12}(?:医学高等专科学校|中医药高等专科学校|医药高等专科学校|医学专科学校|护理职业学院|卫生健康职业学院|卫生职业学院|健康职业学院|医药职业学院|健康学院))")

def bing(q):
    u = "https://cn.bing.com/search?q=" + urllib.parse.quote(q) + "&format=rss&count=30"
    try:
        r = OP.open(urllib.request.Request(u, headers=UA), timeout=12); b = r.read(200000).decode("utf-8", "ignore")
    except Exception:
        return []
    return [(re.sub(r"<[^>]+>", "", t).strip(), l.strip())
            for t, l in re.findall(r"<item>.*?<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>.*?<link>(.*?)</link>", b, re.S)]

def main():
    seeds = json.load(open(SEEDS, encoding="utf-8"))
    have = {s["university"] for s in seeds}
    have_short = set(re.sub(r"(大学|学院|学校)$", "", x) for x in have)
    found = {}
    def one(p):
        for q in (p + " 医学高等专科学校", p + " 护理职业学院", p + " 卫生健康职业学院", p + " 卫生职业学院"):
            for t, l in bing(q):
                if not re.search(r"\.(edu\.cn|cn)(/|$)", l): continue
                for m in NAME.finditer(t):
                    n = m.group(1)
                    if n in have or re.sub(r"(大学|学院|学校)$", "", n) in have_short: continue
                    with LOCK:
                        found.setdefault(n, {"province": p, "url": l})
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=6) as ex:
        list(ex.map(one, PROVS))
    print("检索 %.0fs 发现新校名 %d" % (time.time() - t0, len(found)))

    added = []
    for n, v in sorted(found.items()):
        lv = "高职专科"
        kind = "中医药" if "中医药" in n else ("护理" if "护理" in n else ("医药" if re.search(r"(医学|医药)", n) else "综合"))
        added.append({"university": n, "province": v["province"], "level": lv, "kind": kind,
                      "seed_college_url": v["url"], "seed_recruit_url": "", "origin": "按省补检索",
                      "focus": "", "colleges": [], "hr": "", "recruit": ""})
    if added:
        seeds.extend(added)
        seeds.sort(key=lambda x: (x["province"], x["university"]))
        json.dump(seeds, open(SEEDS, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("新增种子 %d，种子总数 %d" % (len(added), len(seeds)))
    for a in added[:40]: print("  ", a["province"], a["university"], a["seed_college_url"][:55])

if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""生成本地院校种子队列 data/med/seeds.json（只做一次）。
来源：上传包 school_candidates.csv / official_sources.csv / job_leads.csv
不做任何网址推断，种子里的链接一律原样保留待核验。
"""
import csv, json, os, re, sys

ZIPDIR = sys.argv[1] if len(sys.argv) > 1 else r"F:/Onedrive/OneDrive - stu.shzu.edu.cn/Desk/2026.12.2公卫求职网站制作/_extract"
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "data", "med", "seeds.json")

def rd(name):
    p = os.path.join(ZIPDIR, name)
    with open(p, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))

def level_of(n):
    if re.search(r"(高等专科学校|职业学院|职业技术学院|职业大学|专科学校)$", n):
        return "高职专科"
    return "本科"

def kind_of(n):
    if "中医药" in n or "中医" in n: return "中医药"
    if "护理" in n and "医学" not in n: return "护理"
    if re.search(r"(医科大学|医学院|医学高等专科学校|医药)", n): return "医药"
    if "师范" in n: return "师范"
    if "民族" in n: return "民族"
    return "综合"

def main():
    cand = rd("school_candidates.csv")
    off = rd("official_sources.csv")
    leads = rd("job_leads.csv")

    seeds = {}
    for r in cand:
        u = r["university"].strip()
        if not u: continue
        s = seeds.setdefault(u, {
            "university": u, "province": r["province"].strip(),
            "level": level_of(u), "kind": kind_of(u),
            "seed_college_url": "", "seed_recruit_url": "",
            "origin": "上传候选队列", "focus": r.get("focus", ""),
            "colleges": [], "hr": "", "recruit": "",
        })
        if r.get("college_url", "").strip(): s["seed_college_url"] = r["college_url"].strip()
        if r.get("recruitment_url", "").strip(): s["seed_recruit_url"] = r["recruitment_url"].strip()

    # 官方检索已命中的入口：按学校归并
    for r in off:
        u = r["university"].strip()
        if not u: continue
        s = seeds.setdefault(u, {
            "university": u, "province": r["province"].strip(),
            "level": level_of(u), "kind": kind_of(u),
            "seed_college_url": "", "seed_recruit_url": "",
            "origin": "上传官方入口表", "focus": "",
            "colleges": [], "hr": "", "recruit": "",
        })
        url = r["url"].strip()
        st = r["source_type"].strip()
        col = r["college"].strip()
        if not url: continue
        if st == "学院官网" and col:
            s["colleges"].append({"name": col, "type": r["category"].strip(), "seed_url": url})
        elif st in ("招聘栏目", "人才招聘"):
            s["recruit"] = s["recruit"] or url
        elif "人事" in st:
            s["hr"] = s["hr"] or url

    for s in seeds.values():
        # 去重学院
        seen, cs = set(), []
        for c in s["colleges"]:
            if c["name"] in seen: continue
            seen.add(c["name"]); cs.append(c)
        s["colleges"] = cs

    out = list(seeds.values())
    out.sort(key=lambda x: (x["province"], x["university"]))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("seeds:", len(out), "provinces:", len(set(x["province"] for x in out)))
    print("含种子学院链接:", sum(1 for x in out if x["colleges"]), "含招贤链接:", sum(1 for x in out if x["recruit"]))

if __name__ == "__main__":
    main()

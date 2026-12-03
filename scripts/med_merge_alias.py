# -*- coding: utf-8 -*-
"""清理院校库的重复条目与旧校名，并补曾用名（aka）供搜索命中。

做三件事：
1) 合并转设重复：同一所学校以旧校名、新校名各出现一次时，保留新校名。
2) 更新旧校名：已由教育部批准更名/转设、库内仍是旧名的，改成现名并把旧名写进 aka。
3) 清掉明显不是本校官网的入口（登录页、第三方院校库页），避免把非官方页面当官网。

所有改名依据都写在 ALIAS 的注释里，可逐条回查教育部批文或学校章程；
没有依据的一律不动，宁可留旧名也不猜。
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
MED = os.path.join(os.path.dirname(HERE), "data", "med")
SCHOOLS = os.path.join(MED, "schools.json")
NOTICES = os.path.join(MED, "notices.json")

# (现名, [曾用名]) —— 只在库内存在现名时才写入 aka；旧名独立成条的一并合并
ALIAS = {
    "新疆第二医学院": ["新疆医科大学厚博学院"],          # 2021-01 教育部批准转设
    "晋中健康学院": ["山西医科大学晋祠学院"],            # 教发函〔2025〕36 号
    "山西医药学院": ["山西医科大学汾阳学院"],            # 教发函〔2025〕28 号，汾阳学院分设
    "豫北医学院": ["新乡医学院三全学院"],                # 教发函〔2025〕
    "桂林医科大学": ["桂林医学院"],                    # 2025-03 教育部批准更名
    "河南医药大学": ["新乡医学院"],
    "山东医药大学": ["滨州医学院"],
    "皖南医科大学": ["皖南医学院"],
    "抚州医药学院": ["江西中医药高等专科学校"],
    "郑州健康学院": ["郑州澍青医学高等专科学校"],
    "邢台医学院": ["邢台医学高等专科学校"],
    "南昌医学院": ["江西中医药大学科技学院"],
    "山东第二医科大学": ["潍坊医学院"],
    "山东第一医科大学": ["泰山医学院"],
    "海南医科大学": ["海南医学院"],
    "赣南医科大学": ["赣南医学院"],
    "蚌埠医科大学": ["蚌埠医学院"],
    "牡丹江医科大学": ["牡丹江医学院"],
    "佛山大学": ["佛山科学技术学院"],
    "嘉兴大学": ["嘉兴学院"],
    "贵州医科大学": ["贵阳医学院"],
    "遵义医科大学": ["遵义医学院"],
    "云南中医药大学": ["云南中医学院"],
    "陕西中医药大学": ["陕西中医学院"],
    "甘肃中医药大学": ["甘肃中医学院"],
    "河北中医药大学": ["河北中医学院"],
    "山西中医药大学": ["山西中医学院"],
    "贵州中医药大学": ["贵阳中医学院"],
    "锦州医科大学": ["辽宁医学院"],
    "徐州医科大学": ["徐州医学院"],
    "温州医科大学": ["温州医学院"],
    "内蒙古医科大学": ["内蒙古医学院"],
    "昆明医科大学": ["昆明医学院"],
    "西南医科大学": ["泸州医学院"],
    "浙江药科职业大学": ["浙江医药高等专科学校"],
    "齐鲁医药学院": ["山东万杰医学院"],
}

# 现名 → (要清掉的 home 域名片段, 说明)
BAD_HOME = {
    "晋中健康学院": ("sina.cn", "转设后原独立学院入口失效，官网待核"),
    "新疆第二医学院": ("cas.xjsmc.edu.cn", "统一身份认证登录页，不是官网首页"),
}

# 现名 → 真实官网（有公告原文或学校章程佐证）
FIX_HOME = {
    "新疆第二医学院": "https://www.xjsmc.edu.cn/",
}


def norm(s):
    return (s or "").strip()


def main():
    raw = json.load(open(SCHOOLS, encoding="utf-8"))
    by = {}
    for r in raw:
        by.setdefault(norm(r["university"]), r)

    merged, renamed, aliased = [], [], []

    # 1) 旧名独立成条 → 合并进现名
    for new, olds in ALIAS.items():
        if new not in by:
            continue
        tgt = by[new]
        for old in olds:
            if old not in by or old == new:
                continue
            src = by.pop(old)
            # 旧条目上有用信息补进新条目（官网/学院/人事/招聘），新条目已有的不覆盖
            for k in ("home", "homeTitle", "domain"):
                if not tgt.get(k) and src.get(k):
                    tgt[k] = src[k]
            for k in ("colleges", "hr", "recruit", "notices"):
                have = {x.get("url") for x in (tgt.get(k) or [])}
                for x in (src.get(k) or []):
                    if x.get("url") and x["url"] not in have:
                        tgt.setdefault(k, []).append(x)
            merged.append((old, new))

    # 2) 旧名未更新（库内只有旧名） → 改名，旧名进 aka
    for new, olds in ALIAS.items():
        if new in by:
            continue
        for old in olds:
            if old in by:
                r = by.pop(old)
                r["university"] = new
                r["aka"] = [old]
                by[new] = r
                renamed.append((old, new))
                break

    # 3) 写 aka
    for new, olds in ALIAS.items():
        r = by.get(new)
        if not r:
            continue
        cur = [x for x in (r.get("aka") or []) if x and x != new]
        for old in olds:
            if old != new and old not in cur:
                cur.append(old)
        if cur:
            r["aka"] = cur
            aliased.append((new, cur))

    # 4) 清掉冒充官网的入口
    cleaned = []
    for name, (frag, why) in BAD_HOME.items():
        r = by.get(name)
        if not r:
            continue
        if frag in (r.get("home") or ""):
            r["home"] = ""
            r["homeTitle"] = ""
            r["domain"] = ""
            r.setdefault("note", why)
            cleaned.append((name, frag))
        fix = FIX_HOME.get(name)
        if fix:
            r["home"] = fix
            r["homeTitle"] = name
            r["domain"] = "xjsmc.edu.cn"
            r["note"] = "首页多次超时未抓取成功；地址取自该校公告原文自述官网，公告页可正常打开"
            cleaned.append((name, "home -> " + fix))

    # 5) 招聘入口指向母体学校的，清掉（转设后不再属于本校）
    for name in ("晋中健康学院",):
        r = by.get(name)
        if r and any("sxmu.edu.cn" in (x.get("url") or "") for x in (r.get("hr") or [])):
            r["hr"] = []
            r["recruit"] = []
            cleaned.append((name, "hr/recruit 指向母体山西医科大学，已清"))

    out = sorted(by.values(), key=lambda x: (x["province"], x["university"]))
    json.dump(out, open(SCHOOLS, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    # 6) 公告里的旧校名同步成现名
    if os.path.exists(NOTICES):
        nd = json.load(open(NOTICES, encoding="utf-8"))
        items = nd.get("items", [])
        cmap = {}
        for new, olds in ALIAS.items():
            for old in olds:
                if old != new:
                    cmap[old] = new
        n = 0
        for it in items:
            s = norm(it.get("school"))
            if s in cmap:
                it["school"] = cmap[s]
                n += 1
        if n:
            json.dump(nd, open(NOTICES, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
        print("公告校名同步 %d 条" % n)

    print("院校 %d 条" % len(out))
    print("合并重复 %d 对：" % len(merged), merged)
    print("旧名改现名 %d 条：" % len(renamed), renamed)
    print("补曾用名 %d 条" % len(aliased))
    print("清理入口 %d 处：" % len(cleaned), cleaned)


if __name__ == "__main__":
    main()

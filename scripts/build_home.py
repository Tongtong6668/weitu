# -*- coding: utf-8 -*-
"""卫途 · 前端轻量数据构建
把首页需要的统计与首屏卡片预算好，避免手机端为了几个数字下载 5.4 MB 全库。
同时把每个来源的收录条数写回 sources.json，让导航页也不必加载全库。

用法：python scripts/build_home.py
输出：data/home.json、data/jobs/index.json、data/jobs/p00..pNN.json、data/sources.json（补 jobsCount）
"""
import json, os, math, re

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)          # 仓库根目录
D = os.path.join(BASE, "data")
CHUNK = 1000

def load(p, d=None):
    fp = os.path.join(D, p)
    if not os.path.exists(fp):
        return d
    with open(fp, encoding="utf-8") as f:
        return json.load(f)

def dump(p, obj, compact=True):
    fp = os.path.join(D, p)
    os.makedirs(os.path.dirname(fp), exist_ok=True)
    with open(fp, "w", encoding="utf-8", newline="") as f:
        if compact:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        else:
            json.dump(obj, f, ensure_ascii=False, indent=1)
    return os.path.getsize(fp)

jobs = load("jobs.json", [])
pending = load("pending.json", [])
refresh = load("refresh.json", None) or {}
sources = load("sources.json", [])

# ---- 与前端 core.js 相同的合并去重：正式库优先，同 url 的线索剔除 ----
def normalize_lead(p):
    deg = p.get("degree") if isinstance(p.get("degree"), list) else []
    return {
        "id": p.get("id"), "title": p.get("title") or "(未识别标题)",
        "org": p.get("org") or "", "province": p.get("province") or "", "city": p.get("city") or "",
        "type": p.get("type") or "招聘", "degree": deg,
        "degreeRaw": " / ".join(deg) if deg else "待确认",
        "employment": "待确认", "salary": "未披露",
        "major": p.get("major") or "", "deadline": p.get("deadline") or None,
        "url": p.get("url") or "", "src": p.get("src") or "",
        "verification": p.get("verification") or "待人工核验",
        "category": p.get("category") or "", "note": p.get("note") or "",
        "foundAt": p.get("found_at") or "", "isLead": True,
    }

leads = [normalize_lead(p) for p in pending]
seen, merged = set(), []
for j in jobs:
    u = (j.get("url") or "").strip()
    if u:
        seen.add(u)
    merged.append(j)
for l in leads:
    u = (l.get("url") or "").strip()
    if u and u in seen:
        continue
    if u:
        seen.add(u)
    merged.append(l)

# ---- 统计（口径与页面一致） ----
from datetime import datetime, timedelta, timezone
CST = timezone(timedelta(hours=8))
now = datetime.now(CST)

def days_left(dl):
    if not dl:
        return None
    try:
        end = datetime.fromisoformat(str(dl)[:10] + "T23:59:59").replace(tzinfo=CST)
    except Exception:
        return None
    return math.ceil((end - now).total_seconds() / 86400)

def found_time(v):
    if not v:
        return None
    try:
        s = str(v).replace("Z", "+00:00")
        d = datetime.fromisoformat(s)
        return d if d.tzinfo else d.replace(tzinfo=CST)
    except Exception:
        return None

week_ago = now - timedelta(days=7)

# ---- 统计口径（严格区分，不把"截止未知"计入在招） ----
# cumulative 累计岗位：正式库 + 线索去重后的全部记录，只表示"库内收录了多少条"
# verified_open 官方已核验在招：明确标注"官方已核对" 且 有明确截止日且未过期
# leads 待核验线索：pending.json 中的自动采集线索
# closed 已截止：有明确截止日且已过期
# longterm 长期招聘：公告原文标题或备注明确写"长期/常年/长期有效"（文本标注，非人工复核）
# unknown_deadline 截止时间未知：deadline 为空，一律不计入在招
# soon 即将截止：有明确截止日且 0~7 天内
LONGTERM = re.compile(r"(长期|常年|长期有效)")
OFFICIAL = "官方已核对"

def verified_open(j):
    """已核验在招：必须由本站 verify_jobs.py 实际打开官网原文核验通过
    （verify.result=verified）且明确截止日期在正文得到确认、且未过期。
    数据自带的'官方已核对'标记不再单独作为核验凭据。"""
    v = j.get("verify") or {}
    dl_confirmed = j.get("deadlineVerified") or (j.get("deadline") if v.get("deadlineConfirmed") else None)
    return v.get("result") == "verified" and bool(dl_confirmed) and (days_left(dl_confirmed) or -1) >= 0

def in_period(j):
    """确实处于报名期：有明确截止日且尚未过期；不看核验状态。"""
    d = days_left(j.get("deadline"))
    return d is not None and d >= 0

closed = [j for j in merged if (days_left(j.get("deadline")) is not None and days_left(j.get("deadline")) < 0)]
unknown_deadline = [j for j in merged if not j.get("deadline")]
longterm = [j for j in merged if LONGTERM.search((j.get("title") or "") + " " + (j.get("note") or ""))]
period = [j for j in merged if in_period(j)]
verified = [j for j in period if verified_open(j)]
soon = [j for j in period if 0 <= days_left(j.get("deadline")) <= 7]
new7 = [j for j in merged if (lambda t: t is not None and t >= week_ago)(found_time(j.get("foundAt")))]

stats = {
    "cumulative": len(merged),      # 累计岗位（全部记录，含待核验与过期）
    "verified_open": len(verified), # 官方已核验且在报名期
    "leads": len(leads),            # 待核验线索
    "closed": len(closed),          # 已截止
    "longterm": len(longterm),      # 文本标注长期招聘
    "unknown_deadline": len(unknown_deadline),  # 截止未知（不计入在招）
    "soon": len(soon),              # 即将截止（明确日期）
    "new7": len(new7),
    "sources": len(sources),
    "all": len(merged),             # 兼容旧字段
    "total": len(verified),         # 兼容旧字段：现在=官方核验在招，不再是全部记录
}

# ---- 首屏 6 条：只展示"明确处于报名期"的岗位；实际机器核验通过的优先，其次按截止日近的排 ----
def sort_key(j):
    d = days_left(j.get("deadline"))  # in_period 已保证非 None
    return (0 if verified_open(j) else 1, d)
latest = sorted(period, key=sort_key)[:6]

recent = {k: refresh.get(k) for k in
          ("updated_at", "trigger", "sources_total", "sources_ok", "found", "added", "pending_total", "jobs_total")}

home = {"stats": stats, "latest": latest, "refresh": recent}
n_home = dump("home.json", home)

# ---- 分片：岗位大厅首屏只取第一片 ----
# 按 id 升序切分，并在索引里记录每片的 id 区间：
# 「我的收藏」只要 1～2 个岗位时，靠区间二分即可只下对应片，不必拉全库。
CHUNK = 1000
merged_sorted = sorted(merged, key=lambda j: str(j.get("id") or ""))
chunks = [merged_sorted[i:i + CHUNK] for i in range(0, len(merged_sorted), CHUNK)]
for i, c in enumerate(chunks):
    dump("jobs/p%02d.json" % i, c)
idx = {
    "total": len(merged), "chunk": CHUNK, "count": len(chunks),
    "ranges": [[c[0]["id"], c[-1]["id"]] for c in chunks if c],
}

# ---- 筛选器选项：分片场景下无法等全量再建下拉，这里预先算好 ----
def uniq(key):
    return sorted({j.get(key) for j in merged if j.get(key)})

deg = set()
for j in merged:
    if isinstance(j.get("degree"), list):
        deg.update(d for d in j["degree"] if d)
idx["facets"] = {
    "provinces": uniq("province"),
    "cities": uniq("city"),
    "categories": uniq("category"),
    "verifications": uniq("verification"),
    "degrees": sorted(deg),
    "employments": uniq("employment"),   # 编制性质 / 用工性质
    "salaries": uniq("salary"),          # 薪资范围
    "degreesRaw": uniq("degreeRaw"),
}
n_idx = dump("jobs/index.json", idx)

# ---- 来源收录数写回 sources.json ----
cnt = {}
for j in merged:
    s = j.get("src")
    if s:
        cnt[s] = cnt.get(s, 0) + 1
for r in sources:
    r["jobsCount"] = cnt.get(r.get("name"), 0)
n_src = dump("sources.json", sources)

print("合并后记录 %d 条（正式库 %d + 线索 %d，去重后）" % (len(merged), len(jobs), len(leads)))
print("统计: 累计 %d / 官方核验在招 %d / 待核验线索 %d / 已截止 %d / 长期招聘 %d / 截止未知 %d / 即将截止 %d / 来源 %d" %
      (stats["cumulative"], stats["verified_open"], stats["leads"], stats["closed"],
       stats["longterm"], stats["unknown_deadline"], stats["soon"], stats["sources"]))
print("首屏展示 %d 条，均为明确在报名期的岗位" % len(latest))
print("home.json        %7d B" % n_home)
print("jobs/index.json  %7d B" % n_idx)
print("jobs/p00.json    %7d B  (每片 %d 条, 共 %d 片)" %
      (os.path.getsize(os.path.join(D, "jobs", "p00.json")), CHUNK, len(chunks)))
print("sources.json     %7d B  (已写入 jobsCount)" % n_src)
print("首页需要下载：home.json + 页面 + css + js ≈ %d KB（gzip 后约 %d KB）" %
      ((n_home + 11065 + 12556 + 12047) / 1024, (n_home + 11065 + 12556 + 12047) / 1024 / 3.2))

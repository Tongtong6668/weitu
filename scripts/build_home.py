# -*- coding: utf-8 -*-
"""卫途 · 前端轻量数据构建
把首页需要的统计与首屏卡片预算好，避免手机端为了几个数字下载 5.4 MB 全库。
同时把每个来源的收录条数写回 sources.json，让导航页也不必加载全库。

用法：python scripts/build_home.py
输出：data/home.json、data/jobs/index.json、data/jobs/p00..pNN.json、data/sources.json（补 jobsCount）
"""
import json, os, math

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
active = [j for j in merged if (lambda d: d is None or d >= 0)(days_left(j.get("deadline")))]
soon = [j for j in merged if (lambda d: d is not None and 0 <= d <= 7)(days_left(j.get("deadline")))]
new7 = [j for j in merged if (lambda t: t is not None and t >= week_ago)(found_time(j.get("foundAt")))]

stats = {
    "total": len(active), "all": len(merged), "soon": len(soon),
    "new7": len(new7), "sources": len(sources), "leads": len(leads),
}

# ---- 首屏 6 条：截止近的优先，无截止日期的排后 ----
def sort_key(j):
    d = days_left(j.get("deadline"))
    return (0, d) if d is not None else (1, 0)
latest = sorted(active, key=sort_key)[:6]

recent = {k: refresh.get(k) for k in
          ("updated_at", "trigger", "sources_total", "sources_ok", "found", "added", "pending_total", "jobs_total")}

home = {"stats": stats, "latest": latest, "refresh": recent}
n_home = dump("home.json", home)

# ---- 分片：岗位大厅首屏只取第一片 ----
CHUNK = 1000
chunks = [merged[i:i + CHUNK] for i in range(0, len(merged), CHUNK)]
for i, c in enumerate(chunks):
    dump("jobs/p%02d.json" % i, c)
idx = {"total": len(merged), "chunk": CHUNK, "count": len(chunks)}

# ---- 筛选器选项：分片场景下无法等全量再建下拉，这里预先算好 ----
def uniq(key):
    return sorted({j.get(key) for j in merged if j.get(key)})

deg = set()
for j in merged:
    if isinstance(j.get("degree"), list):
        deg.update(d for d in j["degree"] if d)
idx["facets"] = {
    "provinces": uniq("province"),
    "categories": uniq("category"),
    "verifications": uniq("verification"),
    "degrees": sorted(deg),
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
print("stats: 有效 %d / 近7天 %d / 即将截止 %d / 来源 %d" % (stats["total"], stats["new7"], stats["soon"], stats["sources"]))
print("home.json        %7d B" % n_home)
print("jobs/index.json  %7d B" % n_idx)
print("jobs/p00.json    %7d B  (每片 %d 条, 共 %d 片)" %
      (os.path.getsize(os.path.join(D, "jobs", "p00.json")), CHUNK, len(chunks)))
print("sources.json     %7d B  (已写入 jobsCount)" % n_src)
print("首页需要下载：home.json + 页面 + css + js ≈ %d KB（gzip 后约 %d KB）" %
      ((n_home + 11065 + 12556 + 12047) / 1024, (n_home + 11065 + 12556 + 12047) / 1024 / 3.2))

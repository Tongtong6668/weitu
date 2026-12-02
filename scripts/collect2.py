# -*- coding: utf-8 -*-
"""卫途 · 增量采集脚本（GitHub Actions 与本地共用）

职责边界（硬约束）：
1. 只向 data/pending.json 追加「待人工核验」线索，**绝不修改 data/jobs.json**。
2. 抓不到就是抓不到，如实写入 data/refresh.json 的失败原因，不编造岗位与截止日期。
3. 去重：规范化 URL 后与 jobs.json、pending.json 比对。
"""
import hashlib
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse, urlsplit, urlunsplit

HERE = os.path.dirname(os.path.abspath(__file__))          # .../github-pages-live/scripts
ROOT = os.path.dirname(HERE)                               # .../github-pages-live
DATA = os.path.join(ROOT, "data")
PENDING = os.path.join(DATA, "pending.json")
REFRESH = os.path.join(DATA, "refresh.json")
JOBS = os.path.join(DATA, "jobs.json")

CST = timezone(timedelta(hours=8))
UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
}

# 招聘相关关键词（用于标题过滤，宁宽勿严，避免漏掉公告）
KW = ("招聘", "招募", "招录", "招考", "应聘", "岗位", "人才", "博士后", "编外",
      "聘用", "引进", "选聘", "公开选调", "合同制", "劳务派遣", "拟聘", "面试")

# 需要排除的噪声标题（非岗位性质）
NOISE = ("公示", "结果", "名单", "成绩", "准考证", "缴费", "考试大纲", "拟录用",
         "招生", "志愿者", "宣讲", "调研", "考察", "体检", "暑期学校", "研修",
         "培训通知", "座谈", "交流会", "讲座", "获奖", "表彰", "评审")

# 采集源配置：只放「列表页可直接抓、结构稳定」的来源
SOURCES = [
    {"name": "中国疾控中心", "url": "https://www.chinacdc.cn/tzgg/", "base": "https://www.chinacdc.cn"},
    {"name": "北京大学公共卫生学院", "url": "https://sph.pku.edu.cn/xwgg/tzgg.htm", "base": "https://sph.pku.edu.cn"},
    {"name": "复旦大学公共卫生学院", "url": "https://sph.fudan.edu.cn/", "base": "https://sph.fudan.edu.cn"},
    {"name": "中山大学公共卫生学院", "url": "https://sph.sysu.edu.cn/", "base": "https://sph.sysu.edu.cn"},
    {"name": "西安交通大学公共卫生学院", "url": "http://sph.xjtu.edu.cn/", "base": "http://sph.xjtu.edu.cn"},
    {"name": "吉林大学公共卫生学院", "url": "https://sph.jlu.edu.cn/", "base": "https://sph.jlu.edu.cn"},
    {"name": "武汉大学公共卫生学院（学校院系导航）", "url": "https://sph.whu.edu.cn/", "base": "https://sph.whu.edu.cn"},
    {"name": "首都医科大学公共卫生学院", "url": "https://sph.ccmu.edu.cn/", "base": "https://sph.ccmu.edu.cn"},
    {"name": "中南大学湘雅公共卫生学院", "url": "https://sph.csu.edu.cn/", "base": "https://sph.csu.edu.cn"},
    {"name": "南京医科大学公共卫生学院", "url": "https://gwxy.njmu.edu.cn/", "base": "https://gwxy.njmu.edu.cn"},
    {"name": "南方医科大学公共卫生学院", "url": "https://portal.smu.edu.cn/gwxy/", "base": "https://portal.smu.edu.cn"},
    {"name": "深圳市卫生健康委", "url": "https://wjw.sz.gov.cn/", "base": "https://wjw.sz.gov.cn"},
    {"name": "北京协和医院", "url": "https://www.pumch.cn/", "base": "https://www.pumch.cn"},
    {"name": "清华大学学生职业发展指导中心", "url": "https://career.tsinghua.edu.cn/", "base": "https://career.tsinghua.edu.cn"},
    {"name": "复旦大学就业指导与生涯发展处", "url": "https://career.fudan.edu.cn/", "base": "https://career.fudan.edu.cn"},
    {"name": "华中科技大学就业信息网", "url": "https://job.hust.edu.cn/", "base": "https://job.hust.edu.cn"},
]


def now_cn():
    return datetime.now(CST).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def norm_url(u):
    """URL 规范化用于去重：去锚点、去常见跟踪参数、统一末尾斜杠。"""
    try:
        sp = urlsplit(u.strip())
        q = [p for p in sp.query.split("&") if p and not p.lower().startswith(("utm_", "spm", "from", "share"))]
        path = re.sub(r"/+$", "", sp.path)
        return urlunsplit((sp.scheme.lower(), sp.netloc.lower(), path or "/", "&".join(q), ""))
    except Exception:
        return u.strip()


def key_of(title, org, url):
    clean_title = re.sub(r"\s+", "", title or "")
    raw = f"{norm_url(url)}|{(org or '').strip()}|{clean_title}"
    return "p" + hashlib.md5(raw.encode("utf-8")).hexdigest()[:12]


def fetch(url, timeout=25, retries=2):
    """抓取页面。DNS/TLS 握手类偶发错误重试一次，连续失败才放弃。"""
    last = None
    for attempt in range(retries + 1):
        try:
            return _fetch_once(url, timeout)
        except Exception as e:  # noqa: BLE001 - 需要区分的只有是否值得重试
            last = e
            name = type(e).__name__
            msg = str(e)
            transient = (
                "name resoluti" in msg
                or "BAD_ECPOINT" in msg
                or "timed out" in msg
                or "Connection reset" in msg
                or name in ("URLError", "TimeoutError", "ConnectionResetError")
            )
            if not transient or attempt == retries:
                raise
            time.sleep(1.5 * (attempt + 1))
    raise last


def _fetch_once(url, timeout):
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        raw = r.read()
        enc = "utf-8"
        ct = r.headers.get("Content-Type", "") or ""
        m = re.search(r"charset=([\w-]+)", ct, re.I)
        if m:
            enc = m.group(1)
        else:
            m2 = re.search(rb'charset=["\']?([\w-]+)', raw[:2000], re.I)
            if m2:
                enc = m2.group(1).decode("ascii", "ignore")
        try:
            return r.geturl(), raw.decode(enc, "replace")
        except LookupError:
            return r.geturl(), raw.decode("utf-8", "replace")


def extract_links(html, base, page_url):
    """从列表页提取 (title, abs_url)，按招聘关键词过滤。"""
    out = []
    # 抓所有 a 标签，取可见文本
    for m in re.finditer(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', html, re.S | re.I):
        href, inner = m.group(1), m.group(2)
        title = re.sub(r"<[^>]+>", "", inner)
        title = re.sub(r"\s+", " ", title).strip()
        title = title.replace("&nbsp;", " ").strip()
        # 清理标题：去掉尾部日期与开头序号
        title = re.sub(r"\s*\d{4}[-./年]\d{1,2}[-./月]\d{1,2}日?\s*$", "", title)
        title = re.sub(r"\s*\d{4}[-./]\d{1,2}\s*$", "", title)
        title = re.sub(r"^\s*\d{1,3}\s+", "", title)
        title = re.sub(r"^\s*[\[\(（【]\s*\d{1,3}\s*[\]\)）】]\s*", "", title)
        title = title.strip()
        if len(title) < 8 or len(title) > 120:
            continue
        if not any(k in title for k in KW):
            continue
        if any(n in title for n in NOISE):
            continue
        if href.startswith(("javascript:", "#", "mailto:", "tel:")):
            continue
        absu = urljoin(page_url or base, href)
        if not absu.startswith("http"):
            continue
        # 过滤非文章页
        if re.search(r"\.(jpg|jpeg|png|gif|pdf|doc|docx|xls|xlsx|zip|rar)$", absu, re.I):
            continue
        out.append((title, absu))
    # 去重（同一 URL 多次出现取首个标题）
    seen, uniq = set(), []
    for t, u in out:
        k = norm_url(u)
        if k in seen:
            continue
        seen.add(k)
        uniq.append((t, u))
    return uniq


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def main():
    trigger = os.environ.get("WEITU_TRIGGER", "manual")
    os.makedirs(DATA, exist_ok=True)

    jobs = load_json(JOBS, [])
    pending = load_json(PENDING, [])
    seen = {norm_url(j.get("url", "")) for j in jobs if j.get("url")}
    seen |= {norm_url(p.get("url", "")) for p in pending if p.get("url")}

    print(f"启动采集｜触发方式={trigger}｜现有岗位 {len(jobs)}｜待核验线索 {len(pending)}")

    stats = []
    added = 0
    for src in SOURCES:
        item = {"name": src["name"], "url": src["url"], "status": "fail",
                "found": 0, "added": 0, "error": "", "checked_at": now_cn()}
        t0 = time.time()
        try:
            final_url, html = fetch(src["url"])
            links = extract_links(html, src["base"], final_url)
            item["found"] = len(links)
            item["status"] = "ok"
            for title, u in links[:40]:
                nu = norm_url(u)
                if nu in seen:
                    continue
                seen.add(nu)
                pending.append({
                    "id": key_of(title, "", u),
                    "title": title[:120],
                    "org": "",
                    "province": "",
                    "city": "",
                    "degree": [],
                    "major": "",
                    "category": "",
                    "type": "招聘",
                    "deadline": None,          # 截止日期必须来自原文，采集阶段不猜
                    "published": None,
                    "checked": None,
                    "verification": "待人工核验",  # 未经查阅原文绝不标已核验
                    "url": u,
                    "src": src["name"],
                    "source": "自动采集",
                    "found_at": now_cn(),
                    "note": f"由 {src['name']} 列表页自动发现，标题与链接为原文；岗位条件、学历、截止时间须查阅原文后填写。",
                })
                added += 1
                item["added"] += 1
        except urllib.error.HTTPError as e:
            item["error"] = f"HTTP {e.code}"
        except Exception as e:
            item["error"] = f"{type(e).__name__}: {str(e)[:100]}"
        item["seconds"] = round(time.time() - t0, 1)
        print(f"  [{item['status']}] {src['name']} 找到 {item['found']} 新增 {item['added']} {item['error']}")
        stats.append(item)

    ok_n = sum(1 for x in stats if x["status"] == "ok")
    refresh = {
        "updated_at": now_cn(),
        "trigger": trigger,
        "sources_total": len(SOURCES),
        "sources_ok": ok_n,
        "sources_fail": len(SOURCES) - ok_n,
        "found": sum(x["found"] for x in stats),
        "added": added,
        "pending_total": len(pending),
        "jobs_total": len(jobs),
        "detail": stats,
        "notice": "自动采集结果一律进入「待人工核验」队列；截止日期、学历、专业等条件须查阅原文后填写。",
    }

    with open(PENDING, "w", encoding="utf-8") as f:
        json.dump(pending, f, ensure_ascii=False, separators=(",", ":"))
    with open(REFRESH, "w", encoding="utf-8") as f:
        json.dump(refresh, f, ensure_ascii=False, indent=1)

    # 保留一份追加式运行日志
    log = os.path.join(DATA, "collect-log.jsonl")
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps({k: refresh[k] for k in
                            ("updated_at", "trigger", "sources_ok", "sources_fail", "found", "added")},
                           ensure_ascii=False) + "\n")

    print(f"\n完成：来源成功 {ok_n}/{len(SOURCES)}｜发现 {refresh['found']}｜新增线索 {added}｜待核验共 {len(pending)}")
    print("jobs.json 未被修改（只写 pending.json 与 refresh.json）")


if __name__ == "__main__":
    main()

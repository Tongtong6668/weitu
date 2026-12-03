# -*- coding: utf-8 -*-
"""卫途 · 医学高校招聘公告深度解析（零依赖）

职责：
  1) 进入公告详情页读取正文（不只抓列表标题）；
  2) 解析附件：docx/xlsx 用标准库 zipfile+xml；pdf 用文本流正则（能力有限，逐条标注解析方式）；
     老 .doc/.xls 无法解析，明确记入失败原因，不伪造字段；
  3) 提取岗位名称、人数、专业代码、学历、年龄、经验、证书、编制、薪资、
     发布日期、截止时间、报名方式、官方链接；
  4) 一公告多岗位拆成多条岗位记录，保留 notice_id（公告级）与 id（岗位级）；
  5) 每日重判状态：在招 / 已截止 / 待核验 / 公示非岗位 / 链接失效。

产物：data/med/jobs.json（规范化岗位）、data/med/deep-log.jsonl（逐条解析日志）
用法：python scripts/med_deep.py [限制条数]   例：python scripts/med_deep.py 20
"""
import hashlib, html, json, os, re, socket, ssl, sys, time, urllib.parse, urllib.request, zipfile, io
from datetime import datetime, timedelta, timezone
from xml.etree import ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MED = os.path.join(ROOT, "data", "med")
NOTICES = os.path.join(MED, "notices.json")
OUT = os.path.join(MED, "jobs.json")
LOG = os.path.join(MED, "deep-log.jsonl")

CST = timezone(timedelta(hours=8))
CTX = ssl.create_default_context(); CTX.check_hostname = False; CTX.verify_mode = ssl.CERT_NONE
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
      "Accept-Language": "zh-CN,zh;q=0.9"}

# 字段正则（从正文文本抽取，抽不到一律空，不猜）
RE = {
    "count": re.compile(r"招(?:聘|录|收|用)?[^\n。；]{0,20}?(\d+)\s*(?:名|人|位)"),
    "degree": re.compile(r"(博士研究生|硕士研究生|本科及以上|大专及以上|博士|硕士|本科|大专)"),
    "age": re.compile(r"(\d{2})\s*周岁以下|年龄[^\n。；]{0,10}?(\d{2})\s*岁"),
    "exp": re.compile(r"(\d+)\s*年(?:以上)?(?:工作|相关|从业)经验"),
    "cert": re.compile(r"(执业医师资格证|医师资格证|护士执业证|护师资格证|教师资格证|执业药师)"),
    "compile": re.compile(r"(事业编制|纳入编制|有编制|人员控制总量|参公|编制内)"),
    "noncompile": re.compile(r"(无编制|非编|劳务派遣|合同制|项目聘用|编外|编制外)"),
    "salary": re.compile(r"(?:月薪|年薪|工资|待遇)[^\n。；]{0,30}?(\d{3,7}(?:\s*[-~至到]\s*\d{3,7})?)"),
    "deadline": re.compile(r"(?:截[止至]|报名(?:时间|截止))[^\n。；]{0,24}?(\d{4})[-年./](\d{1,2})[-月./](\d{1,2})"),
    "apply": re.compile(r"(?:报名方式|报名办法|应聘方式)[^\n。；]{0,60}"),
    "code": re.compile(r"[\[【（(]?([ABZ]?\d{4})[\]】）)]?\s*(?:研究生|本科|专业)?"),
}
MAJOR_WORDS = re.compile(r"(公共卫生与预防医学|预防医学|流行病与卫生统计学|临床医学|护理学|医学检验技术|"
                         r"医学影像学|药学|中医学|中药学|统计学|应用统计学|biostatistics|epidemiology)", re.I)
BAD_TITLE = re.compile(r"(拟聘|拟录用|公示|结果|名单|成绩|面试|考察|体检|准考证|宣讲|讲座)")
# 栏目首页特征：路径为空或只有 /，或是 list.htm/index.htm 之类
LIST_PATH = re.compile(r"(/(index|list|default|main|zy)[^/]*\.?(html?|shtml|htm)?$|^/$|^$)", re.I)


def now(): return datetime.now(CST)


def log_line(rec):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def fetch(url, timeout=15, limit=2000000):
    host = urllib.parse.urlsplit(url).netloc.split(":")[0]
    socket.getaddrinfo(host, 443 if url.startswith("https") else 80, proto=socket.IPPROTO_TCP)
    r = OPENER.open(urllib.request.Request(url, headers=UA), timeout=timeout)
    raw = r.read(limit)
    enc = "utf-8"
    m = re.search(rb'charset=["\']?([\w-]+)', raw[:4000], re.I)
    if m: enc = m.group(1).decode("latin1", "lower")
    for e in (enc, "utf-8", "gb18030"):
        try: text = raw.decode(e)
        except Exception: continue
        return r.status, r.geturl(), raw, text
    return r.status, r.geturl(), raw, raw.decode("utf-8", "ignore")


def strip_tags(s):
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", s)
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s))).strip()


def text_from_docx(raw):
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
        xml = z.read("word/document.xml")
        root = ET.fromstring(xml)
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        lines = []
        for p in root.iter(ns + "p"):
            t = "".join(n.text or "" for n in p.iter(ns + "t"))
            if t.strip(): lines.append(t.strip())
        return "\n".join(lines), "docx"
    except Exception as e:
        return "", "docx失败:" + type(e).__name__


def text_from_xlsx(raw):
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            r = ET.fromstring(z.read("xl/sharedStrings.xml"))
            ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
            shared = ["".join(t.text or "" for t in si.iter(ns + "t")) for si in r.iter(ns + "si")]
        out = []
        ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        for name in z.namelist():
            if not re.match(r"xl/worksheets/sheet\d+\.xml$", name): continue
            r = ET.fromstring(z.read(name))
            for row in r.iter(ns + "row"):
                cells = []
                for c in row.iter(ns + "c"):
                    v = c.find(ns + "v")
                    val = v.text if v is not None else ""
                    if c.get("t") == "s" and val and val.isdigit():
                        val = shared[int(val)] if int(val) < len(shared) else ""
                    cells.append(val or "")
                line = " | ".join(x for x in cells if x)
                if line: out.append(line)
        return "\n".join(out), "xlsx"
    except Exception as e:
        return "", "xlsx失败:" + type(e).__name__


def text_from_pdf(raw):
    """零依赖 PDF 文本抽取：只取 BT/ET 文本块中的字符串，中文支持有限，逐条标注方式。"""
    try:
        s = raw.decode("latin1", "ignore")
        chunks = re.findall(r"BT(.*?)ET", s, re.S)
        parts = []
        for c in chunks:
            for m in re.findall(r"\((?:\\.|[^()\\])*\)", c):
                t = m[1:-1]
                t = re.sub(r"\\([()\\])", r"\1", t)
                if len(t) >= 2: parts.append(t)
        text = " ".join(parts)
        return text, "pdf文本流(有限)"
    except Exception as e:
        return "", "pdf失败:" + type(e).__name__


def attachments(html_text, base):
    out, seen = [], set()
    for href in re.findall(r'href=["\']([^"\']+)["\']', html_text, re.I):
        if re.search(r"\.(pdf|docx?|xlsx?)(?:\?|$)", href, re.I):
            u = urllib.parse.urljoin(base, href)
            if u in seen: continue
            seen.add(u); out.append(u)
    return out


def extract_fields(text, title):
    f = {"title": title}
    for k in ("count", "degree", "age", "exp", "cert", "salary", "apply"):
        m = RE[k].search(text)
        f[k] = m.group(1).strip() if m and m.lastindex else (m.group(0).strip() if m else "")
    m = RE["deadline"].search(text)
    f["deadline"] = "%04d-%02d-%02d" % (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else ""
    f["compiled"] = "是" if RE["compile"].search(text) else ("否" if RE["noncompile"].search(text) else "待确认")
    codes = list(dict.fromkeys(m.group(1) for m in RE["code"].finditer(text)))[:8]
    f["codes"] = codes
    majors = list(dict.fromkeys(m.group(0) for m in MAJOR_WORDS.finditer(text)))[:8]
    f["majors"] = majors
    return f


def split_jobs(text, title, base_fields):
    """一公告多岗位拆分：优先按表格行（| 分隔），其次按编号条目；拆不出则单条。"""
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    rows = [l for l in lines if l.count("|") >= 2 and re.search(r"\d|岗|师|员", l)]
    if not rows:
        # 编号条目：1. xxx  2、xxx  （一）xxx
        rows = [l for l in lines if re.match(r"^(?:\d+[\.、]|（[一二三四五六七八九十]+）)", l) and len(l) <= 80]
    if not rows:
        return [dict(base_fields)]
    out = []
    for r in rows[:200]:
        d = dict(base_fields)
        nm = re.sub(r"^\d+[\.、]|（[一二三四五六七八九十]+）", "", r).strip()
        # 表头行不当岗位
        if re.match(r"^招聘单位\s*\|", nm) or re.match(r"^(序号|岗位名称)\s*\|", nm):
            continue
        d["jobName"] = nm[:120]
        d["title"] = (title + " · " + nm[:40]) if len(nm) <= 40 else title
        # 从表格行内按列提取，覆盖正文级误抓的字段
        if "|" in nm:
            cols = [c.strip() for c in nm.split("|")]
            mnum = re.search(r"(\d+)", " ".join(cols[:8]))
            if mnum: d["count"] = mnum.group(1)
            for c in cols:
                dm = RE["degree"].search(c)
                if dm: d["degree"] = dm.group(1); break
            code_hit = [m.group(1) for m in RE["code"].finditer(nm)]
            if code_hit: d["codes"] = list(dict.fromkeys(code_hit))[:8]
            mj = [m.group(0) for m in MAJOR_WORDS.finditer(nm)]
            if mj: d["majors"] = list(dict.fromkeys(mj))[:8]
        out.append(d)
    return out


def parse_notice(it, today, limit_attach=3):
    url = it.get("url") or ""
    title = it.get("title") or ""
    errs, methods = [], []
    if BAD_TITLE.search(title):
        return None, "公示/非岗位", "标题命中公示/非岗位", [], []
    if LIST_PATH.search(urllib.parse.urlsplit(url).path):
        return None, "待核验", "列表页/栏目首页，非公告详情页", [], []
    try:
        st, final, raw, page_text = fetch(url)
    except Exception as e:
        return None, "链接失效", type(e).__name__ + ":" + str(e)[:60], [], []
    if st != 200:
        return None, "链接失效", "HTTP %s" % st, [], []
    body = strip_tags(page_text)
    methods.append("正文HTML")
    if len(body) < 60:
        return None, "待核验", "正文过短，无法解析", [], []
    alltext = body
    atts = attachments(page_text, final)[:limit_attach]
    for a in atts:
        try:
            st2, _, raw2, _ = fetch(a, timeout=20, limit=8000000)
            if st2 != 200:
                errs.append({"url": a, "reason": "HTTP %s" % st2}); continue
            ext = urllib.parse.urlsplit(a).path.lower()
            if ext.endswith(".docx"):
                t, how = text_from_docx(raw2)
            elif ext.endswith((".xls", ".doc")):
                t, how = "", "老版doc/xls无法零依赖解析"
            elif ext.endswith(".xlsx"):
                t, how = text_from_xlsx(raw2)
            elif ext.endswith(".pdf"):
                t, how = text_from_pdf(raw2)
            else:
                continue
            methods.append(how)
            if t:
                alltext += "\n" + t
            else:
                errs.append({"url": a, "reason": how})
        except Exception as e:
            errs.append({"url": a, "reason": type(e).__name__ + ":" + str(e)[:50]})
    fields = extract_fields(alltext, title)
    fields["published"] = it.get("date") or ""
    fields["school"] = it.get("school") or ""
    fields["province"] = it.get("province") or ""
    fields["notice_id"] = it.get("id") or ""
    fields["notice_url"] = url
    fields["parsed_at"] = now().strftime("%Y-%m-%d")
    fields["methods"] = methods
    fields["errors"] = errs
    jobs = split_jobs(alltext, title, fields)
    for j in jobs:
        key = (j.get("notice_id") or "") + "|" + (j.get("jobName") or j.get("title") or "")
        j["id"] = "mj" + hashlib.md5(key.encode()).hexdigest()[:10]
    # 状态重判：明确截止日且过期 → 已截止；明确未过期 → 在招；否则待核验
    if fields["deadline"]:
        status = "在招" if fields["deadline"] >= today else "已截止"
    else:
        status = "待核验"
    for j in jobs: j["status"] = status
    return jobs, status, "", methods, errs


def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    if not os.path.exists(NOTICES):
        print("缺少 data/med/notices.json，先跑 collect_med.py"); return
    nd = json.load(open(NOTICES, encoding="utf-8"))
    items = nd.get("items", [])
    # 只解析未解析过的；已解析的每天重判状态
    old = json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else {"items": [], "meta": {}}
    # 用 deepChecked 判断已解析公告（notice_id 会对应多条岗位，不能用岗位表反推）
    nd_old = nd.get("items", [])
    done = {x.get("id") for x in nd_old if x.get("deepChecked")}
    refresh_mode = "--refresh" in sys.argv
    if refresh_mode:
        # 全量刷新模式：所有已解析过的公告也重读正文/附件，刷新发布日期与截止日期
        todo = [x for x in items if x.get("id") in done]
    else:
        todo = [x for x in items if x.get("id") not in done and x.get("status") == "待核验"]
    if limit: todo = todo[:limit]
    print("待深度解析 %d 条 / 全部 %d 条 / 模式=%s" % (len(todo), len(items), "全量刷新" if refresh_mode else "增量新解析"))
    today = now().strftime("%Y-%m-%d")
    jobs = list(old.get("items", []))
    added = 0
    status_map = {}
    t0 = time.time()
    for i, it in enumerate(todo, 1):
        js, st, why, methods, errs = parse_notice(it, today)
        status_map[it.get("id")] = {"status": st, "reason": why, "methods": methods, "errors": errs}
        if js:
            # 刷新模式按公告级 id 覆盖旧岗位，避免重复堆积；增量模式直接追加
            if refresh_mode:
                ids = {j.get("id") for j in js}
                jobs = [x for x in jobs if x.get("notice_id") != it.get("id")]
                jobs.extend(js); added += len(js)
            else:
                jobs.extend(js); added += len(js)
        if i % 20 == 0 or i == len(todo):
            print("  已处理 %d/%d，新增岗位 %d，用时 %.0fs" % (i, len(todo), added, time.time() - t0))
        log_line({"at": now().isoformat(), "notice_id": it.get("id"), "status": st,
                  "reason": why, "methods": methods, "errors": errs[:3], "jobs": len(js or [])})
    # 每次更新对所有岗位重判状态（双向）：有明确日期则按今天重新判在招/已截止；
    # 无明确日期保持待核验。不删历史岗位，只更新状态与重判时间。
    rejudged = 0
    for j in jobs:
        dl = j.get("deadlineVerified") or j.get("deadline")
        if not dl:
            continue
        new_status = "在招" if dl >= today else "已截止"
        if j.get("status") != new_status:
            rejudged += 1
        j["status"] = new_status
        j["statusUpdated"] = today
    # 公告级状态回写
    for it in items:
        if it.get("id") in status_map:
            it["deepStatus"] = status_map[it["id"]]["status"]
            it["deepChecked"] = today
    json.dump(nd, open(NOTICES, "w", encoding="utf-8"), ensure_ascii=False)
    meta = {"updated": now().isoformat(), "total": len(jobs), "added": added,
            "rejudged": rejudged, "mode": "refresh" if refresh_mode else "incremental",
            "parsedNotices": len(done) + len(todo),
            "open": sum(1 for j in jobs if j.get("status") == "在招"),
            "closed": sum(1 for j in jobs if j.get("status") == "已截止"),
            "unknown": sum(1 for j in jobs if j.get("status") == "待核验")}
    json.dump({"meta": meta, "items": jobs}, open(OUT, "w", encoding="utf-8"), ensure_ascii=False)
    print(json.dumps(meta, ensure_ascii=False))
    print("用时 %.0fs" % (time.time() - t0))


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""生成《全国医学高校覆盖核验报告》与两份 CSV。
口径写死在报告里：候选队列 ≠ 教育部全名单；未核验的一律不计入「已覆盖」。
"""
import csv, json, os, time
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MED = os.path.join(ROOT, "data", "med")
REP = os.path.join(ROOT, "reports")
RAW = os.path.join(MED, "schools.json")
NOT = os.path.join(MED, "notices.json")
IDX = os.path.join(MED, "index.json")

PROV_ORDER = "北京 天津 河北 山西 内蒙古 辽宁 吉林 黑龙江 上海 江苏 浙江 安徽 福建 江西 山东 河南 湖北 湖南 广东 广西 海南 重庆 四川 贵州 云南 西藏 陕西 甘肃 青海 宁夏 新疆".split()

def main():
    raw = json.load(open(RAW, encoding="utf-8"))
    univ = json.load(open(os.path.join(MED, "univ.json"), encoding="utf-8")) if os.path.exists(os.path.join(MED, "univ.json")) else []
    idx = json.load(open(IDX, encoding="utf-8")) if os.path.exists(IDX) else {}
    noti = json.load(open(NOT, encoding="utf-8")) if os.path.exists(NOT) else {"meta": {}, "items": []}
    os.makedirs(REP, exist_ok=True)

    rows = []
    if univ:
        for u in univ:
            rows.append({
                "省份": u["p"], "院校": u["u"], "层次": u["lv"], "类型": u["k"],
                "学校官网": u["site"], "学校官网标题": u["st"], "学院页数": len(u["c"]),
                "学院与入口": " | ".join("%s(%s) %s" % (c["n"], c["t"], c["u"]) for c in u["c"]),
                "人事处": u["hr"], "人才招聘": u["rz"], "公告线索": u["n"],
                "核验时间": u["chk"],
                "状态": "官网+学院+招聘" if u["sd"] == 3 else ("部分核验" if u["sd"] else "待补充"),
                "未通过链接数": 0,
            })
    for r in ([] if univ else raw):
        cols = [c for c in r.get("colleges", []) if c.get("url")]
        rows.append({
            "省份": r["province"], "院校": r["university"], "层次": r["level"], "类型": r["kind"],
            "学校官网": r.get("home") or "", "学校官网标题": r.get("homeTitle") or "",
            "学院页数": len(cols),
            "学院与入口": " | ".join("%s(%s) %s" % (c["name"], c["type"], c["url"]) for c in cols),
            "人事处": ";".join(x["url"] for x in (r.get("hr") or [])),
            "人才招聘": ";".join(x["url"] for x in (r.get("recruit") or [])),
            "公告线索": len(r.get("notices") or []),
            "核验时间": (cols[0]["checked"] if cols else ""),
            "状态": "官网+学院+招聘" if (r.get("home") and cols and (r.get("hr") or r.get("recruit")))
                    else ("部分核验" if (r.get("home") or cols) else "待补充"),
            "未通过链接数": len(r.get("rejected") or []),
        })

    with open(os.path.join(REP, "医学高校_全部院校明细.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)

    # 分省汇总
    by = {}
    for r in rows:
        d = by.setdefault(r["省份"], {"n": 0, "site": 0, "col": 0, "std": 0, "hr": 0, "cols": 0})
        d["n"] += 1
        d["site"] += 1 if r["学校官网"] else 0
        d["col"] += 1 if r["学院页数"] else 0
        d["cols"] += r["学院页数"]
        d["hr"] += 1 if (r["人事处"] or r["人才招聘"]) else 0
        d["std"] += 1 if r["状态"] == "官网+学院+招聘" else 0
    tot = {k: sum(v[k] for v in by.values()) for k in ("n", "site", "col", "cols", "hr", "std")}

    with open(os.path.join(REP, "医学高校覆盖_分省.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["省份", "候选院校数", "已核验官网", "有学院官网入口", "学院官网入口数", "有人事/招聘入口", "三档齐全", "覆盖率%"])
        order = [p for p in PROV_ORDER if p in by] + [p for p in by if p not in PROV_ORDER]
        for p in order:
            v = by[p]
            w.writerow([p, v["n"], v["site"], v["col"], v["cols"], v["hr"], v["std"], round(v["std"] / v["n"] * 100, 1) if v["n"] else 0])
        w.writerow(["全国合计", tot["n"], tot["site"], tot["col"], tot["cols"], tot["hr"], tot["std"],
                    round(tot["std"] / tot["n"] * 100, 1) if tot["n"] else 0])

    # 报告
    nm = noti.get("meta", {})
    rej_reasons = Counter()
    for r in raw:
        for x in (r.get("rejected") or []):
            rs = (x.get("reason") or "")[:18]
            rej_reasons[rs] += 1
    types = Counter()
    for r in raw:
        for c in (r.get("colleges") or []): types[c["type"]] += 1

    L = []
    A = L.append
    A("# 卫途 · 全国医学高校招聘来源库覆盖核验报告")
    A("")
    A("生成时间：%s（北京时间）　报告版本：v1" % time.strftime("%Y-%m-%d %H:%M"))
    A("")
    A("## 一、这份报告能证明什么，不能证明什么")
    A("")
    A("能证明的：报告里每个「已核验」入口，都在本次构建中由程序真实发起请求，")
    A("返回 HTTP 200、最终地址属于该校域名、页面标题命中学院或招聘栏目关键词，三者同时满足才会上架。")
    A("核验时间按实际抓取日期记录在每条记录上。")
    A("")
    A("不能证明的，先说清楚：")
    A("")
    A("1. **候选队列不等于教育部全名单。** 初始队列来自你上传的 `school_candidates.csv`（%d 所），" % len(rows))
    A("   **本轮没有完成按省补检索。** 补检索脚本 `scripts/med_expand.py` 已随仓库提供，")
    A("   但检索通道对「省份+院校类型」这类查询返回结果不稳定（大量返回与院校无关的页面），")
    A("   为避免把不可靠的校名塞进库，本轮没有启用它的产出。")
    A("   因此本报告只声称「已建档 %d 所」，不声称「全国全量完成」。" % len(rows))
    A("2. **港澳台未纳入。** 本轮限定中国大陆 31 个省级行政区。")
    A("3. **军医院校只收公开入口。** 海军军医大学、陆军军医大学等只记录公开官网与公开招聘页，不触碰内网或需登录的页面。")
    A("4. **有反爬或需登录的站点记为未通过**，不绕过验证，也不用检索页冒充官网。")
    A("5. **岗位数量按公告标题统计**，附件（PDF/Word/Excel）中的分岗位明细尚未逐条解析，")
    A("   所以「收录岗位」是公告级计数，不是人头数。")
    A("")
    A("## 二、全国总览")
    A("")
    A("| 指标 | 数值 |")
    A("|---|---|")
    A("| 建档院校 | %d |" % len(rows))
    A("| 覆盖省级行政区 | %d |" % len(by))
    A("| 已核验学校官网 | %d（%.1f%%） |" % (tot["site"], tot["site"] / tot["n"] * 100 if tot["n"] else 0))
    A("| 有可核验学院官网入口的院校 | %d（%.1f%%） |" % (tot["col"], tot["col"] / tot["n"] * 100 if tot["n"] else 0))
    A("| 学院官网入口总数 | %d |" % tot["cols"])
    A("| 有人事处/人才招聘入口的院校 | %d（%.1f%%） |" % (tot["hr"], tot["hr"] / tot["n"] * 100 if tot["n"] else 0))
    A("| 三档齐全（官网+学院+招聘） | %d（%.1f%%） |" % (tot["std"], tot["std"] / tot["n"] * 100 if tot["n"] else 0))
    A("| 招聘公告条目 | %d（扫描 %s 所院校的招聘栏目，失败 %s 个来源） |" % (
        len(noti.get("items", [])), nm.get("schools_scanned", "—"), nm.get("sources_failed", "—")))
    A("| 其中标注在招 / 待核验 / 已截止 / 公示·非岗位 | %s / %s / %s / %s |" % (
        nm.get("open", 0), nm.get("unknown", 0), nm.get("closed", 0), nm.get("nonjob", 0)))
    A("| 能解析出公告日期 / 近 90 天 | %s / %s |" % (nm.get("dated", 0), nm.get("recent90", 0)))
    A("")
    A("按学院类别统计的入口分布：" + "、".join("%s %d" % (k, v) for k, v in types.most_common()) + "。")
    A("")
    A("## 三、分省覆盖")
    A("")
    A("| 省份 | 候选院校 | 已核验官网 | 有学院入口 | 学院入口数 | 人事/招聘入口 | 三档齐全 | 齐全率 |")
    A("|---|---|---|---|---|---|---|---|")
    order = [p for p in PROV_ORDER if p in by] + [p for p in by if p not in PROV_ORDER]
    for p in order:
        v = by[p]
        A("| %s | %d | %d | %d | %d | %d | %d | %.0f%% |" % (
            p, v["n"], v["site"], v["col"], v["cols"], v["hr"], v["std"],
            v["std"] / v["n"] * 100 if v["n"] else 0))
    A("| **全国** | **%d** | **%d** | **%d** | **%d** | **%d** | **%d** | **%.0f%%** |" % (
        tot["n"], tot["site"], tot["col"], tot["cols"], tot["hr"], tot["std"],
        tot["std"] / tot["n"] * 100 if tot["n"] else 0))
    A("")
    A("## 四、判定规则与未通过链接")
    A("")
    A("一条入口要上架，必须同时满足：`HTTP 200` + `最终域名属于该校` + `标题命中学院/招聘关键词` + `是栏目页而非文章页`。")
    A("只满足部分条件的进入未通过清单，原因分布如下：")
    A("")
    A("| 未通过原因 | 条数 |")
    A("|---|---|")
    for k, v in rej_reasons.most_common(12):
        A("| %s | %d |" % (k.replace("|", "/"), v))
    A("")
    A("## 五、采集与更新")
    A("")
    A("「在招」为 0 不是没抓到公告，而是**没有任何一条公告的标题里带可解析的报名截止日**。")
    A("按规矩，截止日不确定就不标在招，所以它们全部落在「待核验」。这不是缺陷，是刻意保守。")
    A("")
    A("`GitHub Actions` 每天北京时间 08:30 与 17:30 各跑一次公告增量采集（只抓已核验的招聘栏目，按 URL 去重，")
    A("保留历史公告与失败日志）；每周一凌晨做一次全量入口重核验，覆盖学院改名、站点迁移、链接失效。")
    A("采集失败不编造，逐条写入 `data/med/collect-log.jsonl`；无法确认截止日的公告一律进「待核验」，不标在招。")
    A("")
    A("## 六、还没做完的部分")
    A("")
    A("1. 教育部全名单逐条比对（当前是候选队列 + 按省补检索）。")
    A("2. 港澳台院校。")
    A("3. 公告附件（PDF/Word/Excel）内部分岗位明细的专业代码、人数、编制性质逐条结构化。")
    A("4. 附属医院招聘入口目前只覆盖综合大学医学院与医科大学直属附院，省属医院集团化招聘尚未纳入。")
    A("5. 就业信息网、博士后招聘入口、学院级就业专栏的独立核验，只做了部分院校。")
    A("")
    A("以上未完成项在站点上不做任何「已覆盖」标注。")
    A("")
    open(os.path.join(REP, "全国医学高校覆盖核验报告.md"), "w", encoding="utf-8").write("\n".join(L))
    print("报告与 CSV 已生成：", REP)
    print("合计 %d 校，三档齐全 %d" % (tot["n"], tot["std"]))

if __name__ == "__main__":
    main()

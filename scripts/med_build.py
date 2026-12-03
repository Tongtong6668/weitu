# -*- coding: utf-8 -*-
"""把发现结果 data/med/schools.json 压成前端用的轻量库 data/med/univ.json + index.json。
只保留已核验字段；未核验的留在 raw 文件里，不上前端，避免把未核验入口当官方入口展示。
"""
import json, os, re, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MED = os.path.join(ROOT, "data", "med")
RAW = os.path.join(MED, "schools.json")
NOTICES = os.path.join(MED, "notices.json")
OUT = os.path.join(MED, "univ.json")
IDX = os.path.join(MED, "index.json")

CITIES = ("北京 上海 天津 重庆 石家庄 唐山 秦皇岛 邯郸 邢台 保定 张家口 承德 沧州 廊坊 衡水 太原 大同 阳泉 长治 晋城 朔州 晋中 运城 忻州 临汾 吕梁 呼和浩特 包头 乌海 赤峰 通辽 鄂尔多斯 呼伦贝尔 巴彦淖尔 乌兰察布 沈阳 大连 鞍山 抚顺 本溪 丹东 锦州 营口 阜新 辽阳 盘锦 铁岭 朝阳 葫芦岛 长春 吉林 四平 辽源 通化 白山 松原 白城 哈尔滨 齐齐哈尔 鸡西 鹤岗 双鸭山 大庆 伊春 佳木斯 七台河 牡丹江 黑河 绥化 南京 无锡 徐州 常州 苏州 南通 连云港 淮安 盐城 扬州 镇江 泰州 宿迁 杭州 宁波 温州 嘉兴 湖州 绍兴 金华 衢州 舟山 台州 丽水 合肥 芜湖 蚌埠 淮南 马鞍山 淮北 铜陵 安庆 黄山 滁州 阜阳 宿州 六安 亳州 池州 宣城 福州 厦门 莆田 三明 泉州 漳州 南平 龙岩 宁德 南昌 景德镇 萍乡 九江 新余 鹰潭 赣州 吉安 宜春 抚州 上饶 济南 青岛 淄博 枣庄 东营 烟台 潍坊 济宁 泰安 威海 日照 临沂 德州 聊城 滨州 菏泽 郑州 开封 洛阳 平顶山 安阳 鹤壁 新乡 焦作 濮阳 许昌 漯河 三门峡 南阳 商丘 信阳 周口 驻马店 武汉 黄石 十堰 宜昌 襄阳 鄂州 荆门 孝感 荆州 黄冈 咸宁 随州 长沙 株洲 湘潭 衡阳 邵阳 岳阳 常德 张家界 益阳 郴州 永州 怀化 娄底 广州 韶关 深圳 珠海 汕头 佛山 江门 湛江 茂名 肇庆 惠州 梅州 汕尾 河源 阳江 清远 东莞 中山 潮州 揭阳 云浮 南宁 柳州 桂林 梧州 北海 防城港 钦州 贵港 玉林 百色 贺州 河池 来宾 崇左 海口 三亚 成都 自贡 攀枝花 泸州 德阳 绵阳 广元 遂宁 内江 乐山 南充 眉山 宜宾 广安 达州 雅安 巴中 资阳 贵阳 六盘水 遵义 安顺 毕节 铜仁 昆明 曲靖 玉溪 保山 昭通 丽江 普洱 临沧 拉萨 西安 铜川 宝鸡 咸阳 渭南 延安 汉中 榆林 安康 商洛 兰州 嘉峪关 金昌 白银 天水 武威 张掖 平凉 酒泉 庆阳 定西 陇南 西宁 银川 石嘴山 吴忠 固原 中卫 乌鲁木齐 克拉玛依 吐鲁番 哈密").split()

MEDK = re.compile(r"(医学|卫生|健康|护理|中医|中药|药|预防|口腔|康复|检验|影像|临床|基础|附属|公共卫生)")
COL_OK = re.compile(r"(学院|学系|系|医学部|研究院|医院)$")

def college_ok(name, ctype):
    """只认医学相关的学院/学系/医学部/附属医院，挡掉「行政部」「学院动态」这类标题噪声。"""
    n = (name or "").strip()
    if len(n) < 3 or len(n) > 20: return False
    if not COL_OK.search(n): return False
    if n.endswith("医院") and not re.search(r"(附属|临床|口腔|肿瘤|人民|中心)", n): return False
    return bool(MEDK.search(n)) or ctype in ("公共卫生", "护理", "基础医学", "临床医学", "中医药", "医学技术")

def city_of(name, prov):
    for c in sorted(CITIES, key=len, reverse=True):
        if c in name: return c
    return ""

def main():
    raw = json.load(open(RAW, encoding="utf-8"))
    notices = []
    if os.path.exists(NOTICES):
        notices = json.load(open(NOTICES, encoding="utf-8")).get("items", [])
    nby = {}
    for n in notices:
        if n.get("status") == "公示/非岗位":
            continue
        nby[n.get("school", "")] = nby.get(n.get("school", ""), 0) + 1

    out = []
    for r in raw:
        cols = []
        site = r.get("home") or ""
        for c in r.get("colleges", []):
            if not c.get("url"): continue
            nm = c["name"]
            # 「学院」字段里混进学校本身（如校名即页面标题）的，剔掉
            if nm in (r["university"], re.sub(r"(大学|学院|学校)$", "", r["university"])): continue
            if site and c["url"].rstrip("/") == site.rstrip("/"): continue
            # 与学校官网同域且路径为空 → 这是学校首页，不是学院
            import urllib.parse as _u
            cu, su = _u.urlsplit(c["url"]), _u.urlsplit(site) if site else None
            strip = lambda h: h.lower().replace("www.", "", 1)
            if su and cu.path in ("", "/") and strip(cu.netloc) == strip(su.netloc):
                continue
            if not college_ok(nm, c["type"]): continue
            cols.append({"n": nm, "t": c["type"], "u": c["url"]})
        rec = {
            "u": r["university"], "p": r["province"], "city": r.get("city") or city_of(r["university"], r["province"]),
            "lv": r["level"], "k": r["kind"],
            "site": r.get("home") or "", "st": r.get("homeTitle") or "",
            "hr": (r.get("hr") or [{}])[0].get("url", "") if r.get("hr") else "",
            "rz": (r.get("recruit") or [{}])[0].get("url", "") if r.get("recruit") else "",
            "c": cols,
            "n": nby.get(r["university"], 0),
            "chk": (r.get("colleges") or [{}])[0].get("checked", "") if r.get("colleges") else "",
        }
        # 曾用名/旧校名：只用于搜索命中，不作为现行校名展示
        if r.get("aka"): rec["aka"] = r["aka"]
        if r.get("note"): rec["note"] = r["note"]
        # 核验状态：官网+学院+招聘 三档
        sc = (1 if rec["site"] else 0) + (1 if cols else 0) + (1 if (rec["hr"] or rec["rz"]) else 0)
        rec["sd"] = sc
        if not rec["chk"]: rec["chk"] = time.strftime("%Y-%m-%d") if sc else ""
        out.append(rec)

    out.sort(key=lambda x: (x["p"], -x["sd"], x["u"]))
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))

    prov = {}
    for r in out:
        d = prov.setdefault(r["p"], {"n": 0, "site": 0, "col": 0, "hr": 0, "full": 0})
        d["n"] += 1
        d["site"] += 1 if r["site"] else 0
        d["col"] += 1 if r["c"] else 0
        d["hr"] += 1 if (r["hr"] or r["rz"]) else 0
        d["full"] += 1 if r["sd"] == 3 else 0
    types, levels = {}, {}
    type_schools = {}
    for r in out:
        seen_t = set()
        for c in r["c"]:
            types[c["t"]] = types.get(c["t"], 0) + 1   # 学院条目数
            seen_t.add(c["t"])
        for t in seen_t:
            type_schools[t] = type_schools.get(t, 0) + 1  # 含该类型的院校数（筛选口径）
        levels[r["lv"]] = levels.get(r["lv"], 0) + 1
    idx = {
        "updated": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "total": len(out),
        "provinces": dict(sorted(prov.items(), key=lambda kv: -kv[1]["n"])),
        "types": dict(sorted(types.items(), key=lambda kv: -kv[1])),
        "typeSchools": dict(sorted(type_schools.items(), key=lambda kv: -kv[1])),
        "levels": levels,
        "site": sum(1 for r in out if r["site"]),
        "college": sum(len(r["c"]) for r in out),
        "collegeSchools": sum(1 for r in out if r["c"]),
        "hr": sum(1 for r in out if r["hr"] or r["rz"]),
        "full": sum(1 for r in out if r["sd"] == 3),
        "notices": len(notices),
        "jobs": sum(r["n"] for r in out),
    }
    json.dump(idx, open(IDX, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))

    # 院校详情页专用：按校分片，避免为看一所学校下载 670 KB 公告全库
    import hashlib
    ndir = os.path.join(MED, "notices-by-school")
    os.makedirs(ndir, exist_ok=True)
    # 先清掉旧分片，避免改过校名后留下孤儿文件
    for f in os.listdir(ndir):
        if f.endswith(".json"):
            try: os.remove(os.path.join(ndir, f))
            except OSError: pass
    bys = {}
    for n in notices:
        s = n.get("school") or ""
        if not s: continue
        bys.setdefault(s, []).append({k: n.get(k) for k in
            ("school", "title", "url", "date", "status", "deepStatus", "province")})
    smap = {}
    for s, arr in bys.items():
        key = hashlib.md5(s.encode()).hexdigest()[:10] + ".json"
        json.dump(arr, open(os.path.join(ndir, key), "w", encoding="utf-8"),
                  ensure_ascii=False, separators=(",", ":"))
        smap[s] = "data/med/notices-by-school/" + key
    json.dump(smap, open(os.path.join(MED, "notice-map.json"), "w", encoding="utf-8"),
              ensure_ascii=False, separators=(",", ":"))
    print("院校公告分片 %d 个，索引 %d B" % (len(smap), os.path.getsize(os.path.join(MED, "notice-map.json"))))
    print("univ:", len(out), "size", os.path.getsize(OUT) // 1024, "KB")
    print("官网", idx["site"], "有学院页", idx["collegeSchools"], "学院页", idx["college"], "人事/招聘", idx["hr"], "三档齐全", idx["full"])
    print("省份", len(prov), "类别", idx["types"])

if __name__ == "__main__":
    main()

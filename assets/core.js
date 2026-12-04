/* 卫途 WEITU · 公共数据层与工具
   数据来源：data/jobs.json（正式库）+ data/pending.json（自动采集线索）
   原则：线索直接并入全部记录，仅以 verification 字段区分；不伪造核验状态与截止日期 */
'use strict';

const W = {
  jobs: [], sources: [], refresh: null, leads: [],
  loaded: false, error: ''
};

/* ---------------- 基础工具 ---------------- */
const $ = (s, r) => (r || document).querySelector(s);
const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));
const esc = v => String(v == null ? '' : v).replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); return true; } catch (e) { return false; } }
};

let toastTimer = null;
function toast(msg) {
  let el = $('#toast');
  if (!el) { el = document.createElement('div'); el.id = 'toast'; document.body.appendChild(el); }
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 2200);
}
function copyText(t) {
  const done = () => toast('已复制：' + t);
  if (navigator.clipboard && window.isSecureContext) {
    navigator.clipboard.writeText(t).then(done, () => fallbackCopy(t, done));
  } else fallbackCopy(t, done);
}
function fallbackCopy(t, done) {
  const a = document.createElement('textarea');
  a.value = t; a.style.position = 'fixed'; a.style.opacity = '0';
  document.body.appendChild(a); a.select();
  try { document.execCommand('copy'); done(); } catch (e) { toast('复制失败，请手动选择'); }
  a.remove();
}

/* ---------------- 时间 ---------------- */
function fmtTime(v) {
  if (!v) return '—';
  const t = String(v);
  if (/Z$|[+-]\d{2}:?\d{2}$/.test(t)) {
    const d = new Date(t);
    if (!isNaN(d)) {
      const z = n => String(n).padStart(2, '0');
      return d.getFullYear() + '-' + z(d.getMonth() + 1) + '-' + z(d.getDate()) +
        ' ' + z(d.getHours()) + ':' + z(d.getMinutes());
    }
  }
  return t.slice(0, 16).replace('T', ' ');
}
function ageText(v) {
  if (!v) return '时间未知';
  const d = Date.now() - new Date(v).getTime();
  if (!isFinite(d)) return '时间未知';
  const m = Math.max(0, Math.round(d / 60000));
  if (m < 1) return '刚刚';
  if (m < 60) return m + ' 分钟前';
  const h = Math.round(m / 60);
  if (h < 24) return h + ' 小时前';
  return Math.round(h / 24) + ' 天前';
}
/* 截止天数按日历日算：今天截止 = 0（还能报），明天 = 1。
   旧版用 23:59:59 + ceil，会把今天截止算成「剩 1 天」、把昨天截止算成 0，
   与后端 build_home.py 的 (end.date - today).days 差一天，前后端排序会打架。 */
function daysLeft(dl) {
  if (!dl) return null;
  const end = new Date(String(dl).slice(0, 10) + 'T00:00:00');
  if (isNaN(end)) return null;
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  return Math.round((end - today) / 86400000);
}

/* ---------------- 数据加载 ---------------- */
/* noCache=true 时才绕过浏览器缓存。默认走缓存：
   GitHub Pages 返回 Cache-Control: max-age=600，手机第二次打开直接读本地缓存，
   不必重复下载岗位库。只有点「刷新数据」才强制拿最新。 */
async function fetchJSON(path, fallback, noCache) {
  try {
    const url = noCache ? path + '?t=' + Date.now() : path;
    const r = await fetch(url, noCache ? { cache: 'no-store' } : { cache: 'default' });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    return await r.json();
  } catch (e) {
    if (fallback !== undefined) return fallback;
    throw e;
  }
}

/* 首页专用：只读预算好的统计与首屏卡片（约 6 KB），不碰全库 */
let HOME = null;
async function loadHome(force) {
  if (HOME && !force) return HOME;
  const h = await fetchJSON('data/home.json', null, !!force);
  if (!h || !h.stats) throw new Error('首页数据读取失败');
  HOME = h;
  W.refresh = h.refresh || null;
  return HOME;
}

/* 分片加载状态：对外暴露成功率与失败分片，页面据此提示"数据不完整" */
W.shard = { total: 0, ok: 0, fail: 0, retried: 0, failedFiles: [], complete: true };

/* 单个分片取数：失败自动重试（默认 3 次，指数退避）。
   重试仍失败则抛出，由调用方记入失败清单——绝不静默当作空数组。 */
async function fetchShard(file, tries) {
  const n = tries || 4;
  let last = null;
  for (let i = 0; i < n; i++) {
    try {
      const url = i === 0 ? file : file + '?r=' + Date.now() + '-' + i;
      const r = await fetch(url, i === 0 ? { cache: 'default' } : { cache: 'no-store' });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const arr = await r.json();
      if (!Array.isArray(arr)) throw new Error('分片格式异常');
      if (i > 0) W.shard.retried++;
      return arr;
    } catch (e) {
      last = e;
      if (i < n - 1) await new Promise(res => setTimeout(res, 400 * (i + 1)));
    }
  }
  throw last || new Error('分片读取失败');
}

function shardMeta() {
  const s = W.shard;
  return {
    total: s.total, ok: s.ok, fail: s.fail, retried: s.retried,
    failedFiles: s.failedFiles.slice(), complete: s.complete && s.fail === 0,
    rate: s.total ? Math.round(s.ok / s.total * 100) : 0
  };
}

function emitShard() {
  try {
    document.dispatchEvent(new CustomEvent('weitu:shard', { detail: shardMeta() }));
  } catch (e) { /* 忽略：老浏览器无 CustomEvent 构造 */ }
}

/* 岗位大厅分片流式加载：第一片到达即可渲染首屏，其余片并发补齐
   onPart(records, loadedChunks, totalChunks, meta) */
async function loadJobsStream(onPart, idx) {
  if (!idx) idx = await fetchJSON('data/jobs/index.json', null);
  if (!idx) throw new Error('分片索引读取失败');
  const files = [];
  for (let i = 0; i < idx.count; i++) {
    files.push('data/jobs/p' + String(i).padStart(2, '0') + '.json');
  }
  W.shard = { total: idx.count, ok: 0, fail: 0, retried: 0, failedFiles: [], complete: true };
  const first = await fetchShard(files[0]);
  W.shard.ok++;
  if (onPart) onPart(first, 1, idx.count, shardMeta());

  const queue = files.slice(1);
  let loaded = 1;
  const worker = async () => {
    while (queue.length) {
      const f = queue.shift();
      let part = null;
      try {
        part = await fetchShard(f);
        W.shard.ok++;
      } catch (e) {
        part = [];
        W.shard.fail++;
        W.shard.failedFiles.push(f);
      }
      loaded++;
      W.shard.complete = loaded >= idx.count && W.shard.fail === 0;
      if (onPart) onPart(part, loaded, idx.count, shardMeta());
    }
  };
  // 6 路并发：10 片两轮拿完。GitHub Pages 对小站不限并发，本地磁盘缓存也能命中。
  const lanes = Math.min(6, Math.max(1, queue.length));
  await Promise.all(Array.from({ length: lanes }, worker));
  emitShard();
  return idx;
}

/* 只重试失败的分片，成功后把记录交回页面追加（不重拉全库） */
async function retryFailedShards() {
  const list = W.shard.failedFiles.slice();
  if (!list.length) return { fixed: 0, still: 0, records: [] };
  const records = [];
  let fixed = 0;
  for (const f of list) {
    try {
      const arr = await fetchShard(f, 2);
      records.push.apply(records, arr);
      W.shard.ok++;
      W.shard.fail--;
      W.shard.failedFiles = W.shard.failedFiles.filter(x => x !== f);
      fixed++;
    } catch (e) { /* 仍失败，保留在清单里 */ }
  }
  W.shard.complete = W.shard.fail === 0;
  emitShard();
  return { fixed: fixed, still: W.shard.fail, records: records };
}

/* 需要全库的页面（我的收藏、来源统计）走这里，同分片口径 */
async function loadAllJobs(onProgress) {
  const chunks = [];
  await loadJobsStream((recs, loaded, total) => {
    chunks.push(recs);
    if (onProgress) onProgress(loaded, total, chunks);
  });
  return [].concat.apply([], chunks);
}

/* 只知道少量 id 时（我的收藏），按 id 区间只取对应分片，不拉全库 */
function chunkOfId(idx, id) {
  const rs = (idx && idx.ranges) || [];
  const s = String(id);
  for (let i = 0; i < rs.length; i++) {
    if (s >= rs[i][0] && s <= rs[i][1]) return i;
  }
  return -1;
}

async function loadJobsByIds(ids) {
  ids = (ids || []).filter(Boolean);
  if (!ids.length) return [];
  const idx = await fetchJSON('data/jobs/index.json', null);
  if (!idx) return [];
  const need = new Set();
  ids.forEach(id => {
    const k = chunkOfId(idx, id);
    if (k >= 0) need.add(k);
  });
  const list = Array.from(need).sort((a, b) => a - b);
  const parts = await Promise.all(list.map(i =>
    fetchJSON('data/jobs/p' + ('0' + i).slice(-2) + '.json', [])));
  const found = new Map();
  parts.forEach(arr => (arr || []).forEach(j => found.set(j.id, j)));
  return ids.map(id => found.get(id)).filter(Boolean);
}

/* 把自动采集线索转成与正式库一致的字段形状，并标记 isLead。
   不填造任何字段：缺失值一律写"待确认"/"未披露"。 */
function normalizeLead(p) {
  const deg = Array.isArray(p.degree) ? p.degree : [];
  return {
    id: p.id, title: p.title || '(未识别标题)',
    org: p.org || '', province: p.province || '', city: p.city || '',
    type: p.type || '招聘',
    degree: deg, degreeRaw: deg.length ? deg.join(' / ') : '待确认',
    employment: '待确认', salary: '未披露',
    major: p.major || '', deadline: p.deadline || null,
    url: p.url || '', src: p.src || '', verification: p.verification || '待人工核验',
    category: p.category || '', note: p.note || '', foundAt: p.found_at || '',
    isLead: true
  };
}

async function loadData(force) {
  if (W.loaded && !force) return W;
  const [recs, refresh, sources] = await Promise.all([
    loadAllJobs(),
    fetchJSON('data/refresh.json', null, !!force),
    fetchJSON('data/sources.json', [], !!force)
  ]);
  W.jobs = Array.isArray(recs) ? recs : [];
  W.leads = W.jobs.filter(j => j.isLead);
  W.sources = Array.isArray(sources) ? sources : [];
  W.refresh = refresh || null;
  W.loaded = true;
  return W;
}

/* ---------------- 收藏 / 投递进度 ---------------- */
const SAVE_KEY = 'weitu-saved-v2';
const PROG_KEY = 'weitu-progress-v2';
const STAGES = ['未投递', '待投递', '已投递', '面试中', '已结束'];

function saved() { return store.get(SAVE_KEY, []); }
function isSaved(id) { return saved().indexOf(id) > -1; }
function toggleSave(id) {
  const s = saved(), i = s.indexOf(id);
  if (i > -1) { s.splice(i, 1); toast('已取消收藏'); }
  else { s.push(id); toast('已收藏'); }
  store.set(SAVE_KEY, s);
  return i === -1;
}
function progressMap() { return store.get(PROG_KEY, {}); }
function progressOf(id) { return progressMap()[id] || '未投递'; }
function setProgress(id, v) {
  const m = progressMap(); m[id] = v; store.set(PROG_KEY, m);
  toast('投递进度已更新：' + v);
}

/* ---------------- 导航高亮 ---------------- */
function markNav() {
  const here = (location.pathname.split('/').pop() || 'index.html');
  $$('.navlinks a, .tabbar a').forEach(a => {
    const href = a.getAttribute('href') || '';
    if (href === here || (here === 'index.html' && href === './')) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  });
}

/* ---------------- 图标 ---------------- */
const ICON = {
  home: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5.5 9.5V21h13V9.5"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  compass: '<circle cx="12" cy="12" r="9"/><path d="m15.5 8.5-2 5-5 2 2-5z"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4.5 21c0-4.1 3.4-6.5 7.5-6.5s7.5 2.4 7.5 6.5"/>',
  briefcase: '<rect x="3" y="7.5" width="18" height="12.5" rx="2"/><path d="M9 7.5V6a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v1.5"/><path d="M3 12.5h18"/>',
  trend: '<path d="M3 17 9 11l4 4 8-8"/><path d="M15 7h6v6"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5.5l4 2"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a15 15 0 0 1 0 18a15 15 0 0 1 0-18"/>',
  shield: '<path d="M12 3l7 3v6c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V6z"/><path d="m9 12 2 2 4-4"/>',
  verified: '<path d="M12 3.2l2.3 1.7 2.8-.2 1 2.6 2.3 1.7-1 2.6 1 2.6-2.3 1.7-1 2.6-2.8-.2L12 20.8l-2.3-1.7-2.8.2-1-2.6L3.6 15l1-2.6-1-2.6 2.3-1.7 1-2.6 2.8.2z"/><path d="m9.2 12.2 2 2 3.6-3.8"/>',
  hospital: '<path d="M4 21V8l8-5 8 5v13"/><path d="M9.5 21v-5h5v5"/><path d="M12 8v4M10 10h4"/>',
  cap: '<path d="M2 9.5 12 5l10 4.5-10 4.5z"/><path d="M6 12v4.5c0 1.7 2.7 3 6 3s6-1.3 6-3V12"/>',
  pill: '<rect x="3.5" y="9" width="17" height="6.5" rx="3.2" transform="rotate(-45 12 12.25)"/>',
  building: '<rect x="4" y="3" width="16" height="18" rx="1.5"/><path d="M8.5 7h2M13.5 7h2M8.5 11h2M13.5 11h2M8.5 15h2M13.5 15h2"/>',
  chart: '<path d="M4 20V9M10 20V4M16 20v-7M22 20H2"/>',
  leaf: '<path d="M20 4C10 4 4 9 4 16c0 2 .5 3.5.5 3.5S8 12 20 4z"/><path d="M4 20 20 4"/>',
  bag: '<rect x="4" y="8" width="16" height="12" rx="2"/><path d="M9 8V6a3 3 0 0 1 6 0v2"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  mail: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3.5 6.5 8.5 6.5 8.5-6.5"/>',
  star: '<path d="m12 4 2.5 5.6 6 .8-4.4 4.2 1.1 6-5.2-3-5.2 3 1.1-6L3.5 10.4l6-.8z"/>',
  refresh: '<path d="M20 11a8 8 0 1 0-2.3 6.2"/><path d="M20 4v7h-7"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  filter: '<path d="M3 5h18l-7 8v6l-4-2v-4z"/>'
};
function icon(name, size) {
  const s = size || 18;
  return '<svg class="ic" viewBox="0 0 24 24" width="' + s + '" height="' + s + '" fill="none" stroke="currentColor" ' +
    'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    (ICON[name] || ICON.briefcase) + '</svg>';
}

/* ---------------- 八大来源分类 ---------------- */
const GROUPS = [
  { k: 'cdc', n: '疾控与公共卫生', ic: 'shield' },
  { k: 'gov', n: '政府与事业单位', ic: 'building' },
  { k: 'hospital', n: '医院与医疗机构', ic: 'hospital' },
  { k: 'academic', n: '高校与科研院所', ic: 'cap' },
  { k: 'industry', n: '医药与健康企业', ic: 'pill' },
  { k: 'global', n: '国际组织与公益', ic: 'globe' },
  { k: 'platform', n: '招聘平台与公众号', ic: 'bag' },
  { k: 'intern', n: '实习与人才培养', ic: 'briefcase' }
];
function groupName(k) { const g = GROUPS.find(x => x.k === k); return g ? g.n : '其他'; }

/* 首页八个"探索职业方向"入口，落到岗位类型/来源分类 */
const DIRS = [
  { n: '疾控公卫', ic: 'shield', q: '疾控' },
  { n: '医疗卫生', ic: 'hospital', q: '医院' },
  { n: '高校科研', ic: 'cap', cat: '高校科研' },
  { n: '医药企业', ic: 'pill', q: '药业' },
  { n: '卫生管理', ic: 'building', q: '卫生' },
  { n: '健康数据', ic: 'chart', q: '数据' },
  { n: '国际组织', ic: 'globe', q: 'WHO' },
  { n: '实习实践', ic: 'briefcase', q: '实习' }
];

/* ---------------- 岗位卡片 ---------------- */
/* ---------------- 薪资 ----------------
   来源文本样式五花八门：'来源标注：10-15k'、'8-15k·13薪'、'8000-12000元/月'、'面议'。
   这里只做格式归一，不补任何原文没有的数字；解析不出就显示原文。 */
function parseSalary(v) {
  const raw = String(v == null ? '' : v).replace(/^来源标注[:：]?\s*/, '').replace(/\s+/g, ' ').trim();
  // 三态必须分开：面议是公告写了「可谈」，未明确是公告压根没写，两者不能混为一谈
  if (!raw || /^(未披露|未注明|未标明|未提及|暂无|待确认|待定|不详|无|—|-|空)$/.test(raw))
    return { text: '公告未写薪资', kind: 'unknown' };
  if (/面议|面谈|详谈|商议|待议|视经验/.test(raw))
    return { text: '薪资面议', kind: 'negotiable' };
  // 日薪/时薪不折成月薪：200元/天 按 21.75 天折算是我们的假设，不是公告口径，
  // 这类只把原文抄上去，交给读者自己判断。
  if (/(?:\/\s*(?:天|日|时|小时))|日薪|时薪|按天|按小时/.test(raw))
    return { text: raw.slice(0, 22), kind: 'src' };

  const pick = s => String(s).replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
  let lo = '', hi = '', unit = '', m;

  // 10-15k / 8~12千
  if ((m = raw.match(/(\d+(?:\.\d+)?)\s*[-~至到]\s*(\d+(?:\.\d+)?)\s*(k|K|千)/))) {
    lo = pick(m[1]); hi = pick(m[2]); unit = 'k';
  }
  // 15-20万/年
  if (!lo && (m = raw.match(/(\d+(?:\.\d+)?)\s*[-~至到]\s*(\d+(?:\.\d+)?)\s*万\s*\/?\s*年/))) {
    lo = pick(m[1]); hi = pick(m[2]); unit = '万/年';
  }
  // 1-1.2万（未写年，按月薪理解）
  if (!lo && (m = raw.match(/(\d+(?:\.\d+)?)\s*[-~至到]\s*(\d+(?:\.\d+)?)\s*万/))) {
    lo = pick(m[1]); hi = pick(m[2]); unit = '万/月';
  }
  // 8000-12000元/月
  if (!lo && (m = raw.match(/(\d{4,7})\s*[-~至到]\s*(\d{4,7})\s*(?:元|块)?/))) {
    // 元折成千：15.001 这种要收回 15，别把 15001 除以 1000 的小数尾巴带上卡片
    lo = pick(Math.round(+m[1] / 100) / 10); hi = pick(Math.round(+m[2] / 100) / 10); unit = 'k';
  }
  // 单个 k
  if (!lo && (m = raw.match(/(\d+(?:\.\d+)?)\s*(k|K|千)/))) { lo = pick(m[1]); unit = 'k'; }
  // 单个元：只要四位数以上，避免把 200元/天 的日薪折成 0.2k
  if (!lo && (m = raw.match(/(\d{4,7})\s*(?:元|块)/))) { lo = pick(Math.round(+m[1] / 100) / 10); unit = 'k'; }
  // 裸数字 2000 / 6000：来源表里直接写月薪金额
  if (!lo && (m = raw.match(/^(\d{4,7})$/))) { lo = pick(Math.round(+m[1] / 100) / 10); unit = 'k'; }

  // 「0-99k」「0-4k」这类是平台占位值，不代表真实区间，按未明确处理
  if (lo !== '' && Number(lo) === 0) return { text: '公告未写薪资', kind: 'unknown' };
  if (!lo) return { text: raw.slice(0, 22), kind: 'src' };

  // 13薪 / 14薪 只在原文写明时才带，不推算年终奖
  let months = '';
  const mm = raw.match(/(\d{2})\s*薪/);
  if (mm) months = '·' + mm[1] + '薪';

  const body = (unit === '万/年' || unit === '万/月')
    ? lo + (hi ? '-' + hi : '') + unit
    : lo + (hi ? '-' + hi : '') + 'k';
  return { text: body + months, kind: 'num' };
}

/* 薪资一律显示：能解析的显示数值，写「面议」的显示面议，原文没写的显示「薪资未明确」。
   不补原文没有的数字，也不凭低薪/高薪去推断。 */
function salaryChip(v) {
  const s = parseSalary(v);
  const cls = s.kind === 'num' ? '' : (s.kind === 'negotiable' ? ' neg' : (s.kind === 'src' ? ' tbd' : ' unk'));
  const tip = s.kind === 'unknown' ? '原公告未标注薪资，不是本站漏填'
    : s.kind === 'negotiable' ? '原公告标注面议，实际以面谈为准'
    : '薪资为来源页面标注，非招聘方承诺；以原公告为准';
  return '<span class="salary' + cls + '" title="' + tip + '">' + esc(s.text) + '</span>';
}

/* ---------------- 专业方向 ----------------
   公告里的专业写法是两套混着来的：
     1) 学科代码 —— 100401 流行病与卫生统计学、1053 公共卫生（专硕）、100400 公卫学硕、120402 卫管
     2) 自由文字 —— 「公共卫生与预防医学」「公卫相关」「以JD为准」
   代码能精确到二级学科与学硕/专硕，文字只能归大类。所以两者分开：
   文本只写「公共卫生与预防医学」而没有代码的，只标「公卫大类」，不硬猜成 1053 或 1004。
   注意同一串数字在两套目录里含义不同：100401 研究生是流统，本科带 K 的是预防医学专业，
   100403TK 是妇幼保健医学、100404TK 是卫生监督 —— 带 K/TK 的一律按本科目录解释。 */
const MAJOR_CODES = {
  '1001': ['基础医学', 'med'],
  '1002': ['临床医学（学硕）', 'med'],
  '1003': ['口腔医学', 'med'],
  '1004': ['公卫学硕 1004', 'gw_xs'],
  '100400': ['公卫学硕 100400', 'gw_xs'],
  '1005': ['中医学', 'med'],
  '1006': ['中西医结合', 'med'],
  '1007': ['药学（学硕）', 'med'],
  '1008': ['中药学', 'med'],
  '1010': ['医学技术', 'med'],
  '1011': ['护理学', 'med'],
  '1051': ['临床医学（专硕）', 'med'],
  '1052': ['口腔医学（专硕）', 'med'],
  '1053': ['公卫专硕 1053', 'gw_zs'],
  '105300': ['公卫专硕 1053', 'gw_zs'],
  '1054': ['护理（专硕）', 'med'],
  '1055': ['药学（专硕）', 'med'],
  '100401': ['流统 100401', 'gw_lt'],
  '077901': ['流统 077901', 'gw_lt'],
  '100402': ['劳环 100402', 'gw_lh'],
  '100403': ['营养 100403', 'gw_yy'],
  '100404': ['儿少妇幼 100404', 'gw_es'],
  '100405': ['毒理 100405', 'gw_dl'],
  '100406': ['军事预防 100406', 'gw'],
  '120402': ['卫管 120402', 'gw_gl'],
  '0714': ['统计学', 'stat'],
  '071400': ['统计学', 'stat'],
  '0252': ['应用统计', 'stat'],
  '0831': ['生物医学工程', 'other'],
  '0836': ['生物工程', 'other'],
  '0710': ['生物学', 'other'],
  '0303': ['社会学', 'other']
};
/* 本科专业目录（代码 + K/TK 后缀），与研究生目录分开，避免把 100401K 当成流统 */
const BACHELOR_CODES = {
  '100401': '预防医学（本科）',
  '100403': '妇幼保健医学（本科）',
  '100404': '卫生监督（本科）',
  '100201': '临床医学（本科）'
};
const CODE_RE = /(?<![0-9A-Za-z])(?:A)?(\d{6}|\d{4})(K|TK)?(?![0-9])/g;
/* 文字规则按「越具体越先」排序：写「劳动卫生与环境卫生学」的不要只归到公卫大类 */
const MAJOR_TEXT = [
  [/流行病与卫生统计|流行病学|流统|卫生统计/, '流统', 'gw_lt'],
  [/劳动卫生|职业卫生|环境卫生/, '劳环', 'gw_lh'],
  [/营养与食品卫生|食品卫生|营养学|营养/, '营养卫生', 'gw_yy'],
  [/儿少卫生|妇幼保健|少儿卫生|儿童保健/, '儿少妇幼', 'gw_es'],
  [/卫生毒理|毒理学/, '毒理', 'gw_dl'],
  [/社会医学与卫生事业管理|卫生事业管理|卫生管理/, '卫管', 'gw_gl'],
  [/公共卫生与预防医学|预防医学|公共卫生|公卫/, '公卫大类', 'gw'],
  [/卫生检验|检验检疫/, '卫生检验', 'gw'],
  [/临床医学|内科学|外科学|全科医学|影像|麻醉/, '临床医学', 'med'],
  [/护理|助产/, '护理', 'med'],
  [/药学|药物制剂|临床药学|药理/, '药学', 'med'],
  [/医学检验|康复治疗|医学技术|口腔/, '医学技术', 'med'],
  [/基础医学|生物医学/, '基础医学', 'med'],
  [/中医|中药|针灸|中西医/, '中医中药', 'med'],
  [/统计学|生物统计|数据科学|大数据/, '统计', 'stat'],
  [/管理学|经济学|公共管理/, '管理经济', 'other']
];
const MAJOR_NONE = /^(?:未披露|未注明|未标明|未明确|未提及|暂无|待确认|待定|不详|无|—|-|空)?$/;
const MAJOR_VAGUE = /未披露|未注明|未标明|未明确|未提及|暂无|待确认|待定|不详|见职位页|详见|以JD|以公告|以岗位|核对原文/;

/* 返回 {chips:[{t,g}], groups:[...], raw:'原文前 160 字'} */
function majorTags(j) {
  if (j._mt) return j._mt;
  const raw = String(j.major || '').trim().replace(/\s+/g, ' ');
  const text = raw + ' ' + String(j.title || '');
  const chips = [], groups = [], seen = {};
  const push = (t, g) => {
    if (seen[t]) return;
    seen[t] = 1; chips.push({ t: t, g: g });
    if (groups.indexOf(g) < 0) groups.push(g);
  };

  // 1) 先认学科代码（最多留 6 个，卡片只显示前两个）
  CODE_RE.lastIndex = 0;
  let m, n = 0;
  while ((m = CODE_RE.exec(text)) && n < 6) {
    const code = m[1], k = m[2] || '';
    if (k && BACHELOR_CODES[code]) { push(BACHELOR_CODES[code], 'gw'); n++; continue; }
    const hit = MAJOR_CODES[code];
    if (hit) { push(hit[0], hit[1]); n++; }
  }

  // 2) 一个代码都没认到时，才用文字归类（只取一条，不叠加）
  if (!chips.length) {
    const pro = /公共卫生|预防医学|公卫|流行病|劳动卫生|职业卫生|儿少卫生|妇幼保健|卫生毒理/;
    const multi = (raw.match(/公共卫生|预防医学|临床医学|基础医学|药学|护理|医学检验|检验|统计学|营养学|健康管理|流行病学|劳动卫生|环境卫生|妇幼保健|卫生毒理/g) || []).length;
    const vague = /相关|等专业|以JD|详见|以公告|以岗位|以招聘|为准/.test(raw);
    // 采集器自己写的占位串（「专业未披露，请核对原文；不能据此认定公卫可报」）不是专业信息，
    // 里面虽然带着「公卫」两个字，也不能归进公卫大类，否则等于替招聘方扩大了报名范围
    const placeholder = /专业未披露|请核对原文|不能据此认定|专业未分类|专业未填|专业待核|见职位页|详见链接|详见岗位描述|详见职位详情|以岗位条件表为准/;
    if (!raw || MAJOR_NONE.test(raw)) push('专业未写明', 'none');
    else if (/不限专业|专业不限|专业无限制|^不限$/.test(raw)) push('不限专业', 'any');
    else if (placeholder.test(raw)) push('专业待核对', 'none');
    // 公告写「A/B/C/公共卫生等相关专业」时，实为多专业并列，不是只招营养或只招流统，
    // 这类统一标「公卫相关（多专业）」并计入公卫大类，避免被第一个命中的细分词带偏
    else if (pro.test(raw) && (multi >= 2 || vague)) push('公卫相关（多专业）', 'gw');
    else {
      for (let i = 0; i < MAJOR_TEXT.length; i++) {
        if (MAJOR_TEXT[i][0].test(raw)) { push(MAJOR_TEXT[i][1], MAJOR_TEXT[i][2]); break; }
      }
      // 一段里没有任何可识别的专业名（多为采集时串进正文的 JD 段落），一律写未写明，不硬猜
      if (!chips.length) push('专业未写明', 'none');
    }
  }
  j._mt = { chips: chips, groups: groups, raw: raw.slice(0, 160) };
  return j._mt;
}

/* 筛选用：gw 是大类，包含所有以 gw 开头的细分 */
function majorHit(j, key) {
  const t = majorTags(j);
  if (!key) return true;
  if (key === 'gw') return t.groups.some(g => g.indexOf('gw') === 0);
  return t.groups.indexOf(key) > -1;
}

/* 筛选下拉固定顺序：公卫系在前，其他医学在后，未写明垫底 */
const MAJOR_GROUPS = [
  ['gw', '公共卫生与预防医学（全部）'],
  ['gw_xs', '公卫学硕 1004 / 100400'],
  ['gw_zs', '公卫专硕 1053'],
  ['gw_lt', '流行病与卫生统计 100401'],
  ['gw_lh', '劳动卫生与环境卫生 100402'],
  ['gw_yy', '营养与食品卫生 100403'],
  ['gw_es', '儿少卫生与妇幼保健 100404'],
  ['gw_dl', '卫生毒理学 100405'],
  ['gw_gl', '社会医学与卫生事业管理 120402'],
  ['med', '其他医学类（临床/基础/药学/护理/医技/中医）'],
  ['stat', '统计与数据科学'],
  ['other', '非医学专业（管理/经济/生物等）'],
  ['any', '不限专业'],
  ['none', '专业未写明']
];

/* 卡片上的专业短标：超过 2 个折叠成 +N */
function majorRow(j) {
  const t = majorTags(j);
  const show = t.chips.slice(0, 2);
  const more = t.chips.length - show.length;
  const tip = t.raw ? '公告原文专业要求：' + t.raw : '公告未写专业要求';
  return '<div class="majors"><i>专业</i>' +
    show.map(c => '<span class="m-' + c.g + '" title="' + esc(tip) + '">' + esc(c.t) + '</span>').join('') +
    (more > 0 ? '<span class="m-more" title="' + esc(tip) + '">+' + more + '</span>' : '') +
    '</div>';
}

/* 学历：卡片按「学历：硕士及以上」这种固定字段行展示，值只留最短那一截；
   未知写「未写明」而不是编一个默认值。 */
function degreeText(j) {
  let d = String(j.degreeRaw || '').trim().replace(/学历$/, '');
  if (!d || /^(不限|未注明|学历不限|不限\/未注明|学历待确认)$/.test(d)) return '未写明';
  if (/^(不限学历|学历不限|不限)$/.test(d)) return '不限';
  // 来源表里常把整句要求塞进这一格（"硕士研究生（全日制…不超过38周岁）"），
  // 卡片上只要最短那一截，后面那句长限定留给原文。
  d = d.replace(/^(全日制|统招|国民教育|正规|普通高校)/, '');
  const m = d.match(/^(博士后|博士生|博士|硕士生|硕士|研究生|本科|学士|大专|专科|高职|中专|中技|高中|初中|在读|应届|硕|博)/);
  if (m) {
    const norm = { '博': '博士', '硕': '硕士', '博士生': '博士', '硕士生': '硕士',
      '研究生': '硕士', '学士': '本科', '专科': '大专', '高职': '大专', '中技': '中专', '初中': '初中' };
    const base = norm[m[1]] || m[1];
    return base + (/及以上|以上|或以上/.test(d) ? '及以上' : '');
  }
  return d.length > 14 ? d.slice(0, 14) + '…' : d;
}
function kindText(j) {
  const t = String(j.type || '').trim();
  if (/博士后/.test(t)) return '博士后';
  if (/实习/.test(t)) return '实习';
  if (/派遣|劳务/.test(t)) return '劳务派遣';
  return '';                      // 普通「招聘/正式招聘」是默认情况，不必占一个标签
}
function employText(j) {
  const e = String(j.employment || '').trim();
  if (!e || /未注明|未明确|待确认|详见|见公告|以单位|^[—-]$/.test(e)) return '';
  if (/事业编制|纳入编制|有编制|在编/.test(e) && !/未注明/.test(e)) return '事业编制';
  if (/合同|社招|企业|项目聘用|编外|劳务派遣/.test(e)) return '合同制';
  return '';
}
/* 核验状态：四种，白话，带一句解释 */
function verifyState(j) {
  const d = (typeof daysLeft === 'function') ? daysLeft(j.deadline) : null;
  const v = j.vstat || '';
  if (d !== null && d < 0) return { text: '已过截止日', cls: 'v-off', tip: '公告写的截止日期已经过去，仅供查历史' };
  if (v === 'manual' || j.verification === '人工已核验')
    return { text: '人工已核验', cls: 'v-ok', tip: '管理员点开原文确认过这条还在招' };
  if (v === 'closed') return { text: '原公告已下线', cls: 'v-off', tip: '打开原文时，页面写着已下线，或者链接已经失效' };
  if (v === 'open_official') return { text: '官网可查', cls: 'v-ok', tip: '已打开单位官网原文，页面还在，并且能看到这条岗位' };
  if (v === 'open_platform') return { text: '平台在架', cls: 'v-mid', tip: '招聘平台页面还能打开且有这条岗位，但不是单位官网，未经招聘方确认' };
  if (v === 'antibot') return { text: '平台限制核查', cls: 'v-wait', tip: '这个平台拦住了自动访问（返回的是验证页），机器读不到内容，只能点开人工确认' };
  if (v === 'unknown') return { text: '打不开', cls: 'v-wait', tip: '原文要登录或用脚本才能显示，我们读不到内容，建议点开自己看一眼' };
  return { text: '待核验', cls: 'v-wait', tip: '这条还没打开过原文' };
}
/* 薪资在字段行里只给值和颜色：数值绿、面议琥珀、原文没写灰虚。
   不再做成胶囊，避免「薪资：」标签旁边又套一层边框，读者看着像两个东西。 */
function payValue(v) {
  const s = parseSalary(v);
  const cls = s.kind === 'num' ? 'p-num' : (s.kind === 'negotiable' ? 'p-neg' : (s.kind === 'unknown' ? 'p-unk' : 'p-src'));
  const tip = s.kind === 'unknown' ? '原公告没有标注薪资，不是本站漏填'
    : s.kind === 'negotiable' ? '原公告写的是面议，实际待遇以面谈为准'
    : '照来源页面原文照抄，非招聘方承诺';
  return '<b class="' + cls + '" title="' + tip + '">' + esc(s.text) + '</b>';
}

/* 截止：有日期就给日期，7 天内加剩余天数；没有日期就直说以公告为准，不填一个假日期。 */
function deadlineCell(j) {
  const dl = j.deadline;
  if (!dl) return '<b class="d-unk">以原公告为准</b>';
  const d = daysLeft(dl);
  const day = esc(String(dl).slice(0, 10));
  if (d === null) return '<b class="d-unk">' + day + '</b>';
  if (d < 0) return '<b class="d-off">' + day + ' <em>已过</em></b>';
  if (d === 0) return '<b class="d-soon">' + day + ' <em>今天截止</em></b>';
  if (d <= 7) return '<b class="d-soon">' + day + ' <em>剩 ' + d + ' 天</em></b>';
  return '<b>' + day + '</b>';
}

/* 岗位卡片：标题 → 单位 / 工作地点 → 学历·编制·薪资·截止四格 → 专业方向 → 核验状态 → 原公告入口。
   四格是固定结构，缺什么写「未写明」，不藏起来也不补默认值。 */
function jobCard(j) {
  const on = isSaved(j.id) ? '1' : '0';
  const st = verifyState(j);
  const org = String(j.org || '').trim() || '单位未写明';
  const loc = String(j.city || j.province || '').trim();
  const emp = employText(j);
  const pi = 'M12 21s7-6.1 7-11a7 7 0 1 0-14 0c0 4.9 7 11 7 11z';
  return '<article class="job" data-id="' + esc(j.id) + '">' +
    '<button class="star" data-star="' + esc(j.id) + '" data-on="' + on + '" title="收藏" aria-label="收藏">' +
    '<svg viewBox="0 0 24 24" width="17" height="17" fill="' + (on === '1' ? 'currentColor' : 'none') +
    '" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="m12 4 2.5 5.6 6 .8-4.4 4.2 1.1 6-5.2-3-5.2 3 1.1-6L3.5 10.4l6-.8z"/></svg></button>' +
    '<h3>' + esc(j.title) + '</h3>' +
    '<div class="orgbar">' +
      '<span class="org" title="招聘单位">' +
        '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M3 21h18M5 21V8l7-4 7 4v13M9 21v-5h6v5"/></svg>' +
        esc(org) + '</span>' +
      (loc ? '<span class="loc" title="工作地点"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="' + pi + '"/><circle cx="12" cy="10" r="2.4"/></svg>' + esc(loc) + '</span>' : '') +
    '</div>' +
    '<div class="specs">' +
      '<div class="sp"><i>学历</i><b>' + esc(degreeText(j)) + '</b></div>' +
      '<div class="sp"><i>编制</i><b' + (emp ? '' : ' class="p-unk"') + '>' + esc(emp || '未写明') + '</b></div>' +
      '<div class="sp"><i>薪资</i>' + payValue(j.salary) + '</div>' +
      '<div class="sp"><i>截止</i>' + deadlineCell(j) + '</div>' +
    '</div>' +
    majorRow(j) +
    '<div class="tags">' +
    (kindText(j) ? '<span>' + esc(kindText(j)) + '</span>' : '') +
    '<span class="' + st.cls + '" title="' + esc(st.tip) + '">' + esc(st.text) + '</span>' +
    (j._matchVia && $('#majorNote') && $('#majorNote').checked
      ? '<span class="matchvia" title="专业匹配不代表招聘方最终审核结论">' + esc(j._matchVia) + '</span>' : '') +
    '</div>' +
    '<div class="foot">' +
    '<span class="src" title="信息来源">来源：' + esc(String(j.src || '').trim() || '未单列来源') + ' · ' + esc(String(j.type || '').trim() || '招聘') + '</span>' +
    (j.url ? '<a class="go" href="' + esc(j.url) + '" target="_blank" rel="noopener noreferrer">查看原公告 ↗</a>'
           : '<span class="go muted">无原文链接</span>') +
    '</div></article>';
}

/* 卡片上的收藏点击（事件委托） */
document.addEventListener('click', e => {
  const b = e.target.closest('[data-star]');
  if (!b) return;
  e.preventDefault(); e.stopPropagation();
  const id = b.getAttribute('data-star');
  const now = toggleSave(id);
  b.setAttribute('data-on', now ? '1' : '0');
  const svg = b.querySelector('svg');
  if (svg) svg.setAttribute('fill', now ? 'currentColor' : 'none');
  document.dispatchEvent(new CustomEvent('weitu:saved', { detail: { id: id, on: now } }));
});

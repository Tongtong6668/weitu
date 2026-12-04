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
function daysLeft(dl) {
  if (!dl) return null;
  const end = new Date(dl + 'T23:59:59');
  if (isNaN(end)) return null;
  return Math.ceil((end - Date.now()) / 86400000);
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
    lo = pick(+m[1] / 1000); hi = pick(+m[2] / 1000); unit = 'k';
  }
  // 单个 k
  if (!lo && (m = raw.match(/(\d+(?:\.\d+)?)\s*(k|K|千)/))) { lo = pick(m[1]); unit = 'k'; }
  // 单个元：只要四位数以上，避免把 200元/天 的日薪折成 0.2k
  if (!lo && (m = raw.match(/(\d{4,7})\s*(?:元|块)/))) { lo = pick(+m[1] / 1000); unit = 'k'; }
  // 裸数字 2000 / 6000：来源表里直接写月薪金额
  if (!lo && (m = raw.match(/^(\d{4,7})$/))) { lo = pick(+m[1] / 1000); unit = 'k'; }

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

/* 标签文案：只保留能一眼看懂的三种信息——学历、岗位性质、核验状态。
   旧版把来源系统的内部状态（汇总线索待核验/公告未明确/部分字段已核对）直接印在卡片上，
   读者看不懂，这里统一换成白话，未知的一律不显示而不是显示"未注明"。 */
function degreeText(j) {
  let d = String(j.degreeRaw || '').trim().replace(/学历$/, '');
  if (!d || /^(不限|未注明|学历不限|不限\/未注明|学历待确认)$/.test(d)) return '学历不限或未写明';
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
function jobCard(j) {
  const on = isSaved(j.id) ? '1' : '0';
  const dl = j.deadline ? (() => {
    const d = daysLeft(j.deadline);
    if (d === null) return '<span class="dl">截止 ' + esc(j.deadline) + '</span>';
    if (d < 0) return '<span class="dl">公告已截止 ' + esc(j.deadline) + '</span>';
    if (d <= 7) return '<span class="dl"><b>剩 ' + d + ' 天</b> · ' + esc(j.deadline) + '</span>';
    return '<span class="dl">截止 ' + esc(j.deadline) + '</span>';
  })() : '<span class="dl">截止日期以原公告为准</span>';
  const st = verifyState(j);
  const orgLine = [j.org, j.city || j.province].filter(Boolean).join(' · ') || '单位待确认';
  return '<article class="job" data-id="' + esc(j.id) + '">' +
    '<button class="star" data-star="' + esc(j.id) + '" data-on="' + on + '" title="收藏" aria-label="收藏">' +
    '<svg viewBox="0 0 24 24" width="17" height="17" fill="' + (on === '1' ? 'currentColor' : 'none') +
    '" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="m12 4 2.5 5.6 6 .8-4.4 4.2 1.1 6-5.2-3-5.2 3 1.1-6L3.5 10.4l6-.8z"/></svg></button>' +
    '<h3>' + esc(j.title) + '</h3>' +
    '<div class="orgline">' + esc(orgLine) + salaryChip(j.salary) + '</div>' +
    '<div class="tags">' +
    '<span>' + esc(degreeText(j)) + '</span>' +
    (kindText(j) ? '<span>' + esc(kindText(j)) + '</span>' : '') +
    (employText(j) ? '<span title="公告写明的用工形式">' + esc(employText(j)) + '</span>' : '') +
    '<span class="' + st.cls + '" title="' + esc(st.tip) + '">' + esc(st.text) + '</span>' +
    (j._matchVia && $('#majorNote') && $('#majorNote').checked
      ? '<span class="matchvia" title="专业匹配不代表招聘方最终审核结论">' + esc(j._matchVia) + '</span>' : '') +
    '</div>' +
    '<div class="foot">' + dl +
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

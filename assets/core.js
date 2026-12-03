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

/* 岗位大厅分片流式加载：第一片到达即可渲染首屏，其余片并发补齐
   onPart(records, loadedChunks, totalChunks) */
async function loadJobsStream(onPart, idx) {
  if (!idx) idx = await fetchJSON('data/jobs/index.json', null);
  if (!idx) throw new Error('分片索引读取失败');
  const files = [];
  for (let i = 0; i < idx.count; i++) {
    files.push('data/jobs/p' + String(i).padStart(2, '0') + '.json');
  }
  const first = await fetchJSON(files[0], []);
  if (onPart) onPart(first, 1, idx.count);
  const queue = files.slice(1);
  let loaded = 1;
  const worker = async () => {
    while (queue.length) {
      const f = queue.shift();
      let part = [];
      try { part = await fetchJSON(f, []); } catch (e) { part = []; }
      loaded++;
      if (onPart) onPart(part, loaded, idx.count);
    }
  };
  await Promise.all([worker(), worker(), worker()]);
  return idx;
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
  { n: '高校科研', ic: 'cap', q: '学院' },
  { n: '医药企业', ic: 'pill', q: '药业' },
  { n: '卫生管理', ic: 'building', q: '卫生' },
  { n: '健康数据', ic: 'chart', q: '数据' },
  { n: '国际组织', ic: 'globe', q: 'WHO' },
  { n: '实习实践', ic: 'briefcase', q: '实习' }
];

/* ---------------- 岗位卡片 ---------------- */
function jobCard(j) {
  const on = isSaved(j.id) ? '1' : '0';
  const dl = j.deadline ? (() => {
    const d = daysLeft(j.deadline);
    if (d === null) return '<span class="dl">截止 ' + esc(j.deadline) + '</span>';
    if (d < 0) return '<span class="dl">公告已截止 ' + esc(j.deadline) + '</span>';
    if (d <= 7) return '<span class="dl"><b>剩 ' + d + ' 天</b> · ' + esc(j.deadline) + '</span>';
    return '<span class="dl">截止 ' + esc(j.deadline) + '</span>';
  })() : '<span class="dl">截止日期以原公告为准</span>';
  const vClass = j.verification === '官方已核对' ? 'v-ok' : 'v-wait';
  const orgLine = [j.org, j.city || j.province].filter(Boolean).join(' · ') || '单位待确认';
  return '<article class="job" data-id="' + esc(j.id) + '">' +
    '<button class="star" data-star="' + esc(j.id) + '" data-on="' + on + '" title="收藏" aria-label="收藏">' +
    '<svg viewBox="0 0 24 24" width="17" height="17" fill="' + (on === '1' ? 'currentColor' : 'none') +
    '" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="m12 4 2.5 5.6 6 .8-4.4 4.2 1.1 6-5.2-3-5.2 3 1.1-6L3.5 10.4l6-.8z"/></svg></button>' +
    '<h3>' + esc(j.title) + '</h3>' +
    '<div class="orgline">' + esc(orgLine) + '</div>' +
    '<div class="tags">' +
    '<span>' + esc(j.degreeRaw || '学历待确认') + '</span>' +
    '<span>' + esc(j.type || '类型待确认') + '</span>' +
    '<span>' + esc(j.employment === '待确认' ? '用工性质待确认' : (j.employment || '').slice(0, 20)) + '</span>' +
    '<span class="' + vClass + '">' + esc(j.verification || '未核验') + '</span>' +
    (j.isLead ? '<span>自动采集线索</span>' : '') +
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

/* 卫途 WEITU · 匿名访问统计层
   原则：
   1) 未配置 provider 时不加载任何第三方脚本、不发起任何外部请求；
   2) 只上报事件名与离散类别，不采集搜索词、岗位 id、邮箱地址、收藏内容；
   3) URL 带 ?statsdebug=1 时只把事件打到 console，不发送网络请求，用于自检。 */
(function () {
  'use strict';
  var CFG = null, READY = false, QUEUE = [], TIMERS = {};

  function page() {
    var p = location.pathname.split('/').pop() || 'index.html';
    return p === '' ? 'index.html' : p;
  }
  function dbg() { return /[?&]statsdebug=1/.test(location.search); }
  function log(name, label) {
    if (dbg()) console.log('[weitu-stats]', name, label === undefined ? '' : label);
  }

  /* ----------  provider 初始化 ---------- */
  function inject(src, attrs) {
    var s = document.createElement('script');
    s.src = src; s.defer = true;
    if (attrs) Object.keys(attrs).forEach(function (k) { s.setAttribute(k, attrs[k]); });
    (document.head || document.body).appendChild(s);
    return s;
  }

  function initProvider(cfg) {
    if (!cfg.enabled) return false;
    var p = (cfg.provider || '').toLowerCase();
    if (p === 'baidu') {
      if (!cfg.baiduId) return false;
      window._hmt = window._hmt || [];
      inject('https://hm.baidu.com/hm.js?' + encodeURIComponent(cfg.baiduId));
      return true;
    }
    if (p === 'cloudflare') {
      if (!cfg.cloudflareToken) return false;
      inject('https://static.cloudflareinsights.com/beacon.min.js', {
        'data-cf-beacon': JSON.stringify({ token: cfg.cloudflareToken })
      });
      return true; // 免费版只统计 pageview，无自定义事件 API
    }
    if (p === 'umami') {
      if (!cfg.umamiWebsiteId) return false;
      inject(cfg.umamiScript || 'https://cloud.umami.is/script.js', {
        'data-website-id': cfg.umamiWebsiteId
      });
      return true;
    }
    return false;
  }

  function send(name, label) {
    log(name, label);
    if (!CFG || !CFG.enabled) return;
    if (CFG.provider === 'baidu' && window._hmt) {
      window._hmt.push(['_trackEvent', 'weitu', name, String(label || ''), 1]);
    } else if (CFG.provider === 'umami' && window.umami && window.umami.track) {
      window.umami.track(name, { page: page(), label: String(label || '') });
    }
    // cloudflare：只靠脚本自动 pageview，自定义事件不发送
  }

  function flush() {
    if (!READY) return;
    while (QUEUE.length) { var it = QUEUE.shift(); send(it[0], it[1]); }
  }
  function track(name, label) {
    if (dbg()) { log(name, label); return; }
    if (!READY) { QUEUE.push([name, label]); return; }
    send(name, label);
  }
  function debounce(key, fn, ms) {
    clearTimeout(TIMERS[key]);
    TIMERS[key] = setTimeout(fn, ms || 700);
  }

  /* ----------  自动埋点（事件委托，不侵入页面逻辑） ---------- */
  function bind() {
    document.addEventListener('submit', function (e) {
      var f = e.target;
      if (!f || !f.tagName || f.tagName.toLowerCase() !== 'form') return;
      track('form_submit', f.id || 'form');
    }, true);

    document.addEventListener('click', function (e) {
      var a = e.target.closest && e.target.closest('a');
      if (!a) return;
      var href = a.getAttribute('href') || '';
      if (/^mailto:/i.test(href)) { track('contact_mail', 'click'); return; }
      if (a.getAttribute('target') === '_blank' && /^https?:/i.test(href)) {
        try { track('out_link', new URL(href).hostname); } catch (x) { track('out_link', 'external'); }
        return;
      }
      var id = a.id || '';
      if (id === 'reloadBtn') track('refresh_data', 'click');
      else if (id === 'more') track('load_more', page());
      else if (a.classList && a.classList.contains('stat')) track('stat_click', href);
      else if (a.classList && a.classList.contains('dir')) track('dir_click', href);
      else if (a.closest && a.closest('.navlinks')) track('nav_click', href.split('?')[0]);
    }, true);

    document.addEventListener('change', function (e) {
      var t = e.target;
      if (!t || !t.id) return;
      if (t.hasAttribute && t.hasAttribute('data-prog')) { track('progress_change', 'update'); return; }
      debounce('change_' + t.id, function () { track('filter_change', t.id); });
    }, true);

    document.addEventListener('input', function (e) {
      var t = e.target;
      if (!t || !t.id || t.type !== 'search') return;
      debounce('input_' + t.id, function () { track('search_input', t.id); }, 1200);
    }, true);

    document.addEventListener('weitu:saved', function (e) {
      track('save_job', e.detail && e.detail.on ? 'add' : 'remove');
    });

    track('pageview', page());
  }

  /* ----------  读取配置（失败即完全静默） ---------- */
  function load() {
    if (window.WEITU_STATS && typeof window.WEITU_STATS === 'object') {
      CFG = window.WEITU_STATS;
      READY = initProvider(CFG);
      bind(); flush();
      return;
    }
    var x = new XMLHttpRequest();
    x.open('GET', 'data/stats-config.json', true);
    x.onload = function () {
      if (x.status === 200) {
        try { CFG = JSON.parse(x.responseText); } catch (e) { CFG = null; }
      }
      READY = CFG ? initProvider(CFG) : false;
      bind(); flush();
    };
    x.onerror = function () { READY = false; bind(); };
    x.send();
  }

  window.WeituStats = { track: track, config: function () { return CFG; }, ready: function () { return READY; } };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', load);
  else load();
})();

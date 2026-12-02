/*
 * 主世界执行层（world: MAIN）。整段不含任何 chrome.* 调用。
 *
 * 为什么必须放主世界：播放器是 Vue 组件，进度条、逐字稿高亮、按下播放后从哪继续，
 * 读的都是组件自己的 data（currentTime，单位毫秒），实例只挂在 DOM 节点的 __vue__
 * 上——隔离世界读到的同名属性恒为 undefined。
 *
 * 1.8.0 的关键更正（前面 1.7.0 走错了对象）：
 *   实测讯飞分享页（2026-10）的组件方法是
 *     seekPlay(){ this.$audio.currentTime = this.currentTime / 1000 }
 *     play(){ … this.$audio.currentTime = this.currentTime / 1000; this.$audio.play() }
 *   也就是说：<audio>.currentTime 是「结果」，组件 data.currentTime 才是「真相」。
 *   只写 <audio> 或只写 Vuex store 都会在按下播放的一瞬间被组件值覆盖回 0——
 *   这就是「暂停时跳不动」「跳了跟没跳一样」的根因，与 store 无关（实测 store
 *   停 0 也不影响界面）。正确做法是写组件 data 再调它的 seekPlay()。
 *
 * 该文件与 main.js（隔离世界，负责 chrome 通信）同时注入，各自独立工作。
 */
(function () {
  'use strict';

  var bootUrl = '';          // document-start 时先存一份原始 URL
  var target = null;         // 目标秒数
  var done = false;
  var guardTimer = null;
  var pollTimer = null;
  var tipEl = null;
  var started = false;
  var tries = 0;
  var MAX_TRIES = 480;       // 250ms × 480 = 2 分钟

  try { bootUrl = location.href; } catch (e) { bootUrl = ''; }

  /* ---------- 读秒数 ---------- */

  function parseSec(s) {
    if (!s) return null;
    s = String(s).replace(/&amp;/g, '&');
    var m = /[?&#]t=(\d+(?:\.\d+)?)/.exec(s);
    if (m) return parseFloat(m[1]);
    m = /[?&#]ts=(\d{1,2}):(\d{2})(?::(\d{2}))?/.exec(s);
    if (m) {
      return m[3] ? (+m[1]) * 3600 + (+m[2]) * 60 + (+m[3])
                  : (+m[1]) * 60 + (+m[2]);
    }
    return null;
  }

  function targetFromUrl() {
    var t = parseSec(location.href);
    if (t === null) t = parseSec(bootUrl);
    return t;
  }

  function fmt(s) {
    s = Math.max(0, Math.floor(s));
    var m = Math.floor(s / 60);
    return (m < 10 ? '0' : '') + m + ':' + (s % 60 < 10 ? '0' : '') + (s % 60);
  }

  /* ---------- 提示 ---------- */

  function tip(msg, ms) {
    try {
      if (!document.body) { setTimeout(function () { tip(msg, ms); }, 200); return; }
      if (!tipEl) {
        tipEl = document.createElement('div');
        tipEl.id = 'ifly-tip';
        tipEl.style.cssText =
          'position:fixed;left:50%;bottom:28px;transform:translateX(-50%);' +
          'background:#fff;color:#6E8CA0;z-index:2147483647;' +
          'border:1px solid rgba(110,140,160,.30);' +
          'font:13px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif;' +
          'padding:9px 15px;border-radius:9px;pointer-events:none;opacity:0;' +
          'transition:opacity .28s;max-width:82vw;box-shadow:0 6px 22px rgba(110,140,160,.18);';
        document.body.appendChild(tipEl);
      }
      tipEl.textContent = msg;
      tipEl.style.opacity = '1';
      clearTimeout(tipEl._t);
      tipEl._t = setTimeout(function () { tipEl.style.opacity = '0'; }, ms || 3200);
    } catch (e) {}
  }

  /* ---------- 找播放器 ---------- */

  function pickAudio() {
    var byId = document.getElementById('shareAudio');
    if (byId) return byId;
    var list = document.querySelectorAll('audio');
    var i, a, src, score, best = null, bestScore = -1;
    for (i = 0; i < list.length; i++) {
      a = list[i];
      src = '';
      try { src = a.currentSrc || a.getAttribute('src') || ''; } catch (e) {}
      score = 0;
      if (/audioShares|shareAudio|ShareAudioService|AudioStreamService/i.test(src)) score += 10;
      if (/\.mp3|\.m4a|\.wav/i.test(src)) score += 4;
      if (a.controls) score += 1;
      if (a.duration > 0) score += 3;
      if (score > bestScore) { bestScore = score; best = a; }
    }
    return best;
  }

  // 播放器刚插进 DOM 时没有 src 属性，这时 a.src 会解析成页面地址（分享页自己），
  // 照它判断「有音源」就会写一个必然被覆盖的 currentTime。
  function realSrc(a) {
    var s = '', here = '';
    try { s = a.currentSrc || a.getAttribute('src') || ''; } catch (e) {}
    try { here = String(location.href); } catch (e) {}
    if (!s || s === here) return '';
    if (!a.currentSrc && /\/share\.html/i.test(s)) return '';
    return s;
  }

  function ready(a) { return a.readyState >= 1; }

  function isPlayer(vm) {
    return !!vm && typeof vm.seekPlay === 'function' &&
           typeof vm.currentTime === 'number';
  }

  // 播放器组件是 <audio> 的上层节点（实测往上第 2 层）。找不到就整页扫一遍：
  // 有的入口把播放器挂在别处，只要组件同时具备 seekPlay 与 currentTime 就是它。
  function findPlayer() {
    var a = pickAudio();
    var el = a, i, vm;
    for (i = 0; el && i < 10; i++, el = el.parentElement) {
      if (isPlayer(el.__vue__)) return { vm: el.__vue__, audio: a };
    }
    var nodes = [];
    try { nodes = document.querySelectorAll('div,section,main,article'); } catch (e) {}
    for (i = 0; i < nodes.length; i++) {
      vm = nodes[i].__vue__;
      if (isPlayer(vm)) {
        var own = null;
        try { own = (vm.$audio && vm.$audio.tagName) ? vm.$audio : null; } catch (e) {}
        return { vm: vm, audio: a || own };
      }
    }
    return { vm: null, audio: a };
  }

  function clampTarget(a, t) {
    var d = a ? a.duration : NaN;
    if (isFinite(d) && d > 0) return Math.max(0, Math.min(t, d - 0.3));
    return Math.max(0, t);
  }

  /* ---------- 落点：写组件 data，再让它自己推给 <audio> ---------- */

  function putAt(p, goalSec) {
    var ms = Math.round(goalSec * 1000);
    if (p.vm) {
      try { p.vm.currentTime = ms; } catch (e) { return null; }
      // progressTime 是拖动条上的位置；不写它，进度条会停在旧处
      try { if (typeof p.vm.progressTime === 'number') p.vm.progressTime = ms; } catch (e) {}
      // 页面自己节流回写 store 用的中间值，写了可以让逐字稿立刻跟上
      try { if (typeof p.vm.storeCurrentTime === 'number') p.vm.storeCurrentTime = ms; } catch (e) {}
      // seekPlay 只认组件 data：它把 currentTime/1000 写进 <audio>
      try { p.vm.seekPlay(); } catch (e) {}
      return p.vm.currentTime;
    }
    if (p.audio) {
      try { p.audio.currentTime = goalSec; } catch (e) { return null; }
      return p.audio.currentTime * 1000;
    }
    return null;
  }

  /* ---------- 老版本的兜底：Vuex store（1.7.0 起不是主路径，保留不碍事） ---------- */

  function findStore() {
    var g = (typeof globalThis !== 'undefined') ? globalThis : window;
    try {
      if (g.__iflyStore && g.__iflyStore.state && g.__iflyStore.state.share) return g.__iflyStore;
    } catch (e) {}
    var nodes = [], i, vm;
    try { nodes = document.querySelectorAll('div,section,main,article'); } catch (e) {}
    for (i = 0; i < nodes.length; i++) {
      vm = nodes[i].__vue__;
      if (vm && vm.$store && vm.$store.state && vm.$store.state.share) {
        try { g.__iflyStore = vm.$store; } catch (e) {}
        return vm.$store;
      }
    }
    return null;
  }

  function storeMs(store) {
    try {
      var S = store.state.share;
      return (S && typeof S.currentTime === 'number') ? S.currentTime : null;
    } catch (e) { return null; }
  }

  function syncStore(sec) {
    var store = findStore();
    if (!store) return false;
    var ms = Math.round(sec * 1000);
    if (storeMs(store) !== null && Math.abs(storeMs(store) - ms) < 500) return true;
    try {
      if ((store._mutations || {})['share/setCurrentTime']) store.commit('share/setCurrentTime', ms);
    } catch (e) {}
    try {
      if ((store._mutations || {})['share/setProgressTime']) store.commit('share/setProgressTime', ms);
    } catch (e) {}
    return true;
  }

  /* ---------- 跳秒 ---------- */

  // 逐字稿高亮与自动滚动由 timeupdate 驱动；写组件 data 不产生事件，替它补一次
  function fire(a) {
    if (!a) return;
    try { a.dispatchEvent(new Event('timeupdate')); } catch (e) {}
    try { a.dispatchEvent(new Event('seeked')); } catch (e) {}
  }

  function seekOnce(t) {
    var p = findPlayer();
    var a = p.audio;
    if (!p.vm && !a) return 'no-audio';
    if (!p.vm) {                       // 老页面/别的入口：只剩 <audio> 可写
      if (!realSrc(a)) return 'no-src';
      if (!ready(a)) return 'retry';
    } else if (a && !a.duration) {
      if (!ready(a)) return 'retry';
    }

    var goal = clampTarget(a, t);
    var nowMs = putAt(p, goal);
    if (nowMs === null) return 'retry';

    // 落点核对：组件毫秒与音频秒各核一次，偏了就重来（音源可能刚加载完把位置冲掉）
    var okMs = p.vm ? Math.abs(p.vm.currentTime - goal * 1000) < 1500 : true;
    var okS = a ? Math.abs(a.currentTime - goal) < 1.5 : true;
    if (!okMs || !okS) return 'retry';

    if (a) { try { a.pause(); } catch (e) {} }
    syncStore(goal);
    fire(a);
    tip('已定位到 ' + fmt(goal) + ' · 已暂停，按播放继续');
    guard(p, goal);
    return 'ok';
  }

  // 守卫：页面在后面又把位置挪走时拉回来。
  // 只在暂停时纠偏；用户一按播放（play 事件）立刻撒手——这是「要点两次播放」的根因：
  // 旧版靠 300ms 轮询发现「在播」才停，正好把用户的第一次播放按回去。
  function guard(p, goal) {
    var g = (typeof globalThis !== 'undefined') ? globalThis : window;
    var W = g.__iflyWatch;
    if (!W) { W = g.__iflyWatch = { token: 0, stop: null }; }
    W.token++;
    var my = W.token;
    if (W.stop) { try { W.stop(); } catch (e) {} }
    W.stop = null;
    if (guardTimer) { clearInterval(guardTimer); guardTimer = null; }

    var stopped = false;
    var ticks = 0;
    var reseeked = 0;
    var a = p.audio;

    function stopWatch() {
      if (stopped) return;
      stopped = true;
      if (guardTimer) { clearInterval(guardTimer); guardTimer = null; }
      try { if (a) a.removeEventListener('play', stopWatch); } catch (e) {}
      try { document.removeEventListener('pointerdown', stopWatch, true); } catch (e) {}
      if (W.token === my) W.stop = null;
    }

    if (a) { try { a.addEventListener('play', stopWatch); } catch (e) {} }
    try { document.addEventListener('pointerdown', stopWatch, true); } catch (e) {}

    W.stop = stopWatch;

    guardTimer = setInterval(function () {
      if (W.token !== my) { stopWatch(); return; }
      ticks++;
      if (ticks > 60) { stopWatch(); return; }        // 200ms × 60 = 12 秒
      if (a && !a.paused) { stopWatch(); return; }    // 人在放，别插手
      if (reseeked < 5) {
        var ms = Math.round(goal * 1000);
        var drift = false;
        if (p.vm) drift = Math.abs(p.vm.currentTime - ms) > 3000;
        else if (a) drift = Math.abs(a.currentTime * 1000 - ms) > 3000;
        if (drift) { reseeked++; putAt(p, goal); syncStore(goal); fire(a); }
      }
    }, 200);
  }

  /* ---------- 主流程 ---------- */

  function start(t) {
    if (t === null || t === undefined || !isFinite(t)) return;
    target = t;
    done = false;
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
    tries = 0;

    var r = seekOnce(t);
    if (r === 'ok') { done = true; return; }

    pollTimer = setInterval(function () {
      tries++;
      var res = seekOnce(t);
      if (res === 'ok') {
        done = true;
        clearInterval(pollTimer);
        pollTimer = null;
      } else if (tries > MAX_TRIES) {
        clearInterval(pollTimer);
        pollTimer = null;
        tip('没找到可播放的音频，跳不到 ' + fmt(t) + '。可能是页面还没加载完，或这条分享要密码/登录');
      }
    }, 250);
  }

  function boot() {
    if (started) return;
    started = true;
    var t = targetFromUrl();
    try {
      console.log('[按秒回听] 主世界已加载 %s ｜ 读到秒数：%s', location.href, t === null ? '（无）' : t);
    } catch (e) {}
    if (t === null) {
      if (/[?&]audioId=/.test(bootUrl || location.href)) {
        tip('回听脚本已加载，但地址里没读到秒数（t=）', 6000);
      }
      return;
    }
    start(t);
  }

  // 主世界监听隔离世界转来的秒数（扩展被复用时走这条）
  try {
    window.addEventListener('message', function (ev) {
      if (!ev || ev.source !== window) return;
      var d = ev.data;
      if (!d || d.__iflyrec !== 1 || d.type !== 'seek') return;
      var t = parseFloat(d.t);
      if (!isFinite(t)) return;
      try { history.replaceState(null, '', '#t=' + t); } catch (e) {}
      started = true;
      start(t);
    }, false);
  } catch (e) {}

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot, { once: true });
    setTimeout(boot, 3000);
  } else {
    boot();
  }

  setTimeout(boot, 8000);

  window.addEventListener('hashchange', function () {
    var t = targetFromUrl();
    if (t !== null) start(t);
  });
  window.addEventListener('popstate', function () {
    var t = targetFromUrl();
    if (t !== null) start(t);
  });
})();

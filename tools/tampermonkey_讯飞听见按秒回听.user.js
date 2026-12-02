// ==UserScript==
// @name         讯飞听见 · 访谈按秒回听
// @namespace    interview-notes
// @version      1.7.0
// @description  地址里带 t=秒（?t= / &t= / #t=）或 ts=MM:SS 时，把讯飞分享页定位到那一秒并暂停：写播放器组件的 currentTime 再推给音频，进度条与逐字稿同步。配合访谈 Notes 里标黄处挂的链接使用。
// @author       interview-notes
// @match        *://*.iflyrec.com/*
// @include      *iflyrec*
// @run-at       document-start
// @grant        none
// ==/UserScript==

/*
 * 为什么能做：讯飞分享页的播放器就是一个原生 <audio id="shareAudio">，
 * 页面自己的 seek 也是 this.$audio.currentTime = 秒（见 newShare 包）。
 * 所以不用碰它的 Vue 实例，直接改 DOM 元素即可，接口面最小、最抗改版。
 *
 * 装法：Tampermonkey → 添加新脚本 → 全文粘贴 → 保存。
 * 用一次就够，之后所有单通用（秒数在链接里，脚本本身不含任何单子信息）。
 *
 * 1.2.0 改了什么（1.0.0 在真实页面上不生效的四个原因）：
 *   ① document-start 先抓一次 URL。页面初始化时会 replaceState 洗地址，等到
 *      document-idle 再读，t= 可能已经被洗掉了 —— 表现就是「什么都没发生」。
 *   ② @match 放到 *.iflyrec.com。分享链接会先落 shareaudio 子域，
 *      某些入口再跳到别的主机，子域通配一次覆盖。
 *   ③ 不再要求 duration>0 才动手。音频元数据没到也能先写 currentTime，
 *      抛错就等下一轮；只有「要夹取」时才需要 duration。
 *   ④ 跳完守 4 秒。页面自己的初始化回调会把 currentTime 拨回 0，把我们的
 *      seek 冲掉，所以被拉回去就再设一次。
 *
 * 1.3.0：定位之后暂停，不再自动播（回听是看上下文，不是从头放）。
 *   页面初始化那一下自播也会被压回去；顺带不再受浏览器自动播放策略约束。
 *
 * 1.4.0：守卫单例 + 用户交互即退场 + 跳完补发 timeupdate。
 *   连点几处不再被上一处的守卫拽回；点播放不会被压着点好几下；逐字稿跟着滚。
 */
(function () {
  'use strict';

  var bootUrl = '';          // document-start 时先存一份原始 URL
  var target = null;         // 目标秒数
  var done = false;          // 这一次是否已经跳成功
  var guardTimer = null;     // 防覆盖守护
  var pollTimer = null;
  var tipEl = null;
  var started = false;
  var tries = 0;
  var MAX_TRIES = 480;       // 250ms × 480 = 2 分钟，慢慢来的页面也够

  /* ---------- 读秒数 ---------- */

  // 立即记下地址，避免被页面 replaceState 洗掉
  try { bootUrl = location.href; } catch (e) { bootUrl = ''; }

  function parseSec(s) {
    if (!s) return null;
    // WPS 有的版本会把 rels 里的 & 二次转义成 &amp; 带进地址栏，先还原再解析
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
    } catch (e) { /* 提示挂了不影响主逻辑 */ }
  }

  /* ---------- 找音频 ---------- */

  // 页面里可能有不止一个 audio（AI 摘要朗读之类），按可靠度排序挑。
  function findAudio() {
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

  // 真实音源。播放器刚插进 DOM 时没有 src 属性，这时 a.src 会解析成页面地址
  // （分享页自己），照着它判断「有音源」就会写一个必然被覆盖的 currentTime。
  function realSrc(a) {
    var s = '', here = '';
    try { s = a.currentSrc || a.getAttribute('src') || ''; } catch (e) {}
    try { here = String(location.href); } catch (e) {}
    if (!s || s === here) return '';
    if (!a.currentSrc && /\/share\.html/i.test(s)) return '';
    return s;
  }

  // 唯一门槛是「元数据到了」。没到就写 currentTime，等真实音源挂上来会被重置成 0，
  // 看着像「跳了又回去」。duration 为 0 或 Infinity 的流媒体也允许写，只是不夹取。
  function ready(a) {
    return a.readyState >= 1;
  }

  function clampTarget(a, t) {
    var d = a.duration;
    if (isFinite(d) && d > 0) return Math.max(0, Math.min(t, d - 0.3));
    return Math.max(0, t);
  }

  /* ---------- 同步页面进度状态 ---------- */

  // 进度条、逐字稿高亮、按下播放后从哪里继续，读的都是 Vuex 里的
  // share.currentTime（毫秒），不读 <audio>。只改 <audio> 的结果是：
  // 声音位置对了、界面不动，一按播放又按 store 里那个旧值把播放头拽回 0。
  function findStore() {
    var root = (typeof globalThis !== 'undefined') ? globalThis : window;
    try {
      if (root.__iflyStore && root.__iflyStore.state && root.__iflyStore.state.share) {
        return root.__iflyStore;
      }
    } catch (e) {}
    var nodes = [], i, vm;
    try { nodes = document.querySelectorAll('div,section,main,article'); } catch (e) {}
    for (i = 0; i < nodes.length; i++) {
      vm = nodes[i].__vue__;
      if (vm && vm.$store && vm.$store.state && vm.$store.state.share) {
        try { root.__iflyStore = vm.$store; } catch (e) {}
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

  function forceCommit(store, ms) {
    var names = ['share/setCurrentTime', 'share/setProgressTime'];
    for (var i = 0; i < names.length; i++) {
      try { store.commit(names[i], ms); } catch (e) {}
    }
  }

  // 写 store 后一定回读：页面初始化或拖动会把值拨回去，偏了就直写 mutation 兜底。
  function syncStore(sec, hard) {
    var store = findStore();
    if (!store) return false;
    var ms = Math.round(sec * 1000);
    try {
      var acts = store._actions || {};
      if (acts['share/updateCurrentTime']) {
        var p = store.dispatch('share/updateCurrentTime', { t: ms });
        if (p && p.catch) p.catch(function () {});
      }
    } catch (e) {}
    var now = storeMs(store);
    if (hard || now === null || Math.abs(now - ms) > 500) forceCommit(store, ms);
    return true;
  }

  /* ---------- 跳秒 ---------- */

  // 页面的播放时间、逐字稿高亮与自动滚动都由 timeupdate 驱动。
  // 直接写 currentTime 不产生事件，Vue 那边就停在原处——替它补一次。
  function fire(a) {
    try { a.dispatchEvent(new Event('timeupdate')); } catch (e) {}
    try { a.dispatchEvent(new Event('seeked')); } catch (e) {}
  }

  // 逐字稿组件多半对 timeupdate 有节流，且要等 Vue 下一次渲染才有新节点可滚。
  // 一次不够，隔一阵再补两下。
  function fireSoon(a, goal) {
    fire(a);
    try { setTimeout(function () { fire(a); syncStore(goal); }, 400); } catch (e) {}
    try { setTimeout(function () { fire(a); syncStore(goal); }, 1000); } catch (e) {}
  }

  /* ---------- 找播放器组件 ---------- */

  // 1.7.0 的关键更正：组件的 data.currentTime（毫秒）才是真相。
  // 组件的 play() 里有一句 this.$audio.currentTime = this.currentTime/1000，
  // 所以只写 <audio>、只写 Vuex store，按下播放的瞬间都会被组件值覆盖回 0——
  // 这就是「暂停时跳不动」「跳了跟没跳一样」的根因。
  function isPlayer(vm) {
    return !!vm && typeof vm.seekPlay === 'function' && typeof vm.currentTime === 'number';
  }

  function findPlayer() {
    var a = findAudio();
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

  // 写组件 data，再让组件自己推给 <audio>（seekPlay 内部就是 currentTime/1000）
  function putAt(p, goalSec) {
    var ms = Math.round(goalSec * 1000);
    if (p.vm) {
      try { p.vm.currentTime = ms; } catch (e) { return null; }
      try { if (typeof p.vm.progressTime === 'number') p.vm.progressTime = ms; } catch (e) {}
      try { if (typeof p.vm.storeCurrentTime === 'number') p.vm.storeCurrentTime = ms; } catch (e) {}
      try { p.vm.seekPlay(); } catch (e) {}
      return p.vm.currentTime;
    }
    if (p.audio) {
      try { p.audio.currentTime = goalSec; } catch (e) { return null; }
      return p.audio.currentTime * 1000;
    }
    return null;
  }

  function seekOnce(t) {
    var p = findPlayer();
    var a = p.audio;
    if (!p.vm && !a) return 'no-audio';
    if (!p.vm) {                              // 老页面/别的入口：只剩 <audio>
      if (!realSrc(a)) return 'no-src';
      if (!ready(a)) return 'retry';
    } else if (a && !a.duration) {
      if (!ready(a)) return 'retry';
    }

    var goal = clampTarget(a, t);
    if (putAt(p, goal) === null) return 'retry';

    var okMs = p.vm ? Math.abs(p.vm.currentTime - goal * 1000) < 1500 : true;
    var okS = a ? Math.abs(a.currentTime - goal) < 1.5 : true;
    if (!okMs || !okS) return 'retry';

    // 回听是「看一眼上下文」，不是「从头放」：定位到那一秒就停住，等用户自己按播放。
    if (a) { try { a.pause(); } catch (e) {} }
    syncStore(goal, true);
    fire(a);
    tip('已定位到 ' + fmt(goal) + ' · 已暂停，按播放继续');
    guard(p, goal);
    return 'ok';
  }

  // 守卫只做一件事：页面在后面又把位置挪走时，拉回来。
  // 单例（连点几处时旧守卫必须退场）；用户一按播放立刻撒手，不跟人的手抢。
  // 1.7.0：改成监听 play 事件退场，不再靠轮询发现「在播」——
  // 旧写法正好把用户的第一次播放按回去，表现为「要点两次播放键」。
  function guard(p, goal) {
    var root = (typeof globalThis !== 'undefined') ? globalThis : window;
    var W = root.__iflyWatch;
    if (!W) { W = root.__iflyWatch = { token: 0, stop: null }; }
    W.token++;
    var my = W.token;
    if (W.stop) { try { W.stop(); } catch (e) {} }
    W.stop = null;
    if (guardTimer) { clearInterval(guardTimer); guardTimer = null; }

    var a = p.audio;
    var stopped = false;
    var ticks = 0;
    var reseeked = 0;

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
        if (drift) { reseeked++; putAt(p, goal); syncStore(goal, true); fire(a); }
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
    // 控制台留一行：脚本有没有跑、读没读到秒数，F12 一看就知道
    try {
      console.log('[按秒回听] 已加载 %s ｜ 读到秒数：%s', location.href, t === null ? '（无）' : t);
    } catch (e) {}
    if (t === null) {
      // 分享页但读不到秒数：说明参数在传递途中丢了（Word/WPS 截断、转义等）。
      // 这条提示同时也是「脚本确实跑起来了」的肉眼证据。
      if (/[?&]audioId=/.test(bootUrl || location.href)) {
        tip('回听脚本已加载，但地址里没读到秒数（t=）', 6000);
      }
      return;                          // 普通打开，不当干扰
    }
    start(t);
  }

  // document-start 时 body 可能还没有，等 DOM 就绪
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot, { once: true });
    // 有些页面 DOMContentLoaded 被框架推迟，兜底再试
    setTimeout(boot, 3000);
  } else {
    boot();
  }

  // 页面也可能在我们没察觉时把参数写进地址（兜底再看一次）
  setTimeout(boot, 8000);

  // 同一个标签页里连续点不同标黄（只改 hash，页面不重载）
  window.addEventListener('hashchange', function () {
    var t = targetFromUrl();
    if (t !== null) start(t);
  });
  window.addEventListener('popstate', function () {
    var t = targetFromUrl();
    if (t !== null) start(t);
  });
})();

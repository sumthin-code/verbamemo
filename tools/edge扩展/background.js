/*
 * 后台：把「新开的那一页」并回「已经开着的那一页」。
 *
 * 为什么需要它：Word 里点超链接，浏览器一定新开一个标签页，扩展拦不住。
 * 但新开的这页可以一落地就自我了断——把秒数交给同一条录音的旧页面，
 * 再请求后台关闭自己并聚焦旧页面。用户看到的只是闪一下，不再等整页重新加载。
 *
 * 1.6.0 改了什么（有的跳不过去、按播放又从头放、浏览器不到前台）：
 *   ① 注入函数补齐「同步页面进度状态」。页面的进度条、逐字稿高亮、按下播放后
 *      从哪继续，读的都是 Vuex 里的 share.currentTime（毫秒），不读 <audio>。
 *      只改音频元素，旧页面的进度条不动、逐字稿不动，一按播放又被 store 里的
 *      旧值拽回 0——这就是「跳了跟没跳一样」。
 *   ② 等元数据再写 currentTime，并在写完后核对一次。播放器刚插进 DOM 时没有 src，
 *      a.src 会解析成页面地址，旧代码据此认为「有音源」，写进去的位置随后被
 *      真实音源加载冲掉，表现为「有的链接能跳、有的不能」。
 *   ③ 新增 raise 消息：Word 拉起的这一页通常不拿到前台，落地就请后台
 *      激活并还原窗口（最小化时只写 focused 不会自动还原，要带 state）。
 *
 * 1.7.0 改了什么（暂停状态下点链接跳不动）：
 *   ① 注入改到主世界（executeScript 的 world:'MAIN'）。页面把 Vue 实例挂在 DOM 节点的
 *      __vue__ 上，隔离世界读到的同名属性恒为 undefined，store 永远同步不上。
 *      音频在播时页面自己的 rAF 会把位置回写进 store，看着像跳成功了；一暂停 rAF 就停，
 *      store 停在旧值——界面不动，一按播放又回原位。
 *   ② 写 store 后回读，偏了就直写 mutation 兜底；守卫同时盯音频与 store。
 *
 * 只做五件事：查同 audioId 的标签 → 注入定位并同步进度 → 激活并聚焦它 →
 *             把窗口提到前台 → 关掉自己。
 */

var IFLY = 'iflyrec.com';

function audioIdOf(url) {
  var s = String(url || '');
  var i = s.indexOf('audioId=');
  if (i < 0) return '';
  var v = s.slice(i + 8).split(/[&#]/)[0];
  try { return decodeURIComponent(v); } catch (e) { return v; }
}

// 是不是分享播放页（只有这种页重载成 t= 地址才合理）
function isShare(url) {
  return /share\.html|paragraphShare|\/appShare\//i.test(String(url || ''));
}

// 给地址换上新的秒数：清掉旧的 t= 与 hash，query 与 hash 双写
function withT(url, sec) {
  var s = String(url || '').split('#')[0];
  if (!s) return '';
  var i = s.indexOf('?');
  var base = i < 0 ? s : s.slice(0, i);
  var q = i < 0 ? '' : s.slice(i + 1);
  var parts = q ? q.split('&').filter(function (kv) {
    return kv && !/^t=/.test(kv);
  }) : [];
  parts.push('t=' + sec);
  return base + '?' + parts.join('&') + '#t=' + sec;
}

function pick(pool, self) {
  // 优先同窗口，其次最近用过的那个
  pool.sort(function (a, b) {
    var aw = a.windowId === self.windowId ? 1 : 0;
    var bw = b.windowId === self.windowId ? 1 : 0;
    if (aw !== bw) return bw - aw;
    return (b.lastAccessed || 0) - (a.lastAccessed || 0);
  });
  return pool[0];
}

// 把某个窗口提到前台。单独抽出来，成功、失败、放弃三条路都要用。
// 只写 focused 不会把最小化的窗口还原；写 state:'normal' 又会把最大化的窗口缩回去，
// 所以先看一眼状态，只有最小化时才带 state。
function raise(winId, cb) {
  if (winId === undefined || winId === null) { if (cb) cb(); return; }
  function focus(props) {
    try { chrome.windows.update(winId, props, function () { if (cb) cb(); }); }
    catch (e) { if (cb) cb(); }
  }
  try {
    if (chrome.windows.get) {
      chrome.windows.get(winId, function (w) {
        try { void (chrome.runtime.lastError || null); } catch (e) {}
        // 1.8.0：drawAttention 一定要带。从 WPS 点链接时，Windows 的前台锁
        // （SetForegroundWindow 限制）常常拒绝别的进程抢焦点，只写 focused 会静默失败；
        // drawAttention 至少让任务栏闪起来，用户一眼能看到窗口在哪。
        focus(w && w.state === 'minimized'
          ? { focused: true, state: 'normal', drawAttention: true }
          : { focused: true, drawAttention: true });
      });
      return;
    }
  } catch (e) {}
  focus({ focused: true, drawAttention: true });
}

/* ------------------------------------------------------------------ *
 * 注入到目标页里执行的函数。会被序列化后送过去，必须自包含。
 * 返回 'ok' / 'no-audio' / 'no-src' / 'retry'
 * ------------------------------------------------------------------ */
function seekAndPause(sec) {
  var root = (typeof globalThis !== 'undefined') ? globalThis : window;

  /* --- 找播放器 --- */
  function pickEl() {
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

  // 没挂 src 时 a.src 会解析成页面地址，照它判断会写一个必被覆盖的位置
  function realSrc(a) {
    var s = '', here = '';
    try { s = a.currentSrc || a.getAttribute('src') || ''; } catch (e) {}
    try { here = String(location.href); } catch (e) {}
    if (!s || s === here) return '';
    if (!a.currentSrc && /\/share\.html/i.test(s)) return '';
    return s;
  }

  // 唯一门槛是「元数据到了」；duration 为 0 或 Infinity 的流也允许写，只是不夹取
  function ready(a) {
    return a.readyState >= 1;
  }

  /* --- 同步页面的进度状态 --- */
  function findStore() {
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

  /* --- 提示条：白底 + 莫兰迪蓝字，别在讯飞白页上太跳 --- */
  function fmt(s) {
    s = Math.max(0, Math.floor(s));
    var m = Math.floor(s / 60);
    return (m < 10 ? '0' : '') + m + ':' + (s % 60 < 10 ? '0' : '') + (s % 60);
  }

  function tip(msg, ms) {
    try {
      if (!document.body) return;
      var el = document.getElementById('ifly-tip');
      if (!el) {
        el = document.createElement('div');
        el.id = 'ifly-tip';
        el.style.cssText =
          'position:fixed;left:50%;bottom:28px;transform:translateX(-50%);' +
          'background:#fff;color:#6E8CA0;z-index:2147483647;' +
          'border:1px solid rgba(110,140,160,.30);' +
          'font:13px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif;' +
          'padding:9px 15px;border-radius:9px;pointer-events:none;opacity:0;' +
          'transition:opacity .28s;max-width:82vw;box-shadow:0 6px 22px rgba(110,140,160,.18);';
        document.body.appendChild(el);
      }
      el.textContent = msg;
      el.style.opacity = '1';
      clearTimeout(el._t);
      el._t = setTimeout(function () { el.style.opacity = '0'; }, ms || 3200);
    } catch (e) {}
  }

  /* --- 跳 --- */
  // 页面的播放时间、逐字稿高亮与自动滚动由 timeupdate 驱动；
  // 直接写 currentTime 不产生事件，Vue 那边就停在原处——替它补一次。
  function fire(a) {
    try { a.dispatchEvent(new Event('timeupdate')); } catch (e) {}
    try { a.dispatchEvent(new Event('seeked')); } catch (e) {}
  }

  function fireSoon(a) {
    fire(a);
    try { setTimeout(function () { fire(a); }, 400); } catch (e) {}
    try { setTimeout(function () { fire(a); }, 1000); } catch (e) {}
  }
  /* --- 找播放器组件 --- */
  // 实测：组件 data.currentTime 是毫秒，是「真相」；<audio>.currentTime 只是它推下去的结果，
  // play() 时会用 this.currentTime/1000 重设音频位置。只写 <audio> 或只写 store，
  // 按下播放的瞬间就被组件值覆盖回 0——这就是「暂停时跳不动」的根因。
  function isPlayer(vm) {
    return !!vm && typeof vm.seekPlay === 'function' && typeof vm.currentTime === 'number';
  }

  function findPlayer() {
    var a = pickEl();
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

  var p = findPlayer();
  var a = p.audio;
  if (!p.vm && !a) return 'no-audio';
  if (!p.vm) {
    if (!realSrc(a)) return 'no-src';
    if (!ready(a)) return 'retry';
  } else if (a && !a.duration) {
    if (!ready(a)) return 'retry';
  }

  var d = a ? a.duration : NaN;
  var goal = (isFinite(d) && d > 0) ? Math.min(sec, d - 0.3) : sec;
  if (!(goal >= 0)) goal = 0;

  var nowMs = putAt(p, goal);
  if (nowMs === null) return 'retry';

  var okMs = p.vm ? Math.abs(p.vm.currentTime - goal * 1000) < 1500 : true;
  var okS = a ? Math.abs(a.currentTime - goal) < 1.5 : true;
  if (!okMs || !okS) return 'retry';

  if (a) { try { a.pause(); } catch (e) {} }
  syncStore(goal, true);
  fire(a);
  tip('已定位到 ' + fmt(goal) + ' · 已暂停，按播放继续');

  // 单例守卫：连点几处时旧守卫必须退场，否则各拉各的目标（表现为「回不去」）。
  // 1.8.0：改成监听 play 事件立即退场，不再用轮询「发现在播才停」——
  // 旧写法会正好把用户的第一次播放按回去，所以要按两下。
  var W = root.__iflyWatch;
  if (!W) { W = root.__iflyWatch = { token: 0, stop: null }; }
  W.token++;
  var my = W.token;
  if (W.stop) { try { W.stop(); } catch (e) {} }
  W.stop = null;

  var stopped = false;
  var ticks = 0;
  var reseeked = 0;

  function stop() {
    if (stopped) return;
    stopped = true;
    if (iv) { clearInterval(iv); iv = null; }
    try { if (a) a.removeEventListener('play', stop); } catch (e) {}
    try { document.removeEventListener('pointerdown', stop, true); } catch (e) {}
    if (W.token === my) W.stop = null;
  }

  if (a) { try { a.addEventListener('play', stop); } catch (e) {} }
  try { document.addEventListener('pointerdown', stop, true); } catch (e) {}

  var iv = setInterval(function () {
    if (W.token !== my) { stop(); return; }
    ticks++;
    if (ticks > 60) { stop(); return; }         // 200ms × 60 = 12 秒
    if (a && !a.paused) { stop(); return; }     // 人在放，别插手
    if (reseeked < 5) {
      var ms = Math.round(goal * 1000);
      var drift = false;
      if (p.vm) drift = Math.abs(p.vm.currentTime - ms) > 3000;
      else if (a) drift = Math.abs(a.currentTime * 1000 - ms) > 3000;
      if (drift) { reseeked++; putAt(p, goal); syncStore(goal, true); fire(a); }
    }
  }, 200);

  W.stop = stop;

  return (okMs && okS) ? 'ok' : 'retry';
}

chrome.runtime.onMessage.addListener(function (msg, sender, sendResponse) {
  if (!msg) return;

  // Word 拉起的页面通常不拿前台：落地就请后台激活并还原窗口
  if (msg.type === 'raise') {
    var selfTab = sender && sender.tab;
    raise(selfTab && selfTab.windowId, function () { sendResponse({ ok: true }); });
    return true;
  }

  if (msg.type !== 'seek-request') return;

  var self = sender && sender.tab;
  var sec = parseFloat(msg && msg.t);
  if (!self || self.id === undefined || !msg.audioId || !isFinite(sec)) {
    sendResponse({ handled: false });
    return;
  }

  chrome.tabs.query({}, function (tabs) {
    var pool = (tabs || []).filter(function (t) {
      return t.id !== self.id &&
             String(t.url || '').indexOf(IFLY) >= 0 &&
             audioIdOf(t.url) === msg.audioId;
    });
    // 同一条录音可能同时开着分享页和后台详情页，优先并回分享页
    var shares = pool.filter(function (t) { return isShare(t.url); });
    if (shares.length) pool = shares;

    if (!pool.length) {
      // 没有旧页可并：至少把窗口抬起来，让用户在眼前这页看到结果
      raise(self.windowId, function () { sendResponse({ handled: false }); });
      return;
    }

    var tgt = pick(pool, self);
    var finished = false;

    function finish(mode) {
      if (finished) return;
      finished = true;
      chrome.tabs.update(tgt.id, { active: true }, function () {
        raise(tgt.windowId);
      });
      chrome.tabs.remove(self.id, function () {});
      sendResponse({ handled: true, tabId: tgt.id, mode: mode });
    }

    var attempt = 0;

    function trySeek() {
      // 扩展刚更新还没重新加载时 scripting 可能拿不到，直接放行让新页自己跳
      if (!chrome.scripting || !chrome.scripting.executeScript) {
        sendResponse({ handled: false });
        return;
      }
      attempt++;
      chrome.scripting.executeScript({
        target: { tabId: tgt.id },
        func: seekAndPause,
        args: [sec],
        world: 'MAIN'          // __vue__ 只在主世界可见，隔离世界读不到 $store
      }, function (res) {
        var out = (!chrome.runtime.lastError && res && res[0]) ? res[0].result : '';
        if (out === 'ok') { finish('seek'); return; }

        // 页面可能还在加载（播放器没插进来、音源没挂上、元数据没到）：
        // 再等几轮，别急着把新页关掉。
        if (attempt < 5) { setTimeout(trySeek, 400); return; }

        // 确实没有播放器。只有旧页本身是分享页时才让它带 t= 重载一次；
        // 否则（旧页是列表/详情）不接管，保留旧页，让新页自己跳。
        if (!isShare(tgt.url)) {
          raise(self.windowId, function () { sendResponse({ handled: false }); });
          return;
        }

        var aim = withT(msg.url || tgt.url, sec);
        if (!aim) {
          raise(self.windowId, function () { sendResponse({ handled: false }); });
          return;
        }
        chrome.tabs.update(tgt.id, { url: aim }, function () {
          if (chrome.runtime.lastError) {
            raise(self.windowId, function () { sendResponse({ handled: false }); });
            return;
          }
          finish('reload');
        });
      });
    }

    trySeek();
  });

  return true;     // 异步 sendResponse
});

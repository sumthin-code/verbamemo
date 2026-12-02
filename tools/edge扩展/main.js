/*
 * 隔离世界通信层（content script）。
 *
 * 只做三件事：把窗口提到前台、把「同一条录音已经开着」问一下后台、
 * 收到后台转来的秒数时丢给主世界。真正的定位与界面同步在 inject.js（world: MAIN）。
 *
 * 为什么必须拆开：读 Vue 实例（__vue__）只有主世界做得到，写 store 才跳得动界面；
 * 而 chrome.runtime 只有隔离世界能用。两边用 window.postMessage 传一个秒数。
 *
 * 1.7.0：旧版把 <audio>、store 同步、chrome 通信全塞在这一个文件里，
 * 结果 store 永远同步不上（隔离世界读 __vue__ 恒为 undefined），
 * 表现是「播放时能跳、暂停就跳不动」。
 */
(function () {
  'use strict';

  var bootUrl = '';
  try { bootUrl = location.href; } catch (e) { bootUrl = ''; }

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

  function askMain(t) {
    try {
      window.postMessage({ __iflyrec: 1, type: 'seek', t: t }, '*');
    } catch (e) {}
  }

  function audioIdOfUrl(s) {
    s = String(s || '');
    var i = s.indexOf('audioId=');
    if (i < 0) return '';
    var v = s.slice(i + 8).split(/[&#]/)[0];
    try { return decodeURIComponent(v); } catch (e) { return v; }
  }

  // Word 点链接时浏览器窗口往往不拿到前台（尤其最小化或别的虚拟桌面），
  // 用户还得自己去任务栏点一下。让后台把本窗口提到前台并还原。
  function raiseWindow() {
    try {
      if (typeof chrome === 'undefined' || !chrome.runtime || !chrome.runtime.sendMessage) return;
      chrome.runtime.sendMessage({ type: 'raise' }, function () {
        try { void (chrome.runtime.lastError || null); } catch (e) {}
      });
    } catch (e) {}
  }

  var reuse = { tried: false, state: '' };

  // 返回 true 表示「已交给后台判断」；后台说没人可复用（handled=false）时
  // 本页自己跳（主世界那份本来就在跳，这里再发一次是幂等的）。
  function askReuse(t) {
    if (typeof chrome === 'undefined' || !chrome.runtime || !chrome.runtime.sendMessage) return false;
    var aid = audioIdOfUrl(bootUrl);
    if (!aid) return false;
    reuse.tried = true;
    reuse.state = 'asking';

    var settled = false;
    var settle = function (handled) {
      if (settled) return;
      settled = true;
      reuse.state = handled ? 'taken' : 'none';
      askMain(t);
    };

    try {
      chrome.runtime.sendMessage({ type: 'seek-request', audioId: aid, t: t }, function (r) {
        if (chrome.runtime.lastError) { settle(false); return; }
        settle(!!(r && r.handled));
      });
    } catch (e) {
      return false;
    }
    setTimeout(function () { settle(false); }, 1600);
    return true;
  }

  // 页面落地先问一次：有旧页就并过去，省掉整页重载
  (function () {
    var t = targetFromUrl();
    if (t === null) return;
    raiseWindow();
    askReuse(t);
  })();

  // 后台若走消息下发（executeScript 不可用时），转给主世界
  try {
    if (typeof chrome !== 'undefined' && chrome.runtime && chrome.runtime.onMessage) {
      chrome.runtime.onMessage.addListener(function (msg, _sender, sendResponse) {
        if (!msg || msg.type !== 'do-seek') return;
        var t = parseFloat(msg.t);
        if (!isFinite(t)) return;
        askMain(t);
        try { sendResponse({ ok: true }); } catch (e) {}
      });
    }
  } catch (e) {}
})();

/*
 * test_userscript.js —— 回听用户脚本（Tampermonkey）逻辑回归
 *
 * 没法在这里开真浏览器，但脚本只用 DOM 的几个接口 + 定时器，
 * 用最小 stub 就能把「读秒数 → 定位 → 夹取 → 轮询 → 守卫 → hash 切换」全跑一遍。
 *
 * 跑法：node tools/test_userscript.js
 */
const fs = require('fs'), path = require('path'), vm = require('vm');

const SRC_PATH = process.env.US_JS
  ? process.env.US_JS
  : path.join(__dirname, 'tampermonkey_讯飞听见按秒回听.user.js');
const SRC = fs.readFileSync(SRC_PATH, 'utf8');
const IS_USERSCRIPT = /==UserScript==/.test(SRC);

let fails = 0, total = 0;
function check(name, cond, extra) {
  total++;
  console.log('  ' + (cond ? 'OK  ' : 'FAIL') + ' ' + name + (extra ? '  ' + extra : ''));
  if (!cond) fails++;
}

function run(hash, query, opts) {
  opts = opts || {};
  const audio = {
    id: 'shareAudio',
    src: opts.src === undefined ? 'https://x/ShareAudioService/v1/a.mp3' : opts.src,
    readyState: opts.readyState === undefined ? 4 : opts.readyState,
    duration: opts.duration === undefined ? 1762.4 : opts.duration,
    controls: true,
    paused: true,
    played: 0,
    pausedCalls: 0,
    events: [],
    play() { this.played++; this.paused = false; return Promise.resolve(); },
    pause() { this.pausedCalls++; this.paused = true; },
    dispatchEvent(e) { this.events.push(e && e.type); return true; }
  };
  audio.currentSrc = audio.src;
  // 真浏览器：元数据没到时写 currentTime 抛 InvalidStateError，stub 照此模拟
  let _ct = 0;
  Object.defineProperty(audio, 'currentTime', {
    get() { return _ct; },
    set(v) {
      if (this.readyState < 1) {
        const e = new Error('InvalidStateError');
        e.name = 'InvalidStateError';
        throw e;
      }
      _ct = v;
    }
  });

  const timers = new Map();
  let seq = 1;
  const listeners = {};
  const doc = {
    readyState: opts.loading ? 'loading' : 'complete',
    getElementById(id) { return id === 'shareAudio' && opts.withId !== false ? audio : null; },
    querySelector(sel) { return sel === 'audio' && opts.withAny !== false ? audio : null; },
    querySelectorAll(sel) { return sel === 'audio' && opts.withAny !== false ? [audio] : []; },
    createElement() { return { style: { cssText: '' }, textContent: '', _t: null }; },
    addEventListener(k, fn) { (listeners['doc:' + k] = listeners['doc:' + k] || []).push(fn); },
    removeEventListener(k, fn) { listeners['doc:' + k] = (listeners['doc:' + k] || []).filter(f => f !== fn); },
    body: { appendChild() {} }
  };
  if (opts.noBody) doc.body = null;
  const win = {
    addEventListener(k, fn) { (listeners[k] = listeners[k] || []).push(fn); }
  };
  const location = {
    href: 'https://shareaudio.iflyrec.com/appShare/share.html' + (query || '') + (hash || ''),
    search: query || '', hash: hash || ''
  };
  const ctx = {
    document: doc, window: win, location,
    setInterval: (fn) => { const id = seq++; timers.set(id, fn); return id; },
    clearInterval: (id) => { timers.delete(id); },
    setTimeout: (fn) => { const id = seq++; timers.set(id, fn); return id; },
    clearTimeout: (id) => { timers.delete(id); },
    parseFloat, isFinite, isNaN, Math,
    Event: function (t) { this.type = t; },
    console: { log() {}, warn() {}, error() {} }   // 脚本自己会打诊断日志，测试里静音
  };
  if (opts.chrome) ctx.chrome = opts.chrome;       // 扩展形态才有 chrome.runtime
  vm.createContext(ctx);
  vm.runInContext(SRC, ctx, { filename: 'userscript.js' });
  return {
    audio, timers, listeners, location, ctx,
    pump(n) { for (let i = 0; i < n; i++) [...timers.values()].forEach(f => f()); },
    fire(k) { (listeners[k] || []).forEach(f => f()); },
    fireDoc(k) { (listeners['doc:' + k] || []).forEach(f => f()); },
    setHash(h) { location.hash = h; location.href = location.href.split('#')[0] + h; }
  };
}

console.log('回听用户脚本：');

// 1) 正常跳秒
let r = run('#t=125.5');
check('#t=125.5 → currentTime=125.5', Math.abs(r.audio.currentTime - 125.5) < 0.01,
      '(' + r.audio.currentTime + ')');
check('跳完停在原位，不自动播', r.audio.played === 0 && r.audio.paused === true);
check('跳完确实按了暂停', r.audio.pausedCalls >= 1);
check('跳完派发 timeupdate，让逐字稿跟上', r.audio.events.indexOf('timeupdate') >= 0,
      JSON.stringify(r.audio.events));

// 1b) 用户自己按播放：守卫立刻退场，不能点一下被压一下
{
  const u = run('#t=300');
  u.pump(1);
  u.audio.paused = false;          // 用户按下播放
  u.fireDoc('pointerdown');
  u.pump(4);
  check('用户按播放后不再被暂停', u.audio.paused === false);
  check('守卫退出后摘掉交互监听', (u.listeners['doc:pointerdown'] || []).length === 0);
}

// 1c) 连点两处：守卫必须单例，否则旧守卫会把人拉回上一次的秒数
{
  const u = run('#t=900');
  u.pump(2);
  u.setHash('#t=50');
  u.fire('hashchange');
  check('第二次跳秒后 token 递增（旧守卫被顶掉）',
        u.ctx.__iflyWatch && u.ctx.__iflyWatch.token >= 2,
        'token=' + (u.ctx.__iflyWatch && u.ctx.__iflyWatch.token));
  check('停在最后一次点的位置', Math.abs(u.audio.currentTime - 50) < 1,
        '(' + u.audio.currentTime + ')');
}

// 2) 三种参数写法都认
r = run('', '?audioId=SATxxx&t=277');
check('&t=277（query 写法）', Math.abs(r.audio.currentTime - 277) < 0.01,
      '(' + r.audio.currentTime + ')');
r = run('?t=310');
check('?t=310（search 写法）', Math.abs(r.audio.currentTime - 310) < 0.01);
r = run('#ts=12:34');
check('#ts=12:34 → 754s', Math.abs(r.audio.currentTime - 754) < 0.01);
r = run('#ts=1:02:03', '', { duration: 7200 });
check('#ts=1:02:03 → 3723s', Math.abs(r.audio.currentTime - 3723) < 0.01,
      '(' + r.audio.currentTime + ')');

r = run('', '?audioId=SATxxx&amp;t=44');
check('WPS 二次转义 &amp;t=44 也能读', Math.abs(r.audio.currentTime - 44) < 0.01,
      '(' + r.audio.currentTime + ')');

// 3) 越界夹取
r = run('#t=99999');
check('#t=99999 → 夹到 duration-0.3', Math.abs(r.audio.currentTime - (1762.4 - 0.3)) < 0.01,
      '(' + r.audio.currentTime + ')');

// 4) 没有 t 就完全别动
r = run('');
check('地址无 t → 不动音频', r.audio.currentTime === 0 && r.audio.played === 0);
r = run('?audioId=SAT4d9a6e4d28b54d6a8deaa809eab63563');
check('只有 audioId → 不动音频', r.audio.currentTime === 0 && r.audio.played === 0);

// 5) document-start：body 还没有、DOM 还在 loading，等 DOMContentLoaded 再动手
r = run('#t=88', '', { loading: true, noBody: true });
check('loading 时先不跳', r.audio.currentTime === 0);
r.fireDoc('DOMContentLoaded');
check('DOMContentLoaded 后跳 88', Math.abs(r.audio.currentTime - 88) < 0.01,
      '(' + r.audio.currentTime + ')');

// 6) 地址被页面 replaceState 洗掉，仍能靠启动时记下的 URL 跳
r = run('#t=432');
check('先按启动 URL 跳 432', Math.abs(r.audio.currentTime - 432) < 0.01);
r.location.href = 'https://shareaudio.iflyrec.com/appShare/share.html?audioId=SATxxx';
r.setHash('#t=0');
r.audio.currentTime = 0;
r.fire('hashchange');
check('洗掉参数后不再乱跳', Math.abs(r.audio.currentTime) < 0.01);

// 7) 没有 id 但页面上有 audio（改版兜底）
r = run('#t=61', '', { withId: false });
check('没有 #shareAudio 也能找到 audio', Math.abs(r.audio.currentTime - 61) < 0.01);

// 8) src 还没挂上 → 等；挂上后补跳
r = run('#t=61.2', '', { src: '', readyState: 0 });
check('src 空时先不跳', r.audio.currentTime === 0);
r.audio.src = 'https://x/ShareAudioService/v1/b.mp3';
r.audio.currentSrc = r.audio.src;
r.audio.readyState = 4;
r.pump(2);
check('src 到位后补跳 61.2', Math.abs(r.audio.currentTime - 61.2) < 0.01,
      '(' + r.audio.currentTime + ')');

// 9) 元数据没就绪也要能轮询补上
r = run('#t=61.2', '', { readyState: 0, duration: 0 });
check('元数据未就绪时先不跳', r.audio.currentTime === 0);
r.audio.duration = 100;
r.audio.readyState = 4;
r.pump(3);
check('就绪后跳 61.2（不夹成 99.7）', Math.abs(r.audio.currentTime - 61.2) < 0.01,
      '(' + r.audio.currentTime + ')');

// 10) duration 为 0 时不做夹取
r = run('#t=99999', '', { duration: 0 });
check('duration=0 时不夹取，按原值跳', Math.abs(r.audio.currentTime - 99999) < 0.01);

// 11) 页面把 currentTime 拨回 0 → 守卫重设
r = run('#t=900');
check('先跳 900', Math.abs(r.audio.currentTime - 900) < 0.01);
r.audio.currentTime = 0;
r.audio.paused = true;
r.pump(1);
check('被拨回 0 后守卫重新定位', Math.abs(r.audio.currentTime - 900) < 0.01,
      '(' + r.audio.currentTime + ')');

// 12) 同标签页点第二处标黄（只改 hash）
r = run('#t=10');
check('先跳 10s', Math.abs(r.audio.currentTime - 10) < 0.01);
r.setHash('#t=500');
r.fire('hashchange');
check('hash 改成 500 后跟着跳', Math.abs(r.audio.currentTime - 500) < 0.01,
      '(' + r.audio.currentTime + ')');

// 13) 同一秒再点一次要能重新定位（仍然停在原位，不自动播）
r.setHash('#t=500');
r.audio.played = 0;
const pcBefore = r.audio.pausedCalls;
r.fire('hashchange');
check('同一秒重复点击会重新定位', Math.abs(r.audio.currentTime - 500) < 0.01,
      '(' + r.audio.currentTime + ')');
check('重复点击也不自动播', r.audio.played === 0 && r.audio.pausedCalls > pcBefore);

// 14) 页面上压根没有音频 → 轮询到底，不抛错
r = run('#t=30', '', { withId: false, withAny: false });
r.pump(600);
check('找不到音频元素也不崩', true);

// 15) 脚本元信息必须够门槛，否则 Tampermonkey 不启用（content script 版没有头，跳过）
if (IS_USERSCRIPT) {
  check('@match 覆盖子域', /@match\s+\*:\/\/\*\.iflyrec\.com\/\*/.test(SRC));
  check('@run-at document-start', /@run-at\s+document-start/.test(SRC));
  check('@grant none', /@grant\s+none/.test(SRC));
} else {
  console.log('  （content script 版，跳过 UserScript 头检查）');
}

// 16) 扩展形态：已有同录音的页面 → 不自己跳，把秒数交给后台（省掉整页重载）
//     只有扩展版有后台握手；Tampermonkey 版没有 background.js，跳过这两组
if (/seek-request/.test(SRC)) {
  const calls = [];
  const chromeStub = {
    runtime: {
      onMessage: { addListener(fn) { chromeStub._msg = fn; } },
      sendMessage(msg, cb) { calls.push(msg); cb({ handled: true, tabId: 7 }); }
    }
  };
  r = run('#t=277', '?audioId=SAT4d9a6e4d28b54d6a8deaa809eab63563', { chrome: chromeStub });
  check('接管时把 audioId 与秒数报给后台',
        calls.length === 1 &&
        calls[0].audioId === 'SAT4d9a6e4d28b54d6a8deaa809eab63563' &&
        calls[0].t === 277,
        JSON.stringify(calls[0] || null));
  check('接管后本页先不动音频', r.audio.currentTime === 0);

  r.audio.readyState = 4;
  chromeStub._msg({ type: 'do-seek', t: 541 });
  check('收到 do-seek 后就地跳 541', Math.abs(r.audio.currentTime - 541) < 0.01,
        '(' + r.audio.currentTime + ')');

  // 17) 扩展形态：没有可复用的页面 → 自己跳
  const chromeStub2 = {
    runtime: {
      onMessage: { addListener() {} },
      sendMessage(msg, cb) { cb({ handled: false }); }
    }
  };
  r = run('#t=44', '?audioId=SAT4d9a6e4d28b54d6a8deaa809eab63563', { chrome: chromeStub2 });
  check('后台说没人可复用就自己跳', Math.abs(r.audio.currentTime - 44) < 0.01,
        '(' + r.audio.currentTime + ')');
} else {
  console.log('  （Tampermonkey 版没有后台，跳过复用两项）');
}

console.log(fails ? '回听脚本：' + fails + ' / ' + total + ' 项失败'
                  : '回听脚本：' + total + ' 项全过');
process.exit(fails ? 1 : 0);

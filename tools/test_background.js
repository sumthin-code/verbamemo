/*
 * test_background.js —— 扩展后台（复用已开页面）逻辑回归
 *
 * 1.4.0 起后台不再靠 chrome.tabs.sendMessage 找旧页的 content script，
 * 改成 chrome.scripting.executeScript 直接注入，所以 stub 也换成 scripting。
 * 顺带把注入函数本身拉出来单跑：它必须「定位 + 暂停」，不许自动播。
 *
 * 跑法：node tools/test_background.js
 */
const fs = require('fs'), path = require('path'), vm = require('vm');

const SRC = fs.readFileSync(path.join(__dirname, 'edge扩展/background.js'), 'utf8');

let fails = 0, total = 0;
function check(name, cond, extra) {
  total++;
  console.log('  ' + (cond ? 'OK  ' : 'FAIL') + ' ' + name + (extra ? '  ' + extra : ''));
  if (!cond) fails++;
}

const AID = 'SAT4d9a6e4d28b54d6a8deaa809eab63563';
const SHARE = 'https://shareaudio.iflyrec.com/appShare/share.html?audioId=';
const DETAIL = 'https://www.iflyrec.com/html/audioDetail.html?audioId=';

function load(opts) {
  opts = opts || {};
  const env = {
    tabs: opts.tabs || [],
    executed: [], updated: [], removed: [], winUpdated: [], winGet: [], timers: []
  };
  let listener = null;

  const chrome = {
    runtime: {
      lastError: null,
      onMessage: { addListener(fn) { listener = fn; } }
    },
    tabs: {
      query(_q, cb) { cb(env.tabs); },
      // 真机上成功调用会把 lastError 清掉再进回调，这里照做，否则重试链里会读到上一步的旧错误
      update(id, props, cb) { env.updated.push([id, props]); chrome.runtime.lastError = null; if (cb) cb(); },
      remove(id, cb) { env.removed.push(id); chrome.runtime.lastError = null; if (cb) cb(); }
    },
    windows: {
      get(id, cb) { env.winGet.push(id); cb({ id: id, state: opts.winState || 'normal' }); },
      update(id, props, cb) { env.winUpdated.push([id, props]); if (cb) cb(); }
    },
    scripting: {
      executeScript(inj, cb) {
        env.executed.push(inj);
        chrome.runtime.lastError = opts.scriptError ? 'Cannot access contents of the page.' : null;
        const res = typeof opts.inject === 'function'
          ? opts.inject(env.executed.length, inj)
          : (opts.inject || [{ result: 'ok' }]);
        cb(res);
        chrome.runtime.lastError = null;
      }
    }
  };

  const ctx = {
    chrome, decodeURIComponent, String, parseFloat, isFinite, Number,
    // 重试任务排队，ask 之后统一 flush：避免同步递归把 lastError 的时序搅乱
    setTimeout(fn) { env.timers.push(fn); return env.timers.length; },
    clearInterval() {}, setInterval() { return 1; }
  };
  vm.createContext(ctx);
  vm.runInContext(SRC, ctx);

  const flush = () => {
    let guard = 0;
    while (env.timers.length && guard++ < 50) env.timers.shift()();
  };

  let reply = null;
  const ask = (msg, tab) => {
    reply = null;
    const self = tab || { id: 1, windowId: 1, url: SHARE + AID + '&t=60#t=60' };
    listener(msg || { type: 'seek-request', audioId: AID, t: 300 }, { tab: self }, (r) => { reply = r; });
    flush();
    return reply;
  };
  return { env, ask, ctx };
}

console.log('扩展后台：');

// 1) 还没有任何页面 → 不接管，交给当前页自己跳
{
  const { env, ask } = load({ tabs: [{ id: 1, windowId: 1, url: SHARE + AID + '&t=60' }] });
  const r = ask();
  check('只有自己时不接管', r && r.handled === false, JSON.stringify(r));
  check('不关标签', env.removed.length === 0);
  check('不激活任何页', env.updated.length === 0);
  check('不注入脚本', env.executed.length === 0);
}

// 2) 已有一条同录音的页面 → 注入定位、聚焦、关掉自己
{
  const { env, ask } = load({
    tabs: [
      { id: 1, windowId: 1, url: SHARE + AID + '&t=60' },      // 自己（新开的）
      { id: 7, windowId: 1, url: SHARE + AID }                  // 早就开着的那页
    ]
  });
  const r = ask();
  check('有旧页就接管', r && r.handled === true, JSON.stringify(r));
  check('目标是旧页', r && r.tabId === 7);
  check('注入到旧页且带秒数', env.executed.length === 1 &&
        env.executed[0].target.tabId === 7 &&
        env.executed[0].args[0] === 300, JSON.stringify(env.executed[0] && env.executed[0].args));
  check('用的是注入而不是 content script 消息', typeof env.executed[0].func === 'function');
  check('注入到主世界', env.executed[0].world === 'MAIN', '得到 ' + env.executed[0].world);
  check('走 seek 模式', r && r.mode === 'seek');
  check('激活旧页', env.updated.some(u => u[0] === 7 && u[1].active === true));
  check('窗口提到前台', env.winUpdated.some(u => u[0] === 1 && u[1].focused === true));
  check('关掉自己', env.removed.length === 1 && env.removed[0] === 1);
}

// 3) 不同录音不互相串
{
  const { env, ask } = load({
    tabs: [
      { id: 1, windowId: 1, url: SHARE + AID },
      { id: 9, windowId: 1, url: SHARE + 'SATotherrecord000000000000000000' }
    ]
  });
  const r = ask();
  check('audioId 不同不复用', r && r.handled === false);
  check('没动别的录音页面', env.updated.length === 0 && env.removed.length === 0);
}

// 4) 两个候选：同窗口优先
{
  const { env, ask } = load({
    tabs: [
      { id: 1, windowId: 1, url: SHARE + AID },
      { id: 3, windowId: 2, url: SHARE + AID, lastAccessed: 9999 },
      { id: 5, windowId: 1, url: SHARE + AID, lastAccessed: 1 }
    ]
  });
  ask();
  check('同窗口优先（选 5 不选 3）', env.executed.length === 1 && env.executed[0].target.tabId === 5,
        '选了 ' + (env.executed[0] && env.executed[0].target.tabId));
}

// 5) 同时开着详情页和分享页 → 并回分享页
{
  const { env, ask } = load({
    tabs: [
      { id: 1, windowId: 1, url: SHARE + AID },
      { id: 4, windowId: 1, url: DETAIL + AID, lastAccessed: 8888 },
      { id: 6, windowId: 1, url: SHARE + AID, lastAccessed: 1 }
    ]
  });
  ask();
  check('优先挑分享页（选 6 不选 4）', env.executed.length === 1 && env.executed[0].target.tabId === 6,
        '选了 ' + (env.executed[0] && env.executed[0].target.tabId));
}

// 6) 旧页确实没有播放器（还在加载）→ 等五轮仍不行，让旧页带 t= 重载
{
  const { env, ask } = load({
    tabs: [
      { id: 1, windowId: 1, url: SHARE + AID },
      { id: 7, windowId: 1, url: SHARE + AID }
    ],
    inject: () => [{ result: 'no-audio' }]
  });
  const r = ask({ type: 'seek-request', audioId: AID, t: 541, url: SHARE + AID + '&t=541#t=541' });
  const u = env.updated.find(x => x[0] === 7 && x[1].url);
  check('重试五轮才放弃', env.executed.length === 5, '注入了 ' + env.executed.length + ' 次');
  check('重载地址带正确秒数', !!u && /[?&]t=541(?:&|#|$)/.test(u[1].url) && /#t=541$/.test(u[1].url),
        u ? u[1].url : '无');
  check('重载时也激活', env.updated.some(x => x[0] === 7 && x[1].active === true));
  check('仍算接管并关掉自己', r && r.handled === true && r.mode === 'reload' && env.removed[0] === 1);
}

// 7) 旧页不是分享页（列表/详情）→ 不接管，别把用户的页面顶掉
{
  const { env, ask } = load({
    tabs: [
      { id: 1, windowId: 1, url: SHARE + AID },
      { id: 8, windowId: 1, url: DETAIL + AID }
    ],
    inject: () => [{ result: 'no-audio' }]
  });
  const r = ask();
  check('非分享页不接管', r && r.handled === false, JSON.stringify(r));
  check('不重载、不关自己', env.updated.length === 0 && env.removed.length === 0);
}

// 8) 注入失败（页面被限制）→ 也走重试与降级，不会静默吞掉
{
  const { env, ask } = load({
    tabs: [
      { id: 1, windowId: 1, url: SHARE + AID },
      { id: 7, windowId: 1, url: SHARE + AID }
    ],
    scriptError: true
  });
  const r = ask();
  const u = env.updated.find(x => x[0] === 7 && x[1].url);
  check('注入报错时降级为重载', !!u, u ? u[1].url : '无');
  check('降级后仍然只有旧页一个', r && r.handled === true && env.removed[0] === 1);
}

// 9) 缺 audioId 一律不接管（普通打开不算）
{
  const { env, ask } = load({ tabs: [{ id: 1, windowId: 1, url: SHARE + AID }] });
  const r = ask({ type: 'seek-request', t: 300 });
  check('没有 audioId 不接管', r && r.handled === false);
  check('什么都没做', env.executed.length === 0 && env.removed.length === 0);
}

// 10) 秒数不是数字 → 不接管
{
  const { env, ask } = load({ tabs: [{ id: 1, windowId: 1, url: SHARE + AID }] });
  const r = ask({ type: 'seek-request', audioId: AID, t: 'abc' });
  check('秒数非法不接管', r && r.handled === false);
  check('没注入', env.executed.length === 0);
}

// 11) 注入函数本体：必须定位 + 暂停，不许自动播
{
  // 一个能手动推进定时器的假页面。注入函数会往 globalThis.__iflyWatch 挂守卫，
  // 所以同一个 ctx 连续 seek 两次，就等价于「同一页被注入两次」，正好测单例。
  function fakePage(opts) {
    opts = opts || {};
    const timers = new Map();
    let seq = 1;
    const docL = {};
    const audio = {
      src: 'https://x/audioShares/abc.mp3',
      currentSrc: 'https://x/audioShares/abc.mp3',
      duration: opts.duration === undefined ? 3600 : opts.duration,
      readyState: opts.readyState === undefined ? 4 : opts.readyState,
      getAttribute(k) { return k === 'src' ? (opts.attrSrc === undefined ? 'https://x/audioShares/abc.mp3' : opts.attrSrc) : null; },
      paused: false,
      _t: opts.start === undefined ? 0 : opts.start,
      playCalls: 0, pauseCalls: 0, events: [],
      play() { this.playCalls++; this.paused = false; return Promise.resolve(); },
      pause() { this.pauseCalls++; this.paused = true; },
      addEventListener() {},
      dispatchEvent(e) { this.events.push(e && e.type); return true; }
    };
    Object.defineProperty(audio, 'currentTime', {
      get() { return this._t; },
      set(v) { this._t = v; }
    });
    const doc = {
      getElementById() { return opts.noAudio ? null : audio; },
      querySelectorAll() { return opts.store ? [{ __vue__: { $store: opts.store } }] : []; },
      addEventListener(k, fn) { (docL[k] = docL[k] || []).push(fn); },
      removeEventListener(k, fn) { docL[k] = (docL[k] || []).filter(f => f !== fn); }
    };
    const ctx = {
      document: doc, parseFloat, isFinite, Number,
      // 这个块只测注入函数本身，后台监听器注册一下就行，不需要真跑
      chrome: { runtime: { onMessage: { addListener() {} } } },
      setInterval(fn) { const id = seq++; timers.set(id, fn); return id; },
      clearInterval(id) { timers.delete(id); },
      Event: function (t) { this.type = t; }
    };
    vm.createContext(ctx);
    vm.runInContext(SRC, ctx);
    return {
      audio, docL, timers,
      seek(sec) { return ctx.seekAndPause(sec); },
      tick(n) { for (let i = 0; i < (n || 1); i++) [...timers.values()].forEach(f => f()); },
      user(k) { (docL[k] || []).forEach(f => f({ type: k })); }
    };
  }

  const p1 = fakePage();
  const r1 = p1.seek(617);
  check('注入后 currentTime 到位', Math.abs(p1.audio._t - 617) < 0.01, '得到 ' + p1.audio._t);
  check('注入后处于暂停', p1.audio.paused === true && p1.audio.pauseCalls >= 1);
  check('注入不调用 play', p1.audio.playCalls === 0);
  check('返回 ok', r1 === 'ok', String(r1));
  check('派发 timeupdate 让逐字稿跟上', p1.audio.events.indexOf('timeupdate') >= 0,
        JSON.stringify(p1.audio.events));

  // 连点两处：第二次注入必须把第一次的守卫停掉，否则两个守卫各拉各的目标，
  // 表现就是「点了后面的，再点前面的回不去」。
  const p2 = fakePage();
  p2.seek(900);
  p2.tick(2);
  p2.seek(50);
  check('新一次注入只留一个守卫', p2.timers.size === 1, '当前 ' + p2.timers.size + ' 个');
  p2.audio._t = 50;
  p2.tick(6);
  check('连点后不会被旧目标拉回去', Math.abs(p2.audio._t - 50) < 1, '得到 ' + p2.audio._t);

  // 用户自己按播放：守卫必须立刻退场，不能点一下被压一下
  const p3 = fakePage();
  p3.seek(300);
  p3.audio.paused = false;          // 用户按下播放
  p3.user('pointerdown');
  p3.tick(5);
  check('用户按播放后不再被暂停', p3.audio.paused === false);
  check('用户交互后守卫退出', p3.timers.size === 0, '还剩 ' + p3.timers.size + ' 个');
  check('守卫退出时把交互监听也摘了',
        (p3.docL.pointerdown || []).length === 0 && (p3.docL.keydown || []).length === 0);

  // 秒数超出时长要夹到末尾前，不能写一个越界值
  const p4 = fakePage({ duration: 100 });
  p4.seek(500);
  check('超出时长时夹取', p4.audio._t > 90 && p4.audio._t <= 100, '得到 ' + p4.audio._t);

  // 页面里没有播放器
  const p5 = fakePage({ noAudio: true });
  check('无播放器返回 no-audio', p5.seek(10) === 'no-audio');

  // 定位完必须把页面的进度状态一起对齐：进度条、逐字稿、按下播放后从哪继续，
  // 读的都是 store 里的 share.currentTime，不是 <audio>
  const calls = [];
  const store = {
    state: { share: { currentTime: 0 } },
    _actions: { 'share/updateCurrentTime': 1 },
    dispatch(name, payload) { calls.push([name, payload]); },
    commit(name, payload) { calls.push([name, payload]); }
  };
  const p6 = fakePage({ store: store });
  const r6 = p6.seek(1234);
  check('定位后同步页面进度', r6 === 'ok' && calls.length >= 1 &&
        calls[0][0] === 'share/updateCurrentTime' && calls[0][1].t === 1234000,
        JSON.stringify(calls[0]));
  // 只靠 dispatch 不够：页面把 action 吞掉时（暂停态常见）界面不动，
  // 所以定位那一下还要直写两个 mutation
  check('硬同步直写 currentTime 与 progressTime',
        calls.some(c => c[0] === 'share/setCurrentTime' && c[1] === 1234000) &&
        calls.some(c => c[0] === 'share/setProgressTime' && c[1] === 1234000),
        JSON.stringify(calls.map(c => c[0])));
  check('没有 store 也不崩', fakePage().seek(10) === 'ok');

  // 元数据没到就写位置，随后的音源加载会把它冲掉——必须返回 retry 让调用方再等
  const p7 = fakePage({ readyState: 0 });
  check('元数据没到不写位置', p7.seek(100) === 'retry' && p7.audio._t === 0, 't=' + p7.audio._t);

  // 播放器还没挂 src 时 a.src 会等于页面地址，不能当成「有音源」
  const p8 = fakePage({ attrSrc: '', readyState: 0 });
  p8.audio.currentSrc = '';
  check('没挂音源返回 no-src', p8.seek(100) === 'no-src');
}

// 12) raise：Word 拉起的页面不拿前台，落地就请后台聚焦窗口
{
  const { env, ask } = load({ tabs: [] });
  const r = ask({ type: 'raise' }, { id: 1, windowId: 3, url: SHARE + AID });
  check('raise 聚焦发起窗口', env.winUpdated.some(u => u[0] === 3 && u[1].focused === true),
        JSON.stringify(env.winUpdated));
  check('raise 不关标签、不注入', env.removed.length === 0 && env.executed.length === 0);
}

// 13) 窗口最小化时才带 state=normal（否则会把最大化的窗口缩回去）
{
  const { env, ask } = load({ tabs: [], winState: 'minimized' });
  ask({ type: 'raise' }, { id: 1, windowId: 5, url: SHARE + AID });
  check('最小化时带 state=normal', env.winUpdated.some(u => u[0] === 5 && u[1].state === 'normal'),
        JSON.stringify(env.winUpdated));
}
{
  const { env, ask } = load({ tabs: [], winState: 'maximized' });
  ask({ type: 'raise' }, { id: 1, windowId: 5, url: SHARE + AID });
  check('最大化时不动 state', env.winUpdated.every(u => u[1].state === undefined),
        JSON.stringify(env.winUpdated));
}

// 14) no-pool 时也要把窗口抬起来，否则用户看不到结果
{
  const { env, ask } = load({ tabs: [{ id: 1, windowId: 2, url: SHARE + AID }] });
  const r = ask(null, { id: 1, windowId: 2, url: SHARE + AID });
  check('没人可复用时也聚焦窗口', env.winUpdated.some(u => u[0] === 2 && u[1].focused === true),
        JSON.stringify(env.winUpdated));
  check('仍然不接管', r && r.handled === false);
}

console.log(fails ? '扩展后台：' + fails + ' / ' + total + ' 项失败'
                  : '扩展后台：' + total + ' 项全过');
process.exit(fails ? 1 : 0);

const fs = require('fs'), vm = require('vm');
const HTML = process.argv[2];
if (!HTML) { console.log('用法: node test_audio_replay.js <html> [hash] [query]'); process.exit(1); }
const HASH = process.argv[3] || '';
const QUERY = process.argv[4] || '';

const src = fs.readFileSync(HTML, 'utf8');

// 1) 抽出内嵌数据，校验 JSON
const k = src.indexOf('const D = ');
let j = src.slice(k + 10, src.indexOf('\nconst au', k)).trim();
if (j.endsWith(';')) j = j.slice(0, -1);
let D;
try { D = JSON.parse(j); console.log('数据 JSON：OK，章 ' + D.chapters.length + ' / 块 ' + D.chapters.reduce((a,c)=>a+c.blocks.length,0) + ' / 句 ' + D.sentences.length + ' / 时长 ' + D.duration + 's'); }
catch (e) { console.log('数据 JSON：FAIL -> ' + e.message); process.exit(1); }

// 2) 抽出脚本，语法 + 运行时
const m = src.match(/<script>([\s\S]*?)<\/script>/g);
const code = m[m.length - 1].replace(/^<script>/, '').replace(/<\/script>$/, '');

function mkEl(id){
  return {
    id, tagName:'DIV', style:{}, dataset:{}, textContent:'', innerHTML:'',
    checked:true, value:'', paused:true, currentTime:0, duration:0, playbackRate:1,
    readyState: 4,   // 让「从文档跳进来」的定位分支立即执行，不必等 loadedmetadata
    classList:{add(){},remove(){},toggle(){},contains(){return false}},
    addEventListener(){}, setAttribute(){}, appendChild(){}, insertBefore(){},
    removeChild(){}, remove(){}, scrollIntoView(){}, setPointerCapture(){},
    releasePointerCapture(){}, click(){ if (this.onclick) this.onclick(); },
    querySelector(){return null}, querySelectorAll(){return []},
    getBoundingClientRect(){return {top:0,left:0,width:1000,height:10}},
    play(){this.paused=false; return Promise.resolve()}, pause(){this.paused=true}
  };
}
const cache = {};
const bodyEl = mkEl('body');
global.document = {
  body: bodyEl,
  getElementById(id){ return cache[id] || (cache[id] = mkEl(id)); },
  querySelectorAll(){ return []; }, querySelector(){ return null; },
  createTreeWalker(){ return {nextNode(){return false}}; },
  createElement(){ return mkEl('x'); }, addEventListener(){}
};
global.window = { scrollTo(){}, addEventListener(){} };
global.NodeFilter = { SHOW_TEXT: 4 };
global.setInterval = () => 0;
global.location = { search: QUERY, hash: HASH, href: 'file:///x.html' + QUERY + HASH };
global.confirm = () => true;               // 清理键的二次确认
let gotBlob = null;
global.Blob = class { constructor(parts, opt){ this.parts = parts; this.type = opt && opt.type; } };
global.URL = {
  createObjectURL(b){ gotBlob = b; return 'blob:test'; },
  revokeObjectURL(){}
};

let ok = true;
try {
  vm.runInThisContext(code + '\n;globalThis.__x = {lastIdx, tick, paint, S, BLK, D, fmt, ' +
                      'seekTo, au, T0, targetFromUrl};',
                      {filename:'page.js'});
  console.log('脚本初始化：通过');
} catch(e){ console.log('脚本初始化：抛错 -> ' + e.message); ok = false; }
if (!ok) process.exit(1);

const x = globalThis.__x;
console.log('运行数据：章 ' + x.D.chapters.length + ' / 块 ' + x.BLK.length + ' / 句 ' + x.S.length);

// 从 Word 点进来：网址里的 t / ts 必须落到 currentTime
if (HASH || QUERY) {
  const want = x.targetFromUrl();
  const got = x.au.currentTime;
  const exp = Math.max(0, Math.min(want, x.D.duration - 0.2));
  const okJump = want !== null && Math.abs(got - exp) < 0.5;
  console.log('文档跳转：' + (HASH || QUERY) + ' -> 解析 ' + want + 's，落到 ' +
              got.toFixed(2) + 's ' + (okJump ? 'OK' : 'FAIL（期望 ' + exp.toFixed(2) + '）'));
  if (!okJump) process.exit(1);
}

let bad = 0;
x.BLK.forEach(b => { const r = x.lastIdx(x.BLK, b.start, 'start');
  if (!(x.BLK[r].start <= b.start + 0.001 && b.start < x.BLK[r].end + 0.001)) bad++; });
console.log('块时间覆盖：失败 ' + bad + ' / ' + x.BLK.length);

let self = 0;
x.BLK.forEach((b,i) => { if (x.lastIdx(x.BLK, b.start, 'start') === i) self++; });
console.log('点时间戳命中自己：' + self + ' / ' + x.BLK.length);

let bad2 = 0;
x.S.forEach((s,i) => { const r = x.lastIdx(x.S, s.t, 't');
  if (r !== i && Math.abs(x.S[r].t - s.t) > 0.001) bad2++; });
console.log('句定位：不符 ' + bad2 + ' / ' + x.S.length);

let mono = true;
for (let i = 1; i < x.S.length; i++) if (x.S[i].t < x.S[i-1].t) mono = false;
for (let i = 1; i < x.BLK.length; i++) if (x.BLK[i].start < x.BLK[i-1].start) mono = false;
console.log('时间轴单调：' + (mono ? '是' : '否'));

try {
  const probes = [0, 14.6, 60.9, 300, 900, 1760, x.D.duration - 1];
  probes.forEach(t => { x.au.currentTime = t; x.paint(true); });
  x.tick();
  console.log('paint / tick：' + probes.length + ' 个时间点全通过');
  x.seekTo(61.2);
  console.log('seekTo(61.2)：currentTime=' + x.au.currentTime + ' paused=' + x.au.paused);
} catch(e){ console.log('播放路径抛错 -> ' + e.message); process.exit(1); }

console.log('时间格式：' + x.fmt(0) + ' / ' + x.fmt(65.4) + ' / ' + x.fmt(x.D.duration));
console.log('标黄 <mark>：' + (src.match(/<mark>/g) || []).length + ' 处');

/* ---------- 8) 清理键：点一下就要能真删掉中间产物、且不动 docx ---------- */
{
  if (!/id="btnClean"/.test(src)) {
    console.log('清理键：FAIL 页面上没有按钮'); process.exit(1);
  }
  const btn = document.getElementById('btnClean');
  if (typeof btn.onclick !== 'function') {
    console.log('清理键：FAIL 按钮没挂事件'); process.exit(1);
  }
  btn.onclick();
  if (!gotBlob) { console.log('清理键：FAIL 点击后没生成 Blob'); process.exit(1); }

  const bytes = gotBlob.parts[0];
  let batText;
  try { batText = new TextDecoder('gbk').decode(bytes); }
  catch (e) { batText = Buffer.from(bytes).toString('utf8'); }

  const md = /set "D=(.+?)"/.exec(batText);
  if (!md) { console.log('清理键：FAIL 脚本里没有目录变量'); process.exit(1); }
  const realDir = md[1];
  const dels = [...batText.matchAll(/^[ \t]*del \/f \/q "%D%\\(.+?)"/gm)].map(a => a[1]);
  if (dels.length !== 3) {
    console.log('清理键：FAIL 应删 3 个文件，实际 ' + dels.length + '：' + dels.join(' / '));
    process.exit(1);
  }
  if (/%D%\\.*\*|del .*\\\*\./.test(batText)) {
    console.log('清理键：FAIL 出现通配删除，会误伤 docx'); process.exit(1);
  }
  if (/\.docx/.test(dels.join(' '))) {
    console.log('清理键：FAIL 删除清单里出现 docx：' + dels.join(' / ')); process.exit(1);
  }
  console.log('清理键：目录 ' + realDir);
  console.log('清理键：删 ' + dels.join(' ＋ ') + '（无通配、不含 docx）');
  // 真实删除另见 test_clean_bat.py（Node 侧只验生成物，不真跑，免得误删交付目录）
}

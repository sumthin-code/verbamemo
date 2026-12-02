/*
 * test_ext_shape.js —— 扩展三个文件的职责边界（静态检查）
 *
 * 为什么单列：1.7.0 把「定位 + 同步 store」挪到主世界，隔离世界只留 chrome 通信。
 * 边界一旦破，症状是「播放时能跳、暂停跳不动」——很难从表现上看出来。
 *
 * 跑法：node tools/test_ext_shape.js
 */
const fs = require('fs'), path = require('path');
const D = path.join(__dirname, 'edge扩展');
const read = f => fs.readFileSync(path.join(D, f), 'utf8');

let fails = 0, total = 0;
function check(name, cond, extra) {
  total++;
  console.log('  ' + (cond ? 'OK  ' : 'FAIL') + ' ' + name + (extra ? '  ' + extra : ''));
  if (!cond) fails++;
}

const mf = JSON.parse(read('manifest.json'));
const main = read('main.js');
const inject = read('inject.js');
const bg = read('background.js');

// 1) manifest：两个世界各注入一份
const cs = mf.content_scripts || [];
const iso = cs.find(c => (c.js || []).indexOf('main.js') >= 0);
const mn = cs.find(c => (c.js || []).indexOf('inject.js') >= 0);
check('main.js 注入隔离世界', iso && iso.world === 'ISOLATED', iso && String(iso.world));
check('inject.js 注入主世界', mn && mn.world === 'MAIN', mn && String(mn.world));
check('两份都在 document-start', iso && mn && iso.run_at === 'document_start' && mn.run_at === 'document_start');
check('manifest 版本 1.7.0', /^1\.7\./.test(mf.version), mf.version);

// 2) 主世界那份不许碰 chrome.*（MAIN world 没有扩展 API）
check('inject.js 不调用 chrome.*', !/chrome\.(runtime|tabs|scripting)/.test(inject));
check('inject.js 读 __vue__ 找 store', /__vue__/.test(inject) && /findStore/.test(inject));

// 3) 隔离世界那份不许自己改音频（改不到 store，跳了也白跳）
check('main.js 不再直接改 currentTime', !/currentTime\s*=/.test(main));
check('main.js 不再自己找播放器', !/findAudio/.test(main));
check('main.js 用 postMessage 交给主世界', /postMessage\(\s*\{\s*__iflyrec/.test(main));

// 4) 后台注入必须进主世界
check('executeScript 指定 world MAIN', /executeScript\(\{[\s\S]{0,220}?world:\s*'MAIN'/.test(bg));
check('写 store 后回读并直写 mutation兜底',
  /forceCommit/.test(bg) && /setProgressTime/.test(bg) && /storeMs/.test(bg));

// 5) 油猴那份与 inject.js 同源（关键函数都在）
const tm = fs.readFileSync(path.join(__dirname, 'tampermonkey_讯飞听见按秒回听.user.js'), 'utf8');
['findStore', 'syncStore', 'forceCommit', 'storeMs', 'seekOnce', 'guard'].forEach(fn => {
  check('油猴版也有 ' + fn, new RegExp('function ' + fn + '\\s*\\(').test(tm));
});

console.log(fails ? '扩展形态：' + fails + ' / ' + total + ' 项失败' : '扩展形态：' + total + ' 项全过');
process.exit(fails ? 1 : 0);

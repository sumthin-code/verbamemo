# -*- coding: utf-8 -*-
"""
audio_replay.py —— 生成「点击即回听」的本地网页（S11 交付附件）

做什么
    1. 用讯飞听见分享 audioId 取到音频直链，下载 mp3 到本地；
    2. 读台账 `_整理稿.tsv`（句号/时间/角色/文本）与 `_map.json`（章-段-句号）；
    3. 读定稿 Notes docx（按 numPr 的 ilvl：0=章、1=a)、2=i)），与 _map.json 一一对齐；
    4. 产出一个单文件 HTML：Notes 视图 + 逐字稿视图，每条带时间戳，点击跳到对应秒数播放。

用法
    python audio_replay.py --share <分享链接或 audioId> \
        --ledger <台账目录> --notes <定稿.docx> \
        [--out <输出目录>] [--name <文件名前缀>] [--no-download]

输出
    <out>/<name>_回听页.html
    <out>/<name>_录音.mp3        （--no-download 时不产，HTML 改走在线直链）

清理
    HTML 顶部「清理中间产物」键：浏览器不许网页删本地文件（file:// 下连
    File System Access API 都不可用），所以按钮只下载一个路径写死的
    `清理中间产物.bat`，双击即删录音 mp3、本页 html、生成净版的 bat，
    只留笔记与核对表，以及手改后生成的 _净版.docx。脚本只删这三个
    明确文件名，不做通配删除。

约定
    · 时间戳取 `_整理稿.tsv` 的秒级 MM:SS，但若 raw.json 可用则改用毫秒；
    · 块（a)/i)）的起点 = 该块第一个句号的时间；
    · docx 编号段落数必须等于 `_map.json` 项数，不等就报错，不做猜测性对齐；
    · 标黄 run 渲染成 <mark>，回听时能一眼看到待核处。
"""
import argparse
import base64
import io
import json
import os
import re
import ssl
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

API = 'https://shareaudio.iflyrec.com/ShareAudioService/v1/audioShares/%s'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')

# ---------------------------------------------------------------- 网络


def _get(url, timeout=60, want_bytes=False):
    req = urllib.request.Request(url, headers={
        'User-Agent': UA,
        'Referer': 'https://shareaudio.iflyrec.com/appshare/share.html',
        'Accept': '*/*',
    })
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        return r.read() if want_bytes else r.read().decode('utf-8', 'replace')


def resolve_audio_id(s):
    s = s.strip()
    if re.fullmatch(r'SAT[0-9a-fA-F]{20,}', s):
        return s
    m = re.search(r'[?&]audioId=([^&#]+)', s)
    if m:
        return urllib.parse.unquote(m.group(1))
    m = re.search(r'(SAT[0-9a-fA-F]{20,})', s)
    if m:
        return m.group(1)
    raise SystemExit('认不出 audioId：%s' % s)


def fetch_share(audio_id):
    raw = _get(API % audio_id)
    js = json.loads(raw)
    if js.get('code') != '000000':
        raise SystemExit('接口返回异常：%s' % raw[:200])
    b = js['biz']
    return {
        'audio_id': audio_id,
        'name': b.get('orderName') or b.get('audioName') or audio_id,
        'url': b.get('audioPlayUrl'),
        'duration_ms': b.get('audioDuration') or 0,
    }


def download(url, path):
    """优先 curl（走系统代理），失败回退 urllib。"""
    proxy = os.environ.get('http_proxy') or os.environ.get('HTTP_PROXY')
    tmp = path + '.part'
    cmd = ['curl', '-sSL', '--max-time', '600', '-o', tmp, url]
    if proxy:
        cmd[1:1] = ['-x', proxy]
    try:
        subprocess.run(cmd, check=True)
        if os.path.getsize(tmp) > 100000:
            os.replace(tmp, path)
            return os.path.getsize(path)
    except Exception:
        pass
    data = _get(url, timeout=600, want_bytes=True)
    with open(tmp, 'wb') as f:
        f.write(data)
    os.replace(tmp, path)
    return os.path.getsize(path)


# ---------------------------------------------------------------- 台账

def parse_ts(s):
    s = s.strip()
    if not s:
        return 0.0
    parts = [p for p in re.split(r'[:：]', s) if p.strip() != '']
    try:
        nums = [int(p) for p in parts]
    except ValueError:
        return 0.0
    if len(nums) >= 3:
        return nums[-3] * 3600 + nums[-2] * 60 + nums[-1]
    if len(nums) == 2:
        return nums[0] * 60 + nums[1]
    return nums[0] if nums else 0.0


def load_ms_times(ledger_dir):
    """从 raw.json 还原每句的毫秒起点。

    `_整理稿.tsv` 只有 MM:SS，同一秒常挤着两三条，点 00:44 会高亮到同秒的
    另一条。raw.json 的 words[].time 是毫秒级，`_整理稿_原始切句.tsv` 与它
    逐字相等（已验证 8569 字全等），所以按字符数顺序切分即可取到首字毫秒。
    两者一旦不相等就整体回退秒级，不做局部猜测。
    """
    rj = os.path.join(ledger_dir, 'raw.json')
    orig = os.path.join(ledger_dir, '_整理稿_原始切句.tsv')
    if not (os.path.exists(rj) and os.path.exists(orig)):
        return {}
    try:
        biz = json.load(io.open(rj, encoding='utf-8'))['biz']
        ps = json.loads(biz['transcriptResult']['content'])['ps']
        chars = [(c, w['time'][0]) for p in ps for w in p.get('words', [])
                 for c in w.get('text', '') if not c.isspace()]
        rows = [l.split('\t') for l in
                io.open(orig, encoding='utf-8').read().splitlines()[1:] if l.strip()]
        cs = ''.join(c for c, _ in chars)
        ts = ''.join(c for r in rows for c in r[3] if not c.isspace())
        if cs != ts:
            print('  ! 原始切句与 raw.json 不逐字相等（%d vs %d），回退秒级时间'
                  % (len(ts), len(cs)))
            return {}
        out, pos = {}, 0
        for r in rows:
            n = sum(1 for c in r[3] if not c.isspace())
            if pos >= len(chars):
                return {}
            out[int(r[0])] = chars[pos][1] / 1000.0
            pos += n
        return out
    except Exception as e:
        print('  ! 毫秒时间不可用（%s），回退秒级' % e)
        return {}


def load_ledger(ledger_dir):
    tsv = os.path.join(ledger_dir, '_整理稿.tsv')
    mp = os.path.join(ledger_dir, '_map.json')
    if not os.path.exists(tsv):
        raise SystemExit('缺台账：%s' % tsv)
    if not os.path.exists(mp):
        raise SystemExit('缺 _map.json：%s' % mp)

    rows = [l.split('\t') for l in
            io.open(tsv, encoding='utf-8').read().splitlines()[1:] if l.strip()]
    sent = {}
    order = []
    for c in rows:
        if len(c) < 4:
            continue
        no = int(c[0])
        sent[no] = {'n': no, 't': parse_ts(c[1]), 'ts': c[1].strip(),
                    'r': c[2].strip(), 's': c[3].strip()}
        order.append(no)
    order.sort(key=lambda n: sent[n]['t'])
    mapping = json.load(io.open(mp, encoding='utf-8'))
    return sent, [sent[n] for n in order if n in sent], mapping


# ---------------------------------------------------------------- docx

def esc(s):
    return (s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;'))


W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


def para_html(p):
    """按文档顺序拼段落里的所有 w:r —— 包括包在 w:hyperlink 里的。

    python-docx 的 p.runs 只给直接子 run。标黄文字一旦挂了超链接
    （w:hyperlink > w:r），p.runs 与 p.text 都会把它整段漏掉，
    回听页上就凭空少字。所以这里直接遍历 XML。
    """
    out = []
    for r in p._p.iter(W + 'r'):
        dead, anc = False, r.getparent()
        while anc is not None and anc.tag not in (W + 'body',):
            if anc.tag == W + 'del':
                dead = True
                break
            anc = anc.getparent()
        if dead:
            continue
        t = ''.join(x.text or '' for x in r.iter(W + 't'))
        if not t:
            continue
        t = esc(t)
        rPr = r.find(W + 'rPr')
        hl = rPr.find(W + 'highlight') if rPr is not None else None
        if hl is not None and hl.get(W + 'val') not in (None, 'none'):
            t = '<mark>' + t + '</mark>'
        out.append(t)
    return ''.join(out)


def para_plain(p):
    """整段纯文本，含 hyperlink 里的字（p.text 不含）。"""
    return ''.join(x.text or '' for x in p._p.iter(W + 't'))


def load_notes(docx_path):
    import docx
    d = docx.Document(docx_path)
    title, link, chapters = '', '', []
    cur = None
    meta = []
    if d.tables:
        for row in d.tables[0].rows:
            cells = [c.text.strip() for c in row.cells]
            meta.append(cells)
    for p in d.paragraphs:
        t = para_plain(p).strip()
        if not t:
            continue
        pr = p._p.pPr
        ilvl = None
        if pr is not None and pr.numPr is not None and pr.numPr.ilvl is not None:
            ilvl = int(pr.numPr.ilvl.val)
        if ilvl is None:
            if not title:
                title = t
            elif t.startswith('http'):
                link = t
            continue
        if ilvl == 0:
            cur = {'t': t, 'blocks': []}
            chapters.append(cur)
        else:
            if cur is None:
                raise SystemExit('docx 第一个编号段落不是章标题，结构异常')
            cur['blocks'].append({'lv': ilvl, 'html': para_html(p),
                                  'plain': t})
    return title, link, chapters, meta


# ---------------------------------------------------------------- 组装

def build(docx_path, ledger_dir, dur_ms):
    sent, seq, mapping = load_ledger(ledger_dir)
    mst = load_ms_times(ledger_dir)
    if mst:
        for s in seq:
            if s['n'] in mst:
                # 台账的 MM:SS 是「整段 ASR 块」的起点，块内每一句都挂着同一个时间，
                # 拿它跳会偏十几秒。毫秒是该句首字的真实位置，显示与跳转都用它，
                # 原串留在 tsv_ts 里备查（docx 括注上的时间就是它）。
                s['tsv_ts'] = s['ts']
                s['t'] = mst[s['n']]
                s['ts'] = fmt_sec(s['t'])
    title, link, chapters, meta = load_notes(docx_path)

    flat = [b for ch in chapters for b in ch['blocks']]
    if len(flat) != len(mapping):
        raise SystemExit(
            '对齐失败：docx 编号段落 %d 个，_map.json %d 项。\n'
            '请先确认 docx 是这一单的定稿、且 a)/i) 层级没被手改。'
            % (len(flat), len(mapping)))

    for blk, item in zip(flat, mapping):
        # 渲染必须一字不差：p.runs 曾把 w:hyperlink 里的标黄 run 整段漏掉
        flat_txt = (blk['html'].replace('</mark>', '').replace('<mark>', '')
                    .replace('&lt;', '<').replace('&gt;', '>').replace('&amp;', '&'))
        if flat_txt != blk['plain']:
            raise SystemExit(
                '第 %d 章第 %d 块渲染丢字（docx %d 字 / 页面 %d 字）：\n  docx: %s\n  页面: %s'
                % (int(item[0]), int(item[1]), len(blk['plain']), len(flat_txt),
                   blk['plain'][:80], flat_txt[:80]))
        nos = [int(x) for x in item[2]]
        blk['nos'] = nos
        hit = [sent[n] for n in nos if n in sent]
        if hit:
            first = min(hit, key=lambda h: h['t'])
            blk['start'], blk['ts'] = first['t'], first['ts']
            blk['tsv_ts'] = first.get('tsv_ts', first['ts'])
        else:
            blk['start'], blk['ts'], blk['tsv_ts'] = 0.0, '00:00', '00:00'
        blk['ch'] = int(item[0])
        blk['pos'] = int(item[1])

    # 每块的结束时间 = 下一块起点（最后一章最后一块用总时长）
    for i, blk in enumerate(flat):
        blk['end'] = flat[i + 1]['start'] if i + 1 < len(flat) else dur_ms / 1000.0

    # 前端用「最后一个起点 <= 当前时间」定位，时间必须单调，
    # 否则高亮会跳到别的块上。不单调就直接拦下，不做兜底猜测。
    prev = -1.0
    for s in seq:
        if s['t'] < prev - 0.001:
            raise SystemExit('第 %d 句时间（%s）比上一句还早，时间轴不单调' % (s['n'], s['ts']))
        prev = s['t']
    prev = -1.0
    for b in flat:
        if b['start'] < prev - 0.001:
            raise SystemExit('第 %d 章第 %d 块的起点（%s）比上一块还早' % (b['ch'], b['pos'], b['ts']))
        prev = b['start']

    data = {
        'title': title or os.path.splitext(os.path.basename(docx_path))[0],
        'link': link,
        'duration': round(dur_ms / 1000.0, 1),
        'meta': meta,
        'chapters': [{'t': ch['t'], 'blocks': [
            {'lv': b['lv'], 'html': b['html'], 'start': b['start'],
             'end': b['end'], 'ts': b['ts'], 'tsv_ts': b['tsv_ts'],
             'ch': b['ch'], 'pos': b['pos'], 'nos': b['nos']}
            for b in ch['blocks']]} for ch in chapters],
        'sentences': [{'n': s['n'], 't': s['t'], 'ts': s['ts'],
                       'tsv_ts': s.get('tsv_ts', s['ts']),
                       'r': s['r'], 's': s['s']} for s in seq],
    }
    return data


HTML = r'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__ · 回听</title>
<style>
:root{
  --bg:#fbfbfc; --panel:#fff; --tx:#1c1d21; --tx2:#656a76; --tx3:#9aa0ab;
  --line:#e6e8ee; --line2:#f0f1f5; --acc:#2f6fed; --accbg:#eaf1ff;
  --hl:#fff2a8; --hl2:#ffe066; --exp:#1c1d21; --int:#7a8290;
}
@media (prefers-color-scheme:dark){
  :root{ --bg:#131519; --panel:#1a1d23; --tx:#e7e8ec; --tx2:#9ba1ad; --tx3:#6b7280;
    --line:#2a2e37; --line2:#22262e; --acc:#6da2ff; --accbg:#1e2b44;
    --hl:#6d5c14; --hl2:#8a7419; --exp:#e7e8ec; --int:#8b93a1; }
}
*{box-sizing:border-box}
html,body{margin:0;padding:0}
body{
  background:var(--bg); color:var(--tx);
  font:16px/1.85 -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif;
  -webkit-font-smoothing:antialiased;
}
mark{background:var(--hl);color:inherit;padding:0 .1em;border-radius:2px}
mark.hit{background:var(--hl2);outline:1px solid var(--acc)}

/* ---------- 顶栏 ---------- */
header{
  position:sticky;top:0;z-index:50;background:var(--panel);
  border-bottom:1px solid var(--line);
  padding:10px 18px 8px;
}
.row1{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
.play{
  width:38px;height:38px;flex:0 0 auto;border-radius:50%;border:none;cursor:pointer;
  background:var(--acc);color:#fff;font-size:15px;line-height:1;
  display:flex;align-items:center;justify-content:center;
}
.play:active{transform:scale(.94)}
.time{font-variant-numeric:tabular-nums;font-family:ui-monospace,Consolas,monospace;
  font-size:13px;color:var(--tx2);flex:0 0 auto;letter-spacing:.2px}
.time b{color:var(--tx);font-weight:600}
.bar{flex:1 1 220px;min-width:140px;height:22px;display:flex;align-items:center;cursor:pointer}
.bar i{display:block;width:100%;height:5px;border-radius:3px;background:var(--line);
  position:relative;overflow:visible}
.bar i u{display:block;height:100%;width:0;border-radius:3px;background:var(--acc);
  text-decoration:none}
.bar:hover i{height:7px}
.seg{display:flex;gap:6px;flex:0 0 auto}
.seg button{
  border:1px solid var(--line);background:transparent;color:var(--tx2);
  border-radius:7px;padding:4px 9px;font-size:12px;cursor:pointer;line-height:1.4;
}
.seg button.on{background:var(--acc);border-color:var(--acc);color:#fff}
.row2{display:flex;align-items:center;gap:12px;margin-top:8px;flex-wrap:wrap}
input[type=search]{
  flex:1 1 200px;min-width:120px;height:32px;padding:0 11px;font-size:14px;
  border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--tx);
  outline:none;
}
input[type=search]:focus{border-color:var(--acc)}
.hint{font-size:12px;color:var(--tx3);flex:0 0 auto}
.tog{display:flex;align-items:center;gap:5px;font-size:12px;color:var(--tx2);cursor:pointer;
  user-select:none;flex:0 0 auto}
.tog input{accent-color:var(--acc);margin:0}

/* ---------- 布局 ---------- */
main{display:flex;align-items:flex-start;max-width:1180px;margin:0 auto}
nav{
  position:sticky;top:104px;width:212px;flex:0 0 212px;padding:6px 10px 40px 18px;
  max-height:calc(100vh - 120px);overflow:auto;
}
nav a{
  display:block;padding:5px 9px;border-radius:7px;font-size:13.5px;color:var(--tx2);
  text-decoration:none;line-height:1.5;
}
nav a:hover{background:var(--line2);color:var(--tx)}
nav a.on{background:var(--accbg);color:var(--acc);font-weight:600}
nav a.cur::before{content:"▶";font-size:8px;margin-right:5px;color:var(--acc);vertical-align:2px}
article{flex:1 1 auto;min-width:0;padding:20px 30px 42vh 20px}

h1{font-size:22px;margin:0 0 6px;font-weight:700;letter-spacing:-.2px}
.sub{color:var(--tx2);font-size:13px;margin:0 0 20px;display:flex;gap:14px;flex-wrap:wrap}
.sub a{color:var(--acc);text-decoration:none}
.sub a:hover{text-decoration:underline}

.sec{margin:34px 0 0}
.sec>h2{
  font-size:16.5px;margin:0 0 14px;font-weight:700;letter-spacing:-.1px;
  padding-left:11px;border-left:3px solid var(--acc);line-height:1.4;
}
.blk{
  position:relative;padding:9px 12px 9px 13px;margin:0 0 7px;border-radius:9px;
  transition:background .12s;
}
.blk:hover{background:var(--line2)}
.blk.i{margin-left:26px}
.blk.on{background:var(--accbg)}
.blk.on::before{
  content:"";position:absolute;left:0;top:8px;bottom:8px;width:3px;
  border-radius:2px;background:var(--acc);
}
.tsb{
  font:11.5px/1 ui-monospace,Consolas,monospace;font-variant-numeric:tabular-nums;
  color:var(--tx2);background:var(--line2);border:1px solid var(--line);
  border-radius:6px;padding:3px 6px;cursor:pointer;margin-right:8px;
  vertical-align:2px;user-select:none;
}
.tsb:hover{background:var(--acc);border-color:var(--acc);color:#fff}
.blk.on .tsb{background:var(--acc);border-color:var(--acc);color:#fff}

/* 逐字稿 */
#tr .line{
  display:flex;gap:12px;padding:7px 12px 7px 6px;border-radius:8px;
  border-bottom:1px solid var(--line2);
}
#tr .line:hover{background:var(--line2)}
#tr .line.on{background:var(--accbg)}
#tr .line.on .tsb{background:var(--acc);border-color:var(--acc);color:#fff}
#tr .who{
  flex:0 0 auto;font-size:11.5px;line-height:1.6;padding-top:3px;width:44px;
  color:var(--int);font-weight:600;
}
#tr .line[data-r="专家"] .who{color:var(--exp)}
#tr .body{flex:1 1 auto;min-width:0;line-height:1.75;font-size:15.5px}
#tr .line .tsb{margin-right:2px;flex:0 0 auto;align-self:flex-start;margin-top:2px}

.cln{
  flex:0 0 auto;border:1px solid #e8bcbc;background:transparent;color:#b63b2e;
  border-radius:7px;padding:5px 10px;font-size:12px;cursor:pointer;line-height:1.4;
  margin-left:auto;
}
.cln:hover{background:#b63b2e;border-color:#b63b2e;color:#fff}
@media (prefers-color-scheme:dark){
  .cln{border-color:#5c2f28;color:#f09384}
  .cln:hover{background:#b63b2e;border-color:#b63b2e;color:#fff}
}

.empty{color:var(--tx3);font-size:14px;padding:40px 0;text-align:center}

/* 提示条 */
#warn{
  display:none;background:#fff4e5;border:1px solid #ffd9a8;color:#8a4b00;
  padding:9px 13px;border-radius:9px;font-size:13.5px;margin:0 0 16px;
}
@media (prefers-color-scheme:dark){
  #warn{background:#3a2a12;border-color:#5c4318;color:#f0c07a}
}

@media (max-width:820px){
  nav{display:none}
  article{padding:16px 16px 42vh;flex:1 1 100%}
  .blk.i{margin-left:10px}
  header{padding:9px 12px 7px}
  .row1{gap:9px}
  .bar{flex:1 1 100%;order:9}
}
</style>
</head>
<body>

<header>
  <div class="row1">
    <button class="play" id="btn" aria-label="播放">▶</button>
    <div class="time"><b id="t1">00:00</b> / <span id="t2">00:00</span></div>
    <div class="bar" id="bar"><i><u id="fill"></u></i></div>
    <div class="seg" id="spd">
      <button data-r="0.75">0.75×</button>
      <button data-r="1" class="on">1×</button>
      <button data-r="1.25">1.25×</button>
      <button data-r="1.5">1.5×</button>
      <button data-r="2">2×</button>
    </div>
  </div>
  <div class="row2">
    <div class="seg" id="tabs">
      <button data-v="notes" class="on">笔记</button>
      <button data-v="tr">逐字稿</button>
    </div>
    <label class="tog"><input type="checkbox" id="follow" checked>跟随</label>
    <label class="tog"><input type="checkbox" id="loop">循环本句</label>
    <input type="search" id="q" placeholder="搜索全文，回车跳到第一处…">
    <span class="hint" id="qh"></span>
    <button class="cln" id="btnClean" title="删除录音、本页与生成净版的脚本，只留访谈笔记和逐句核对表">清理中间产物</button>
  </div>
</header>

<main>
  <nav id="nav"></nav>
  <article>
    <h1>__TITLE__</h1>
    <p class="sub">__SUB__</p>
    <div id="warn"></div>
    <div id="notes"></div>
    <div id="tr" style="display:none"></div>
  </article>
</main>

<audio id="au" preload="metadata" src="__AUDIO__"></audio>

<script>
const D = __DATA__;
const au = document.getElementById('au');
let ONLINE = __ONLINE__;
let triedOnline = false;
au.addEventListener('error', () => {
  if (triedOnline || !ONLINE) {
    document.getElementById('warn').style.display = 'block';
    document.getElementById('warn').textContent =
      '音频加载失败。若把本页和 mp3 分开放了，请保持同一目录；仍不行说明浏览器限制了本地文件，改用本地服务器打开即可。';
    return;
  }
  triedOnline = true;
  au.src = ONLINE;
  document.getElementById('warn').style.display = 'block';
  document.getElementById('warn').textContent = '本地音频未就绪，已切到在线直链（需联网）。';
});

/* ---------------- 数据 ---------- */
const S = D.sentences;
const BLK = [];
D.chapters.forEach((ch, ci) => ch.blocks.forEach((b, bi) => {
  BLK.push({...b, ci, bi});
}));

// 线性扫：381 句／81 块，180ms 一次毫无压力，
// 且不依赖时间单调，比二分安全（曾因排序副本与 BLK 索引错位而高亮错块）。
function lastIdx(list, t, key){
  let k = -1;
  for (let i = 0; i < list.length; i++){
    if (list[i][key] <= t + 0.001) k = i;
  }
  return k;
}
function fmt(s){
  s = Math.max(0, Math.floor(s));
  const m = Math.floor(s / 60);
  return String(m).padStart(2,'0') + ':' + String(s % 60).padStart(2,'0');
}

/* ---------------- 渲染 ---------- */
const navEl = document.getElementById('nav');
const notesEl = document.getElementById('notes');
const trEl = document.getElementById('tr');

let h = '';
D.chapters.forEach((ch, ci) => {
  h += '<div class="sec" id="ch' + ci + '"><h2>' + ch.t + '</h2>';
  ch.blocks.forEach((b, bi) => {
    const nos = b.nos.length > 6
      ? '第 ' + b.nos.slice(0, 6).join('、') + '…共 ' + b.nos.length + ' 句'
      : '第 ' + b.nos.join('、') + ' 句';
    const tip = nos + '｜' + b.ts + (b.tsv_ts && b.tsv_ts !== b.ts
      ? '（台账记 ' + b.tsv_ts + '，那是整段 ASR 块的起点）' : '');
    h += '<div class="blk' + (b.lv === 2 ? ' i' : '') + '" data-ch="' + ci +
         '" data-bi="' + bi + '" title="' + tip + '">' +
         '<span class="tsb" data-t="' + b.start + '">' + b.ts + '</span>' +
         b.html + '</div>';
  });
  h += '</div>';
});
notesEl.innerHTML = h;

let nav = '';
D.chapters.forEach((ch, ci) => {
  nav += '<a href="#ch' + ci + '" data-ch="' + ci + '">' + ch.t + '</a>';
});
navEl.innerHTML = nav;
navEl.querySelectorAll('a').forEach(a => a.addEventListener('click', e => {
  e.preventDefault();
  const el = document.getElementById('ch' + a.dataset.ch);
  if (el) window.scrollTo({top: el.getBoundingClientRect().top + scrollY - 118, behavior:'smooth'});
}));

let tr = '';
S.forEach((s, i) => {
  const tip = '第 ' + s.n + ' 句' + (s.tsv_ts && s.tsv_ts !== s.ts
    ? '（台账记 ' + s.tsv_ts + '）' : '');
  tr += '<div class="line" data-i="' + i + '" data-r="' + s.r + '" title="' + tip + '">' +
        '<span class="tsb" data-t="' + s.t + '">' + s.ts + '</span>' +
        '<span class="who">' + s.r + '</span>' +
        '<span class="body">' + esc(s.s) + '</span></div>';
});
trEl.innerHTML = tr;

function esc(x){return x.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')}

/* ---------------- 播放控制 ---------- */
const btn = document.getElementById('btn');
const t1 = document.getElementById('t1'), t2 = document.getElementById('t2');
const fill = document.getElementById('fill'), bar = document.getElementById('bar');
const followCk = document.getElementById('follow'), loopCk = document.getElementById('loop');

let view = 'notes';
let curBlk = -1, curLine = -1, loopAt = null;

function seekTo(t){
  try { au.currentTime = Math.max(0, t + 0.05); } catch(e){}
  au.play();
}
function toggle(){
  if (au.paused) au.play(); else au.pause();
}
btn.onclick = toggle;

document.querySelectorAll('.tsb').forEach(b => {
  b.addEventListener('click', e => {
    e.stopPropagation();
    seekTo(parseFloat(b.dataset.t));
  });
});

const spd = document.getElementById('spd');
spd.querySelectorAll('button').forEach(b => b.onclick = () => {
  spd.querySelectorAll('button').forEach(x => x.classList.remove('on'));
  b.classList.add('on');
  au.playbackRate = parseFloat(b.dataset.r);
});

const tabs = document.getElementById('tabs');
tabs.querySelectorAll('button').forEach(b => b.onclick = () => {
  tabs.querySelectorAll('button').forEach(x => x.classList.remove('on'));
  b.classList.add('on');
  view = b.dataset.v;
  notesEl.style.display = view === 'notes' ? '' : 'none';
  trEl.style.display = view === 'tr' ? '' : 'none';
  paint(true);
});

// 进度条
function pctToTime(clientX){
  const r = bar.getBoundingClientRect();
  const p = Math.min(1, Math.max(0, (clientX - r.left) / r.width));
  return p * (au.duration || D.duration || 0);
}
let dragging = false;
bar.addEventListener('pointerdown', e => {
  dragging = true; bar.setPointerCapture(e.pointerId);
  au.currentTime = pctToTime(e.clientX);
});
bar.addEventListener('pointermove', e => {
  if (dragging) au.currentTime = pctToTime(e.clientX);
});
bar.addEventListener('pointerup', e => {
  dragging = false;
  try { bar.releasePointerCapture(e.pointerId); } catch(_){}
});

/* ---------------- 跟随高亮 ---------- */
function paint(force){
  const ct = au.currentTime;
  const bi = lastIdx(BLK, ct, 'start');
  if (bi !== curBlk || force){
    notesEl.querySelectorAll('.blk.on').forEach(e => e.classList.remove('on'));
    if (bi >= 0){
      const sel = '.blk[data-ch="' + BLK[bi].ci + '"][data-bi="' + BLK[bi].bi + '"]';
      const el = notesEl.querySelector(sel);
      if (el){
        el.classList.add('on');
        if (followCk.checked && view === 'notes' && !dragging)
          el.scrollIntoView({block:'center', behavior:'auto'});
      }
    }
    curBlk = bi;
  }
  const li = lastIdx(S, ct, 't');
  if (li !== curLine || force){
    trEl.querySelectorAll('.line.on').forEach(e => e.classList.remove('on'));
    const el = trEl.querySelector('.line[data-i="' + li + '"]');
    if (el){
      el.classList.add('on');
      if (followCk.checked && view === 'tr' && !dragging)
        el.scrollIntoView({block:'center', behavior:'auto'});
    }
    curLine = li;
  }
  // 目录高亮
  const curCh = bi >= 0 ? BLK[bi].ci : (li >= 0 ? blkOfSent(li) : -1);
  if (curCh >= 0){
    navEl.querySelectorAll('a').forEach(a => {
      a.classList.toggle('cur', +a.dataset.ch === curCh);
    });
  }
}
function blkOfSent(i){
  const n = S[i].n;
  for (let k = 0; k < BLK.length; k++) if (BLK[k].nos.indexOf(n) >= 0) return BLK[k].ci;
  return -1;
}

function tick(){
  const d = au.duration || D.duration || 0;
  const ct = au.currentTime;
  t1.textContent = fmt(ct);
  t2.textContent = fmt(d);
  fill.style.width = d ? (ct / d * 100) + '%' : '0%';
  paint(false);
  if (!au.paused && loopCk.checked){
    const base = view === 'notes'
      ? (curBlk >= 0 ? BLK[curBlk] : null)
      : (curLine >= 0 ? {start: S[curLine].t,
                         end: (S[curLine+1] ? S[curLine+1].t : (D.duration || 1e9))} : null);
    if (base){
      if (loopAt === null || Math.abs(base.start - loopAt) > 0.4) loopAt = base.start;
      const end = (base.end && base.end > base.start + 0.3) ? base.end : base.start + 8;
      if (ct > end) { au.currentTime = base.start + 0.05; loopAt = base.start; }
    }
  }
}
setInterval(tick, 180);
au.addEventListener('play', () => btn.textContent = '❚❚');
au.addEventListener('pause', () => btn.textContent = '▶');
au.addEventListener('loadedmetadata', () => { t2.textContent = fmt(au.duration || D.duration); });

/* ---------------- 搜索 ---------- */
const q = document.getElementById('q'), qh = document.getElementById('qh');
function markIn(root, kw, limit){
  let n = 0;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
  const jobs = [];
  while (walker.nextNode()){
    const node = walker.currentNode;
    if (!node.nodeValue) continue;
    const low = node.nodeValue.toLowerCase();
    let from = 0;
    while (true){
      const k = low.indexOf(kw, from);
      if (k < 0) break;
      jobs.push([node, k, kw.length]);
      from = k + kw.length;
      if (++n >= limit) break;
    }
    if (n >= limit) break;
  }
  jobs.reverse().forEach(([node, k, len]) => {
    const after = node.splitText(k);
    after.splitText(len);
    const m = document.createElement('mark');
    m.className = 'hit';
    m.textContent = after.nodeValue;
    after.parentNode.replaceChild(m, after);
  });
  return n;
}

let lastQ = '';
function doSearch(kw, jump){
  kw = (kw || '').trim().toLowerCase();
  if (kw === lastQ) return;
  lastQ = kw;
  // 直接重建：比逐个还原 <mark> 干净，标黄本来就在原始 HTML 里
  notesEl.innerHTML = h;
  trEl.innerHTML = tr;
  rebind();
  if (!kw) { qh.textContent = ''; return; }

  const inNotes = notesEl.textContent.toLowerCase().split(kw).length - 1;
  const inTr = trEl.textContent.toLowerCase().split(kw).length - 1;
  qh.textContent = '笔记 ' + inNotes + ' · 逐字稿 ' + inTr;
  if (!jump) return;

  const root = view === 'notes' ? notesEl : trEl;
  const n = markIn(root, kw, 999);
  if (!n) { qh.textContent = '没找到：' + kw; return; }
  const first = root.querySelector('mark.hit');
  if (first) first.scrollIntoView({block:'center', behavior:'smooth'});
}
q.addEventListener('input', () => {
  const n = q.value.trim().length;
  if (n >= 1 || n === 0) doSearch(q.value, false);
});
q.addEventListener('keydown', e => {
  if (e.key === 'Enter'){ lastQ = ''; doSearch(q.value, true); }
  if (e.key === 'Escape'){ q.value = ''; lastQ = ''; doSearch('', false); }
});

function rebind(){
  document.querySelectorAll('.tsb').forEach(b => {
    if (b.dataset.bound) return;
    b.dataset.bound = '1';
    b.addEventListener('click', e => {
      e.stopPropagation();
      seekTo(parseFloat(b.dataset.t));
    });
  });
}
rebind();

/* ---------------- 键盘 ---------- */
document.addEventListener('keydown', e => {
  const tag = (e.target.tagName || '').toLowerCase();
  if (tag === 'input' || tag === 'textarea') return;
  if (e.key === ' '){ e.preventDefault(); toggle(); }
  else if (e.key === 'ArrowRight'){ e.preventDefault(); au.currentTime += 3; }
  else if (e.key === 'ArrowLeft'){ e.preventDefault(); au.currentTime -= 3; }
  else if (e.key === 'ArrowDown'){ e.preventDefault(); seekTo(BLK[curBlk + 1] ? BLK[curBlk + 1].start : au.currentTime); }
  else if (e.key === 'ArrowUp'){ e.preventDefault(); seekTo(curBlk > 0 ? BLK[curBlk - 1].start : 0); }
});

t2.textContent = fmt(D.duration);
paint(true);

/* ---------------- 从 Word 点进来：定位到指定秒 ---------------- */
function targetFromUrl(){
  const qs = (location.search || '') + '&' + (location.hash || '').replace(/^#/, '');
  let m = /[?&]t=(\d+(?:\.\d+)?)/.exec(qs);
  if (m) return parseFloat(m[1]);
  m = /[?&]ts=(\d{1,2}):(\d{2})(?::(\d{2}))?/.exec(qs);
  if (m) return m[3] ? (+m[1]) * 3600 + (+m[2]) * 60 + (+m[3])
                     : (+m[1]) * 60 + (+m[2]);
  return null;
}
const T0 = targetFromUrl();
let jumped = false;

function jumpFromDoc(){
  if (jumped || T0 === null || !isFinite(T0)) return;
  jumped = true;
  const t = Math.max(0, Math.min(T0, (au.duration || D.duration || T0 + 1) - 0.2));
  try { au.currentTime = t; } catch(e){}
  t1.textContent = fmt(t);
  paint(true);
  const w = document.getElementById('warn');
  w.style.display = 'block';
  w.textContent = '已从文档跳到 ' + fmt(t) + '。';
  au.play().then(() => {
    w.textContent = '已从文档跳到 ' + fmt(t) + '，正在播放。';
    setTimeout(() => { w.style.display = 'none'; }, 2600);
  }).catch(() => {
    w.textContent = '已定位到 ' + fmt(t) + '，浏览器拦了自动播放：点播放键或按空格继续。';
  });
  if (curBlk >= 0 && view === 'notes'){
    const el = notesEl.querySelector('.blk[data-ch="' + BLK[curBlk].ci +
                                     '"][data-bi="' + BLK[curBlk].bi + '"]');
    if (el) el.scrollIntoView({block: 'center'});
  }
}

if (T0 !== null && isFinite(T0)){
  if (au.readyState >= 1) jumpFromDoc();
  else au.addEventListener('loadedmetadata', jumpFromDoc, {once: true});
  // 本地文件 metadata 偶发很慢，兜底再试一次
  setTimeout(jumpFromDoc, 1500);
}

/* ---------------- 核对完毕：清理中间产物 ----------------
   浏览器不许网页直接删本地文件（file:// 下连 File System Access API
   都用不了），所以按钮只做一件事：下载一个路径写死的清理脚本，
   双击即删。脚本只删三个明确文件名，不碰任何 docx——
   手改后生成的 _净版.docx 与两份交付 docx 一律保留。            */
const CLEAN_B64 = '__CLEAN_B64__';
const CLEAN_NAME = '__CLEAN_NAME__';

function b64bytes(b64){
  const bin = atob(b64), u8 = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
  return u8;
}

function say(msg){
  const w = document.getElementById('warn');
  w.style.display = 'block';
  w.textContent = msg;
}

document.getElementById('btnClean').onclick = () => {
  if (!confirm('将删除本目录下的：\n· 录音 mp3\n· 本页 html\n· 生成净版的 bat\n\n只保留访谈笔记与逐句核对表。\n\n浏览器不能直接删文件，会下载一个清理脚本，双击运行即可。继续？')) return;
  try {
    const u8 = b64bytes(CLEAN_B64);
    const blob = new Blob([u8], {type: 'application/octet-stream'});
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = CLEAN_NAME;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    say('已下载「' + CLEAN_NAME + '」。双击运行，即可删掉录音与本页，只留笔记和核对表。');
  } catch (e) {
    say('下载清理脚本失败：' + e.message + '。可手动删除录音 mp3 与本页 html。');
  }
};
</script>
</body>
</html>
'''


# 清理脚本：路径全部写死，只删三个明确文件，绝不碰任何 docx。
# cmd 读 bat 用系统 ANSI（936），所以内容按 GBK 编码落盘，中文路径才不会乱。
CLEAN_BAT = r'''@echo off
chcp 936 >nul 2>&1
set "D=@@DIR@@"
if not exist "%D%" goto :end
del /f /q "%D%\@@NAME@@_录音.mp3" 2>nul
del /f /q "%D%\@@NAME@@_回听页.html" 2>nul
if exist "%D%\@@NAME@@_净版.docx" (
  del /f /q "%D%\核对完成_生成净版.bat" 2>nul
) else (
  echo   还没出净版：生成净版的 bat 先留着，出完再点一次清理键。
)
echo.
echo   目录：%D%
echo   已删：录音 mp3、回听页 html
echo   保留：访谈笔记 docx、逐句核对表 docx、净版 docx（如有）
echo.
timeout /t 4 >nul 2>nul || ping -n 5 127.0.0.1 >nul 2>nul
:end
'''


def clean_bat_bytes(out_dir, name):
    """生成清理脚本的字节（GBK+CRLF），交给前端做 Blob 下载。"""
    s = (CLEAN_BAT.replace('@@DIR@@', os.path.abspath(out_dir))
                 .replace('@@NAME@@', name))
    s = s.replace('\r\n', '\n').replace('\n', '\r\n')
    try:
        return s.encode('gbk')
    except UnicodeEncodeError:
        # 极少数生僻字 GBK 收不了，退回 UTF-8 并同步切代码页
        return s.replace('chcp 936', 'chcp 65001').encode('utf-8')


def render(data, audio_src, online, clean_b64='', clean_name=''):
    sub = []
    if data.get('link'):
        sub.append('<a href="%s" target="_blank" rel="noopener">讯飞原页</a>' % data['link'])
    m = {c[0]: c[1] for c in data.get('meta', []) if len(c) >= 2}
    for k in ('访谈日期', '录音时长', '整理日期'):
        if m.get(k):
            sub.append(esc(k + ' ' + m[k]))
    if not sub:
        sub.append('录音 %s' % fmt_sec(data['duration']))
    html = HTML
    html = html.replace('__TITLE__', esc(data['title']))
    html = html.replace('__SUB__', ' · '.join(sub))
    html = html.replace('__AUDIO__', audio_src)
    html = html.replace('__ONLINE__', json.dumps(online))
    html = html.replace('__CLEAN_B64__', clean_b64)
    html = html.replace('__CLEAN_NAME__', clean_name)
    js = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    js = js.replace('</', '<\\/')
    html = html.replace('__DATA__', js)
    return html


def fmt_sec(s):
    s = int(s)
    return '%02d:%02d' % (s // 60, s % 60)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--share', required=True, help='分享链接或 audioId')
    ap.add_argument('--ledger', required=True, help='台账目录（含 _整理稿.tsv 与 _map.json）')
    ap.add_argument('--notes', required=True, help='定稿 Notes docx')
    ap.add_argument('--out', default='', help='输出目录，默认与 docx 同目录')
    ap.add_argument('--name', default='', help='文件名前缀，默认取 docx 文件名')
    ap.add_argument('--no-download', action='store_true', help='不下载 mp3，HTML 走在线直链')
    ap.add_argument('--force', action='store_true', help='本地已有 mp3 也重新下载')
    a = ap.parse_args()

    aid = resolve_audio_id(a.share)
    info = fetch_share(aid)
    print('audioId  :', aid)
    print('音频      :', info['url'])
    print('时长      :', fmt_sec(info['duration_ms'] / 1000))

    out = a.out or os.path.dirname(os.path.abspath(a.notes))
    os.makedirs(out, exist_ok=True)
    name = a.name or os.path.splitext(os.path.basename(a.notes))[0]
    name = re.sub(r'_访谈Notes$', '', name)

    audio_src, online = '', info['url']
    if not a.no_download:
        mp3 = os.path.join(out, name + '_录音.mp3')
        if os.path.exists(mp3) and os.path.getsize(mp3) > 100000 and not a.force:
            print('已存在    : %s（%.1f MB，要重下加 --force）'
                  % (mp3, os.path.getsize(mp3) / 1048576))
        else:
            size = download(info['url'], mp3)
            print('已下载    : %s（%.1f MB）' % (mp3, size / 1048576))
        audio_src = os.path.basename(mp3)
    else:
        audio_src = info['url']

    data = build(a.notes, a.ledger, info['duration_ms'])
    b64 = base64.b64encode(clean_bat_bytes(out, name)).decode('ascii')
    html = render(data, audio_src, online, b64, '清理中间产物.bat')
    hp = os.path.join(out, name + '_回听页.html')
    io.open(hp, 'w', encoding='utf-8').write(html)

    nb = sum(len(c['blocks']) for c in data['chapters'])
    print('笔记      : %d 章 / %d 块' % (len(data['chapters']), nb))
    print('逐字稿    : %d 句' % len(data['sentences']))
    print('输出      : %s（%.1f KB）' % (hp, os.path.getsize(hp) / 1024))
    return hp


if __name__ == '__main__':
    main()

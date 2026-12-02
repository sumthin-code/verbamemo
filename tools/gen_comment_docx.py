# -*- coding: utf-8 -*-
"""生成「正文 + 逐句批注」的访谈 Notes（Word 原生批注，可在 Word/WPS 里逐条看、就地回复）。

用法：
  python gen_comment_docx.py <content.py> <ann.py> <data.py> <ledger.tsv> <out.docx> [问句补入.tsv]

  content.py  与交付件同源的正文文件（TITLE / TABLE / LINK / SECTIONS）
  ann.py      句子锚点（ANN：每段由哪些 K 号按序拼成），由 build 脚本 dump
  data.py     落笔表（FINAL / DROP）
  ledger.tsv  逗号句清单（列：序号 来源句 句内序 时间戳 编号 后标点 文本）

设计：
  · 批注单位 = 一个「来源句」在一个段落内的全部逗号句，不是一条一条逗号句；
  · 逐字未改的句子不生成批注 —— 审阅面板里只剩真正改动过的地方；
  · 删除的句子挂在同来源句的批注里（正文里已无锚点）；
  · 先校验 content 与 ann 逐字相等，不等就拒绝生成（防止锚点漂移）。
"""
import io
import os
import re
import sys
import zipfile
from xml.sax.saxutils import escape

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE = os.path.join(_BASE, 'templates', '访谈Notes整理格式模板.docx')
AUTHOR = '整理'
DATE = __import__('datetime').date.today().isoformat() + 'T00:00:00Z'
INITIALS = 'ZL'

PPR_RPR = ('<w:rPr><w:rFonts w:ascii="Tahoma" w:hAnsi="Tahoma" w:cs="Tahoma" w:eastAsia="华文楷体"/>'
           '<w:sz w:val="22"/><w:szCs w:val="22"/></w:rPr>')
ASCII = r'[A-Za-z0-9.,;:!?%+/()\'\-~]+'
NEGASCII = r'[^A-Za-z0-9.,;:!?%+/()\'\-~]+'

CONTENT, ANN_PATH, DATA, LEDGER, OUTPUT = sys.argv[1:6]
BASIS_PATH = sys.argv[6] if len(sys.argv) > 6 else None
ROOT = os.path.dirname(os.path.abspath(CONTENT))


def load(p):
    p = p if os.path.isabs(p) else os.path.join(ROOT, p)
    g = {}
    exec(compile(io.open(p, encoding='utf-8').read(), p, 'exec'), g)
    return g


C = load(CONTENT)
D = load(DATA)
ANN = load(ANN_PATH)['ANN']
FINAL, DROP = D['FINAL'], D['DROP']
TITLE, TABLE, LINK = C['TITLE'], C['TABLE'], C.get('LINK')
SECTIONS = C['SECTIONS']
HILITE = C.get('HILITE') or []

SEP = '，。；？！'


# ---------------------------------------------------------------- 台账原话
ALL = {}
for line in io.open(LEDGER, encoding='utf-8'):
    if line.startswith('#') or not line.strip():
        continue
    f = line.rstrip('\n').split('\t')
    if f[4] == 'DEL' or len(f) < 7:
        continue
    ALL[f[4]] = {'sid': f[1], 'seq': f[2], 'ts': f[3], 'p': f[5], 't': f[6]}


BASIS = {}
if BASIS_PATH:
    for line in io.open(BASIS_PATH, encoding='utf-8'):
        if line.startswith('#') or not line.strip():
            continue
        f = line.rstrip('\n').split('\t')
        if len(f) >= 3 and re.match(r'^K\d{4}$', f[0]):
            what = f[2].strip()
            q, ts = (f[3].strip() if len(f) > 3 else ''), (f[4].strip() if len(f) > 4 else '')
            if q and q != '—':
                if '？' in q or '?' in q:
                    BASIS[f[0]] = '%s ｜ 问句「%s」%s' % (what, q, (' ' + ts) if ts else '')
                else:
                    BASIS[f[0]] = '%s ｜ %s%s' % (what, q, (' ' + ts) if ts else '')
            else:
                BASIS[f[0]] = what + ((' ｜ ' + ts) if ts else '')

# ---------------------------------------------------------------- 同源校验
assert len(SECTIONS) == len(ANN), '★ content 与 ann 章数不同'
for (st, items), (sa, ann_items) in zip(SECTIONS, ANN):
    assert st == sa, '★ 章名不同：%s vs %s' % (st, sa)
    assert len(items) == len(ann_items), '★ 章「%s」条目数不同' % st
    for (lab, txt, subs), (ids, segs, subsegs) in zip(items, ann_items):
        assert ''.join(t for _, t in segs) == txt, '★ 段落文本与锚点不同：%s' % txt[:40]
        assert len(subs) == len(subsegs), '★ 子条数不同：%s' % txt[:40]
        for s, (ids2, segs2) in zip(subs, subsegs):
            assert ''.join(t for _, t in segs2) == s, '★ 子条文本与锚点不同：%s' % s[:40]
print('同源校验：content 与锚点逐字相等（%d 章 / %d 段）'
      % (len(SECTIONS), sum(len(b) for _, b in SECTIONS)))


# ---------------------------------------------------------------- 判断每句
def punct(k):
    p = FINAL[k][1] if FINAL[k][1] is not None else ALL[k]['p']
    if not p:
        p = '。'
    return '，' if p == '？' else p


def score(a, b):
    import difflib
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return sum(bl.size for bl in sm.get_matching_blocks()) / max(1, len(a))


def judge(k):
    """返回 (类型, 原话, 落笔, 理由)；类型为 改 / 删 / 保留。"""
    old = ALL[k]['t'] + (ALL[k]['p'] or '。')
    if k in DROP:
        return '删', old, None, DROP[k]
    new = FINAL[k][0] + punct(k)
    if ALL[k]['t'] == FINAL[k][0]:
        return '保留', old, new, None
    return ('小改' if score(ALL[k]['t'], FINAL[k][0]) >= 0.6 else '改写'), old, new, None


# ---------------------------------------------------------------- 批注
COMMENTS = []      # [(cid, blocks)]  blocks = [(text, bold)]
MARKS = []         # [(start, end, cid)]  针对段落 text 的字符偏移


def build_marks(it):
    """一个段落：按来源句分组（含已删句），生成批注与锚点。it = (ids, segs, subs)"""
    ids, segs = it[0], it[1]
    pos, off = 0, {}
    for k, t in segs:
        off[k] = (pos, pos + len(t))
        pos += len(t)

    groups = []
    for k in ids:
        sid = ALL[k]['sid']
        if groups and groups[-1][0] == sid:
            groups[-1][1].append(k)
        else:
            groups.append((sid, [k]))

    plan = []
    for sid, ks in groups:
        rows, n_ch, n_del, n_keep = [], 0, 0, 0
        for k in ks:
            kind, old, new, why = judge(k)
            if kind == '保留':
                n_keep += 1
            elif kind == '删':
                n_del += 1
                rows.append(('删', old, None, why, k))
            else:
                n_ch += 1
                rows.append((kind, old, new, None, k))
        anchors = [off[k] for k in ks if k in off]
        plan.append({
            'ts': ALL[ks[0]]['ts'], 'te': ALL[ks[-1]]['ts'],
            'rows': rows, 'ch': n_ch, 'del': n_del, 'keep': n_keep,
            'a': min(x[0] for x in anchors) if anchors else None,
            'b': max(x[1] for x in anchors) if anchors else None,
        })

    out, pending = [], []
    last = None
    for p in plan:
        if p['a'] is None:
            pending.extend(p['rows'])
            continue
        rows = pending + p['rows']
        pending = []
        if not rows:
            continue
        stat = []
        if p['ch']:
            stat.append('改 %d 处' % p['ch'])
        if p['del']:
            stat.append('删 %d 句' % p['del'])
        if p['keep']:
            stat.append('其余 %d 句原样' % p['keep'])
        span = p['ts'] if p['te'] == p['ts'] else '%s–%s' % (p['ts'], p['te'])
        blocks = [('%s ｜ %s' % (span, '、'.join(stat) or '改动'), True)]
        for kind, old, new, why, k0 in rows:
            if kind == '删':
                blocks.append(('删：' + old, False))
                if why:
                    blocks.append(('　　理由：' + why, False))
            else:
                blocks.append(('原：' + old, False))
                blocks.append(('改：' + new, False))
                if BASIS.get(k0):
                    blocks.append(('　　依据：' + BASIS[k0], False))
        cid = len(COMMENTS)
        COMMENTS.append((cid, blocks))
        out.append((p['a'], p['b'], cid))
        last = cid
    if pending and last is not None:
        # 段落末尾整组被删，正文里没有锚点，并入本段最后一条批注
        cid, blocks = COMMENTS[last]
        for kind, old, new, why, k0 in pending:
            blocks.append(('删：' + old, False))
            if why:
                blocks.append(('　　理由：' + why, False))
        # 首行统计要跟着补，否则「删 N 句」与实际列出的条数不符
        n = len(pending)
        head = blocks[0][0]
        m = re.search(r'删 (\d+) 句', head)
        if m:
            head = head.replace(m.group(0), '删 %d 句' % (int(m.group(1)) + n))
        else:
            head += '、删 %d 句' % n
        blocks[0] = (head, True)
    return out


for (st, items), (sa, ann_items) in zip(SECTIONS, ANN):
    for (lab, txt, subs), it in zip(items, ann_items):
        MARKS.append(('item', lab, txt, build_marks(it)))
        for s, sb in zip(subs, it[2]):
            MARKS.append(('sub', None, s, build_marks(sb)))
print('批注：%d 条（按来源句合并；原样未改的句子不留批注）' % len(COMMENTS))


# ---------------------------------------------------------------- 渲染
def attrs(text, bold0=False):
    n = len(text)
    B, H, keep = [bold0] * n, [False] * n, [True] * n
    bold, hl, i = bold0, False, 0
    while i < n:
        if text.startswith('**', i):
            bold = not bold
            keep[i] = keep[i + 1] = False
            i += 2
            continue
        ch = text[i]
        if ch == '\x01':
            hl, keep[i] = True, False
        elif ch == '\x02':
            hl, keep[i] = False, False
        else:
            B[i], H[i] = bold, hl
        i += 1
    for w in HILITE:
        for m in re.finditer(re.escape(w), text):
            for i in range(m.start(), m.end()):
                if keep[i]:
                    H[i] = True
    return B, H, keep


def run_for(chunk, is_bold, hl):
    hint = '' if re.match('^' + ASCII + '$', chunk) else ' w:hint="eastAsia"'
    rpr = ('<w:rPr><w:rFonts' + hint + ' w:ascii="Tahoma" w:hAnsi="Tahoma" w:cs="Tahoma" w:eastAsia="华文楷体"/>')
    if is_bold:
        rpr += '<w:b/><w:bCs/>'
    if hl:
        rpr += '<w:highlight w:val="yellow"/>'
    rpr += '<w:sz w:val="22"/><w:szCs w:val="22"/><w:lang w:val="en-US" w:eastAsia="zh-CN"/></w:rPr>'
    return '<w:r>' + rpr + '<w:t xml:space="preserve">' + escape(chunk) + '</w:t></w:r>'


def runs_xml(text, bold=False, marks=None):
    B, H, keep = attrs(text, bold)
    ev = {}
    for a, b, cid in marks or []:
        ev.setdefault(a, []).append(('o', cid))
        ev.setdefault(b, []).append(('c', cid))

    n = len(text)
    cuts = {0, n}
    for i in range(1, n):
        if keep[i] != keep[i - 1]:
            cuts.add(i)
        elif keep[i] and (B[i], H[i]) != (B[i - 1], H[i - 1]):
            cuts.add(i)
    for p in ev:
        cuts.add(max(0, min(n, p)))
    cuts = sorted(cuts)

    out = []
    for a, b in zip(cuts, cuts[1:]):
        for typ, cid in ev.get(a, []):
            if typ == 'c':
                out.append('<w:commentRangeEnd w:id="%d"/>'
                           '<w:r><w:commentReference w:id="%d"/></w:r>' % (cid, cid))
            else:
                out.append('<w:commentRangeStart w:id="%d"/>' % cid)
        idx = next((i for i in range(a, b) if keep[i]), None)
        if idx is None:
            continue
        seg = ''.join(text[i] for i in range(a, b) if keep[i])
        out.append(run_for(seg, B[idx], H[idx]))
    for typ, cid in ev.get(n, []):
        if typ == 'c':
            out.append('<w:commentRangeEnd w:id="%d"/>'
                       '<w:r><w:commentReference w:id="%d"/></w:r>' % (cid, cid))
        else:
            out.append('<w:commentRangeStart w:id="%d"/>' % cid)
    return ''.join(out)


def ppr(ilvl=None, center=False):
    p = '<w:pPr><w:widowControl w:val="0"/>'
    if ilvl is not None:
        p += ('<w:numPr><w:ilvl w:val="%d"/><w:numId w:val="1"/></w:numPr>' % ilvl)
    p += ('<w:spacing w:line="400" w:lineRule="exact"/><w:jc w:val="%s"/>'
          % ('center' if center else 'both')) + PPR_RPR + '</w:pPr>'
    return p


def plain_para(text, bold=False, center=False):
    return '<w:p>' + ppr(None, center) + runs_xml(text, bold) + '</w:p>'


def num_para(text, ilvl, bold=False, marks=None):
    return '<w:p>' + ppr(ilvl) + runs_xml(text, bold, marks) + '</w:p>'


def item_para(label, text, marks=None):
    head = runs_xml(label + '：', True) if label else ''
    return '<w:p>' + ppr(1) + head + runs_xml(text, False, marks) + '</w:p>'


def sub_para(text, marks=None):
    return '<w:p>' + ppr(2) + runs_xml(text, False, marks) + '</w:p>'


# ---------------------------------------------------------------- 模板
tz = zipfile.ZipFile(TEMPLATE)
old_doc = tz.read('word/document.xml').decode('utf-8')
m = re.search(r'<w:sectPr.*?</w:sectPr>', old_doc, re.S)
sectpr = m.group(0) if m else ''
m2 = re.search(r'<w:tbl>.*?</w:tbl>', old_doc, re.S)
assert m2, '模板里没有元信息表'
tpl_tbl = m2.group(0)

NS = tz.read('word/numbering.xml').decode('utf-8')


def fill_table(tbl):
    tblpr = re.search(r'<w:tblPr>.*?</w:tblPr>', tbl, re.S)
    tblgrid = re.search(r'<w:tblGrid>.*?</w:tblGrid>', tbl, re.S)
    rows = re.findall(r'<w:tr>.*?</w:tr>', tbl, re.S)
    assert len(rows) == len(TABLE), '元信息表行数 %d != TABLE %d' % (len(rows), len(TABLE))
    out = []
    for i, row in enumerate(rows):
        cells = re.findall(r'<w:tc>.*?</w:tc>', row, re.S)
        if len(cells) >= 2:
            new = ('<w:p><w:pPr><w:widowControl w:val="0"/>'
                   '<w:spacing w:line="360" w:lineRule="exact"/>' + PPR_RPR + '</w:pPr>'
                   + runs_xml(TABLE[i]) + '</w:p>')
            row = row.replace(cells[1], re.sub(r'<w:p>.*?</w:p>', new, cells[1], flags=re.S))
        out.append(row)
    return ('<w:tbl>' + (tblpr.group(0) if tblpr else '') + (tblgrid.group(0) if tblgrid else '')
            + ''.join(out) + '</w:tbl>')


# ---------------------------------------------------------------- 正文
parts = []
if TITLE:
    parts.append(plain_para(TITLE, center=True))
parts.append(fill_table(tpl_tbl))
if LINK:
    parts.append(plain_para(LINK))
parts.append(plain_para('访谈内容', bold=True))

mk = 0
for sec_title, items in SECTIONS:
    parts.append(num_para(sec_title, 0, bold=True))
    for lab, text, subs in items:
        kind, mlab, mtxt, marks = MARKS[mk]
        mk += 1
        parts.append(item_para(lab, text, marks))
        for s in subs:
            kind, mlab, mtxt, marks = MARKS[mk]
            mk += 1
            parts.append(sub_para(s, marks))
assert mk == len(MARKS)

body = ''.join(parts)

new_doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           '<w:body>' + body + sectpr + '</w:body></w:document>')


# ---------------------------------------------------------------- 批注部件
def comment_xml(cid, blocks):
    ps = []
    for i, (t, b) in enumerate(blocks):
        rpr = ('<w:rPr>' + ('<w:b/><w:bCs/>' if b else '')
               + '<w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr>')
        pid = (' w14:paraId="%08X"' % (0x20000000 + cid * 16 + i)) if i == 0 else ''
        ps.append('<w:p%s><w:r>%s<w:t xml:space="preserve">%s</w:t></w:r></w:p>'
                  % (pid, rpr, escape(t)))
    return ('<w:comment w:id="%d" w:author="%s" w:date="%s" w:initials="%s">%s</w:comment>'
            % (cid, AUTHOR, DATE, INITIALS, ''.join(ps)))


CMT = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
       '<w:comments xmlns:wpc="http://schemas.microsoft.com/office/word/2010/wordprocessingCanvas" '
       'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
       'xmlns:o="urn:schemas-microsoft-com:office:office" '
       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
       'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" '
       'xmlns:v="urn:schemas-microsoft-com:vml" '
       'xmlns:wp14="http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing" '
       'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
       'xmlns:w10="urn:schemas-microsoft-com:office:word" '
       'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
       'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
       'xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml" '
       'xmlns:wpg="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup" '
       'xmlns:wpi="http://schemas.microsoft.com/office/word/2010/wordprocessingInk" '
       'xmlns:wne="http://schemas.microsoft.com/office/word/2006/wordml" '
       'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
       'mc:Ignorable="w14 w15 wp14">%s</w:comments>'
       % ''.join(comment_xml(cid, blocks) for cid, blocks in COMMENTS))

EX = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
      '<w15:commentsEx xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml" '
      'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
      'mc:Ignorable="w15">%s</w15:commentsEx>'
      % ''.join('<w15:commentEx w15:paraId="%08X" w15:done="0"/>' % (0x20000000 + cid * 16)
                for cid, _ in COMMENTS))

PEOPLE = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
          '<w15:people xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml" '
          'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
          '<w15:person w15:author="%s"><w15:presenceInfo w15:providerId="WPS Office" '
          'w15:userId="%s"/></w15:person></w15:people>' % (AUTHOR, AUTHOR))

TMP = os.path.join(os.path.dirname(OUTPUT), '~tmp_' + os.path.basename(OUTPUT))
with zipfile.ZipFile(TMP, 'w', zipfile.ZIP_DEFLATED) as zout:
    for item in tz.infolist():
        if item.filename.endswith('/'):
            continue
        data = tz.read(item.filename)
        if item.filename == 'word/document.xml':
            data = new_doc.encode('utf-8')
        elif item.filename == 'word/comments.xml':
            data = CMT.encode('utf-8')
        elif item.filename == 'word/commentsExtended.xml':
            data = EX.encode('utf-8')
        elif item.filename == 'word/people.xml':
            data = PEOPLE.encode('utf-8')
        elif item.filename == 'word/numbering.xml':
            data = NS.encode('utf-8')
        zout.writestr(item, data)

try:
    os.replace(TMP, OUTPUT)
except (PermissionError, OSError):
    import shutil
    alt = OUTPUT.replace('.docx', '_v1.docx')
    shutil.copyfile(TMP, alt)
    os.remove(TMP)
    print('★ 目标被占用，改落 ->', alt)
print('OK ->', OUTPUT)

#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""判定表 / 逐句核对表生成器（2026-10-27 第 43 单改版，替代旧 K 编号版）。

一份工具两个阶段，吃同一份判定表 TSV：

  --stage judge   判定表：专家表 + 访谈方表，同一文档。五列
                  句号｜时间｜原句｜处置理由｜去处。成文前先填理由，去处可留「待定」。
  --stage final   逐句核对稿：按录音顺序逐行，左列 ASR 原话，右列对应最终段落。
                  同一段只显示一次（合并格），略去的原句留原位并写理由。

判定表 TSV 六列（制表符分隔，可带表头）：
  句号  时间  角色  原句  处置理由  去处
  角色只写「专家」「访谈方」「旁场」。
  去处写「第1章第2段第3句」，未进正文写「未进正文」；成文前未定的写「待定」。

判据（不过就非零退出）：
  - 处置理由不许为空，也不许只写「无信息」，要写清是什么、去了哪里；
  - 专家句的每条去处要么是合法章-段-句，要么是「未进正文」；
  - 去处里的章-段必须与 content.py 中该段的实际位置一致（防止段序变了没回填）；
  - 同一段内的句序号必须从 1 连续到 n，不许缺号、不许重号。

用法
----
  python tools/check_table.py --stage judge \
      --judge _ledger/某某_判定.tsv \
      --title "某某 访谈逐句判定表" --sub "公司 职位｜录音 69:21" \
      --out 某某_判定表.docx

  python tools/check_table.py --stage final \
      --content content.py --judge _ledger/某某_工作记录.tsv \
      --title "某某 访谈逐句核对稿" --sub "公司 职位｜录音 69:21｜2026/10/27" \
      --out 某某_逐句核对稿.docx
"""
import argparse
import io
import os
import re
import sys
import zipfile
from xml.sax.saxutils import escape

HAN = re.compile(r'[一-鿿]')
h = lambda t: len(HAN.findall(t))
WHERE = re.compile(r'^第(\d+)章第(\d+)段第(\d+)句$')
# 访谈方问句被用作正文背景补入时的去处写法（块四「去向」列留痕用）
BG = re.compile(r'^已作背景补入第(\d+)章第(\d+)段$')

# 版心 9638 dxa（A4 竖版，左右各 1134）
W_JUDGE = [600, 800, 4200, 2400, 1638]
H_JUDGE = ['句号', '时间', '原句（ASR 原字）', '处置理由', '去处']
W_FINAL = [3600, 420, 660, 480, 1000, 3478]
H_FINAL = ['正文（合并后的完整一段）', '序号', '时间', '章-段-句', '改动',
           '原句（被合并的句子）']
W_OTHER = [440, 700, 520, 760, 1000, 6218]
H_OTHER = ['序号', '时间', '去向', '是否进正文', '改动', '原文']
# 块四的「去向」列要写「已作背景补入第X章第Y段」，字多，把左列原因栏压窄一些
W_QOUT = [3000, 420, 660, 1900, 1000, 2658]
H_QOUT = ['未录入正文的原因', '序号', '时间', '去向', '改动', '原文（ASR 原字）']
# 逐句核对稿：序号｜时间｜说话人｜原话｜对应正文｜处理｜依据
W_PROOF = [420, 620, 720, 2900, 3200, 1000, 778]
H_PROOF = ['句号', '时间', '说话人', '原话（ASR 原字）', '对应正文', '处理', '依据']
# 核对表逐句对照：句号｜时间｜章-段-句/去向｜改动｜原句
W_TAB = [3200, 420, 700, 1100, 2200, 2018]


# ---------------------------------------------------------------- 读入
def load_content(path):
    ns = {}
    exec(compile(io.open(path, encoding='utf-8').read(), path, 'exec'), ns)
    secs = ns.get('SECTIONS')
    assert secs, 'content 里没有 SECTIONS'
    hilite = tuple(ns.get('HILITE') or ())
    paras, order, pos = [], {}, {}
    for title, items in secs:
        if title not in order:
            order[title] = len(order) + 1
            pos[title] = 0
        for it in items:
            pos[title] += 1
            body, subs = it[-2], it[-1]
            paras.append({'ch': title, 'loc': (order[title], pos[title]), 'text': body, 'hl': hilite})
            for s in subs:
                pos[title] += 1
                paras.append({'ch': title, 'loc': (order[title], pos[title]), 'text': s, 'hl': hilite})
    return paras


def load_trace(path):
    d = {}
    if not path or not os.path.exists(path):
        return d
    for line in io.open(path, encoding='utf-8'):
        c = line.rstrip('\n').split('\t')
        if len(c) < 2 or c[0] in ('句号', '序号'):
            continue
        typ = c[2].strip() if len(c) > 2 and c[2].strip() else '删'
        key = c[0].strip()
        d[key if '-' in key else int(key)] = (c[1].strip(), typ)
    return d


def load_judge(path):
    rows = []
    for line in io.open(path, encoding='utf-8'):
        if not line.strip():
            continue
        c = line.rstrip('\n').split('\t')
        if c[0] in ('句号', '序号', '行号'):
            continue
        while len(c) < 6:
            c.append('')
        rows.append({'no': int(c[0]), 'ts': c[1].strip(), 'role': c[2].strip(),
                     'text': c[3], 'why': c[4].strip(), 'where': c[5].strip()})
    nos = [r['no'] for r in rows]
    assert len(nos) == len(set(nos)), '判定表里句号重复'
    return sorted(rows, key=lambda r: r['no'])


def split_sents(t):
    """按逗号句切分，括注（…）内部不切。"""
    out, buf, depth = [], '', 0
    for ch in t:
        buf += ch
        if ch == '（':
            depth += 1
        elif ch == '）':
            depth = max(0, depth - 1)
        elif depth == 0 and ch in '，。；？！':
            out.append(buf)
            buf = ''
    if buf:
        out.append(buf)
    return out


# ---------------------------------------------------------------- docx 片段
PPR = ('<w:pPr><w:widowControl w:val="0"/><w:spacing w:line="240" w:lineRule="auto"/>'
       '<w:jc w:val="both"/></w:pPr>')
PPR_LEFT = ('<w:pPr><w:widowControl w:val="0"/><w:spacing w:line="240" w:lineRule="auto"/>'
            '<w:jc w:val="left"/></w:pPr>')


def rpr(size=16, bold=False):
    return ('<w:rPr><w:rFonts w:hint="eastAsia" w:ascii="Tahoma" w:hAnsi="Tahoma" '
            'w:eastAsia="宋体" w:cs="Tahoma"/>%s'
            '<w:sz w:val="%d"/><w:szCs w:val="%d"/></w:rPr>'
            % ('<w:b/><w:bCs/>' if bold else '', size, size))


def cell(text, w, bold=False, gray=False, vmerge=None, size=16, left=False, hilite=()):
    tcpr = '<w:tcW w:w="%d" w:type="dxa"/>' % w
    if vmerge == 'restart':
        tcpr += '<w:vMerge w:val="restart"/>'
    elif vmerge == 'cont':
        tcpr += '<w:vMerge/>'
    if gray:
        tcpr += '<w:shd w:val="clear" w:color="auto" w:fill="EDEDED"/>'
    tcpr += '<w:vAlign w:val="%s"/>' % ('top' if vmerge else 'center')
    ppr = PPR_LEFT if left else PPR
    txt = str(text)
    if hilite:
        # 长串在前逐个切开，标黄词单独成 run
        runs, pos = [], 0
        while pos < len(txt):
            hit = None
            for h in sorted(hilite, key=len, reverse=True):
                k = txt.find(h, pos)
                if k >= 0 and (hit is None or k < hit[0]):
                    hit = (k, h)
            if not hit:
                runs.append((txt[pos:], False)); break
            k, h = hit
            if k > pos:
                runs.append((txt[pos:k], False))
            runs.append((h, True))
            pos = k + len(h)
        body = ''.join('<w:r>%s%s<w:t xml:space="preserve">%s</w:t></w:r>'
                       % (rpr(size, bold),
                          '<w:highlight w:val="yellow"/>' if hl else '', escape(t))
                       for t, hl in runs)
    else:
        body = '<w:r>%s<w:t xml:space="preserve">%s</w:t></w:r>' % (rpr(size, bold), escape(txt))
    return '<w:tc><w:tcPr>%s</w:tcPr><w:p>%s%s</w:p></w:tc>' % (tcpr, ppr, body)


def table(widths, head, body_rows):
    out = ['<w:tbl><w:tblPr><w:tblW w:w="%d" w:type="dxa"/>'
           '<w:tblLayout w:val="fixed"/>'
           '<w:tblBorders>'
           '<w:top w:val="single" w:sz="4" w:space="0" w:color="999999"/>'
           '<w:left w:val="single" w:sz="4" w:space="0" w:color="999999"/>'
           '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="999999"/>'
           '<w:right w:val="single" w:sz="4" w:space="0" w:color="999999"/>'
           '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
           '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
           '</w:tblBorders>'
           '<w:tblCellMar><w:top w:w="28" w:type="dxa"/><w:left w:w="60" w:type="dxa"/>'
           '<w:bottom w:w="28" w:type="dxa"/><w:right w:w="60" w:type="dxa"/></w:tblCellMar>'
           '</w:tblPr><w:tblGrid>' % sum(widths)]
    out += ['<w:gridCol w:w="%d"/>' % w for w in widths]
    out.append('</w:tblGrid>')
    out.append('<w:tr><w:trPr><w:tblHeader/></w:trPr>%s</w:tr>'
               % ''.join(cell(x, widths[i], True, True) for i, x in enumerate(head)))
    out += body_rows
    out.append('</w:tbl>')
    return ''.join(out)


def plain_rows(rows, widths):
    return ['<w:tr>%s</w:tr>' % ''.join(cell(v, widths[i]) for i, v in enumerate(r))
            for r in rows]


def para(text, bold=False, center=False, size=20, space=320):
    return ('<w:p><w:pPr><w:widowControl w:val="0"/>'
            '<w:spacing w:line="%d" w:lineRule="exact"/>'
            '<w:jc w:val="%s"/></w:pPr><w:r>%s'
            '<w:t xml:space="preserve">%s</w:t></w:r></w:p>'
            % (space, 'center' if center else 'both', rpr(size, bold), escape(text)))


def write_docx(out, doc):
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/word/document.xml" '
          'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
          '</Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/></Relationships>')
    tmp = out + '.new'
    z = zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED)
    z.writestr('[Content_Types].xml', ct)
    z.writestr('_rels/.rels', rels)
    z.writestr('word/document.xml', doc)
    z.close()
    os.replace(tmp, out)      # 不先删，避开文件被 WPS 占用时的删除失败


def shell(title, sub, blocks):
    bx = [para(title, True, True, 28)]
    if sub:
        bx.append(para(sub, False, True, 18))
    bx.append(para(''))
    bx += blocks
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<w:body>' + ''.join(bx) +
            '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
            '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" '
            'w:header="851" w:footer="992" w:gutter="0"/></w:sectPr></w:body></w:document>')


# ---------------------------------------------------------------- 判据
def check_rows(rows):
    bad = []
    ok_other = ('未进正文', '未录', '待定', '')
    for r in rows:
        if not r['why'] or r['why'] in ('无信息', '无信息量', '—', '-'):
            bad.append('句 %d：处置理由为空或只写「无信息」' % r['no'])
        w = r['where']
        if r['role'] == '专家':
            if not w:
                bad.append('句 %d：专家句没写去处' % r['no'])
            elif w not in ('未进正文', '待定') and not WHERE.match(w):
                bad.append('句 %d：去处写法不合法（%s）' % (r['no'], w))
        else:
            if w not in ok_other and not WHERE.match(w) and not BG.match(w) and not w.startswith('已作背景补入'):
                bad.append('句 %d：访谈方去处写法不合法（%s）' % (r['no'], w))
    assert not bad, '判定表不合格：\n  ' + '\n  '.join(bad[:20])


# ---------------------------------------------------------------- judge
def build_judge(a, rows):
    check_rows(rows)
    exp = [r for r in rows if r['role'] == '专家']
    oth = [r for r in rows if r['role'] != '专家']
    e_rows = ['<w:tr>%s</w:tr>' % ''.join([
        cell(r['no'], W_JUDGE[0]), cell(r['ts'], W_JUDGE[1]),
        cell(r['text'], W_JUDGE[2], left=True),
        cell(r['why'], W_JUDGE[3], left=True), cell(r['where'], W_JUDGE[4])])
        for r in exp]
    o_rows = ['<w:tr>%s</w:tr>' % ''.join([
        cell(r['no'], W_JUDGE[0]), cell(r['ts'], W_JUDGE[1]),
        cell(r['text'], W_JUDGE[2], left=True),
        cell(r['why'], W_JUDGE[3], left=True), cell(r['where'], W_JUDGE[4])])
        for r in oth]
    n_in = sum(1 for r in exp if WHERE.match(r['where']))
    blocks = [
        para('全篇按逗号句切开共 %d 句：专家 %d 句（进正文 %d、未进 %d、待定 %d），'
             '访谈方与旁场 %d 句。处置理由逐句写清是哪一种情况，不用固定分类词。'
             % (len(rows), len(exp), n_in, sum(1 for r in exp if r['where'] == '未进正文'),
                sum(1 for r in exp if r['where'] in ('', '待定')), len(oth)), size=18),
        para('表一　专家句（%d 句）' % len(exp), True, False, 22),
        table(W_JUDGE, H_JUDGE, e_rows),
        para(''),
        para('表二　访谈方与旁场（%d 句）' % len(oth), True, False, 22),
        para('访谈方的话原则上不录；确需录入正文补通顺时，去处写到章-段-句。', size=16),
        table(W_JUDGE, H_JUDGE, o_rows)]
    write_docx(a.out, shell(a.title, a.sub, blocks))
    print('判定表：专家 %d 句（进正文 %d／未进 %d／待定 %d）｜访谈方 %d 句'
          % (len(exp), n_in, sum(1 for r in exp if r['where'] == '未进正文'),
             sum(1 for r in exp if r['where'] in ('', '待定')), len(oth)))
    print('->', a.out)


# ---------------------------------------------------------------- final
def where_short(w):
    m = WHERE.match(w or '')
    return '%d.%d.%d' % (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else (w or '—')


def change_cell(r, w, sub=None):
    """改动列：显示这句（或这一小句）的完整改动，不加前缀。"""
    key = ('%d-%d' % (int(r['no']), sub)) if sub else int(r['no'])
    t = TRACE.get(key)
    if t is None and sub:
        t = TRACE.get(int(r['no']))       # 旧痕迹没有小句键时退回整句
    return cell((t[0] if t and t[0] and t[0] != '—' else ''), w, gray=True, left=True)


def inner_order(paras, groups):
    """段内语序：正文按句号切句，逐句回查它对应哪条原句，句号序列必须递增。
    段间断言只保证「后一段的句号整体大于前一段」，段内把第 203 句提到第 199 句
    前面它拦不住——这一层是成文时最常见的顺手动作，必须单独查。"""
    import difflib
    NOTE_ = re.compile(r'（\d{1,3}:\d{2}(?::\d{2})?）|（(?:(?:不确定|原话如此|转录可疑)，(?:录音 )?|录音作「[^」]*」，)\d{1,3}:\d{2} 处）')
    norm = lambda x: re.sub(r'[^\u4e00-\u9fffA-Za-z0-9]', '', NOTE_.sub('', x))
    bad = []
    for p in paras:
        items = groups.get(p['loc'])
        if not items:
            continue
        sents = [x for x in re.split(r'(?<=[。？！])', p['text']) if norm(x)]
        nums, cur = [], 0
        for s in sents:
            n, best, bs = norm(s), None, 0.0
            # 只在上一个命中之后找：段内回退一律算逆序，不靠全局取最高（同一人名反复出现会误配）
            for idx in range(cur, len(items)):
                ratio = difflib.SequenceMatcher(None, n, norm(items[idx][1]['text']),
                                                autojunk=False).ratio()
                if ratio > bs:
                    best, bs = idx, ratio
            if best is not None and bs > 0.3:
                nums.append(int(items[best][1]['no']))
                cur = best + 1
        if nums != sorted(nums):
            bad.append((p['loc'], nums))
    return bad


def build_final(a, rows):
    """四块核对表：正文一格一次（合并格），原句按句号一行一句，改动完整写出。"""
    global TRACE
    global EXTRA
    TRACE = load_trace(getattr(a, 'trace', None))
    EXTRA = load_work_extra(getattr(a, 'judge', ''))
    check_rows(rows)
    paras = load_content(a.content)
    exp = [r for r in rows if r['role'] == '专家']
    oth = [r for r in rows if r['role'] != '专家']

    loc2para = {p['loc']: p for p in paras}
    groups = {}
    for r in rows:
        m = WHERE.match(r['where'] or '')
        if not m:
            continue
        key = (int(m.group(1)), int(m.group(2)))
        groups.setdefault(key, []).append((int(m.group(3)), r))
    for key, items in groups.items():
        assert key in loc2para, '去处写了第%d章第%d段，但正文里没有这个位置' % key
        items.sort()
        nums = [n for n, _ in items]
        assert nums == list(range(1, len(nums) + 1)), \
            '第%d章第%d段的句序号不连续：%s' % (key[0], key[1], nums)

    prev = 0
    for p in paras:
        nums = sorted(int(r['no']) for _, r in groups.get(p['loc'], []))
        if not nums:
            continue
        if nums[0] <= prev:
            msg = ('语序错位：第%d章第%d段起于句 %d，但上一段已经用到句 %d'
                   % (p['loc'][0], p['loc'][1], nums[0], prev))
            if getattr(a, 'allow_reorder', False):
                print('  [警告] ' + msg)
            else:
                assert False, msg + ' ——正文语序必须与原文一致'
        prev = nums[-1]

    # 一行一个句号句；正文一段只占一格（合并格），后续小句行留空
    def small_rows(items, where_kind=True, with_body=True):
        out = []
        last_loc = None
        n_row = 0
        for r in items:
            m = WHERE.match(r['where'] or '')
            key = (int(m.group(1)), int(m.group(2))) if m else None
            clauses = [x for x in re.split(r'(?<=[。？！])', r['text']) if x.strip()]
            if not clauses:
                clauses = [r['text']]
            for sub, cl in enumerate(clauses, 1):
                n_row += 1
                # 正文：同一段只在第一行显示，后面用 cont 合并；未进正文的行不显示
                if not with_body or key is None:
                    body_cell = cell('', W_TAB[0])
                    vm_body = None
                    last_loc = None
                elif last_loc == key:
                    body_cell = cell('', W_TAB[0], vmerge='cont')
                    vm_body = 'cont'
                else:
                    body_cell = cell(loc2para[key]['text'], W_TAB[0],
                                     vmerge='restart', size=15, left=True,
                                     hilite=loc2para[key].get('hl', ()))
                    vm_body = 'restart'
                    last_loc = key
                w = where_short(r['where']) if where_kind else (r['where'] or '未录')
                if r['where'] == '未进正文' and r['role'] == '专家' and sub == 1:
                    why2 = EXTRA.get(int(r['no']), ('', ''))[1]
                    if why2:
                        w = '未进正文｜理由：' + why2
                out.append('<w:tr>%s</w:tr>' % ''.join([
                    body_cell,
                    cell(str(r['no']) if sub == 1 else '%d-%d' % (int(r['no']), sub), W_TAB[1]),
                    cell(r['ts'] if sub == 1 else '', W_TAB[2]),
                    cell(w if sub == 1 else '', W_TAB[3]),
                    change_cell(r, W_TAB[4], sub),
                    cell(cl, W_TAB[5], left=True)]))
        return out

    gone = sorted([r for r in exp if r['where'] == '未进正文'],
                  key=lambda r: int(r['no']))
    exp_in = [r for r in exp if WHERE.match(r['where'])]
    q_in = [r for r in oth if WHERE.match(r['where'])]
    q_out = [r for r in oth if not WHERE.match(r['where'])]
    H_TAB = ['正文（一段一格）', '句号', '时间', '章-段-句 / 去向', '改动', '原句（一个句号句一行）']

    blocks = [
        para('全篇共%d句，与原稿句数相等；按句号切分共%d个小句。四块相加：专家未进%d＋'
             '专家进%d＋访谈方进%d＋访谈方未进%d＝%d。正文一段占一格，'
             '原句一句一行，改动列写全这句话怎么成了正文。'
             % (len(rows), sum(len(re.split(r'(?<=[。？！])', r['text'])) for r in rows),
                len(gone), len(exp_in), len(q_in), len(q_out), len(rows)), size=18),
        para('一、专家未进正文（%d句）' % len(gone), True, False, 22),
        table(W_TAB, H_TAB, small_rows(gone, False, False)), para(''),
        para('二、专家进正文（%d句，合成%d段）' % (len(exp_in), len(paras)), True, False, 22),
        table(W_TAB, H_TAB, small_rows(exp_in)), para(''),
        para('三、访谈方与旁场进正文（%d句）' % len(q_in), True, False, 22),
        table(W_TAB, H_TAB, small_rows(q_in)
              or ['<w:tr>%s</w:tr>' % cell('（无）', W_TAB[0], gray=True, left=True)]), para(''),
        para('四、访谈方与旁场未进正文（%d句）' % len(q_out), True, False, 22),
        table(W_TAB, H_TAB, small_rows(q_out, False, False))]
    write_docx(a.out, shell(a.title, a.sub, blocks))
    bad_order = inner_order(paras, groups)
    if bad_order:
        print('⚠ 段内语序逆序 %d 段：' % len(bad_order))
        for loc, nums in bad_order:
            print('   第%d章第%d段：%s' % (loc[0], loc[1], nums))
    print('四块核对表：未进 %d ｜专家进 %d 句/%d 段｜访谈方进 %d ｜访谈方未进 %d ｜合计 %d'
          % (len(gone), len(exp_in), len(paras), len(q_in), len(q_out), len(rows)))
    print('->', a.out)


def load_work_extra(path):
    """读工作表第 7、8 列（问答组、依据）。旧判定表只有六列，返回空串。"""
    out = {}
    for line in io.open(path, encoding='utf-8'):
        c = line.rstrip('\n').split('\t')
        if not c or not c[0].isdigit():
            continue
        out[int(c[0])] = (c[6].strip() if len(c) > 6 else '',
                          c[7].strip() if len(c) > 7 else '')
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--stage', choices=['judge', 'final'], default='final')
    ap.add_argument('--judge', required=True, help='判定表 TSV：句号｜时间｜角色｜原句｜理由｜去处')
    ap.add_argument('--content', help='content.py（final 阶段必需）')
    ap.add_argument('--trace', help='删改痕迹 TSV：句号｜删除内容｜类型')
    ap.add_argument('--title', required=True)
    ap.add_argument('--sub', default='')
    ap.add_argument('--out', required=True)
    ap.add_argument('--allow-reorder', action='store_true',
                    help='旧版按主题重排的正文：段间语序只报警告不拦（默认关闭）')
    a = ap.parse_args()

    rows = load_judge(a.judge)
    if a.stage == 'judge':
        build_judge(a, rows)
    else:
        assert a.content, 'final 阶段要给 --content'
        build_final(a, rows)


if __name__ == '__main__':
    main()

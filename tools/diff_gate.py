# -*- coding: utf-8 -*-
"""S8 改动闸门：正文与 ASR 原句逐段对照，防止「直接换词、不标黄、不登记」。

判据（任一条不过即 exit 1）：
  1. `_改动.tsv` 六列：章 段 原词 正词 类型 依据；
     末尾有覆盖行 `# 逐段对照 1–N 章 M 段（正文）`，M == 正文段数；
  2. 每行类型只能是 用户给过／写法归一／顺句／书面化；依据写到句（含「第N句」）或写「用户给定」；
  3. 正文里的英文词（含缩写）若在该段 ASR 原句里找不到、也不在任何标黄项里，
     就必须在 `_改动.tsv` 的「正词」列登记，否则算越界。

中文内容词的改动无法可靠自动切词，靠 `_改动.tsv` 的覆盖行 + S9 抽读；本脚本只卡英文词与登记格式。

用法：
    python tools/diff_gate.py --content content.py --judge _判定.tsv \
        --sent _sent_raw.tsv --changes _改动.tsv [--docx 成品.docx]
"""
import argparse
import io
import os
import re
import sys

HDR = ['章', '段', '原词', '正词', '类型', '依据']
COVER = re.compile(r'^#\s*逐段对照.*?(\d+)\s*段')
EVID = re.compile(r'第\s*\d+\s*句|用户给定')
ENG = re.compile(r'[A-Za-z][A-Za-z0-9&./+-]*')
KEEP = re.compile(r'[\u4e00-\u9fffA-Za-z0-9]')


def norm(s):
    return ''.join(ch for ch in s if KEEP.match(ch))


def para_list(content):
    ns = {}
    exec(compile(io.open(content, encoding='utf-8').read(), content, 'exec'), ns)
    out = []
    for ci, (title, items) in enumerate(ns['SECTIONS'], 1):
        seg = 0
        for it in items:
            seg += 1
            out.append((ci, seg, it[1]))
            for s in (it[-1] or []):
                seg += 1
                out.append((ci, seg, s))
    return out, ns


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--content', required=True)
    ap.add_argument('--judge', required=True)
    ap.add_argument('--sent', required=True)
    ap.add_argument('--changes', required=True)
    ap.add_argument('--docx', default='')
    ap.add_argument('--list-cn', action='store_true',
                    help='把中文替换对逐条列出来（只报，不判失败）：拿来当 S8 逐段对照的清单')
    a = ap.parse_args()

    if not os.path.exists(a.changes):
        sys.exit('!! 没有 _改动.tsv：改动没有留痕，S8 视为没做')

    if a.list_cn:
        import difflib
        paras, ns = para_list(a.content)
        judge = {}
        for line in io.open(a.judge, encoding='utf-8').read().split('\n'):
            c = line.split('\t')
            if len(c) < 6:
                continue
            m = re.match(r'第(\d+)章第(\d+)段第(\d+)句$', c[5])
            if m:
                judge[int(c[0])] = (int(m.group(1)), int(m.group(2)))
        sent = {}
        for line in io.open(a.sent, encoding='utf-8').read().split('\n')[1:]:
            c = line.split('\t')
            if len(c) >= 4 and c[0].isdigit():
                sent[int(c[0])] = c[3]
        byseg = {}
        for no, (ci, pi) in judge.items():
            byseg.setdefault((ci, pi), []).append((no, sent.get(no, '')))
        reg = ''
        if os.path.exists(a.changes):
            reg = io.open(a.changes, encoding='utf-8').read()
        print('── 中文替换对（逐条判断：登记过／水词／该标黄）──')
        n = 0
        for ci, pi, body in paras:
            items = sorted(byseg.get((ci, pi), []))
            src = norm(''.join(x[1] for x in items))
            dst = norm(body)
            if not src:
                continue
            for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, src, dst, autojunk=False).get_opcodes():
                if tag != 'replace' or i2 - i1 < 2 or j2 - j1 < 2:
                    continue
                old_, new_ = src[i1:i2], dst[j1:j2]
                n += 1
                mark = '登记' if old_ in reg else '  ?  '
                print('  [%s] %d-%d  %s → %s' % (mark, ci, pi, old_, new_))
        print('  合计 %d 对（标「?」的一律要处理：登记进 _改动.tsv 或原字标黄）' % n)

    paras, ns = para_list(a.content)
    # (章,段) -> 原句
    seg2raw = {}
    for line in io.open(a.judge, encoding='utf-8').read().split('\n')[1:]:
        if not line.strip():
            continue
        c = line.split('\t')
        m = re.match(r'第(\d+)章第(\d+)段第(\d+)句', c[5])
        if m:
            seg2raw.setdefault((int(m.group(1)), int(m.group(2))), []).append(c[3])

    rows, cover = [], None
    for line in io.open(a.changes, encoding='utf-8').read().split('\n'):
        if not line.strip():
            continue
        if line.startswith('#'):
            if line.startswith('# 逐段对照'):
                cover = line.strip()
            continue
        rows.append([x.strip() for x in line.split('\t')])

    bad = []
    if not rows or rows[0][:6] != HDR:
        bad.append('表头不是六列：%s' % (rows[0] if rows else '空'))
        rows = rows[1:]
    else:
        rows = rows[1:]

    if not cover:
        bad.append('末尾没有覆盖行「# 逐段对照 1–N 章 M 段（正文）」')
    else:
        m = COVER.search(cover)
        if not m:
            bad.append('覆盖行读不出段数：%s' % cover)
        elif int(m.group(1)) != len(paras):
            bad.append('覆盖行写 %s 段，正文实际 %d 段' % (m.group(1), len(paras)))

    positives = set()
    for i, c in enumerate(rows, 2):
        if len(c) < 6:
            bad.append('第%d行不足六列' % i)
            continue
        ch, seg, old, new, typ, ev = c[:6]
        if typ not in ('用户给过', '写法归一', '顺句', '书面化'):
            bad.append('第%d行类型不合法：%s' % (i, typ))
        if not EVID.search(ev):
            bad.append('第%d行依据没写到句：%s' % (i, ev[:24]))
        if not old or not new:
            bad.append('第%d行原词/正词为空' % i)
        if new:
            positives.add(new.lower())

    hl = [w[:w.index('（')].lower() for w in (ns.get('HILITE') or []) if '（' in w]
    for ch, seg, body in paras:
        raw = norm(''.join(seg2raw.get((ch, seg), []))).lower()
        b = body.lower()
        for tok in set(ENG.findall(b)):
            lo = tok.lower()
            if lo in raw or lo in positives:
                continue
            if any(lo in h for h in hl):
                continue
            bad.append('第%d章第%d段英文词「%s」原句没有、也没登记/标黄' % (ch, seg, tok))

    if bad:
        print('!! 改动闸门未过（%d 条）：' % len(bad))
        for x in bad[:40]:
            print('  -', x)
        sys.exit(1)
    print('改动闸门通过：登记 %d 条，英文词全部有出处，%s' % (len(rows), cover))


if __name__ == '__main__':
    main()

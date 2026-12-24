# -*- coding: utf-8 -*-
"""待判表处置沿用：正文只改了几段，重扫出来的待判表不必整张重判。

用法：
    python tools/disp_sync.py --old _s6_待判.tsv --new _todo/_s6_待判_新.tsv \
        [--out _s6_待判.tsv] [--text-col 句子]

做法：
  * 键：两表都有的列名，按 章/段/句/规则/组号/方向/句号 取交集（没有就用前两列）；
  * 文本列：句子／段首句／原句／正文／原话（用于判断「这一条到底变没变」）；
  * 新表某行与旧表同键且文本一致、旧处置有效（放行/补/标黄/已核/过）→ 原样沿用处置与理由；
  * 同键但文本变了 → 处置清空，理由写「原判针对旧文本…（本句已改，需重判）」，计入「需重判」；
  * 新表新增的键 → 空处置，计入「新增」；旧表有、新表没有的 → 计入「消失」。
输出仍是新表原列（缺 处置/理由 列时自动补），可直接交给各 --gate / --strict 工具读。
"""
import argparse
import io
import os
import sys

VALID = ('放行', '补', '标黄', '已核', '过')
KEY_CAND = ('章', '段', '句', '规则', '组号', '方向', '句号')
TEXT_CAND = ('句子', '段首句', '原句', '正文', '原话', '文本')


def read_tsv(path):
    lines = io.open(path, encoding='utf-8-sig').read().replace('\r\n', '\n').splitlines()
    rows = [l.split('\t') for l in lines if l.strip()]
    return rows[0] if rows else [], rows[1:]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--old', required=True, help='已填过处置的旧表')
    ap.add_argument('--new', required=True, help='刚扫出来的新表')
    ap.add_argument('--out', default='', help='输出（默认写回 --old）')
    ap.add_argument('--text-col', default='', help='变化判定用哪一列（默认自动找）')
    a = ap.parse_args()

    if not os.path.exists(a.old):
        sys.exit('!! 没有旧表：%s' % a.old)
    if not os.path.exists(a.new):
        sys.exit('!! 没有新表：%s' % a.new)

    oh, orows = read_tsv(a.old)
    nh, nrows = read_tsv(a.new)
    for col in ('处置',):
        if col not in nh:
            nh.append(col)
            nrows = [r + [''] for r in nrows]
    why_col = '理由' if '理由' in nh else ('依据' if '依据' in nh else None)
    if why_col is None:
        nh.append('理由')
        why_col = '理由'
        nrows = [r + [''] for r in nrows]

    oi = {}
    for i, name in enumerate(oh):
        oi.setdefault(name, i)
    ni = {}
    for i, name in enumerate(nh):
        ni.setdefault(name, i)
    if '处置' not in oi or (why_col not in oi and '理由' not in oi and '依据' not in oi):
        sys.exit('!! 旧表里找不到「处置」或「理由/依据」列：%s' % oh)
    o_why = oi.get('理由', oi.get('依据'))

    keys = [k for k in KEY_CAND if k in oi and k in ni]
    if not keys:
        keys = oh[:2] if all(c in ni for c in oh[:2]) else []
    if not keys:
        sys.exit('!! 两张表没有可用的公共键列：%s / %s' % (oh, nh))
    tcol = a.text_col or next((t for t in TEXT_CAND if t in oi and t in ni), '')

    old = {}
    for r in orows:
        r = (r + [''] * len(oh))[:len(oh)]
        k = tuple(r[oi[c]].strip() for c in keys)
        old[k] = (r[oi['处置']].strip(), r[o_why].strip(), r[oi[tcol]].strip() if tcol else '')

    kept = changed = added = 0
    out = [nh]
    for r in nrows:
        r = (r + [''] * len(nh))[:len(nh)]
        k = tuple(r[ni[c]].strip() for c in keys)
        if k in old:
            od, ow, ot = old[k]
            nt = r[ni[tcol]].strip() if tcol else ''
            if od in VALID and ow and (not tcol or ot == nt):
                r[ni['处置']] = od
                r[ni[why_col]] = ow
                kept += 1
            else:
                r[ni['处置']] = ''
                r[ni[why_col]] = ('原判「%s」针对旧文本：%s（本句已改，需重判）'
                                  % (od or '空', ow[:70])) if od else ''
                changed += 1
        else:
            r[ni['处置']] = ''
            r[ni[why_col]] = ''
            added += 1
        out.append(r)
    gone = len(set(old) - {tuple((r + [''] * len(nh))[ni[c]].strip() for c in keys) for r in nrows})

    outp = a.out or a.old
    with io.open(outp, 'w', encoding='utf-8', newline='\n') as f:
        for r in out:
            f.write('\t'.join(r) + '\n')
    print('键 %s ｜ 文本列 %s ｜ 沿用 %d ｜ 文本已改需重判 %d ｜ 新增 %d ｜ 消失 %d → %s'
          % ('+'.join(keys), tcol or '（无）', kept, changed, added, gone, outp))
    if changed or added:
        print('待重判的行已在处置列留空、理由列带旧判，按新文本读过再填。')


if __name__ == '__main__':
    main()

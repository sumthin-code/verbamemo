# -*- coding: utf-8 -*-
"""逐句对读台账：保真的唯一判据是「原句与它落进去的正文段并排读过」。

机械工具只做定位灯（水词、重复、段号、形式），不宣称保真。
本工具把每句成文专家原话和对应正文段并排摆出来，判定与依据必须由人逐句填。
只有全部填完、且没有「漏」未处置，才允许交付。

用法：
    python tools/pair_review.py content.py _工作记录.tsv --build
    python tools/pair_review.py _逐句对照.tsv --gate
    python tools/pair_review.py _逐句对照.tsv --show 0 25

台账列序：句号｜时间｜原话｜去处｜正文段全文｜判定｜依据
判定只写：过 / 漏已补 / 略去不进正文（仅用于工作表标为略去的行）。
依据写这句里的关键事实在正文哪一处，不写「已核对」这种空话。
"""
import argparse
import importlib.util
import io
import re

WHERE = re.compile(r'第(\d+)章第(\d+)段第(\d+)句')
HEAD = '句号\t时间\t原话\t去处\t正文段全文\t判定\t依据'


def load_body(path):
    spec = importlib.util.spec_from_file_location('_pr_content', path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    out = {}
    for ci, (_, items) in enumerate(m.SECTIONS, 1):
        seg = 0
        for _, text, subs in items:
            for t in [text] + list(subs or []):
                seg += 1
                out[(ci, seg)] = t
    return out


def build(content, judge, out):
    body = load_body(content)
    rows = []
    for line in io.open(judge, encoding='utf-8'):
        c = line.rstrip('\n').split('\t')
        if len(c) < 6 or not c[0].strip().isdigit():
            continue
        if c[2].strip() not in ('专家', '目标人', '被访者'):
            continue
        mm = WHERE.search(c[5])
        if not mm:
            continue
        key = (int(mm.group(1)), int(mm.group(2)))
        rows.append([c[0], c[1], c[3], c[5], body.get(key, ''), '', ''])
    with io.open(out, 'w', encoding='utf-8', newline='') as f:
        f.write(HEAD + '\n')
        for r in rows:
            f.write('\t'.join(r) + '\n')
    print('写出 %d 对（句号｜时间｜原话｜去处｜正文段全文），判定与依据待逐句填' % len(rows))
    return rows


def check(path, gate):
    rows = [l.rstrip('\n').split('\t') for l in io.open(path, encoding='utf-8') if l.strip()][1:]
    bad = []
    for r in rows:
        r = (r + [''] * 7)[:7]
        if r[5] not in ('过', '漏已补', '略去不进正文'):
            bad.append((r[0], '判定未填或写法不对'))
        elif len(r[6].strip()) < 6:
            bad.append((r[0], '依据没写关键事实落在哪'))
    print('对读 %d 对｜未处置 %d' % (len(rows), len(bad)))
    for no, why in bad[:20]:
        print('  句%s：%s' % (no, why))
    if bad:
        print('!! 逐句对读未完成；机械工具报 0 不能替代人读')
        if gate:
            raise SystemExit(1)
    else:
        print('逐句对读通过')


def show(path, start, count):
    rows = [l.rstrip('\n').split('\t') for l in io.open(path, encoding='utf-8') if l.strip()][1:]
    for r in rows[start:start+count]:
        print('--- 句%s %s ｜ %s' % (r[0], r[1], r[3]))
        print('原：' + r[2])
        print('文：' + r[4])
        print('判：%s ｜ %s' % (r[5] if len(r) > 5 else '', r[6] if len(r) > 6 else ''))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('a')
    ap.add_argument('b', nargs='?')
    ap.add_argument('--build', action='store_true')
    ap.add_argument('--gate', action='store_true')
    ap.add_argument('--show', nargs=2, type=int, metavar=('START', 'COUNT'))
    a = ap.parse_args()
    if a.build:
        build(a.a, a.b, '逐句对读台账.tsv')
    elif a.show:
        show(a.a, a.show[0], a.show[1])
    else:
        check(a.a, a.gate)


if __name__ == '__main__':
    main()

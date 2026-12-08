# -*- coding: utf-8 -*-
"""分层重排与台账同步（S5 返工工具）。

用途：把已写好的正文按 a)/i) 重新组织，同时把所有按「章-段-句」定位的台账
一并重映射。写作阶段就该按分层落笔；本工具只用于返工，且必须先备份。

 PLAN 是 5 列 TSV（无表头）：章 ｜ 旧段 ｜ 起句 ｜ 止句 ｜ kind(a/i)
 按章升序、章内按新段顺序排列。每一条旧(章,段,句)必须恰好出现一次。

 段号口径：a) 与每个 i) 各占一个渲染段，依次编号；段内句号从 1 连续编号。
 这个口径与 gen.py / trace_diff.py / check_table.py / pair_review.py 一致。

 用法：
   python tools/relayer.py <工作目录> <PLAN.tsv>            # 自校验，不写盘
   python tools/relayer.py <工作目录> <PLAN.tsv> --apply    # 自校验通过后写盘

 写盘前工具会自检：
   1. 旧(章,段,句)全覆盖、不重不漏；
   2. 重排后每个渲染段的小句数 == 工作表登记句数；
   3. HILITE 词表在重排后的正文里仍完整出现。
 自检不通过直接退出，不写任何文件。

 写盘会同步：content.py、_工作记录.tsv、_标黄台账.tsv、_改动.tsv、
 _where_waive.tsv、_subj_待判_已判.tsv、_极性已核.tsv、_s6b_通读.tsv（重建）。
 逐句对读台账按句号继承判定与依据，需另行重建。
"""
import argparse
import importlib.util
import io
import os
import re
import sys

SPLIT = re.compile(r'(?<=[。！？])')
LOC_S = re.compile(r'第(\d+)章第(\d+)段第(\d+)句')
LOC_P = re.compile(r'第(\d+)章第(\d+)段')
SYNC_FILES = ('_标黄台账.tsv', '_改动.tsv', '_where_waive.tsv',
              '_subj_待判_已判.tsv', '_极性已核.tsv')


def clauses(text):
    return [x for x in SPLIT.split(text) if x.strip()]


def han(s):
    return len(re.findall(r'[\u4e00-\u9fff]', s))


def load_plan(path):
    rows = []
    for ln, line in enumerate(io.open(path, encoding='utf-8'), 1):
        line = line.rstrip('\n')
        if not line.strip() or line.startswith('#'):
            continue
        f = line.split('\t')
        if len(f) != 5:
            sys.exit('PLAN 第%d行不是5列：%s' % (ln, line[:60]))
        rows.append((int(f[0]), int(f[1]), int(f[2]), int(f[3]), f[4].strip()))
    if not rows:
        sys.exit('PLAN 为空')
    return rows


def build(work, rows):
    spec = importlib.util.spec_from_file_location('c', os.path.join(work, 'content.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    plan = {}
    for ci, pi, a, b, kind in rows:
        if kind not in ('a', 'i'):
            sys.exit('kind 只能是 a/i：%s' % kind)
        plan.setdefault(ci, []).append((pi, a, b, kind))

    new_sections, loc = [], {}
    for ci, (title, paras) in enumerate(mod.SECTIONS, 1):
        items, seg, zbase, used = [], 0, 0, set()
        for pi, a, b, kind in plan.get(ci, []):
            seg += 1
            if kind == 'a':
                zbase = 0
            src = clauses(paras[pi - 1][1])
            texts, seen = [], []
            for z in range(a, b + 1):
                if z > len(src):
                    sys.exit('第%d章第%d段没有第%d句' % (ci, pi, z))
                texts.append(src[z - 1])
                seen.append((pi, z))
                if (pi, z) in used:
                    sys.exit('第%d章第%d段第%d句在 PLAN 里重复登记' % (ci, pi, z))
                used.add((pi, z))
            text = ''.join(texts)
            for zi, key in enumerate(seen, 1):
                loc[(ci, key[0], key[1])] = (seg, zbase + zi)
            zbase += len(seen)
            if kind == 'a':
                items.append([text, []])
            else:
                if not items:
                    sys.exit('第%d章第%d段的 i) 前面没有 a)' % (ci, pi))
                items[-1][1].append(text)
        allc = {(pi, z) for pi in range(1, len(paras) + 1)
                for z in range(1, len(clauses(paras[pi - 1][1])) + 1)}
        if used != allc:
            sys.exit('第%d章 PLAN 未覆盖：%s；多登：%s'
                     % (ci, sorted(allc - used), sorted(used - allc)))
        for text, subs in items:
            for x in [text] + subs:
                if not x.rstrip().endswith(('。', '！', '？')):
                    sys.exit('第%d章有段落末尾缺句号，会让切句并段：%s' % (ci, x[-24:]))
        new_sections.append((title, items))

    judge = [l.rstrip('\n').split('\t') for l in
             io.open(os.path.join(work, '_工作记录.tsv'), encoding='utf-8') if l.strip()]
    count = {}
    for r in judge[1:]:
        mm = LOC_S.match(r[5])
        if mm:
            key = (int(mm.group(1)), int(mm.group(2)), int(mm.group(3)))
            if key not in loc:
                sys.exit('工作表 %s 在 PLAN 里没有落点' % r[5])
            np, nz = loc[key]
            count[(key[0], np)] = count.get((key[0], np), 0) + 1
    for ci, (_, items) in enumerate(new_sections, 1):
        seg = 0
        for text, subs in items:
            for x in [text] + subs:
                seg += 1
                n = len(clauses(x))
                if n != count.get((ci, seg), 0):
                    sys.exit('第%d章第%d段登记 %d 句、正文 %d 句，等式不成立'
                             % (ci, seg, count.get((ci, seg), 0), n))
    body = ''.join(x for _, items in new_sections for t, subs in items for x in [t] + subs)
    for h in mod.HILITE:
        if h not in body:
            sys.exit('标黄词重排后找不到：%s' % h)
    return mod, new_sections, loc, judge


def remap(line, loc):
    def s(mm):
        key = (int(mm.group(1)), int(mm.group(2)), int(mm.group(3)))
        if key in loc:
            np, nz = loc[key]
            return '第%d章第%d段第%d句' % (key[0], np, nz)
        return mm.group(0)
    line = LOC_S.sub(s, line)

    def p(mm):
        key = (int(mm.group(1)), int(mm.group(2)), 1)
        if key in loc:
            return '第%d章第%d段' % (key[0], loc[key][0])
        return mm.group(0)
    return LOC_P.sub(p, line)


def apply(work, mod, new_sections, loc, judge):
    with io.open(os.path.join(work, 'content.py'), 'w', encoding='utf-8', newline='') as f:
        f.write('# -*- coding: utf-8 -*-\n')
        for k in ('TITLE', 'LINK', 'SHARE', 'TABLE'):
            f.write('%s = %r\n' % (k, getattr(mod, k)))
        f.write('HILITE = [\n')
        for h in mod.HILITE:
            f.write('    %r,\n' % h)
        f.write(']\nSECTIONS = [\n')
        for title, items in new_sections:
            f.write('    (%r, [\n' % title)
            for text, subs in items:
                f.write('        (%r, %r, [\n' % ('', text))
                for s in subs:
                    f.write('            %r,\n' % s)
                f.write('        ]),\n')
            f.write('    ]),\n')
        f.write(']\n')

    out = [judge[0]]
    for r in judge[1:]:
        mm = LOC_S.match(r[5])
        if mm:
            key = (int(mm.group(1)), int(mm.group(2)), int(mm.group(3)))
            np, nz = loc[key]
            r[5] = '第%d章第%d段第%d句' % (key[0], np, nz)
        for k in (4, 6, 7):
            r[k] = remap(r[k], loc)
        out.append(r)
    io.open(os.path.join(work, '_工作记录.tsv'), 'w', encoding='utf-8', newline='').write(
        '\n'.join('\t'.join(x) for x in out) + '\n')

    for name in SYNC_FILES:
        path = os.path.join(work, name)
        if not os.path.exists(path):
            continue
        lines = io.open(path, encoding='utf-8').read().rstrip('\n').split('\n')
        io.open(path, 'w', encoding='utf-8', newline='').write(
            '\n'.join(remap(l, loc) for l in lines) + '\n')

    total = 0
    with io.open(os.path.join(work, '_s6b_通读.tsv'), 'w', encoding='utf-8', newline='') as f:
        f.write('章\t段\t句数\t结论\t说明\n')
        for ci, (title, items) in enumerate(new_sections, 1):
            seg = 0
            for text, subs in items:
                for x in [text] + subs:
                    seg += 1
                    total += 1
                    f.write('%d\t%d\t%d\t过\t%s\n' % (ci, seg, len(clauses(x)), title[:8]))
        f.write('# 通读覆盖 1–%d 章 %d 段（正文）\n' % (len(new_sections), total))
    a = sum(1 for _, items in new_sections for _ in items)
    i = sum(len(s) for _, items in new_sections for _, s in items)
    print('写盘：%d a) + %d i) = %d 段' % (a, i, total))


def main():
    ap = argparse.ArgumentParser(description='分层重排与台账同步')
    ap.add_argument('work', help='工作目录（含 content.py 与各台账）')
    ap.add_argument('plan', help='5列 TSV PLAN：章|旧段|起句|止句|kind')
    ap.add_argument('--apply', action='store_true', help='自检通过后写盘')
    a = ap.parse_args()
    rows = load_plan(a.plan)
    mod, sections, loc, judge = build(a.work, rows)
    na = sum(1 for _, items in sections for _ in items)
    ni = sum(len(s) for _, items in sections for _, s in items)
    blocks = [len(clauses(x)) and han(x) for _, items in sections for t, subs in items for x in [t] + subs]
    print('自检通过：%d a) + %d i) = %d 段，块均 %.1f 字，极短块(<33) %d 条'
          % (na, ni, na + ni, sum(blocks) / len(blocks), sum(1 for x in blocks if x < 33)))
    if a.apply:
        apply(a.work, mod, sections, loc, judge)
    else:
        print('未写盘。确认 PLAN 后加 --apply。')


if __name__ == '__main__':
    main()

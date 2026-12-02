# -*- coding: utf-8 -*-
"""trace_diff.py —— 生成核对表的「删改痕迹」列（S10）

为什么
    核对表左列是一段正文、右列是合成它的几行原句。不加痕迹，用户只看到
    左右字数不一样，得自己逐字猜哪句被删了什么。SKILL S10 要求右列每句后面
    用灰色小字标「（删改：然后／所谓的叫）」，但一直靠临时脚本手搓。

怎么算
    工作表「第X章第Y段第Z句」的 Z 就是正文里第 Z 个小句。逐句把原话与它
    对应的那个正文小句做 diff，改动只归这一句：既不跨句错位，也不会把
    整段拼成一长串不可读的碎片。

用法
    python tools/trace_diff.py content.py _判定.tsv -o _痕迹.tsv
    # 列：句号｜删改内容｜类型    类型 ∈ 删／改／整句未用
"""
import argparse
import difflib
import io
import os
import re
import sys

KEEP = re.compile(r'[\u4e00-\u9fffA-Za-z0-9]')
NOTE = re.compile(r'（(?:\d{1,3}:\d{2}(?::\d{2})?|(?:不确定|原话如此|转录可疑)，(?:录音 )?\d{1,3}:\d{2} 处|录音作「[^」]*」，\d{1,3}:\d{2} 处)）')
WHERE = re.compile(r'第\s*(\d+)\s*章第\s*(\d+)\s*段第\s*(\d+)\s*句')


def norm(s):
    # 标黄括注（原话如此，录音 07:58 处）不是正文，留着会把「左右对应」算错
    return ''.join(ch for ch in NOTE.sub('', s or '') if KEEP.match(ch))


def load_paras(path):
    ns = {}
    exec(compile(io.open(path, encoding='utf-8').read(), path, 'exec'), ns)
    paras = {}
    for ci, (title, blocks) in enumerate(ns['SECTIONS'], 1):
        pi = 0
        for it in blocks:
            body, subs = it[-2], it[-1]
            pi += 1
            paras[(ci, pi)] = body
            for s in subs or []:
                pi += 1
                paras[(ci, pi)] = s
    return paras


def load_judge(path):
    """句号 -> (章, 段, 句, 原句)"""
    rows = {}
    for line in io.open(path, encoding='utf-8'):
        if not line.strip():
            continue
        c = line.rstrip('\n').split('\t')
        if c[0] in ('句号', '序号', '行号'):
            continue
        while len(c) < 6:
            c.append('')
        m = WHERE.search(c[5])
        if not m:
            continue
        rows[int(c[0])] = (int(m.group(1)), int(m.group(2)), int(m.group(3)), c[3])
    return rows


def split_change(a, b):
    """把 replace 的 (原, 新) 压成「删了什么／改成了什么」"""
    p = os.path.commonprefix([a, b])
    a2, b2 = a[len(p):], b[len(p):]
    s = 0
    while s < len(a2) and s < len(b2) and a2[-1 - s] == b2[-1 - s]:
        s += 1
    a3 = a2[:len(a2) - s] if s else a2
    b3 = b2[:len(b2) - s] if s else b2
    if a3 and b3:
        return '%s→%s' % (a3, b3)
    return a3 or b3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('content')
    ap.add_argument('judge')
    ap.add_argument('-o', '--out', required=True)
    a = ap.parse_args()

    paras = load_paras(a.content)
    judge = load_judge(a.judge)

    groups = {}
    for no, (ci, pi, si, text) in judge.items():
        groups.setdefault((ci, pi), []).append((si, no, text))

    out, warn = [], []
    for loc, items in sorted(groups.items()):
        body = paras.get(loc)
        if body is None:
            warn.append('正文缺 %s，工作表有 %d 句' % (loc, len(items)))
            continue
        sents = [x for x in re.split(r'(?<=[。？！])', body) if norm(x)]
        for si, no, text in sorted(items):
            if 1 <= si <= len(sents):
                target = sents[si - 1]
            else:
                warn.append('句%d 登记第%d句，但正文第%d段只有%d个小句'
                            % (no, si, loc[1], len(sents)))
                target = body          # 登记不对应时退回整段，至少不丢改动
            # 小句数对得上才逐小句 diff；对不上（短应答展开／合句）则整句一次 diff
            clauses = [x for x in re.split(r'(?<=[。？！])', text) if norm(x)]
            bclauses = [x for x in re.split(r'(?<=[。？！])', target) if norm(x)]
            aligned = len(clauses) == len(bclauses)
            pairs = [(sub, cl, bclauses[sub - 1]) for sub, cl in enumerate(clauses, 1)] \
                if aligned else [(1, text, target)]
            for sub, cl, bt in pairs:
                A, B = norm(cl), norm(bt)
                if A == B:
                    continue
                sm = difflib.SequenceMatcher(None, A, B, autojunk=False)
                ops = []
                for tag, i1, i2, j1, j2 in sm.get_opcodes():
                    if tag == 'equal':
                        continue
                    if tag == 'delete':
                        piece = A[i1:i2]
                        if piece:
                            ops.append('删：' + piece)
                    elif tag == 'insert':
                        piece = B[j1:j2]
                        if piece:
                            ops.append('补：' + piece)
                    else:
                        a3, b3 = A[i1:i2], B[j1:j2]
                        if a3 and b3:
                            ops.append('改：%s→%s' % (a3, b3))
                        elif a3:
                            ops.append('删：' + a3)
                        elif b3:
                            ops.append('补：' + b3)
                if ops:
                    out.append('%d-%d\t%s\t删改'
                               % (no, sub, ' ／ '.join(ops)))

    seen, uniq = set(), []
    for line in out:
        k = line.split('\t')[0]
        if k in seen:
            continue
        seen.add(k)
        uniq.append(line)

    io.open(a.out, 'w', encoding='utf-8').write(
        '句号\t删改内容\t类型\n' + '\n'.join(uniq) + '\n')
    print('痕迹 %d 条 → %s' % (len(uniq), a.out))
    for w in warn:
        print('  警告', w)


if __name__ == '__main__':
    main()

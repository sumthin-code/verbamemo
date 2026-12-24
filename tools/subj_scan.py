#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""subj_scan.py — 段首无主语扫描

ref_scan 只认代词（他/这个/这块），s6_scan 只认段首代词；
中文里更常见的是**主语干脆没写**：
    「做不了，项目转向了」「封锁这不是这个风险」「当时把这个事过于复杂化了」
两个工具都放行，读者在段首找不到「谁」。

段内省略主语是中文常态，不算错；本脚本只查**每个段落的第一句**
（a) 正文一段、i) 子条各算一段），判据两条同时成立才报：
    1. 该句整句没有出现人称／专名／机构（我们、他、专家、团队、公司…）；
    2. 首字不是名词性成分（人、团队、方案、芯片、客户…）。
首字是「开发」「交付」这类兼类词时按名词放过，避免误伤。

用法：
    python subj_scan.py content.py
    python subj_scan.py content.py --out ./_subj_待判.tsv
    python subj_scan.py content.py --gate      # 有候选即退出码 1

另查**单句短段**（整段只有一句、汉字 ≤32）：短答离开问句最容易缺主语、缺宾语，
或把「这个场景」「属于小众需求」这类承前指代照搬进正文。候选不自动判错，
逐条读一遍：读得通的写「放行」，缺的补出问句里的主语或宾语（处置写「补」）。
边界：抓不到「有主语但指代不明」（ref_scan 的活）；
抓不到段中后半句突然换主语（S6b 逐段对读的活）。
"""
import argparse
import io
import os
import re
import sys

SUBJ = ['我们', '他们', '她们', '它们', '咱们', '大家', '人家', '各位',
        '我', '你', '他', '她', '它', '专家', '团队', '公司', '客户', '老板',
        '领导', '员工', '同事', '人力']

# 首字是这些 → 视为名词性主语，放过。
NOUN_HEAD = tuple('人团公客老专芯技方产市成时规架软硬风问需交开验管能口项资部系平厂商'
                  '我他她它这那其每各该本上述前此零件条句话事点面边里内外中间上下左右'
                  '新目方性品德力法度')

# 时间/范围状语起头时，先剥再判。
LEAD = ('当时', '后来', '现在', '最后', '本来', '最开始', '一开始', '目前',
        '另外', '但是', '而且', '所以', '不过', '可是', '因此', '至于', '同时')

SENT = re.compile(r'[^。！？；]+[。！？；]?')


def han(t):
    return len(re.findall(r'[\u4e00-\u9fff]', t))


def first_sent(text):
    for s in SENT.findall(text):
        s = s.strip()
        if han(s) >= 5:
            return s
    return ''


def judge(s):
    if not s:
        return None
    if any(w in s for w in SUBJ):
        return None
    core = s
    for w in LEAD:
        if core.startswith(w):
            core = core[len(w):].lstrip('，、 ')
            break
    if not core:
        return None
    if core[0] in NOUN_HEAD:
        return None
    return '段首句整句无主语'


def sentence_count(t):
    return len([x for x in re.split(r'[。！？]', t or '') if x.strip()])


def scan(content_path):
    ns = {}
    with io.open(content_path, encoding='utf-8') as fh:
        exec(compile(fh.read(), content_path, 'exec'), ns)
    rows = []
    for ci, (title, items) in enumerate(ns['SECTIONS'], 1):
        seg = 0
        for it in items:
            seg += 1
            for t in [it[1]] + list(it[-1] or []):
                if t != it[1]:
                    seg += 1
                why = judge(first_sent(t))
                if not why and sentence_count(t) == 1 and han(t) <= 32:
                    why = '单句短段，核对是否缺主语/宾语或承前指代'
                if why:
                    rows.append((ci, seg, first_sent(t), why))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('content')
    ap.add_argument('--out', default='./_subj_待判.tsv')
    ap.add_argument('--gate', action='store_true')
    a = ap.parse_args()
    rows = scan(a.content)
    out = ['章\t段\t提示\t段首句']
    for ci, seg, s, why in rows:
        out.append('%d\t%d\t%s\t%s' % (ci, seg, why, s))
    io.open(a.out, 'w', encoding='utf-8', newline='\n').write('\n'.join(out) + '\n')
    print('段首无主语 %d 条 -> %s' % (len(rows), a.out))
    for ci, seg, s, why in rows:
        print('  %d-%d %s' % (ci, seg, s[:60]))

    pending = rows
    ledger = os.path.join(os.path.dirname(os.path.abspath(a.out)), '_subj_待判_已判.tsv')
    if os.path.exists(ledger):
        done = set()
        for line in io.open(ledger, encoding='utf-8').read().splitlines()[1:]:
            f = line.split('\t')
            if len(f) >= 6 and f[4].strip() in ('补', '放行') and f[5].strip():
                done.add((f[0].strip(), f[1].strip()))
        pending = [r for r in rows if (str(r[0]), str(r[1])) not in done]
        print('已人工判定 %d 条，未处置 %d 条' % (len(rows) - len(pending), len(pending)))
    if a.gate and pending:
        sys.exit(1)


if __name__ == '__main__':
    main()

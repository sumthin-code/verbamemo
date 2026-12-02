#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""段首指代检查：找出以应答词开头的段落，并列出它承接的那句访谈方问话。

用户第 43/44 单反复提的同一个问题：「我觉得是的」这种段首，读者不知道"是的"指什么。
管用的做法是把上一句问句的核心词压进答句（问「算是一个主动的选择吗？还是延伸？」→
答「我觉得算是主动选择，也是一种延伸」）。

用法：
    python tools/ref_lead.py content.py _ledger/<公司>/_整理稿.tsv _ledger/<公司>/_map.json

输出每处以应答词开头的段，附「上一句访谈方说了什么」，逐条判断要不要补。
"""
import io
import json
import re
import sys

# 段首应答词：命中即报。按长度从长到短匹配，避免「是的」吃掉「是这样子的」。
LEAD = [
    '我觉得是这样', '我觉得是的', '我觉得是', '我觉得',
    '是这样子的', '是这样的',
    '也不是', '那也没有',
    '是的', '对啊', '对的', '对，', '对。', '对 ',
    '不是，', '没有，', '还好', '明白',
]

HAN = re.compile(r'[\u4e00-\u9fff]')


def first_clause(text, n=28):
    m = re.match(r'\s*(.*?)[。？！]', text)
    s = m.group(1) if m else text
    return s[:n]


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(1)
    content, sent_path, map_path = sys.argv[1:4]

    ns = {}
    exec(compile(io.open(content, encoding='utf-8').read(), 'c', 'exec'), ns)
    rg = [l.rstrip('\n').split('\t')
          for l in io.open(sent_path, encoding='utf-8')][1:]
    txt = {int(r[0]): r[3] for r in rg}
    role = {int(r[0]): r[2] for r in rg}
    mp = json.load(io.open(map_path, encoding='utf-8'))

    # 展开成 45 段（a 与 i 都算一段），顺序与 _map.json 一致
    segs = []
    for t, its in ns['SECTIONS']:
        ch = ns['SECTIONS'].index((t, its)) + 1
        for l, b, ss in its:
            segs.append(('a', ch, t, b))
            for s in ss:
                segs.append(('i', ch, t, s))

    hits = []
    for k, (kind, ch, title, body) in enumerate(segs):
        if not body:
            continue
        head = body.lstrip()
        word = next((w for w in LEAD if head.startswith(w)), None)
        if not word:
            continue
        first = HAN.search(head)
        if first and first.start() > 0:
            continue  # 「对产品的理解」这类不是应答
        # 「我觉得王老师…」是完整判断，不是应答；「我觉得算是…」才是
        if word == '我觉得' and re.match(
                r'我觉得(王老师|老师|这个|那个|他|她|团队|课题组|王)', head):
            continue
        # 往前找最近的访谈方句
        prev = ''
        if k < len(mp):
            lo = min(mp[k][2]) if mp[k][2] else None
            if lo:
                for n in range(lo - 1, 0, -1):
                    if role.get(n) != '专家':
                        prev = txt.get(n, '')
                        break
        hits.append((k + 1, ch, title, kind, word, first_clause(body), prev))

    if not hits:
        print('段首指代：0 处待查')
        return
    print('段首指代待查 %d 处（以应答词开头，检查有没有把问句的核心词补进来）\n' % len(hits))
    for seg, ch, title, kind, word, body, prev in hits:
        print('段%d（第%d章 %s｜%s）以「%s」开头' % (seg, ch, title, kind, word))
        print('   正文：%s…' % body)
        if prev:
            print('   上一句访谈方：%s…' % prev[:60])
        print()


if __name__ == '__main__':
    main()

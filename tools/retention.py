#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""保留度：正文汉字 ÷ 专家原话汉字。

用法
----
    python tools/retention.py content.py _ledger/<公司>/_工作记录.tsv
    python tools/retention.py content.py _ledger/<公司>/_工作记录.tsv --gate --line 0.70

口径
----
- 正文汉字：content.py 里 SECTIONS 全部段落的汉字数，**a) 正文与 i) 子条都算**，不含章标题，不含数字与标点。
- 专家原话：工作记录里角色为「专家」的原话汉字，访谈方与旁场不计入分母。
- 这条线是防概括的：正文把几句原话熔成一句概括时，句级去向仍然对得上，
  只有按汉字算才看得出来。低于线不是硬错，是要回去把被熔掉的细节按原话展开。

判定
----
--gate 时低于线 exit 1；不带 --gate 只打印读数。
工作记录可带表头，列序为 句号｜时间｜角色｜原话｜处理动作｜去处｜问答组｜依据。
"""
import argparse
import importlib.util
import os
import re
import sys

HAN = re.compile(r'[\u4e00-\u9fff]')


def han(s):
    return len(HAN.findall(s))


def load_sections(path):
    spec = importlib.util.spec_from_file_location('_content', path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.SECTIONS


def body_han(sections):
    return sum(han(t) + sum(han(s) for s in (subs or []))
               for _, paras in sections for _, t, subs in paras)


def expert_han(judge):
    total = 0
    n = 0
    with open(judge, encoding='utf-8') as f:
        for i, line in enumerate(f):
            cols = line.rstrip('\n').split('\t')
            if len(cols) < 4:
                continue
            if i == 0 and not cols[0].strip().isdigit():
                continue
            role = cols[2].strip()
            if role not in ('专家', '目标人', '被访者'):
                continue
            total += han(cols[3])
            n += 1
    return total, n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('content')
    ap.add_argument('judge')
    ap.add_argument('--line', type=float, default=0.70, help='判据线，默认 0.70')
    ap.add_argument('--gate', action='store_true', help='低于线 exit 1')
    a = ap.parse_args()

    for p in (a.content, a.judge):
        if not os.path.exists(p):
            sys.exit('找不到文件：%s' % p)

    body = body_han(load_sections(a.content))
    base, n = expert_han(a.judge)
    if base == 0:
        sys.exit('专家原话汉字为 0，检查工作面第 3 列角色写法')
    rate = body / base
    print('正文汉字 %d ｜ 专家原话汉字 %d（%d 句）｜ 保留度 %.3f ｜ 线 %.2f'
          % (body, base, n, rate, a.line))
    if rate < a.line:
        need = int(round(base * a.line)) - body
        print('!! 低于线，还差 %d 个汉字：回原话把被概括掉的细节按段展开' % need)
        if a.gate:
            sys.exit(1)
    else:
        print('达标（超线 %d 个汉字）' % (body - int(round(base * a.line))))


if __name__ == '__main__':
    main()

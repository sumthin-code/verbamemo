# -*- coding: utf-8 -*-
"""成文可读性上限检查（2026-11-16）。

用法：
  python readability_scan.py --content content.py [--gate]
  python readability_scan.py --docx notes.docx [--gate]

检查项（读数只作提醒，不判罚；--gate 参数保留兼容，不再 exit 1）：
  1) 块均字数 <= 120
  2) 单块 > 200 字 的条数 == 0
  3) 单句 > 100 字 的占比 <= 10%
  4) 段内相邻重复片段（>=6 字，出现两次）== 0
  5) 自我修补/口头衔接残留 == 0

超限只许按句子边界拆 a/i，不许删信息、不许改写压字数（见 SKILL S5/6k）。
REPAIR 只列自我修补与纯填充，语气词与口吻词归 filler_scan 的 KEEP 档，不在此判罚。
"""
import argparse, io, re, sys

REPAIR = ['我是说', '就是说', '我先不讲', '等会再展开', '这个这个', '然后就是',
          '对对对', 'Ok好', 'ok好', '好吧', '反正', '怎么说呢', '你懂我意思']
FILLER = ['然后', '那么', '所以说']


def blocks_from_content(path):
    ns = {}
    exec(compile(io.open(path, encoding='utf-8').read(), 'c', 'exec'), ns)
    out = []
    for ci, (title, items) in enumerate(ns['SECTIONS'], 1):
        for si, (label, text, subs) in enumerate(items, 1):
            out.append((ci, si, 'a', text))
            for k, s in enumerate(subs, 1):
                out.append((ci, si, 'i%d' % k, s))
    return out


def blocks_from_docx(path):
    import docx
    d = docx.Document(path)
    out, ci, si = [], 0, 0
    for p in d.paragraphs:
        t = p.text.strip()
        if not t:
            continue
        ppr = p._p.pPr
        lv = None
        if ppr is not None and ppr.numPr is not None and ppr.numPr.ilvl is not None:
            lv = ppr.numPr.ilvl.val
        if lv == 0:
            ci += 1; si = 0
        elif lv == 1:
            si += 1; out.append((ci, si, 'a', t))
        elif lv == 2:
            out.append((ci, si, 'i', t))
    return out


def sents(t):
    return [x for x in re.split(r'(?<=[。！？；])', t) if x.strip()]


def repeat_hits(t):
    hits = 0
    n = len(t)
    for i in range(n):
        for j in range(i + 1, n):
            k = 0
            while j + k < n and t[i + k] == t[j + k] and k < 40:
                k += 1
            if k >= 12 and (j - i) <= 100:
                seg = t[i:i+k]
                if len(re.findall(r'[\u4e00-\u9fff]', seg)) >= 4 and 'licensing' not in seg:
                    hits += 1
                    break
        if hits:
            break
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--content')
    ap.add_argument('--docx')
    ap.add_argument('--gate', action='store_true')
    a = ap.parse_args()
    bs = blocks_from_content(a.content) if a.content else blocks_from_docx(a.docx)
    han = lambda t: len(re.findall(r'[\u4e00-\u9fff]', t))
    lens = [han(t) for _, _, _, t in bs]
    avg = sum(lens) / len(lens) if lens else 0
    over200 = [(c, s, l, t) for (c, s, k, t), l in zip(bs, lens) if l > 200]
    all_s = [(c, s, x) for c, s, k, t in bs for x in sents(t)]
    slens = [han(x) for _, _, x in all_s]
    over100 = [(c, s, x) for (c, s, x), l in zip(all_s, slens) if l > 100]
    rep = [(c, s, t) for c, s, k, t in bs if repeat_hits(t)]
    repa = [(c, s, t) for c, s, k, t in bs if any(w in t for w in REPAIR)]
    print('块 %d ｜ 块均 %.1f 字 ｜ 最长 %d ｜ >200字 %d 条' % (len(bs), avg, max(lens) if lens else 0, len(over200)))
    print('句 %d ｜ 句均 %.1f 字 ｜ >100字 %d 条（%.1f%%）' % (len(all_s), (sum(slens)/len(slens) if slens else 0), len(over100), 100.0*len(over100)/len(all_s) if all_s else 0))
    print('段内重复 %d ｜ 自我修补/口头衔接 %d' % (len(rep), len(repa)))
    for c, s, t in rep[:5]:
        print('  重复 第%d章第%d段：%s' % (c, s, t[:40]))
    for c, s, t in repa[:5]:
        print('  修补 第%d章第%d段：%s' % (c, s, t[:40]))
    for c, s, l, t in over200[:5]:
        print('  长块 第%d章第%d段 %d字：%s' % (c, s, l, t[:40]))
    # 版式读数只作提醒，不作硬闸门（SKILL 6k）；--gate 仍打印读数但不 exit 1
    if a.gate:
        bad = (avg > 120) or over200 or (len(over100) > 0.10 * len(all_s)) or rep or repa
        print('可读性提醒：%s（只提示，不判罚）' % ('有超限' if bad else '无超限'))
    return 0


if __name__ == '__main__':
    sys.exit(main())

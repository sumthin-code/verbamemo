# -*- coding: utf-8 -*-
"""给 ASR 逐句稿算精确起点（字级顺序对齐）

为什么
    台账里的 MM:SS 是 ASR **段落**起点：一段十几句共用一个值，最多能差半分钟。
    标黄挂链接、核对表填时间、回听页跳秒，全都要「这一句」的起点。
    raw.json 的 words 带毫秒，逐句顺序对齐即可拿到句子级起点。

怎么对
    777 句原句本来就是从 raw 逐字切出来的，去标点后逐句在 raw 字串里顺序 find，
    命中即记该字所在词的起点毫秒。改过字的句子才走兜底：
      ① 前半句 find → ② 后半句 find（各 12 字）→ ③ MISS（不猜，留空）

用法
    python tools/sent_time.py raw.json _sent_raw.tsv -o _sent_time.tsv
    # 列：句号 角色 MM:SS 毫秒 方式 原句
"""
import argparse
import io
import json
import re
import sys

KEEP = re.compile(r'[\u4e00-\u9fffA-Za-z0-9]')


def norm(s):
    return ''.join(ch for ch in s if KEEP.match(ch))


def load_raw(p):
    d = json.load(io.open(p, encoding='utf-8'))
    c = json.loads(d['biz']['transcriptResult']['content'])
    chars, times = [], []
    for para in c['ps']:
        for w in para.get('words') or []:
            t = (w.get('time') or [None, None])[0]
            if t is None:
                continue
            for ch in (w.get('text') or ''):
                if KEEP.match(ch):
                    chars.append(ch)
                    times.append(t)
    return ''.join(chars), times


def fmt(ms):
    s = int(ms // 1000)
    return '%d:%02d' % (s // 60, s % 60)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('raw')
    ap.add_argument('sent')
    ap.add_argument('-o', '--out', required=True)
    a = ap.parse_args()

    text, times = load_raw(a.raw)
    rows = []
    for line in io.open(a.sent, encoding='utf-8'):
        f = line.rstrip('\n').split('\t')
        if len(f) < 4:
            continue
        rows.append(f)

    pos = 0
    out, miss, back = [], 0, 0
    for f in rows:
        no, old, role, sent = f[0], f[1], f[2], f[3]
        n = norm(sent)
        i, how = -1, ''
        if n:
            i = text.find(n, pos)
            if i >= 0:
                how = '整句'
            else:
                head, tail = n[:12], n[-12:]
                j = text.find(head, pos)
                if j >= 0 and len(head) >= 6:
                    i, how = j, '前半'
                else:
                    k = text.find(tail, max(0, pos - 200))
                    if k >= 0 and len(tail) >= 6:
                        i, how = k - (len(n) - len(tail)), '后半'
        if i < 0:
            miss += 1
            out.append('\t'.join([no, role, 'MISS', '-', 'NONE', sent]))
            continue
        if i < pos:
            back += 1
        pos = max(pos, i + max(1, len(n) // 2))
        out.append('\t'.join([no, role, fmt(times[i]), str(times[i]), how, sent]))

    io.open(a.out, 'w', encoding='utf-8').write(
        '句号\t角色\tMM:SS\t毫秒\t方式\t原句\n' + '\n'.join(out) + '\n')
    print('句数 %d ｜ MISS %d ｜ 回退 %d ｜ 写出 %s' % (len(rows), miss, back, a.out))
    for r in out:
        if '\tMISS\t' in r:
            print('  MISS', r[:60])


if __name__ == '__main__':
    main()

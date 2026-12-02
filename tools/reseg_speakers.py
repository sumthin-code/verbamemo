#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""给「无说话人分离」的讯飞听见稿补说话人标注（锚点插入法）。

背景：shareaudio 分享链的部分录音没有做声纹分离，接口返回的 ps 段
`role` 全是 "0"。直接喂 sentence_ledger.py 时，工具默认「先开口者＝访、
其余＝专」，会把全部句子算成访谈方，污染覆盖率分母。

做法：**不改一个字**，只在指定的转折点插入「说话人N + 时间戳」两行标记。
sentence_ledger.parse_transcript 会把标记行当乘客剥掉、把其余文本原样拼回，
所以切句口径（句号索引）与原文一致。

时间戳：由逐词时间映射回推（字符偏移 → 该词起始时间），比段落起始时间精确。

用法
    # 1) 先看逐词，把转折点写成锚点清单（每行：锚点<TAB>说话人序号）
    #    锚点必须唯一，否则脚本会直接报错退出（防错位）
    python tools/reseg_speakers.py 崔先生_讯飞听见原始.json \
        --turns _ledger/崔先生_转折点.tsv \
        --out 崔先生_逐字稿.txt --header "1008-崔先生-主体 H2 GR 总监" --first 1

锚点清单示例（说话人 1 = 访谈方，2 = 专家）
    对，主要华东和华东这两个为主	2
    是吗？对的理解，其实我们也让同事	1
    ...
"""
import argparse
import io
import json
import os
import sys


def load_words(path):
    d = json.load(io.open(path, encoding='utf-8'))
    ps = json.loads(d['biz']['transcriptResult']['content'])['ps']
    chars, times = [], []
    for p in ps:
        for w in p.get('words', []):
            t = w.get('text', '')
            for ch in t:
                chars.append(ch)
                times.append(w['time'][0])
    return ''.join(chars), times, len(ps)


def ts(ms):
    s = int(ms) // 1000
    return '%02d:%02d' % (s // 60, s % 60)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('raw_json', help='iflyrec_fetch.py --json 落盘的原始 JSON')
    ap.add_argument('--turns', required=True, help='锚点清单 TSV：锚点<TAB>说话人序号')
    ap.add_argument('--out', required=True, help='输出逐字稿 txt')
    ap.add_argument('--header', default='', help='文件头（音频名）')
    ap.add_argument('--first', type=int, default=1, help='第一个锚点之前那段算谁的（默认 1＝访谈方）')
    a = ap.parse_args()

    full, times, nseg = load_words(a.raw_json)
    if not full:
        sys.exit('原始 JSON 里没有 words 文本')

    pts = []
    for ln, line in enumerate(io.open(a.turns, encoding='utf-8'), 1):
        line = line.rstrip('\n')
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        parts = line.split('\t')
        if len(parts) < 2:
            sys.exit('第 %d 行格式不对（应为 锚点<TAB>说话人序号）: %s' % (ln, line[:40]))
        anc, spk = parts[0], parts[1].strip()
        n = full.count(anc)
        if n != 1:
            sys.exit('锚点不唯一（出现 %d 次）：%s\n  请改长一点或换一处。' % (n, anc[:30]))
        off = full.index(anc)
        pts.append((off, spk, ts(times[off])))
    pts.sort()

    out = [x for x in (a.header, '', '说话人%d' % a.first, '00:00') if x != '']
    prev = 0
    for off, spk, t in pts:
        out.append(full[prev:off])
        out.append('说话人%s' % spk)
        out.append(t)
        prev = off
    out.append(full[prev:])
    text = '\n'.join(x for x in out if x != '') + '\n'

    d = os.path.dirname(os.path.abspath(a.out))
    if d and not os.path.isdir(d):
        os.makedirs(d)
    io.open(a.out, 'w', encoding='utf-8').write(text)

    # 统计各说话人汉字数，便于当场判断归属是否合理（专家通常应占多数）
    import re
    han = lambda s: len(re.findall(r'[\u4e00-\u9fff]', s))
    acc, cur = {}, None
    for l in text.split('\n'):
        s = l.strip()
        m = re.match(r'^说话人(\d+)$', s)
        if m:
            cur = m.group(1)
            continue
        if re.match(r'^\d{2}:\d{2}$', s) or not s:
            continue
        acc[cur] = acc.get(cur, 0) + han(s)
    print('原始段落 %d ｜ 全文 %d 字 ｜ 插入标记 %d 处' % (nseg, len(full), len(pts)))
    print('各说话人汉字数：%s' % acc)
    print('→ %s' % a.out)
    print('提示：专家（受访者）通常应占多数；若相反，检查 --first 与锚点归属。')


if __name__ == '__main__':
    main()

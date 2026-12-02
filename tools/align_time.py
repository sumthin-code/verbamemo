# -*- coding: utf-8 -*-
"""align_time.py —— 把正文每一句对回 raw.json 的词级时间（S8 标黄取时间 / S9 回读）

为什么不能直接用台账时间
    台账（`_整理稿.tsv`）的 MM:SS 是 **ASR 段落起点**：一段十几句共用一个值。
    第 46 单第一次标黄就是直接抄段起点，四处时间偏了 6 秒到 8 分半
    （台账写 01:32，实际 10:08）。用户点标黄跳过去，落在别的话题上，等于白跳。

怎么对
    1. 把 raw.json 的 `ps[*].words[*]` 摊平成一条字符流，每个字带起始毫秒；
    2. 正文按块（a 与每个 i）顺序往下走，对每块取 2-gram 集合，
       从上次结束位置往前退 `--back` 字开始，逐字扩窗累积 2-gram，
       直到覆盖率 ≥ `--cover`（默认 0.86）或窗长超限，取这一窗为块区间；
    3. 块内再逐句（。！？切）取前 8 个汉字在窗里找，得到句首毫秒。

    覆盖率低于 `--warn`（默认 0.6）的块会打 `LOW` —— 那是改写过多或原文里
    压根没有这句（自己加的过渡、合并过的两句），需要人看一眼。

用法
    python tools/align_time.py content.py raw.json --out _时间表.tsv
    python tools/align_time.py content.py raw.json --only 第7章     # 只看某章
    python tools/align_time.py content.py raw.json --check          # 只报 LOW 块

输出 TSV：章 段 句 秒 MM:SS 覆盖率 句子
    标黄取时间就查这张表；同一句里要标多个词，取该句时间或再对词精查（hl_time.py）。
"""
import argparse
import io
import json
import re
import sys

KEEP = re.compile(r'[\u4e00-\u9fffA-Za-z0-9]')
NOTE = re.compile(r'（[^（）]*）')


def load_raw(path):
    d = json.load(io.open(path, encoding='utf-8'))
    content = json.loads(d['biz']['transcriptResult']['content'])
    chars = []          # [(ch, ms, ps_index)]
    ps = []             # [(text, start_ms, end_ms, first_char_idx, last_char_idx)]
    for pi, para in enumerate(content.get('ps') or []):
        words = para.get('words') or []
        if not words:
            continue
        t0 = (words[0].get('time') or [None])[0]
        t1 = (words[-1].get('time') or [None, None])[-1]
        if t0 is None:
            continue
        first = len(chars)
        text = ''
        for w in words:
            tt = (w.get('time') or [None, None])[0]
            if tt is None:
                continue
            for ch in w.get('text') or '':
                if KEEP.match(ch):
                    chars.append((ch, tt, pi))
                    text += ch
        if text:
            ps.append((text, t0, t1 or t0, first, len(chars) - 1))
    return chars, ps


def norm(s):
    """只留汉字/字母/数字。注意不能用 KEEP.sub('', s) —— 那是把命中的字符删掉，
    结果只剩标点，跟 ps 里的纯汉字串一条都交集不上（第一版就是这个 bug，
    全篇覆盖率 0.00）。"""
    return ''.join(ch for ch in NOTE.sub('', s) if KEEP.match(ch))


def grams(s):
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) > 1 else {s}


def sents(text):
    out, buf = [], ''
    for ch in text:
        buf += ch
        if ch in '。！？':
            if buf.strip():
                out.append(buf.strip())
            buf = ''
    if buf.strip():
        out.append(buf.strip())
    return out


def blocks(content_path):
    ns = {}
    src = io.open(content_path, encoding='utf-8').read()
    exec(compile(src, content_path, 'exec'), ns)
    out = []
    for ci, (title, items) in enumerate(ns['SECTIONS'], 1):
        pi = 0
        for lab, a, il in items:
            for blk in [a] + list(il):
                pi += 1
                if blk:
                    out.append((ci, title, pi, blk))
    return out


def align_ps(ps, text, start_ps, back, cover):
    """以 ASR 段（ps）为单位，找覆盖正文块的最佳连续区间。

    两个坑都踩过：
      ① 字级扩窗在短块上会漂（`对` `有` 只要一两字，随便一段都「全覆盖」）；
      ② 从 lo 一路累积到末尾的做法，遇到正文里合并/改写的块永远到不了阈值，
        累积集合把前后文都算进去，覆盖率被稀释，而 `best` 的终点却停在最后一段——
        游标一推就是录音末尾，后面所有块全打进 48:28（46 单第二版就是这样）。

    现在：短块就近（±8 段）；长块固定跨度滑动窗（1..8 段），取覆盖最高的一窗。
    未达阈值时游标只推进到最佳窗口起点 +1，绝不跳到窗口终点。
    """
    target = grams(norm(text))
    n = len(norm(text))
    lo = max(0, start_ps - back)
    if not target:
        return 1.0, start_ps, start_ps

    if n < 6:
        best = (0.0, start_ps, start_ps)
        for i in range(lo, min(len(ps), start_ps + 8)):
            c = len(grams(ps[i][0]) & target) / len(target)
            if c > best[0] or (c == best[0] and abs(i - start_ps) < abs(best[1] - start_ps)):
                best = (c, i, i)
            if c >= 0.999:
                break
        return best

    # 一个块的合理跨度：按字数估，至少 1 段、最多 8 段
    kmax = max(1, min(8, n // 8 + 1))
    best = (0.0, start_ps, start_ps)
    for k in range(1, kmax + 1):
        for i in range(lo, len(ps) - k + 1):
            acc = set()
            for j in range(i, i + k):
                acc |= grams(ps[j][0])
            c = len(acc & target) / len(target)
            if c > best[0]:
                best = (c, i, i + k - 1)
        if best[0] >= cover:
            return best
    return best


def align(chars, text, pos, back, cover, maxratio):
    """兼容旧签名（字级）；主流程已改用 align_ps。"""
    target = grams(norm(text))
    if not target:
        return pos, pos, 1.0
    lo = max(0, pos - back)
    acc = set()
    limit = min(len(chars), lo + int(len(text) * maxratio) + 120)
    for i in range(lo, limit):
        if i > lo:
            acc.add(chars[i - 1][0] + chars[i][0])
        if len(acc & target) / len(target) >= cover:
            return lo, i, len(acc & target) / len(target)
    return lo, min(limit, len(chars) - 1), 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('content')
    ap.add_argument('raw')
    ap.add_argument('--out', default='')
    ap.add_argument('--back_ps', type=int, default=4, help='每块允许往前回退的 ASR 段数（应对重排）')
    ap.add_argument('--cover', type=float, default=0.86)
    ap.add_argument('--warn', type=float, default=0.60)
    ap.add_argument('--only', default='')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()

    chars, ps = load_raw(a.raw)
    blks = blocks(a.content)

    rows, pos = [], 0
    low = []
    for ci, title, pi, text in blks:
        cov, s_ps, e_ps = align_ps(ps, text, pos, a.back_ps, a.cover)
        s = ps[s_ps][3]
        e = ps[e_ps][4]
        # 块内逐句：取前 8 个汉字，在 [s, e] 字窗里定位，拿不到就退回块起点
        win = ''.join(c for c, _, _ in chars[s:e + 1])
        cursor = 0
        for k, sent in enumerate(sents(text), 1):
            key = norm(sent)[:8]
            base = s
            if len(key) >= 4:
                j = win.find(key, cursor)
                if j < 0:
                    j = win.find(key)
                if j >= 0:
                    cursor = j + 1
                    base = s + j
            ms = chars[min(base, len(chars) - 1)][1] if chars else 0
            rows.append((ci, title, pi, k, ms // 1000, '%d:%02d' % (ms // 60000, (ms // 1000) % 60),
                         round(cov, 2), sent))
        if cov < a.warn:
            low.append((ci, title, pi, round(cov, 2), text[:40]))
        # 达标就推进到窗口之后；不达标只推进一格——推进到窗口终点会把游标甩到录音末尾
        pos = max(pos, e_ps + 1) if cov >= a.warn else max(pos, s_ps + 1)

    if a.only:
        rows = [r for r in rows if a.only in r[1]]
    if a.check:
        print('块 %d ｜ 低覆盖 %d' % (len(blks), len(low)))
        for x in low:
            print('  LOW 第%d章第%d段 覆盖%.2f ｜ %s' % (x[0], x[2], x[3], x[4]))
        return

    lines = ['章\t标题\t段\t句\t秒\tMM:SS\t覆盖\t句子']
    for r in rows:
        lines.append('%d\t%s\t%d\t%d\t%d\t%s\t%.2f\t%s' % r)
    txt = '\n'.join(lines) + '\n'
    if a.out:
        io.open(a.out, 'w', encoding='utf-8', newline='\n').write(txt)
        print('写出 %s（%d 句）' % (a.out, len(rows)))
        if low:
            print('低覆盖 %d 块：' % len(low))
            for x in low:
                print('  LOW 第%d章第%d段 覆盖%.2f ｜ %s' % (x[0], x[2], x[3], x[4]))
    else:
        sys.stdout.write(txt)


if __name__ == '__main__':
    main()

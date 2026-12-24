# -*- coding: utf-8 -*-
"""hl_time.py —— 给标黄项取精确到秒的录音时间（S8 前置）

为什么有这一件
    台账里的 MM:SS 是 **ASR 段落起点**：一段里的十几句话共用一个时间，
    拿去挂链接会偏十几秒。要跳到「那一句」，只能回到 raw.json 的词级时间。
    以前每标一处黄就手工翻一次 raw，慢且容易取错段。

怎么取
    raw.json（iflyrec_fetch.py 下载的原件）里 `biz.transcriptResult.content.ps[*].words[*]`
    带 `time: [起毫秒, 止毫秒]`。把全部词按顺序拼成一条长串，同时记住每个字符属于哪个词；
    查询串只保留汉字/字母/数字后在这条长串里找，命中就把位置映射回词的起始毫秒。

用法
    python tools/hl_time.py raw.json "多少有点真" "稍微有点野"
    python tools/hl_time.py raw.json --from-content content.py     # 检查 HILITE 里各项时间对不对
    python tools/hl_time.py raw.json --file terms.txt

    输出：查询串<TAB>MM:SS<TAB>毫秒<TAB>是否原文连续（miss 表示被分词拆开、只能定位到首字）

口径
    · 取**首次出现**的时间（SKILL：标黄首次给时间，后续同词只标黄不重复括注）；
    · 同一句里有多处要标，各自取各自的词时间，不要共用段起点；
    · 查不到时打印 `MISS`，此时不要猜时间，回原录音听。
"""
import argparse
import io
import json
import re
import sys

KEEP = re.compile(r'[\u4e00-\u9fffA-Za-z0-9]')


def load_words(raw_path):
    d = json.load(io.open(raw_path, encoding='utf-8'))
    biz = d['biz']
    content = json.loads(biz['transcriptResult']['content'])
    seq = []          # [(char, start_ms)]
    for para in content['ps']:
        for w in para.get('words') or []:
            t = (w.get('time') or [None, None])[0]
            if t is None:
                continue
            for ch in (w.get('text') or ''):
                if KEEP.match(ch):
                    seq.append((ch, t))
    return seq, content


def norm(s):
    return ''.join(ch for ch in s if KEEP.match(ch))


def find(seq, needle, start=0, end=None):
    """在词级长串里找 needle，返回 (字符下标, 起始毫秒, 是否连续)。

    退化的前缀匹配很容易在**别的段落**撞上同样的开头（「这家公司其实是很复杂的」
    在 0:57 也出现过一次），所以前缀兜底也必须在 [start, end) 窗口里，
    窗口由 --after / --before 给。窗口里找不到就报 MISS，宁可让人回录音，也别给错时间。
    """
    ns = ''.join(c for c, _ in seq)
    lo = start or 0
    hi = len(ns) if end is None else end
    i = ns.find(needle, lo, hi)
    if i >= 0:
        return i, seq[i][1], True
    for cut in range(len(needle) - 1, max(3, len(needle) // 2), -1):
        j = ns.find(needle[:cut], lo, hi)
        if j >= 0:
            return j, seq[j][1], False
    return -1, None, False


def fmt(ms):
    s = int(ms // 1000)
    return '%d:%02d' % (s // 60, s % 60)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('raw')
    ap.add_argument('terms', nargs='*')
    ap.add_argument('--file', help='每行一个查询串')
    ap.add_argument('--after', type=float, help='只在 Nth 秒之后找（同一说法前后出现多次时用）')
    ap.add_argument('--before', type=float, help='只在 Nth 秒之前找')
    ap.add_argument('--from-content', help='从 content.py 的 HILITE 取裸词逐项核对')
    a = ap.parse_args()

    seq, content = load_words(a.raw)

    def pos_of(sec):
        if sec is None:
            return None
        for i, (_, t) in enumerate(seq):
            if t >= sec * 1000:
                return i
        return len(seq)

    lo = pos_of(a.after) or 0
    hi = pos_of(a.before)

    terms = [(t, None) for t in a.terms]
    declared = {}
    if a.file:
        for line in io.open(a.file, encoding='utf-8'):
            t = line.strip()
            if t:
                terms.append((t, None))
    if a.from_content:
        ns = {}
        exec(compile(io.open(a.from_content, encoding='utf-8').read(), a.from_content, 'exec'), ns)
        for w in ns.get('HILITE') or []:
            m = re.search(r'（(\d{1,3}):(\d{2})(?::\d{2})?）|（(?:(?:不确定|原话如此|转录可疑)，(?:录音 )?|录音作「[^」]*」，)(\d{1,3}):(\d{2}) 处）', w)
            if not m:
                m = re.search(r'（(\d{1,3}):(\d{2})(?::\d{2})?）', w)
            bare = w[:m.start()] if m else w
            # 「张总（录音作「张柳」，01:43 处）」：raw 里那一句写的是「张柳」，
            # 拿「张总」去查会命中后文第一次真写成「张总」的位置（10:08），
            # 所以这种情况要按括注里的原词查。
            m2 = re.search(r'录音作「([^」]*)」', w)
            if m:
                sec = int(m.group(1)) * 60 + int(m.group(2))
                declared.setdefault(bare, sec)
                # 只有带括注的那一项参与「文档写的时间对不对」的比对；
                # 后面那条裸词是「后续出现只标黄」，不该拿自己的位置去比。
                terms.append(((m2.group(1) if m2 else bare), sec))
            else:
                terms.append((bare, None))

    if not terms:
        print('没有查询串')
        return

    print('全文 %d 字 ｜ raw 词级时间可用' % len(seq))
    bad = 0
    for t, decl in terms:
        needle = norm(t)
        i, ms, exact = find(seq, needle, lo, hi)
        if i < 0:
            print('%s\tMISS\t-\t查不到，回录音听' % t)
            bad += 1
            continue
        flag = 'ok' if exact else '部分匹配（ASR 断词）'
        line = '%s\t%s\t%d\t%s' % (t, fmt(ms), ms, flag)
        if decl is not None:
            d = decl
            diff = abs(d - ms // 1000)
            line += '\t文档写 %d:%02d，差 %ds' % (d // 60, d % 60, diff)
            if diff > 2:
                bad += 1
                line += ' ← 核对'
        print(line)
    if a.from_content and bad:
        sys.stderr.write('%d 项时间对不上，改完再生成\n' % bad)


if __name__ == '__main__':
    main()

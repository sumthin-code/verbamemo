# -*- coding: utf-8 -*-
"""ref_scan —— 指代闭合 + 应答式开头 + 问句实体核

三件事都从成品正文出发，不依赖台账：

  A 应答式开头
     句首是「不是／没有／应该是／暂时没有」这类词，说明这句承接的是访谈方的问句。
     整理稿不留问句，这类句子必须自带中心词，否则读者不知道在答什么。

  B 章首／段首指代
     重点看每章第一段、每段第一句里的代词与指示词。口语最常靠上一问的先行词起头，
     问句被删掉以后，这里就成了悬空指代的重灾区。

  C 问句实体核（需要 --script 逐字稿）
     抽取访谈方轮次里的年份、数字、大写英文词，与正文比对。
     正文没有的，要么把实体补进专家陈述（访谈方提问、专家确认过），
     要么在台账里写明「专家未确认，不写」。
     注意：访谈方的复述不能直接当事实——专家答「忘了／应该是」就是没确认。

用法：
    python ref_scan.py --content content.py [--script 逐字稿.txt] [--gate]

--gate 命中即非零退出，可挂进构建脚本。
"""
import argparse
import io
import re
import sys

ANSWER_HEAD = ['不是', '是', '对', '没有', '也不', '应该是', '暂时没有',
               '没有这么分', '我不是', '那就不', '这个', '这些', '这种', '这位']

DEIXIS_HEAD = ['他', '她', '它', '这', '那', '该', '其', '此']

SOFT_DEIXIS = ['这个', '那个', '这些', '那些', '这位', '这种', '这样',
               '这方面', '这块', '该', '其', '此', '上面', '刚才']

# 单字应答词后面接这些字符才算应答；接名词就是介词或判断词（「对数据中心的管控」）
ACK_TAIL = set('，。；：、！？,.;:!? 的了啊吧呀呢')

YEAR = re.compile(r'(?:19|20)\d{2}\s*年|\d{2}\s*年(?:代)?|零几年|\d+\s*年')
NUM = re.compile(r'\d+\s*(?:个|人|年|月|倍|万|亿|%|％)')
LATIN = re.compile(r'[A-Za-z][A-Za-z0-9\-]{1,}')

# 访谈方口头语，不是实体
NOISE = set('ok okay yes yeah hi hello ppt pptx excel word email ceo cto hr it ai'.split())

# 中文数字归一：问句说「10 年」、正文写「十年」，不该算缺失
CN = {'一': '1', '二': '2', '两': '2', '三': '3', '四': '4',
      '五': '5', '六': '6', '七': '7', '八': '8', '九': '9', '十': '10'}


def norm(t):
    # 5.2.x 正文约定「2023 年」带空格、问句常写「2023年」，比对前把空白归一，
    # 否则同一个实体会被判成两个（2026-11-02 第 50 单实测）。
    t = ''.join(ch for ch in (t or '') if not ch.isspace())
    for k, v in CN.items():
        t = t.replace(k + '年', v + '年')
    return t


def load_sections(path):
    ns = {}
    exec(compile(io.open(path, encoding='utf-8').read(), path, 'exec'), ns)
    secs = []
    for title, items in ns['SECTIONS']:
        paras = []
        for item in items:
            if item[1]:
                paras.append(item[1])
            for s in item[2]:
                if s:
                    paras.append(s)
        secs.append((title, paras))
    return secs


def strip_note(t):
    return re.sub(r'（[^（）]*）', '', t)


def sents(text):
    return [s.strip() for s in re.split(r'(?<=[。！？])', text) if s.strip()]


def parse_turns(path):
    lines = [l.rstrip('\n') for l in io.open(path, encoding='utf-8')]
    turns, i = [], 0
    while i < len(lines):
        if lines[i].startswith('说话人') and i + 2 < len(lines) and re.match(r'^\d+:\d+$', lines[i + 1]):
            spk, ts, j, buf = lines[i], lines[i + 1], i + 2, []
            while j < len(lines) and lines[j].strip() and not lines[j].startswith('说话人'):
                buf.append(lines[j])
                j += 1
            turns.append((spk, ts, ''.join(buf)))
            i = j
        else:
            i += 1
    return turns


def gate_a(secs):
    print('\n=== A 应答式开头（句首就要接问句的词）===')
    hits = []
    for title, paras in secs:
        for pi, para in enumerate(paras):
            for s in sents(strip_note(para)):
                for w in ANSWER_HEAD:
                    if s.startswith(w):
                        if len(w) == 1 and len(s) > 1 and s[1] not in ACK_TAIL:
                            continue      # 「对数据中心的管控」「是高速率这一块」不是应答
                        hits.append((title, pi + 1, s, w))
                        break
    for title, pi, s, w in hits:
        print('  [%s] 段%d  «%s»  %s' % (title, pi, s[:56], s))
    print('  → %d 处（逐条确认句内是否已有中心词）' % len(hits))
    return hits


def gate_b(secs, waive=None):
    print('\n=== B 章首／段首指代 ===')
    hits = []
    for title, paras in secs:
        for pi, para in enumerate(paras):
            first = sents(strip_note(para))
            if not first:
                continue
            f = first[0]
            if waive and any(norm(k) in norm(f) for k in waive):
                continue
            # 章首段 / 段首句，看开头有没有裸代词或指示词
            if pi == 0 and f[:1] in DEIXIS_HEAD:
                hits.append((title, pi + 1, f, '章首句以代词起头'))
                continue
            for w in SOFT_DEIXIS:
                if f.startswith(w) or (w in f[:12] and len(f) < 26):
                    hits.append((title, pi + 1, f, '段首句含「%s」' % w))
                    break
    for title, pi, s, why in hits:
        print('  [%s] 段%d  %s  ｜ %s' % (title, pi, s[:56], why))
    print('  → %d 处（看本章前文有没有先行名词）' % len(hits))
    return hits


def load_waive(path):
    if not path:
        return {}
    out = {}
    for line in io.open(path, encoding='utf-8').read().split('\n'):
        c = line.split('\t')
        if len(c) >= 2 and c[0].strip():
            out[norm(c[0].strip())] = c[1].strip()
    return out


def gate_c(secs, script, waive=None):
    print('\n=== C 问句实体核（访谈方提到、正文没有）===')
    body = norm(''.join(p for _, ps in secs for p in ps)).lower()
    turns = parse_turns(script)
    # 说话人2 视为访谈方；若反了，改这里
    q = [(ts, t) for spk, ts, t in turns if spk == '说话人2']
    miss, seen, ok = [], set(), []
    for ts, text in q:
        for pat, kind in ((YEAR, '年份'), (NUM, '数量'), (LATIN, '英文')):
            for m in set(pat.findall(text)):
                e = m.strip()
                if len(e) < 2 or e.lower() in NOISE:
                    continue
                if kind == '英文' and len(e) < 3:
                    continue
                if norm(e).lower() in body:
                    continue
                if waive and norm(e) in waive:
                    ok.append((ts, kind, e))
                    continue
                key = (norm(e), ts)
                if key in seen:
                    continue
                seen.add(key)
                miss.append((ts, kind, e, text[:44]))
    for ts, kind, e, ctx in miss:
        print('  %s [%s] %-14s ← %s' % (ts, kind, e, ctx))
    for ts, kind, e in ok:
        print('  %s [%s] %-14s 已登记，不改正文' % (ts, kind, e))
    print('  → %d 处（补进正文，或登记「专家未确认」）｜已登记 %d 处' % (len(miss), len(ok)))
    return miss


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--content', required=True)
    ap.add_argument('--script')
    ap.add_argument('--gate', action='store_true')
    ap.add_argument('--waive', default='',
                    help='登记表（每行：实体<TAB>理由）。已登记的实体不算缺失，'
                         '用于「专家未确认」或「访谈方自述」这类不改正文的情形')
    a = ap.parse_args()

    secs = load_sections(a.content)
    print('章 %d ｜ 段 %d' % (len(secs), sum(len(p) for _, p in secs)))

    waive = load_waive(a.waive)
    ha = gate_a(secs)
    hb = gate_b(secs, waive)
    hc = gate_c(secs, a.script, waive) if a.script else []

    print('\n小计：应答开头 %d ｜ 段首指代 %d ｜ 问句实体缺 %d' % (len(ha), len(hb), len(hc)))
    if a.gate and (hb or hc):
        sys.exit(1)


if __name__ == '__main__':
    main()

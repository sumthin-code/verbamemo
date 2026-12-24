# -*- coding: utf-8 -*-
"""残留口播壳、同处重复、同段指代壳、元话语、口语数字扫描（S9 硬闸门 6o）。

补保留度时最容易把刚删掉的口语起头重新从原话搬回正文；分层重排时只改段落归属，
也不会回头看同一段里有没有把一句话写两遍。filler_scan 只查固定水词，
where_check 只查原话去向，diff_gate 只查词有没有登记，都抓不到这两类问题。

用法：
    python tools/residue_scan.py --content content.py [--cleaned _清理词表.tsv] [--gate]

--cleaned 每行一个刚从正文清掉的词或短语（可带 TAB，取第一列）。
命中即打印，--gate 时 exit 1。
"""
import argparse
import importlib.util
import re
from collections import Counter
from pathlib import Path

# 口播壳：转写里常见的起头、应答、圈内闲话。必留档（其实/比较/大概/我觉得/应该）不在这里。
SHELLS = [
    '我跟你讲', '我跟你说', '我给你讲', '我跟你大概', '我跟你讲一下',
    '你懂吗', '你懂我意思吗', '你明白吗', '你知道吧', '怎么说呢',
    '就是说', '等于说', '反正', '对吧', '是吧', '对不对', '我说白了',
    '也就是说', '你看', '这个东西', '我跟你说一下我的看法',
]
DEIXIS = ['这一块', '这边', '这方面', '这块']
HEDGE = ['相当于', '等于说']
# 全稿高频通用词不做同句重复判定
GENERIC = set('存储芯片 测试设备 国产替代 半导体设备 老化测试 客户验证 测试机 封装 产业链 存储 芯片 设备 公司 我们 他们 这个 一个 可以 没有 就是'.split())
SPLIT = re.compile(r'(?<=[。！？])')
DIGIT = re.compile(r'\d[\d,]*(?:\.\d+)?')
TIME_PAREN = re.compile(r'（[^）]*录音[^）]*）|（\d{1,3}:\d{2}(?::\d{2})?）')
META = ['回听确认', '需要回听', '仍要回听', '要回听', '分开看']
# 口语数字：2 万大几／小几百／2,000 来圈／10 来个这一级，写进正文前按原意规范成区间或左右
NUM_SLOPPY = [
    re.compile(r'\d[\d,]*(?:\.\d+)?\s*万[大小]几'),
    re.compile(r'[大小]几百|[大小]几千'),
    re.compile(r'\d[\d,]*(?:\.\d+)?\s*来(?:个|圈|万|亿|吨|GWh|兆瓦时)'),
]


def norm(s):
    return re.sub(r'\s+', '', s or '')


def load_content(path):
    spec = importlib.util.spec_from_file_location('residue_content', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out = []
    for ci, (title, items) in enumerate(mod.SECTIONS, 1):
        seg = 0
        for lab, text, subs in items:
            for t in [text] + list(subs):
                seg += 1
                out.append((ci, seg, norm(t)))
    return out


def load_cleaned(path):
    if not path:
        return []
    out = []
    for line in Path(path).read_text(encoding='utf-8').split('\n'):
        w = line.split('\t')[0].strip()
        if w and not w.startswith('#'):
            out.append(w)
    return out


def scan(paras, cleaned):
    hits = []
    corpus = Counter()
    for ci, seg, t in paras:
        for n in (5, 6):
            for i in range(len(t) - n + 1):
                g = t[i:i+n]
                if re.search(r'[\u4e00-\u9fff]{5,}', g):
                    corpus[g] += 1
    for ci, seg, t in paras:
        for w in SHELLS:
            if w in t:
                hits.append((ci, seg, '口播壳', w, t[max(0, t.find(w)-14):t.find(w)+len(w)+14]))
        for w in cleaned:
            if w and w in t:
                hits.append((ci, seg, '刚清理又出现', w, t[max(0, t.find(w)-14):t.find(w)+len(w)+14]))
        for w in DEIXIS:
            pass
        dcount = sum(t.count(w) for w in DEIXIS)
        if dcount > 1:
            hits.append((ci, seg, '同段指代壳超一次', '/'.join(w for w in DEIXIS if w in t), t[:70]))
        if any(t.startswith(w) for w in DEIXIS):
            hits.append((ci, seg, '段首指代壳', t[:8], t[:70]))
        if sum(t.count(w) for w in HEDGE) > 1:
            hits.append((ci, seg, '同段「相当于／等于说」超一次', '', t[:70]))
        plain_all = TIME_PAREN.sub('', t)
        for w in META:
            if w in plain_all:
                hits.append((ci, seg, '元话语', w, t[:70]))
        for pat in NUM_SLOPPY:
            for m in pat.finditer(plain_all):
                hits.append((ci, seg, '口语数字', m.group(0), t[max(0, m.start()-12):m.end()+12]))
        for clause in [x for x in SPLIT.split(t) if x.strip()]:
            plain = TIME_PAREN.sub('', clause)
            nums = [m.group(0) for m in DIGIT.finditer(plain) if len(m.group(0)) >= 2]
            dup = [n for n, c in Counter(nums).items() if c > 1]
            dup = [n for n in dup if sum(plain[max(0, m.start()-1):m.start()] in '到至~-' for m in DIGIT.finditer(plain) if m.group(0) == n) < Counter(n for n in DIGIT.findall(plain)).get(n, 0)]
            for n in dup:
                hits.append((ci, seg, '同句数字重复', n, clause[:90]))
            seen = Counter()
            for n in (5, 6):
                for i in range(len(clause) - n + 1):
                    g = clause[i:i+n]
                    if not re.search(r'[\u4e00-\u9fff]{5,}', g):
                        continue
                    if g in GENERIC or corpus[g] >= 3:
                        continue
                    seen[g] += 1
            dups = [g for g, c in seen.items() if c > 1]
            # 重叠窗口只留最长的一个，避免同一处重复报一串
            dups = [g for g in dups if not any(g != h and g in h for h in dups)]
            # 并列反义结构（高速/低速的测试机）属正常表达
            dups = [g for g in dups if not (('高速' in clause and '低速' in clause) and '测试机' in g)]
            for g in dups:
                hits.append((ci, seg, '同句短语重复', g, clause[:90]))
    return hits


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--content', required=True)
    ap.add_argument('--cleaned', help='本轮清理掉的词表，每行一个')
    ap.add_argument('--gate', action='store_true')
    a = ap.parse_args()
    paras = load_content(a.content)
    cleaned = load_cleaned(a.cleaned)
    hits = scan(paras, cleaned)
    print('渲染段 %d｜清理词表 %d｜命中 %d' % (len(paras), len(cleaned), len(hits)))
    for ci, seg, kind, word, ctx in hits:
        print('  %d-%d [%s] %s ｜ %s' % (ci, seg, kind, word, ctx))
    if hits:
        print('!! 口播壳／同处重复／同段指代壳／元话语／口语数字未清；删字后回原话补，不要留口语起头与不规范数字')
        if a.gate:
            raise SystemExit(1)
    else:
        print('残留扫描通过')


if __name__ == '__main__':
    main()

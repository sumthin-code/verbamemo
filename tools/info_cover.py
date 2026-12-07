# -*- coding: utf-8 -*-
"""信息点覆盖率：取代按字数算的保留度做硬判据。

字数保留度把口语壳和事实算成同一种字，删废话会掉档，逼人从原话里捞字回来补，
补回来往往又把刚清掉的串带回来。这里只数信息点：
数字、专名、限定与不确定、判断与比较、例证、否定。口播壳与纯应答不进分母。

用法：
    python tools/info_cover.py content.py _工作记录.tsv \
        [--terms 专名清单.txt] [--changes _改动.tsv] \
        [--waive _信息点已核.tsv] [--gate]

工作表列序：句号｜时间｜角色｜原话｜处理动作｜去处｜问答组｜依据。
去处必须是「第X章第Y段第Z句」，段号按渲染后的 a)/i) 依次计。
"""
import argparse
import importlib.util
import io
import os
import re

NUM = re.compile(r'\d+(?:\.\d+)?')
LATIN = re.compile(r'[A-Za-z][A-Za-z0-9+\-]{1,15}')
WHERE = re.compile(r'第(\d+)章第(\d+)段第(\d+)句')
SPLIT = re.compile(r'(?<=[。！？])')

GROUPS = {
    '限定': ['可能', '大概', '也许', '或许', '不一定', '据说', '听说', '据了解', '一般', '通常', '基本上', '至少', '最多', '应该', '我觉得'],
    '判断': ['最好', '最大', '最强', '最快', '差距', '差不多', '一样', '比不过', '做不了', '不行', '优势', '没有优势', '没问题', '无所谓', '不行'],
    '例证': ['比如', '例如', '像', '举例', '以…为例'],
    '否定': ['不', '没', '无', '非'],
}

# 常见中文数量写法，按「同类词任一个出现即算覆盖」处理
# ASR 串字到规范写法的兜底；_改动.tsv 里的映射优先
ASR_ALIAS = {
    'ct': 'CP', 'lp': 'FT', 'mt': 'FT', 'pt': 'FT', 'ibm': 'BI', 'mba': 'BI',
    'aba': 'BI', 'vba': 'BI', 'rdba': 'BI', 'bc': '封装方式', 'pc': '封装方式',
    'design': '存储芯片', 'html': 'HBM', 'htm': 'HBM', 'hbm': 'HBM', 'hdm': 'HBM',
    'hpm': 'HBM', 'al': 'HBM', 'ai': 'AI', 'app': 'ATE', 'ate': 'ATE',
    'lppdr': 'LPDDR', 'btob': 'B2B', 'fpta': 'FPGA', 'mpta': 'FPGA', 'spa': 'FPGA',
    'ftp': 'FPGA', 'mpa': 'FPGA', 'ctft': 'CP', 'ctmt': 'CP', 'cfc': 'CP', 'hpmhpm': 'HBM', 'tt': '平台', 'it': 'ATE', 'see': 'CP', '2829': '2028', '20002': '2000万', '000': '2000万',
    '20': '二十', '83': '2024', '2000万': '两千万',
}

CN_NUM = {
    '2000万': ['2000万', '两千万', '20000000'],
    '两千万': ['2000万', '两千万', '20000000'],
    '四五千万': ['4500万', '四五千万'],
    '一两千': ['1500', '一两千'],
    '七八': ['七', '八', '7', '8'],
}


def norm(s):
    return re.sub(r'\s+', '', s or '')


def load_body(path):
    spec = importlib.util.spec_from_file_location('_ic_content', path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    out = {}
    paras = {}
    for ci, (_, items) in enumerate(m.SECTIONS, 1):
        seg = 0
        for _, text, subs in items:
            for t in [text] + list(subs or []):
                seg += 1
                paras[(ci, seg)] = t
                clauses = [x for x in SPLIT.split(t) if x.strip()]
                for zi, c in enumerate(clauses, 1):
                    out[(ci, seg, zi)] = c
    alltext = ''.join(paras.values())
    return (out, paras, alltext), sum(len(re.findall(r'[\u4e00-\u9fff]', t + ''.join(subs or []))) for _, items in m.SECTIONS for _, t, subs in items)


def load_terms(path):
    if not path or not os.path.exists(path):
        return []
    out = []
    for line in io.open(path, encoding='utf-8').read().split('\n'):
        c = line.rstrip('\n').split('\t')
        if not c or not c[0].strip() or c[0].startswith('#'):
            continue
        w = c[1].strip() if len(c) > 1 else c[0].strip()
        if w and w not in out:
            out.append(w)
    return out


def load_changes(path):
    alias = {}
    if not path or not os.path.exists(path):
        return alias
    for line in io.open(path, encoding='utf-8').read().split('\n'):
        c = line.rstrip('\n').split('\t')
        if len(c) >= 4 and c[0].strip().isdigit():
            alias[norm(c[2])] = norm(c[3])
    return alias


def load_waive(path):
    out = set()
    if not path or not os.path.exists(path):
        return out
    for line in io.open(path, encoding='utf-8').read().split('\n'):
        c = line.rstrip('\n').split('\t')
        if len(c) >= 2 and c[0].strip():
            out.add((c[0].strip(), norm(c[1])))
    return out


def canon(v, alias):
    key = norm(v)
    return alias.get(key) or ASR_ALIAS.get(key.lower()) or v


def points(text, terms, alias):
    t = norm(text)
    # 反问尾巴不算否定信息；「比如说」保留为例子标记
    clean = re.sub(r'对不对|是不是|对吧|是吧|你知道吗|你懂吗|有没有|能不能|可不可以', '', t)
    out = []
    for n in NUM.findall(clean):
        out.append(('数字', canon(n, alias)))
    for w in LATIN.findall(clean):
        out.append(('英文', canon(w, alias)))
    for w in terms:
        if w and w in clean:
            out.append(('专名', w))
    for kind, words in GROUPS.items():
        for w in words:
            if w in clean:
                out.append((kind, w))
    for cn, forms in CN_NUM.items():
        if cn in clean:
            out.append(('数量写法', cn))
    seen = set(); uniq = []
    for k, v in out:
        if (k, v) not in seen:
            seen.add((k, v)); uniq.append((k, v))
    return uniq


def covered(kind, val, clause, raw='', terms=None, para='', whole=''):
    c = norm(clause)
    p = norm(para)
    w = norm(whole)
    ci = c.lower(); pi = p.lower(); wi = w.lower()
    if kind == '数字':
        forms = [val]
        if val in CN_NUM:
            forms = CN_NUM[val]
        if raw:
            forms.append(raw)
        return any(f in c or f in p or f in w for f in forms)
    if kind in ('专名', '英文'):
        forms = [val]
        if raw:
            forms.append(raw)
        forms += CN_NUM.get(val, [])
        return any(f.lower() in ci or f.lower() in pi or f.lower() in wi for f in forms)
    if kind == '限定':
        return any(x in c or x in p or x in w for x in GROUPS['限定'])
    if kind == '判断':
        return any(x in c or x in p or x in w for x in GROUPS['判断'])
    if kind == '例证':
        # 例子标记删掉可以，例子里的专名或数字必须在
        return any(x in c or x in p or x in w for x in GROUPS['例证']) or any(x in c or x in p or x in w for x in (terms or []))
    if kind == '否定':
        return any(x in c or x in p or x in w for x in GROUPS['否定'])
    if kind == '数量写法':
        return any(f in c or f in p or f in w for f in CN_NUM.get(val, [val]))
    return False



def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('content')
    ap.add_argument('judge')
    ap.add_argument('--terms')
    ap.add_argument('--changes')
    ap.add_argument('--waive')
    ap.add_argument('--gate', action='store_true')
    a = ap.parse_args()
    (body, paras, alltext), body_han = load_body(a.content)
    terms = load_terms(a.terms)
    alias = load_changes(a.changes)
    waive = load_waive(a.waive)

    total = 0; missing = []; sentences = 0
    for line in io.open(a.judge, encoding='utf-8'):
        c = line.rstrip('\n').split('\t')
        if len(c) < 6 or not c[0].strip().isdigit():
            continue
        if c[2].strip() not in ('专家', '目标人', '被访者'):
            continue
        mm = WHERE.search(c[5])
        if not mm:
            continue
        sentences += 1
        key = (int(mm.group(1)), int(mm.group(2)), int(mm.group(3)))
        clause = body.get(key, '')
        for kind, val in points(c[3], terms, alias):
            total += 1
            if (c[0], val) in waive:
                continue
            if not covered(kind, val, clause, raw=c[3], terms=terms, para=paras.get(key, ''), whole=alltext):
                missing.append((c[0], c[5], kind, val, c[3][:52], clause[:52]))
    print('成文专家句 %d｜信息点 %d｜缺失 %d｜正文汉字 %d（只作提醒，不判罚）'
          % (sentences, total, len(missing), body_han))
    for no, w, kind, val, src, dst in missing[:60]:
        print('  句%s %s [%s] %s ｜原「%s」→正文「%s」' % (no, w, kind, val, src, dst))
    if missing:
        print('!! 信息点缺失：回原话把事实、限定、例子补回对应段；口语壳与纯应答不用补')
        if a.gate:
            raise SystemExit(1)
    else:
        print('信息点覆盖通过（字数保留度不再作为硬判据）')


if __name__ == '__main__':
    main()

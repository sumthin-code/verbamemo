# -*- coding: utf-8 -*-
"""正文结构与编辑前置检查的公共库（被 edit_content.py / gen.py --check / audit_all.py 调用）。

只做两件事：
  1. 把 content.py 的 SECTIONS 摊平成与 `_锚定.tsv` 同口径的段序列（章｜段｜文本）；
  2. 按 `_锚定.tsv` 核对「段内小句数 == 登记句数」、中英文之间不留空格、无元话语。

段号口径与 gen.py / trace_diff.py / check_table.py / pair_review.py / relayer.py 完全一致：
每章内 a) 与每个 i) 各占一段，顺序递增（a1, a2, i(a2), a3, ...）。
"""
import io
import os
import re

SENT_SPLIT = re.compile(r'(?<=[。？！])')
TIME_PAREN = re.compile(r'（[^（）]*录音[^（）]*处）|（\d{1,3}:\d{2}(?::\d{2})?）')
SPACE_BAD = re.compile(r'(?<=[\u4e00-\u9fff])[ \t]+(?=[A-Za-z0-9])'
                       r'|(?<=[A-Za-z0-9])[ \t]+(?=[\u4e00-\u9fff])')
META_WORDS = ('回听确认', '需要回听', '分开看')


def load_sections(path):
    ns = {}
    with io.open(path, encoding='utf-8') as fh:
        exec(compile(fh.read(), path, 'exec'), ns)
    return ns


def clauses(text):
    return [x for x in SENT_SPLIT.split(text) if x.strip()]


def paragraphs(ns):
    """返回 [(章, 段, 文本, 层级)]，层级 a/i；段号按渲染顺序累加。"""
    out = []
    for ci, (title, items) in enumerate(ns['SECTIONS'], 1):
        seg = 0
        for item in items:
            label, text, subs = item[0], item[1], item[2]
            seg += 1
            out.append((ci, seg, text, 'a', label))
            for sub in subs:
                seg += 1
                out.append((ci, seg, sub, 'i', ''))
    return out


def read_anchor(path):
    """_锚定.tsv -> {(章, 段): [句号...]}；文件不存在返回 None。"""
    if not os.path.exists(path):
        return None
    m = {}
    for i, line in enumerate(io.open(path, encoding='utf-8-sig').read().splitlines()):
        if i == 0 or not line.strip() or line.startswith('#'):
            continue
        f = line.split('\t')
        if len(f) >= 3 and f[0].strip().isdigit():
            nos = [x.strip() for x in f[2].replace('，', ',').split(',') if x.strip()]
            m[(int(f[0]), int(f[1]))] = nos
    return m


def check_content(path, anchor_path=None, ledger=None):
    """返回 (ok, 报告行列表)。检查：模块可加载、三元组格式、锚定句数、中英文空格、元话语。"""
    errs = []
    try:
        ns = load_sections(path)
    except Exception as e:                                  # noqa: BLE001
        return False, ['content.py 加载失败：%s' % e]
    for k in ('TITLE', 'TABLE', 'HILITE', 'SECTIONS'):
        if k not in ns:
            errs.append('缺变量 %s' % k)
    if errs:
        return False, errs
    for title, items in ns['SECTIONS']:
        for it in items:
            if len(it) != 3:
                errs.append('条目不是三元组：%r' % (it,))
    paras = paragraphs(ns)
    base = os.path.dirname(os.path.abspath(path))
    apath = anchor_path or os.path.join(ledger or base, '_锚定.tsv')
    anchor = read_anchor(apath)
    if anchor is None:
        errs.append('找不到锚定表：%s（句数无法核对）' % apath)
    else:
        have = {(c, s) for c, s, _t, _k, _l in paras}
        for key in sorted(set(anchor) - have):
            errs.append('锚定表有第%d章第%d段，正文里没有' % key)
        for c, s, t, kind, _lab in paras:
            if (c, s) not in anchor:
                errs.append('正文第%d章第%d段(%s)在锚定表里没有登记' % (c, s, kind))
                continue
            n_cl = len(clauses(t))
            n_an = len(anchor[(c, s)])
            if n_cl != n_an:
                errs.append('第%d章第%d段(%s) 小句 %d ≠ 锚定 %d'
                            % (c, s, kind, n_cl, n_an))
    n_sp = 0
    for c, s, t, kind, _lab in paras:
        plain = TIME_PAREN.sub('', t)
        for m in SPACE_BAD.finditer(plain):
            n_sp += 1
            errs.append('第%d章第%d段 中英文间有空格：…%s…'
                        % (c, s, plain[max(0, m.start() - 6):m.end() + 6]))
        for w in META_WORDS:
            if w in t:
                errs.append('第%d章第%d段 出现元话语「%s」' % (c, s, w))
        # 标黄占位符 «...» 必须由 build/resolve 全部替换；不对称配对会静默漏进正文
        for ch in ('«', '»'):
            if ch in t:
                errs.append('第%d章第%d段 残留标黄占位符「%s」，检查占位是否严格成对（«词»）' % (c, s, ch))
    head = ('章 %d ｜ 段 %d（a %d / i %d）｜ 正文汉字 %d ｜ 空格 %d'
            % (len(ns['SECTIONS']), len(paras),
               sum(1 for p in paras if p[3] == 'a'),
               sum(1 for p in paras if p[3] == 'i'),
               len(re.findall(r'[\u4e00-\u9fff]', ''.join(p[2] for p in paras))), n_sp))
    return (not errs), [head] + errs

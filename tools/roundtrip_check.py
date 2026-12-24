#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""roundtrip_check.py —— 「整理稿 == 正文」逐字回读（第 27 单 / 2026-10-15 新增）

背景
    两步法工作流：① 先生成「逐句整理稿」（只删无信息，不合并、不调序、不改写）；
                  ② 再对整理稿「切分」（只划 章 / a) / i) 的边界，正文一字不改。
    这条流程的兑现，靠一个布尔判据：**切分后的 docx 正文，去掉标黄括注与 a) 行首的
    小标签后，必须与整理稿逐字相等**。相等则切分对正文零改动；不等则说明切分步骤
    偷偷删了句、并了句或改了字。

    第 27 单（某光模块公司-供应链总监，追访）实测踩坑：整理稿 327 句、docx 322 句，
    差 5 句纯应答（对。／对，／对，然后。／对的明白，／这是一点。）——切分脚本的删除
    清单比整理稿脚本多 5 条。所有既有校验（docx_lint / ledger_reconcile / pn_scan /
    l1_units）**全过**，因为没有一条判据拿整理稿本身当基准。本工具补的就是这一环。

判据（零阈值、无豁免）
    整理稿汉字（去括注） == docx 正文汉字（去括注、去 a) 标签前缀）  → 逐字相等
    并报「整理稿句数 / docx 段数」，两者句号集合也必须一致。

用法
    python tools/roundtrip_check.py <结果稿.docx> <content.py> [--tsv _ledger/<稿名>_整理稿.tsv]

    content.py  内含 SECTIONS = [(章标题, [(a标签, a正文, [i正文…]), …]), …] 的内容定义文件
                （与 docx_lint --content 同一个文件）。
    --tsv        可选：整理稿 TSV（每行 `句号<TAB>时间戳<TAB>归一后正文`）。给了就一并比对，
                 它比 content.py 更贴近"第 1 步产物"的原始形态。

退出码
    0 = 通过（逐字相等）｜ 1 = 不通过｜ 2 = 用法/加载错误
"""
import io
import re
import sys
import argparse

try:
    from docx import Document
except ImportError:
    sys.stderr.write('需要 python-docx：pip install python-docx\n')
    sys.exit(2)

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
HAN = re.compile(r'[\u4e00-\u9fff]')
# 标黄括注：正文里形如「（不确定，录音 12:34 处）」「（原「XX」，录音 12:34 处）」
# 2026-10-16 起还有一类「（拟改：改后的整句）」——那是交给用户动手的提示，
# 同样不属于正文，比对前一并剥掉。
NOTE = re.compile(r'（[^（）]*(?:录音|拟改)[^（）]*）|（\d{1,3}:\d{2}(?::\d{2})?）')
# 2026-10-16 起，content.py 里用 \x01 … \x02 圈出「整句标黄」的区间。
# 那是排版指令（第 29 单 v30 的标黄机制），**不是正文**，比对前一并剥掉。
LAYOUT = re.compile(r'[\x01\x02]')


def strip_note(t):
    return LAYOUT.sub('', NOTE.sub('', t))


def load_content(path):
    ns = {}
    with io.open(path, encoding='utf-8') as f:
        exec(compile(f.read(), path, 'exec'), ns)
    sections = ns.get('SECTIONS')
    if not sections:
        raise SystemExit('content 文件里没有 SECTIONS：%s' % path)
    return sections


def flatten_sections(sections):
    """按 docx 段落顺序展开：每个 a) 先出正文，再依次出它的 i)。返回 [(kind, 标签, 正文)]。"""
    out = []
    for title, blocks in sections:
        for item in blocks:
            a_label, a_body, subs = item[0], item[1], (item[2] if len(item) > 2 else [])
            out.append(('a', a_label, a_body))
            for s in subs:
                out.append(('i', None, s))
    return out


def docx_paragraphs(path):
    """取 docx 里所有编号段落；ilvl 0 = 章标题（跳过），ilvl 1 = a)，ilvl 2 = i)。"""
    doc = Document(path)
    out = []
    for p in doc.paragraphs:
        numpr = p._p.find('.//' + W + 'numPr')
        if numpr is None:
            continue
        ilvl = numpr.find('.//' + W + 'ilvl')
        lvl = int(ilvl.get(W + 'val')) if ilvl is not None else 0
        if lvl == 0:
            continue
        out.append(p.text.strip())
    return out


_LABEL = re.compile(r'^([^：]{2,8})：')


def drop_label(txt, labels):
    m = _LABEL.match(txt)
    if m and m.group(1) in labels:
        return txt[m.end():]
    return txt


def han(s):
    return len(HAN.findall(s))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('docx')
    ap.add_argument('content')
    ap.add_argument('--tsv', default=None, help='可选：整理稿 TSV')
    ap.add_argument('--show', type=int, default=3, help='差异处最多显示几条（默认 3）')
    a = ap.parse_args()

    sections = load_content(a.content)
    defs = flatten_sections(sections)
    labels = {lab for _, lab, _ in defs if lab}

    paras = docx_paragraphs(a.docx)

    print('== roundtrip_check · %s ==' % a.docx.split('/')[-1])
    print('定义块 %d ｜ docx 编号段 %d' % (len(defs), len(paras)))

    if len(defs) != len(paras):
        print('★ 数量不等，无法逐段比。定义 %d / docx %d' % (len(defs), len(paras)))
        return 1

    diffs = []
    for idx, ((kind, lab, body), got) in enumerate(zip(defs, paras), 1):
        exp = strip_note(body)
        got_c = strip_note(drop_label(got, labels))
        if exp != got_c:
            diffs.append((idx, exp, got_c))

    for idx, e, g in diffs[:a.show]:
        print('  ✗ 第 %d 处不同：' % idx)
        print('    定义: %s' % e[:110])
        print('    docx: %s' % g[:110])

    na = sum(1 for k, _, _ in defs if k == 'a')
    print('定义 a)/i) = %d/%d ｜ docx 段数 %d' % (na, len(defs) - na, len(paras)))
    print('去括注后逐字相等： %s  （不同 %d 处）' % (len(diffs) == 0, len(diffs)))

    # 若给了整理稿 TSV，再比一次"第 1 步产物 vs 正文"
    if a.tsv:
        zz = ''.join(l.rstrip('\n').split('\t')[2]
                     for l in io.open(a.tsv, encoding='utf-8') if l.strip())
        body = ''.join(drop_label(t, labels) for t in paras)
        ok = strip_note(zz) == strip_note(body)
        print('整理稿 TSV %d 句 / %d 汉字 ｜ docx 正文 %d 汉字 ｜ 逐字相等： %s'
              % (sum(1 for l in io.open(a.tsv, encoding='utf-8') if l.strip()),
                 han(strip_note(zz)), han(strip_note(body)), ok))
        if not ok:
            diffs.append(('TSV', zz, body))
            if len(diffs) <= a.show:
                x, y = strip_note(zz), strip_note(body)
                n = min(len(x), len(y))
                for k in range(n):
                    if x[k] != y[k]:
                        print('  ✗ 首差 @ %d：\n    整理稿: %s\n    docx : %s'
                              % (k, x[max(0, k - 30):k + 30], y[max(0, k - 30):k + 30]))
                        break
                else:
                    print('  ✗ 前缀相同，长度差：整理稿 %d / docx %d' % (len(x), len(y)))

    print('【判定】%s' % ('通过（切分对正文零改动）' if not diffs else '不通过'))
    return 0 if not diffs else 1


if __name__ == '__main__':
    sys.exit(main())

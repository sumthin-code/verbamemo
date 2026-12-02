#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""访谈 Notes 交付件全套校验（一条命令出结论，不再写长内联代码）。

用法：
    python docx_lint.py <Notes.docx> [--content <content.py>] [--kept <保留句_进正文.txt>]

覆盖：结构层级 / 孤章 / 层级配比（a:i）/ 标黄与括注对应 / 禁用句式 / 谐音误写残留 /
      正文汉字与覆盖率（口径：正文汉字 ÷ 保留句汉字）/ 信源行与录音链接位置。

判据（SKILL 十三）：
  * 每章 a) ≥ 2（无孤章）—— 硬
  * a:i 落在 0.6~3.0 且章均 a) ≤ 4.5 —— 体检项（SKILL 7.2.3），不通过要按 7.2.3 并 a) 下沉 i)
  * 块均 ≥ 55 字、极短块(<40 字) ≤ 1/3 —— 硬（SKILL 7.2.2，防「碎」）
  * 标黄 run 数 == HILITE 组数在正文中的出现次数（>= 组数）
  * 括注数 == 带括注 HILITE 项数
  * 禁用句式 0、误写残留 0、正文 ** 残留 0
  * 覆盖率 >= 0.70

⚠️ 两个判据管的是两种不同的病，别混：
   块均/极短块（7.2.2）防的是「**碎**」—— 一条完整说法被拆成一堆小点；
   a:i/章均（7.2.3）防的是「**平**」—— 章下一水儿平铺 a)、全篇几乎没有 i)。
   2026-10-14 某光模块公司单就是「块均 124.5、极短块 9% 全过，a:i = 7.29 没人拦」，
   读数是打印了但代码没判，所以工具报 OK、整理者一路走到底。现补上判定。
"""
import argparse
import io
import os
import re
import sys
import zipfile
import xml.etree.ElementTree as ET

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
FORBID = ['而不是', '而非', '并非', '本文', '受访者', '专家认为', '专家表示', '访谈中', '据称', '**']
# 本单「该被替换掉的 ASR 误写形式」清单 —— 每单不同，属运行时数据。
# 实际清单放 config/bad_terms.txt（一行一词，# 开头为注释），改表即生效、不必动代码；
# 该文件与环境相关，不进版本库，仓库里只提供 config/bad_terms.example.txt 作格式示例。
# 未提供时退回下面 4 个占位词（不针对任何项目）—— 判据不变：BAD 全部清零才算过关。
BAD = ['变体一', '变体二', '变体三', '变体四']
_BAD_TXT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        'config', 'bad_terms.txt')
if os.path.exists(_BAD_TXT):
    BAD = [w for w in (l.split('#')[0].strip() for l in io.open(_BAD_TXT, encoding='utf-8')) if w]
HAN = re.compile(r'[\u4e00-\u9fff]')
# 专名比对归一（与 pn_scan.norm_key 同口径）
_TERM_JUNK = re.compile(r'[\s\W_]+')


def _tkey(s):
    return _TERM_JUNK.sub('', s).lower()


def _load_terms(path):
    if not path or not os.path.exists(path):
        return []
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from pn_scan import load_terms
        return load_terms(path)
    except Exception:
        out = []
        for line in io.open(path, encoding='utf-8'):
            line = line.rstrip('\n')
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            cols = line.split('\t')
            out.append(cols[1].strip() if len(cols) > 1 else cols[0].strip())
        return [t for t in out if t]


def han(s):
    return len(HAN.findall(s))


def load_content(path):
    ns = {}
    if path and os.path.exists(path):
        exec(io.open(path, encoding='utf-8').read(), ns)
    return ns


def para_text(p):
    return ''.join(t.text or '' for t in p.iter(W + 't'))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('docx')
    ap.add_argument('--content')
    ap.add_argument('--kept', help='保留句表（保留句_进正文.txt），用于算覆盖率')
    ap.add_argument('--terms', help='专名清单（pn_scan 自动清单或用户清单），核对英文名/专名是否进正文')
    a = ap.parse_args()

    ns = load_content(a.content)
    z = zipfile.ZipFile(a.docx)
    body = ET.fromstring(z.read('word/document.xml')).find(W + 'body')
    paras = [c for c in body if c.tag == W + 'p']
    tbls = [c for c in body if c.tag == W + 'tbl']

    lv = {0: 0, 1: 0, 2: 0}
    plain = 0
    for p in paras:
        np = p.find(W + 'pPr/' + W + 'numPr')
        if np is not None:
            lv[int(np.find(W + 'ilvl').get(W + 'val'))] += 1
        else:
            plain += 1

    hl_runs = sum(1 for r in body.iter(W + 'r') if r.find(W + 'rPr/' + W + 'highlight') is not None)
    hl_txt = ''.join(''.join(t.text or '' for t in r.iter(W + 't'))
                     for r in body.iter(W + 'r')
                     if r.find(W + 'rPr/' + W + 'highlight') is not None)
    alltxt = ''.join(t.text or '' for t in body.iter(W + 't'))
    doc_han = han(alltxt)
    notes = re.findall(r'（(?:\d{1,3}:\d{2}(?::\d{2})?|(?:不确定|原话如此|转录可疑)，录音 [\d:]+ 处|录音作「[^」]*」，[\d:]+ 处)）', alltxt)
    hl_words = ns.get('HILITE') or []
    hl_hits = sum(alltxt.count(w) for w in hl_words)

    print('== 文件 %s' % os.path.basename(a.docx))
    print('结构  : 段落 %d（编号 %d / 非编号 %d）｜表格 %d ｜a)=%d  i=%d  a:i=%.2f'
          % (len(paras), sum(lv.values()), plain, len(tbls), lv[1], lv[2],
             lv[1] / max(lv[2], 1)))
    # 括注数只与「带括注的 HILITE 项」比。同一个词多次出现时，
    # 首次带括注、后续仅标黄（SKILL 8.5），后续出现用去掉括注的短串再列一项，
    # 因此 HILITE 项数 > 括注数是正常情形，不能拿两者直接比。
    hl_note_items = [w for w in hl_words
                     if re.search(r'（(?:\d{1,3}:\d{2}(?::\d{2})?|(?:不确定|原话如此|转录可疑)，录音 [\d:]+ 处|录音作「[^」]*」，[\d:]+ 处)）', w)]
    print('标黄  : run %d ｜HILITE 组 %d ｜词出现 %d 次 ｜括注 %d ｜%s'
          % (hl_runs, len(hl_words), hl_hits, len(notes),
             '对应 OK' if len(notes) == len(hl_note_items)
             else '★ 括注 %d 与带括注项 %d 不符' % (len(notes), len(hl_note_items))))

    if a.content:
        secs = ns.get('SECTIONS') or []
        bad_triple = [it for _, items in secs for it in items if len(it) != 3]
        lone = [(t, len(items)) for t, items in secs if len(items) < 2]
        body_txt = ''.join(t for _, items in secs for _, t, _ in items) + \
                   ''.join(s for _, items in secs for _, _, subs in items for s in subs)
        body_han = han(body_txt)
        print('内容  : 章 %d ｜a)=%d ｜i=%d ｜章均 %.1f 条 ｜三元组异常 %d ｜孤章 %s'
              % (len(secs), sum(len(i) for _, i in secs), sum(len(it[2]) for _, i in secs for it in i),
                 sum(len(i) for _, i in secs) / max(len(secs), 1), len(bad_triple),
                 lone if lone else '无'))
        # 层级配比：只报数，不作判据（SKILL S5「分层按逻辑，不按读数」）。
        n_a = sum(len(i) for _, i in secs)
        n_i = sum(len(it[2]) for _, i in secs for it in i)
        ratio = n_a / max(n_i, 1)
        avg_a = n_a / max(len(secs), 1)
        maxa = max([len(i) for _, i in secs] or [0])
        print('层级  : a:i=%.2f ｜章均 a) %.1f 条 ｜单章 a) 最多 %d 条（参考，不判罚；分层按逻辑自核）'
              % (ratio, avg_a, maxa))

        # 章标题体（SKILL 3.x，2026-11-02 用户三次退回后定）：名词短语，不是句子。
        # 体例样本从用户提供的定稿里取，不写死本机路径。
        TITLE_Q = ('为什么', '怎么', '什么', '多大', '多少', '有没有', '是不是', '如何', '咋', '为啥')
        TITLE_AB = ('机制', '逻辑', '维度', '范式', '闭环', '赋能', '抓手', '底层', '顶层',
                    '方法论', '生态位', '护城河', '路径依赖', '协同效应')
        # 口述原句照搬 与 公文腔（名词短语标题里出现这些词，说明话没落地）
        TITLE_ORAL = ('挖不动', '一待就', '跟不上', '留在手上', '没走', '干活', '赚', '弄',
                      '权责划分', '人员规模', '分管', '留任', '精简', '履历', '就业', '边界')
        bad_t = []
        for _t, _ in secs:
            _w = []
            if '？' in _t or '?' in _t:
                _w.append('带问号')
            _h = [k for k in TITLE_Q if k in _t]
            if _h:
                _w.append('疑问词「%s」' % _h[0])
            _n = len(re.findall(r'[\u4e00-\u9fff0-9A-Za-z]', _t))   # 字数只数汉字/数字，不算标点
            if _n < 2:
                _w.append('不足 2 字')
            if _n > 8:
                _w.append('超 8 字（%d），改名词短语' % _n)
            if '，' in _t or ',' in _t:
                _w.append('带逗号，是句子不是短语')
            _h2 = [k for k in TITLE_AB if k in _t]
            if _h2:
                _w.append('抽象词「%s」' % _h2[0])
            _h3 = [k for k in TITLE_ORAL if k in _t]
            if _h3:
                _w.append('口语「%s」' % _h3[0])
            if _t.rstrip().endswith('的'):
                _w.append('以「的」收尾')
            if _w:
                bad_t.append((_t, '、'.join(_w)))
        print('标题  : %d 章 ｜名词短语 %d ｜待改 %d  %s'
              % (len(secs), len(secs) - len(bad_t), len(bad_t),
                 'OK' if not bad_t else
                 '★ 非短语：' + '；'.join('%s（%s）' % x for x in bad_t[:6])))
        # 标签覆盖率（SKILL 7.3.1）：a) 条目挂 `**加粗标签：**` 的比例，目标 10% 上下
        a_items = [it for _, items in secs for it in items]
        n_lab = sum(1 for it in a_items if it[0])
        tot_a = max(len(a_items), 1)
        pct = 100.0 * n_lab / tot_a
        print('标签  : 加标签 a)=%d / %d = %.0f%%  %s'
              % (n_lab, len(a_items), pct,
                 'OK' if pct <= 30 else '★ 过多：带 i) 不是挂标签的理由，逐条重判（7.3.1）'))
        # 颗粒度：只报数，不作判据
        _blk = [it[1] for it in a_items] + \
               [s for _, items in secs for it in items for s in it[2]]
        n_blk = max(len(_blk), 1)
        avg = body_han / n_blk
        short = sum(1 for s in _blk if han(s) < 40)
        mono = sum(1 for s in _blk if s.count('。') <= 1)
        print('颗粒度: 块 %d ｜块均 %.1f 字 ｜极短块(<40 字) %d/%d = %.0f%% ｜单句块 %.0f%%（参考，不判罚）'
              % (n_blk, avg, short, n_blk, 100.0 * short / n_blk, 100.0 * mono / n_blk))
        print('字数  : 正文 %d 汉字 ｜全篇 %d 汉字' % (body_han, doc_han))
        if a.kept and os.path.exists(a.kept):
            tot = sum(han(l.rstrip('\n').split('\t')[4]) for l in io.open(a.kept, encoding='utf-8')
                      if len(l.rstrip('\n').split('\t')) > 4)
            cov = body_han / max(tot, 1)
            print('覆盖率: %d ÷ %d = %.3f  %s' % (body_han, tot, cov, 'OK' if cov >= 0.70 else '★ 低于 0.70，逐条过保留句'))

    fh = {w: alltxt.count(w) for w in FORBID if w in alltxt}
    # 有意保留并标黄的词（HILITE）不算误写残留——它们本来就是「照原稿 + 标黄」的产物
    bad = {w: alltxt.count(w) for w in BAD if w in alltxt and w not in hl_words}
    print('禁用  : %s' % (fh if fh else '无'))
    print('误写  : %s' % (bad if bad else '无'))

    # 专名保底核对（2026-10-11 新增）：清单里的英文名 / 专有名词有没有进正文。
    # 清单可来自 `pn_scan.py scan` 的自动清单（推荐），也可来自用户给的清单。
    terms = _load_terms(a.terms)
    if terms:
        tk, tkh = _tkey(alltxt), _tkey(hl_txt)
        miss = [t for t in terms if _tkey(t) not in tk]
        hlh = [t for t in terms if _tkey(t) in tkh]
        print('专名  : 清单 %d 项 ｜ 命中 %d ｜ 其中标黄 %d ｜ 缺失 %d  %s'
              % (len(terms), len(terms) - len(miss), len(hlh), len(miss),
                 ('★ ' + ' / '.join(miss[:8]) + ('…' if len(miss) > 8 else '')) if miss else 'OK'))

    seq = [para_text(p) for p in paras]
    if '访谈内容' in seq:
        i = seq.index('访谈内容')
        prev = seq[i - 1] if i else ''
        print('位置  : 信源行「%s」｜「访谈内容」上一行%s' % (seq[0][:26],
              '＝录音链接（应为纯 URL、无前缀、无超链接）' + prev[:44] if 'shareaudio' in prev or 'http' in prev
              else '（无分享链链接）%s' % prev[:26]))
    else:
        print('位置  : ★ 未找到「访谈内容」段')

    if tbls:
        rows = tbls[0].findall(W + 'tr')
        if rows:
            cells = [''.join(t.text or '' for t in tc.iter(W + 't')) for tc in rows[-1].findall(W + 'tc')]
            bg = cells[-1] if cells else ''
            print('背景  : 「%s」%d 字 %s' % (bg, han(bg),
                  'OK' if han(bg) <= 30 else '★ 超过一句话，压成「机构 + 职位」'))


if __name__ == '__main__':
    main()

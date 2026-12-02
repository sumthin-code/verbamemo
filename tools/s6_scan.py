# -*- coding: utf-8 -*-
"""s6_scan.py —— 指代悬空 + 转录可疑句的硬闸门（S6，第 46 单定案）

为什么非要这一件
    第 46 单（某数据中心项目）交付后用户指出两件事：
      「多少有点真，要不然他也不至于不敢回来。像这种又少指代了，为什么一直有这个问题？」
      「有一些看起来不太合逻辑、可能是转录导致的看起来有点奇怪的也要标黄和时间」
    查下来是工具的判据错了，不是没跑工具：
      · `mid_ref_scan.py` 的 `has_actor()` 只问「这句有没有代词」，有「他」就放行。
        于是「他也不至于不敢回来」这种**有代词但没名字**的句子，一条都报不出来；
      · 更根本的：**整篇 6174 字，一次都没出现目标人的姓名**。全文用「他」指目标人，
        每段开头都是「他」，读者从第一句就不知道在说谁。没有任何工具检查这一条。

判据（两条硬规则 + 两组信号）
    硬规则 1  全文点名：正文里必须出现**人物姓名/称呼**，不能通篇只有「他」。
              代词 ≥ `--min-pron`（默认 8）而专名清单（`--names`）一个都没出现 → 直接失败。
    硬规则 2  段首不悬空：每段第一句不许以代词起头，除非该段之前已经出现过对应专名。

    A 组 指代信号（待人定夺，不是判据）
      A0 全文无点名        —— 硬规则 1 触发时，把所有段首代词一并列出
      A5 事物指代悬空      —— 「那个/这种/那边/另外的」后面直接接谓语或标点，缺中心语。
                              补的**不是人名**，是「哪一块业务／哪类事故／哪一批人」——
                              第 46 单用户原话：「又不是缺人称，可能是缺事情、物品之类的」。
      A1 段首代词          —— 段首 8 字内有 他/她/它/他们
      A2 句中无先行        —— 句中出现代词，但本段此前 + 上两段都没有候选先行词
      A3 指代跳变          —— 同段内出现 ≥2 个不同人名 + ≥2 个代词（谁是「他」说不清）
      A4 性别混用          —— 正文同时用「他」和「她」，且 `--female` 给了女性人名

    B 组 转录/口述可疑（这类**不改字**，原样保留 + 标黄 + 录音时间）
      B1 应声孤句          —— 整句 ≤6 字，只由 对/是/有/没有/嗯/哦/好/行/可以/不是 等构成
      B2 向对方求证        —— 专家句里带 对吧/是吧/对不对/你知道吗/你说
      B3 残缺起句          —— 句首 是/对/有/没有/不是/在/但 且全句 ≤10 字、无专名无代词
      B4 自问              —— 专家句里出现问号（问谁？读者）
      B5 重复卡顿          —— 相邻 2~4 字重复两次以上
      B6 主语缺失          —— 句首直接是「外部的关系/在快走了/肯定明面上」这类状语/判断，
                              全句无施事（这条机器只能猜，宁可多报）

用法
    python tools/s6_scan.py content.py --names 张总,李工,王总,赵工
    python tools/s6_scan.py content.py --names ... --timemap _时间表.tsv --out _s6_待判.tsv
    python tools/s6_scan.py content.py --names ... --strict     # 有待判项就 exit 1

判完怎么办
    `_s6_待判.tsv` 每一行都要填「处置」：
      补     —— 补主语/先行词（同时记 `_指代补入.tsv`）
      标黄   —— 读不通且无法确定原意：正文原字不动，进 HILITE，括注
                「（原话如此，录音 MM:SS 处）」，时间去 `align_time.py` / `hl_time.py` 取
      放行   —— 上下文已经交代清楚，不改
    `--strict` 下空着就失败。这一条是硬闸门：**不许「跑完没报就过」**。
"""
import argparse
import io
import os
import re
import sys

PRON = ['他们', '她们', '它们', '他', '她', '它']
# A5：指示词后面直接接谓语或标点 → 中心语丢了。接名词的（这个公司/那块业务）不算。
# 第 46 单用户原话：「又不是缺人称，可能是缺事情、物品之类的」。
THING = re.compile(r'(这|那)(个|种|样|些|块|边|件事|一回事)(?=[，。；：、！？]|是|都|也|就|应该|可能|要|得|会|不|没|算|跟|和|在)')
THING2 = re.compile(r'(?:^|[，。；])(另外的|别的|同样的|反过来的)')
DEMO_HEAD = ['这个', '那个', '这些', '那些', '这种', '那种', '这样', '那样', '这块', '那块的']
RESP = ['对', '是', '有', '没有', '嗯', '哦', '好', '行', '可以', '不是', '当然', '清楚',
        '确实', '是的', '对的', '没有没有', '算是']
ASK_TAIL = ['对吧', '是吧', '对不对', '是不是', '你知道吗', '你知道吧', '你说呢', '对吧？']
SUBJ = ['公司', '集团', '事业部', '数据中心', '项目', '团队', '客户', '领导', '老板', '工程师',
        '总监', '经理', '董事长', '总裁', '副总裁', '宽带', '机房', '业务', '行业', '部门']
TITLE = re.compile(r'[\u4e00-\u9fff]{1,3}(?:总|董|董事长|经理|总监|工程师|副总裁|总裁)')
LATIN = re.compile(r'[A-Za-z][A-Za-z0-9&.\-]{1,}')

# 句首常见的「状语/判断」起句，读起来缺主语
BARE_HEAD = ['外部', '内部', '早期', '后期', '前期', '当时', '肯定', '肯定明面上', '在快',
             '这个时候', '那个时候', '第一次', '后面', '原来']


# 「其他」占正文里「他」字的一半以上，不排掉，一跑就是几十条假阳性
NOT_PRON = ['其他', '其它', '他日', '他处', '他方', '他律', '他者']


def strip_fake(t):
    for w in NOT_PRON:
        t = t.replace(w, '某某')
    return t


def norm(s):
    return re.sub(r'（[^（）]*）', '', s)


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


def load(content):
    ns = {}
    exec(compile(io.open(content, encoding='utf-8').read(), content, 'exec'), ns)
    secs = []
    for ci, (title, items) in enumerate(ns['SECTIONS'], 1):
        paras = []
        for item in items:
            for blk in [item[1]] + list(item[2]):
                if blk:
                    paras.append(blk)
        secs.append((title, paras))
    return secs, ns


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('content')
    ap.add_argument('--names', default='', help='本篇会出现的所有人名/称呼，逗号分隔（必给）')
    ap.add_argument('--female', default='', help='女性人物的名字/称呼，用于查他/她混用')
    ap.add_argument('--timemap', default='', help='align_time.py 产出的 _时间表.tsv')
    ap.add_argument('--out', default='')
    ap.add_argument('--min-pron', type=int, default=8)
    ap.add_argument('--strict', action='store_true')
    ap.add_argument('--rules', default='A,B', help='只跑 A（指代）或 B（可疑句）')
    a = ap.parse_args()

    secs, ns = load(a.content)
    body = ''.join(p for _, ps in secs for p in ps)
    given = [x.strip() for x in a.names.split(',') if x.strip()]
    auto = sorted(set(TITLE.findall(body)) | set(LATIN.findall(body)))
    names = given or auto
    female = [x.strip() for x in a.female.split(',') if x.strip()]

    times = {}
    if a.timemap:
        for line in io.open(a.timemap, encoding='utf-8').read().splitlines()[1:]:
            f = line.split('\t')
            if len(f) >= 7:
                times[(int(f[0]), int(f[2]), int(f[3]))] = f[5]

    n_pron = sum(body.count(p) for p in PRON[:3])
    hit_names = [n for n in names if n in body]

    rows = []
    runA = 'A' in a.rules
    runB = 'B' in a.rules

    # 硬规则 1：通篇只有「他」
    fatal = []
    if runA and n_pron >= a.min_pron and not hit_names:
        fatal.append('全文没有点名任何人（代词 %d 次）：%s' % (n_pron, '、'.join(PRON[:3])))

    # 全篇按顺序摊平一次，供「往前看有没有先行词」用（别在循环里重复切句）
    flat = []
    for c, (t, ps) in enumerate(secs, 1):
        for j, para in enumerate(ps, 1):
            for kk, s in enumerate(sents(norm(para)), 1):
                flat.append(((c, j, kk), s))
    pos = {key: i for i, (key, _) in enumerate(flat)}

    def look_back(ci, pi, k, window=20):
        """往前看 window 句，返回 (最近一次人名的距离, 窗口里出现过的人名集合)。

        「前文有人名」不等于「读者知道这个他是谁」。第 46 单的
        「多少有点真，要不然他也不至于不敢回来」前文确实有张总/王总，
        但最近的那个名字在十几句之前，中间还夹着集团内其他公司——
        老判据（有没有代词）放行，新判据（名字离多远、几个候选）才报得出来。
        """
        i = pos.get((ci, pi, k))
        if i is None:
            return 0, set()
        back = flat[max(0, i - window):i]
        hits = [(j, n) for j, (_, s) in enumerate(back) for n in names if n in s]
        if not hits:
            return 99, set()
        return len(back) - hits[-1][0], set(n for _, n in hits)

    for ci, (title, paras) in enumerate(secs, 1):
        seen_names = set()
        for pi, para in enumerate(paras, 1):
            ss = sents(norm(para))
            for k, s in enumerate(ss, 1):
                here = times.get((ci, pi, k), '')
                st = strip_fake(s)
                pron_at = [(p, st.find(p)) for p in PRON if p in st]
                early = [(p, i) for p, i in pron_at if i < 5]
                ns_in = [n for n in names if n in s]
                for n in ns_in:
                    seen_names.add(n)

                if runA:
                    if k == 1 and early and not (seen_names - set(ns_in)):
                        rows.append((ci, pi, k, 'A1', '段首代词「%s」，此前没点过名' % early[0][0], s, here))
                    elif pron_at and not ns_in:
                        dist, seen = look_back(ci, pi, k)
                        if dist == 99:
                            subj_recent = any(w in ''.join(x for _, x in flat[max(0, pos.get((ci, pi, k), 0) - 20):pos.get((ci, pi, k), 0)]) for w in SUBJ)
                            if not subj_recent:
                                rows.append((ci, pi, k, 'A2', '句中「%s」前文没有可承接的人或物' % pron_at[0][0], s, here))
                        elif dist > 12:
                            rows.append((ci, pi, k, 'A2', '句中「%s」上一个名字在 %d 句之前' % (pron_at[0][0], dist), s, here))
                        elif len(seen) >= 2 and dist >= 8:
                            rows.append((ci, pi, k, 'A2', '句中「%s」前面有 %d 个候选（%s），指谁不明'
                                         % (pron_at[0][0], len(seen), '、'.join(sorted(seen))), s, here))
                    if len(set(ns_in)) >= 2 and len(pron_at) >= 2:
                        rows.append((ci, pi, k, 'A3', '同段 %d 个人名 + %d 个代词，谁是谁说不清'
                                     % (len(set(ns_in)), len(pron_at)), s, here))
                    if female and ('他' in st and '她' in st):
                        rows.append((ci, pi, k, 'A4', '同句「他」「她」并用', s, here))
                    mt = THING.search(st) or THING2.search(st)
                    if mt:
                        a0 = max(0, mt.start() - 12)
                        b0 = min(len(st), mt.end() + 12)
                        rows.append((ci, pi, k, 'A5',
                                     '事物指代「%s」缺中心语：…%s…' % (mt.group(0), st[a0:b0]),
                                     s, here))

                if runB:
                    bare = re.sub(r'[，。！？、；：\s]', '', s)
                    if len(bare) <= 6 and any(bare.startswith(x) for x in RESP) and len(bare) <= 6:
                        if bare in RESP or bare.rstrip('的') in RESP or len(bare) <= 3:
                            rows.append((ci, pi, k, 'B1', '整句只有应声（%d 字）' % len(bare), s, here))
                    if any(t in s for t in ASK_TAIL):
                        rows.append((ci, pi, k, 'B2', '句尾向访谈方求证', s, here))
                    if len(bare) <= 10 and not ns_in and not pron_at and \
                            any(s.startswith(h) for h in BARE_HEAD):
                        rows.append((ci, pi, k, 'B3', '状语起句、全句没有施事', s, here))
                    if '？' in s or '?' in s:
                        rows.append((ci, pi, k, 'B4', '陈述里夹问号', s, here))
                    if not ns_in and not pron_at and re.match(r'^(多少|有些|有的|大部分|一般|确实|真的|其实|基本上|差不多)', s):
                        rows.append((ci, pi, k, 'B7', '程度副词起句、本句没有话题', s, here))
                    m = re.search(r'([\u4e00-\u9fff]{2,4})\1', s)
                    if m:
                        rows.append((ci, pi, k, 'B5', '重复卡顿「%s」' % m.group(0), s, here))

    # 硬规则 2 的汇总提示
    nA1 = sum(1 for r in rows if r[3] == 'A1')

    print('章 %d ｜ 块 %d ｜ 正文 %d 字 ｜ 代词 %d 次 ｜ 专名命中 %d/%d'
          % (len(secs), sum(len(p) for _, p in secs), len(body), n_pron, len(hit_names), len(names)))
    if not given:
        print('！ 没给 --names，以下按正文里带职位后缀的词自动推断：%s' % '、'.join(auto or ['（一个都没有）']))
    for f in fatal:
        print('✗ 硬规则：' + f)
    print('待判 %d 条（段首代词 %d）' % (len(rows), nA1))

    pending = rows
    checked = 0
    if a.strict and a.out and os.path.exists(a.out):
        done = {}
        for line in io.open(a.out, encoding='utf-8').read().splitlines()[1:]:
            f = line.split('\t')
            if len(f) >= 9:
                done[(f[0].strip(), f[1].strip(), f[2].strip(), f[3].strip())] = (f[7].strip(), f[8].strip())
        pending = []
        for r in rows:
            key = (str(r[0]), str(r[1]), str(r[2]), r[3])
            act, why = done.get(key, ('', ''))
            if act in ('补', '标黄', '放行') and why:
                checked += 1
            else:
                pending.append(r)
        print('逐条处置已核 %d 条，未处置 %d 条' % (checked, len(pending)))
    elif a.out:
        lines = ['章\t段\t句\t规则\t提示\t句子\t时间\t处置\t理由']
        for r in rows:
            lines.append('%d\t%d\t%d\t%s\t%s\t%s\t%s\t\t' % r)
        io.open(a.out, 'w', encoding='utf-8', newline='\n').write('\n'.join(lines) + '\n')
        print('写出 %s' % a.out)
    else:
        for r in rows:
            print('第%d章第%d段第%d句｜%s｜%s｜%s' % (r[0], r[1], r[2], r[3], r[4], r[5][:50]))

    if a.strict and (fatal or pending):
        sys.stderr.write('S6 未通过：硬规则 %d 条、待判 %d 条\n' % (len(fatal), len(pending)))
        sys.exit(1)


if __name__ == '__main__':
    main()

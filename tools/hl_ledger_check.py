# -*- coding: utf-8 -*-
"""S6b 闸门：校验逐段通读表与标黄台账，防止「只跑脚本、不逐段读」。

判据（任一条不过即 exit 1）：
  1. `_s6b_通读.tsv` 五列：章 段 句数 结论 说明；行数 == content.py 正文段数；
     章-段序列与正文段落顺序逐行相同，结论只能是 过／标黄／补／换括注；
  2. `_标黄台账.tsv` 八列：章 段 句号 原句 类 证据 裁定 时间；
     末尾有覆盖行 `# 通读覆盖 1–N 章 M 段（正文）`，M == 正文段数；
  3. 台账每条「证据」写到句（含「第N句」）；裁定只能是 标黄／补／换括注；
     标黄与换括注必须写 MM:SS；
  4. 台账里每条标黄的（章,段），通读表对应行结论必须是 标黄；
  5. 标黄＋换括注条数 == 成品 docx 的括注数（三种括注合计）。

用法：
    python tools/hl_ledger_check.py --read-log <_s6b_通读.tsv> --ledger <_标黄台账.tsv> \
        --content content.py [--docx 成品.docx]

只做格式与数量对账，不判断标黄选得对不对；选得对不对仍由 S6b 三步裁定人工定。
"""
import argparse
import io
import os
import re
import sys

HDR_LOG = ['章', '段', '句数', '结论', '说明']
HDR_HL = ['章', '段', '句号', '原句', '类', '证据', '裁定', '时间']
COVER = re.compile(r'^#\s*通读覆盖.*?(\d+)\s*段')
EVID = re.compile(r'第\s*\d+\s*句')
TS = re.compile(r'^\d{1,3}:\d{2}(?::\d{2})?$')
NOTE = re.compile(r'（(?:\d{1,3}:\d{2}(?::\d{2})?|(?:不确定|原话如此|转录可疑)，(?:录音 )?\d{1,3}:\d{2} 处|录音作「[^」]*」，\d{1,3}:\d{2} 处)）')
VERDICT = ('过', '标黄', '补', '换括注')


def para_list(path):
    """正文段落顺序：[(章, 段), ...]，a 与每个 i 各一段。"""
    ns = {}
    exec(compile(io.open(path, encoding='utf-8').read(), path, 'exec'), ns)
    out = []
    for ci, (title, items) in enumerate(ns['SECTIONS'], 1):
        seg = 0
        for it in items:
            seg += 1
            out.append((ci, seg))
            for _ in (it[-1] or []):
                seg += 1
                out.append((ci, seg))
    return out


def read_tsv(path):
    rows, cover = [], None
    for line in io.open(path, encoding='utf-8').read().split('\n'):
        if not line.strip():
            continue
        if line.startswith('#'):
            if line.startswith('# 通读覆盖'):
                cover = line.strip()
            continue
        rows.append([x.strip() for x in line.split('\t')])
    return rows, cover


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--read-log', required=True)
    ap.add_argument('--ledger', required=True)
    ap.add_argument('--content', required=True)
    ap.add_argument('--docx', default='')
    a = ap.parse_args()

    for p, name in ((a.read_log, '_s6b_通读.tsv'), (a.ledger, '_标黄台账.tsv')):
        if not os.path.exists(p):
            sys.exit('!! 没有 %s：S6b 视为没做' % name)

    paras = para_list(a.content)
    bad = []

    # 1. 通读表
    log, _ = read_tsv(a.read_log)
    if not log:
        bad.append('通读表为空')
    else:
        if log[0][:5] != HDR_LOG:
            bad.append('通读表表头不是五列：%s' % log[0])
        body = log[1:]
        if len(body) != len(paras):
            bad.append('通读表 %d 行，正文 %d 段' % (len(body), len(paras)))
        for i, (c, (ch, seg)) in enumerate(zip(body, paras), 2):
            if len(c) < 5:
                bad.append('通读表第%d行不足五列' % i)
                continue
            if c[0] != str(ch) or c[1] != str(seg):
                bad.append('通读表第%d行章段 %s-%s，正文应为 %d-%d' % (i, c[0], c[1], ch, seg))
            if c[3] not in VERDICT:
                bad.append('通读表第%d行结论不合法：%s' % (i, c[3]))
            desc = c[4] if len(c) > 4 else ''
            if len(desc) < 4 or len(desc) > 20 or desc in ('已读', '无异常', '无', '过', '已读，无异常', '已读；无异常'):
                bad.append('通读表第%d行说明没写本段讲什么（要 4–20 字）：%s' % (i, desc[:24]))
    log_map = {}
    for c in log[1:]:
        if len(c) >= 4:
            log_map[(c[0], c[1])] = c[3]

    # 2-4. 台账
    hl, cover = read_tsv(a.ledger)
    if not hl:
        bad.append('标黄台账为空')
    else:
        if hl[0][:8] != HDR_HL:
            bad.append('台账表头不是八列：%s' % hl[0])
    if not cover:
        bad.append('台账末尾没有覆盖行「# 通读覆盖 1–N 章 M 段（正文）」')
    else:
        m = COVER.search(cover)
        if not m:
            bad.append('覆盖行读不出段数：%s' % cover)
        elif int(m.group(1)) != len(paras):
            bad.append('覆盖行写 %s 段，正文实际 %d 段' % (m.group(1), len(paras)))

    n_mark = 0
    for i, c in enumerate(hl[1:], 2):
        if len(c) < 8:
            bad.append('台账第%d行不足八列' % i)
            continue
        ch, seg, no, sent, typ, ev, verdict, ts = c[:8]
        if not (ch.isdigit() and seg.isdigit() and no.isdigit()):
            bad.append('台账第%d行 章/段/句号 不是数字' % i)
        if not typ:
            bad.append('台账第%d行 类 为空' % i)
        if not EVID.search(ev):
            bad.append('台账第%d行 证据没写到句（缺「第N句」）：%s' % (i, ev[:24]))
        if verdict not in ('标黄', '补', '换括注'):
            bad.append('台账第%d行 裁定不合法：%s' % (i, verdict))
        if verdict in ('标黄', '换括注'):
            n_mark += 1
            if not TS.match(ts):
                bad.append('台账第%d行 标黄缺 MM:SS' % i)
            if log_map.get((ch, seg)) not in ('标黄', '换括注'):
                bad.append('台账第%d行 标黄 %s-%s，通读表该段结论不是「标黄」' % (i, ch, seg))

    # 5. 成品
    if a.docx:
        import docx
        d = docx.Document(a.docx)
        text = '\n'.join(p.text for p in d.paragraphs)
        n_doc = len(NOTE.findall(text))
        if n_doc != n_mark:
            bad.append('成品括注 %d 处，台账标黄 %d 条，对不上' % (n_doc, n_mark))

    if bad:
        print('!! S6b 未过（%d 条）：' % len(bad))
        for b in bad[:30]:
            print('  -', b)
        sys.exit(1)
    print('S6b 通过：通读 %d 段，标黄 %d 条，%s' % (len(paras), n_mark, cover))


if __name__ == '__main__':
    main()

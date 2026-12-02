#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""role_audit.py —— 说话人归属审计：闸门的分母本身对不对。

**为什么要有这个工具（2026-10-20 第 31 单收尾时补）**

之前 source_coverage.py 对齐「专家轮次」，而专家轮次由 `--speaker` 指定，
默认硬编码 `说话人1` —— 整套覆盖校验的分母来自一个默认参数：

  · 若该单的说话人1 实际是访谈方 → 分母全错，专家内容一个字都不在分母里，
    整份正文「零缺口」通过，校验比不校验更危险（给了假的绿灯）。
  · 若 ASR 说话人分离把两三轮接反 → 反接的那几轮专家内容不进分母，
    同样不可见。第 31 单的专名核对表里就留着证据：
    「您有听到他后面去了哪家公司」「我们跟销售一起背」都被标成了「专」。

所以「删除会不会遗漏」的第一问，答案是：删除逃不掉，因为源文件是基数；
但基数本身可能取错，而取错的这一步此前没有任何检查。

**专家是谁，由整理者读稿认定，脚本不给默认值（2026-10-20 用户指出）**

用户原话：「这个不能用 python 啊，是需要你来挑的。」所以本工具分两步：
scan 只摆出材料（基数 + 每个说话人最长的两轮原文），不下判断；
init / check 的 `--expert` 必填、无默认值，认定依据用 `--why` 写进签字表首行，
check 时回显，认定不一致直接拒绝。字数占比只作参考 —— 访谈方也可能话多，
第 31 单之前的某单就是说话人1 为受访者，与其它单相反。

本工具做五件事，全部是「机器列、人签字」：

  R0 基数       各说话人的轮数 / 字数 / 占比 + **原文样张**，供人认定，不作判定。
  R1 疑为访谈方 被判为「专家」的轮里，整轮都是对第二人称的提问
                → ASR 或人工把访谈方标成了专家（第 31 单 00:13 那条问句的形态）。
  R2 疑为专家   被判为「访谈方」的轮里，整轮都是第一人称经验陈述
                → **这一类才是真黑洞**：该轮不进分母，删掉它无迹可寻。
  R3 疑为并轮   同一轮内「对第二人称的提问」在前、「第一人称陈述」在后
                → ASR 把两轮并成了一轮，问句会被当成专家开头一并处理。
  R4 疑为旁场   短轮里是开车、家人之类的通话 → 进预处理删除台账。

判定线：R1–R4 未签字（第 7 列空）必须为 0，`--gate` 命中即非零退出。

用法
----
    # 1) 摆材料：基数 + 样张（不判定，不写字）
    python tools/role_audit.py scan <逐字稿.txt>

    # 2) 读样张认定后出表，依据写进首行
    python tools/role_audit.py init <逐字稿.txt> <签字表.tsv> \
        --expert 说话人N --why "轮003/035 第一人称讲本人经历；说话人2 全程提问"

    # 3) 填第 7 列（ok / 改标专家 / 改标访谈方 / 并轮已拆 / 噪声）后复核
    python tools/role_audit.py check <逐字稿.txt> <签字表.tsv> --expert 说话人N --gate

签字表列：类型 轮号 时间戳 说话人 字数 片段 裁决
匹配键：类型 + 轮号 + 片段前 10 字
首行注释：`# expert=说话人N\twhy=依据`，check 时回显并校验一致
"""
import argparse
import io
import re
import sys
from collections import Counter, OrderedDict

HEAD = re.compile(r'^说话人\s*(\d+)$')
TS = re.compile(r'^\d{1,2}:\d{2}$')
SKIP = ('AI纪要', '复制')

# 对第二人称的提问：第二人称 + 疑问成分
ASK = re.compile(r'(您|你)')
QWORD = re.compile(r'吗|呢|是不是|有没有|怎么样|什么|哪|多少|怎么|为什么|能不能|会不会|对不对|几')
# 口头反问尾巴，不算问句（专家自问自答、泛指第二人称都长这样）
TAIL = re.compile(r'(是吧|对吧|对不对|明白|好吧|知道吧|懂吧|OK|ok)[。，,？?]?$')
# 旁场通话（开车、家人、离开桌前）。只认硬信号，且只判短轮 ——
# 长轮里夹一句「等一下我在开车」是常态，那不是整轮旁场
FIELD = re.compile(r'老婆|老公|我在开车|快到了|你来了|到了没有|喂[，,。]')

# 访谈方复述 / 确认 / 提问的典型开头：命中则整轮判为访谈方，不报 R2
PARAPHRASE = re.compile(r'我跟您|我跟你|您看|你看|我想问|请问|我理解|我确认|相当于|是不是说|我的理解|我总结')

# 第一人称经验陈述（「我看」太宽，访谈方也说「我看他也是…」；
# 「我们公司」是访谈方视角的常用说法，不收）
EXP = re.compile(r'我(在|当时|负责|做|印象|记|进|离开|觉得|知道|了解|听说|带|管|那会儿|以前|之前)'
                 r'|我\d{2}年|我零|我们(那边|部门|团队)')


def parse_turns(path):
    lines = [l.rstrip('\n') for l in io.open(path, encoding='utf-8')]
    turns, i = [], 0
    while i < len(lines):
        m = HEAD.match(lines[i].strip())
        if m and i + 1 < len(lines) and TS.match(lines[i + 1].strip()):
            spk, ts = '说话人' + m.group(1), lines[i + 1].strip()
            j, buf = i + 2, []
            while j < len(lines):
                t = lines[j].strip()
                if HEAD.match(t) or TS.match(t):
                    break
                if t and t not in SKIP:
                    buf.append(t)
                j += 1
            turns.append({'no': len(turns) + 1, 'spk': spk, 'ts': ts, 'text': ''.join(buf)})
            i = j
        else:
            i += 1
    return turns


def hanzi(s):
    return sum(1 for ch in s if '\u4e00' <= ch <= '\u9fff')


def segs(text):
    """按句末标点切小句，保留问号。"""
    out = [s.strip() for s in re.split(r'(?<=[。！？!?])', text) if s.strip()]
    return out or ([text.strip()] if text.strip() else [])


def is_ask(seg):
    seg = seg.strip()
    if TAIL.search(seg):
        return False
    m = ASK.search(seg)
    if not m:
        return False
    # 第二人称要与疑问成分挨得近，否则是泛指：
    # 「你开发的所有的新项目，在今年交了多少订单」不是提问，「你说在公司做什么产品？」
    # 才是。12 字是「你」到疑问词的经验距离上限。
    for q in QWORD.finditer(seg):
        if abs(q.start() - m.start()) <= 12:
            return True
    return seg.endswith(('？', '?')) and hanzi(seg) <= 20


def is_exp(seg):
    return bool(EXP.search(seg)) and hanzi(seg) >= 8


def ratio(ss, fn):
    ss = [s for s in ss if hanzi(s) >= 3]
    if not ss:
        return 0.0
    return sum(1 for s in ss if fn(s)) / float(len(ss))


def audit(turns, expert):
    """返回 (issues, base, top)。expert 为 None 时只统计基数、不出疑点 ——
    谁算专家是人的判断，脚本不代劳，见 main() 的说明。"""
    base = OrderedDict()
    for t in turns:
        d = base.setdefault(t['spk'], {'turns': 0, 'chars': 0, 'long': 0})
        d['turns'] += 1
        d['chars'] += hanzi(t['text'])
        if hanzi(t['text']) >= 40:
            d['long'] += 1

    top = max(base.items(), key=lambda kv: kv[1]['chars'])[0] if base else None
    if expert is None:
        return [], base, top
    issues = []
    for t in turns:
        ss = segs(t['text'])
        n = hanzi(t['text'])
        if n < 12:
            continue
        ra, re_ = ratio(ss, is_ask), ratio(ss, is_exp)

        if n < 120 and FIELD.search(t['text']):
            issues.append(dict(type='R4', **t, n=n,
                               hint='旁场通话，不属于访谈内容（应进预处理删除台账）'))
            continue

        if t['spk'] == expert:
            if ra >= 0.6 and re_ < 0.3 and n < 300:
                issues.append(dict(type='R1', **t, n=n,
                                   hint='整轮是对第二人称的提问，疑为访谈方被标成专家'))
                continue
            # 并轮：问句在前、经验陈述在后
            ai = [k for k, s in enumerate(ss) if is_ask(s)]
            ei = [k for k, s in enumerate(ss) if is_exp(s)]
            if ai and ei and ai[0] < ei[0] and sum(hanzi(s) for s in ss[ei[0]:]) >= 20:
                issues.append(dict(type='R3', **t, n=n,
                                   hint='轮内先提问后陈述，疑为访谈方问句并入专家轮'))
        else:
            if re_ >= 0.6 and n >= 40 and not PARAPHRASE.search(t['text']):
                issues.append(dict(type='R2', **t, n=n,
                                   hint='整轮是第一人称经验陈述，疑为专家被标成访谈方（不进分母）'))
    return issues, base, top


def samples(turns, per=2, width=150):
    """每个说话人取最长的几轮，供人读内容认定角色。脚本不猜。"""
    by = OrderedDict()
    for t in turns:
        by.setdefault(t['spk'], []).append(t)
    out = OrderedDict()
    for spk, ts in by.items():
        out[spk] = sorted(ts, key=lambda x: -hanzi(x['text']))[:per]
        out[spk] = [(t, hanzi(t['text'])) for t in out[spk]]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['scan', 'init', 'check'])
    ap.add_argument('script')
    ap.add_argument('table', nargs='?')
    ap.add_argument('--expert', default=None,
                    help='专家是哪个说话人（如 说话人1）。scan 可省；init/check 必填。'
                         '这个判断只能由整理者读稿作出，脚本不给默认值。')
    ap.add_argument('--why', default='', help='认定依据，写进签字表首行留痕，check 时回显')
    ap.add_argument('--gate', action='store_true')
    a = ap.parse_args()

    needs = a.cmd in ('init', 'check')
    if needs and not a.expert:
        sys.exit('未指定专家。先跑 `scan` 读样张认定（专家是讲经历的一方，访谈方是提问的一方），\n'
                 '再显式传入 `--expert 说话人N --why "依据"`。脚本不提供默认值 —— 分母取错时\n'
                 '整套覆盖校验会给出假的绿灯，这个判断不能由默认值代劳。')

    turns = parse_turns(a.script)
    issues, base, top = audit(turns, a.expert)

    print('== 基数（R0）==')
    for spk, d in sorted(base.items()):
        print('  %s  轮 %3d ｜ %5d 字 ｜ 长轮 %3d ｜ 占比 %5.1f%%'
              % (spk, d['turns'], d['chars'], d['long'],
                 100.0 * d['chars'] / max(1, sum(v['chars'] for v in base.values()))))
    if a.expert:
        print('  已认定专家 = %s%s' % (a.expert, ('（依据：%s）' % a.why) if a.why else ''))
        if top != a.expert:
            print('  注意：字数最多的是 %s，不是 %s —— 字数不作判据，但请确认理由写清了' % (top, a.expert))
    else:
        print('  参考：字数最多 = %s（**仅参考**。专家看内容定，不看字数）' % top)

    if not a.expert:
        print('== 样张：读一遍自己认 ==')
        for spk, rows in samples(turns).items():
            print('  【%s】' % spk)
            for t, n in rows:
                print('    轮%03d %s %d字' % (t['no'], t['ts'], n))
                print('      %s%s' % (t['text'][:150], '…' if len(t['text']) > 150 else ''))
        print('→ 认定后：`init <逐字稿> <签字表.tsv> --expert 说话人N --why "依据"`')
        return 0

    cnt = Counter(i['type'] for i in issues)
    print('== 疑点 ==  R1 %d ｜ R2 %d ｜ R3 %d ｜ R4 %d ｜ 合计 %d'
          % (cnt['R1'], cnt['R2'], cnt['R3'], cnt['R4'], len(issues)))
    for i in issues:
        print('  %s 轮%03d %s %s %4d字  %s' %
              (i['type'], i['no'], i['ts'], i['spk'], i['n'], i['hint']))
        print('        %s' % i['text'][:70] + ('…' if len(i['text']) > 70 else ''))

    if a.cmd == 'scan':
        return 0

    key = lambda i: '%s\t%d\t%s' % (i['type'], i['no'], i['text'].replace('\t', ' ')[:10])

    if a.cmd == 'init':
        if not a.table:
            sys.exit('init 需要 <签字表.tsv>')
        with io.open(a.table, 'w', encoding='utf-8') as f:
            f.write('# expert=%s\twhy=%s\n' % (a.expert, a.why.replace('\t', ' ')))
            f.write('类型\t轮号\t时间戳\t说话人\t字数\t片段\t裁决\n')
            for i in issues:
                f.write('%s\t%d\t%s\t%s\t%d\t%s\t\n'
                        % (i['type'], i['no'], i['ts'], i['spk'], i['n'],
                           i['text'].replace('\t', ' ')))
        print('→ 待签字表 %s（%d 条，填第 7 列）' % (a.table, len(issues)))
        return 0

    # check
    if not a.table:
        sys.exit('check 需要 <签字表.tsv>')
    lines = io.open(a.table, encoding='utf-8').read().splitlines()
    hdr = {}
    if lines and lines[0].startswith('#'):
        for part in lines[0].lstrip('#').split('\t'):
            if '=' in part:
                k, v = part.split('=', 1)
                hdr[k.strip()] = v.strip()
        lines = lines[1:]
    if hdr.get('expert') and hdr['expert'] != a.expert:
        sys.exit('签字表认定的是 %s，本次传入 %s —— 认定变了就重跑 init，不要在旧表上改判。'
                 % (hdr['expert'], a.expert))
    if hdr.get('expert'):
        print('  本表认定：专家 = %s%s' % (hdr['expert'], ('（依据：%s）' % hdr['why']) if hdr.get('why') else ''))

    signed = {}
    for line in lines[1:]:
        if line.startswith('#'):
            continue
        c = line.split('\t')
        if len(c) < 7:
            continue
        k = '%s\t%s\t%s' % (c[0], c[1], c[5][:10])
        signed[k] = c[6].strip()
    miss = [i for i in issues if not signed.get(key(i))]
    print('== 签字核对 ==  待签 %d ｜ 已签 %d ｜ 未签 %d'
          % (len(issues), len(issues) - len(miss), len(miss)))
    for i in miss:
        print('  ★未签  %s 轮%03d %s %s' % (i['type'], i['no'], i['ts'], i['hint']))
    if a.gate and miss:
        print('★ 闸门未过')
        return 1
    print('闸门通过' if a.gate else '（未开闸门）')
    return 0


if __name__ == '__main__':
    sys.exit(main())

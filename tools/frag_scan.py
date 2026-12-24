# -*- coding: utf-8 -*-
"""碎片短应答扫描（S4/S5 硬闸门）。

短应答按问答关系判为信息后，必须写成能独立读通的完整陈述。本工具扫九类
照搬进正文的碎片，命中即失败：

  1. 纯确认／应声独立成句：「算是。」「有的。」「对。」「好像是这样。」「可能。」
  2. 单词复述独立成句：「逻辑。」「Todd。」「深圳。」
  3. 同段相邻确认连发：连续两句都在确认同一件事，且都没有实义名词
  4. 回忆过程语独立成句：「我想一下」「等我找一下」「名字我忘了」后无内容
  5. 句中自我打断：回忆过程语夹在句中，整句读得通所以单看句子扫不出来，
     例如「哪一年应该我想想，大概是2024年就已经在接触了」
  6. 段首应声词：句子以「明白／了解／对／好的／OK」开头并接逗号或句号，
     后面才是实质内容。应声词是对话过程，不进正文；剩余部分若本身就是
     应声串（「好的，没问题。」），整句删
  7. 判断词残片：整句只有判断／推测词，没有对象（「应该也是。」「可能是。」
     「好像是。」）。它不是信息，是上一句的尾巴
  8. 相邻重复残片：同段相邻两句，短的一句用字被长的一句全部包含
     （「刚进去时前期主要对接的是惠州工厂。」＋「主要是惠州工厂。」）
  9. 断尾残片：陈述句停在悬空的「什么」「就」上（「…你就一直什么。」「商标就。」），
     句子没说完；转述「是什么」「没什么」「有什么」不算

用法：
  python tools/frag_scan.py content.py [--gate]
  python tools/frag_scan.py content.py --waive _frag_已判.tsv

豁免表两列 `原句<TAB>依据`，写清这句为什么在正文里成立（例如带实义名词、
是纠正而非应声）。判定只能逐句人写，脚本不生成豁免。
"""
import argparse
import importlib.util
import io
import os
import re
import sys

SPLIT = re.compile(r'(?<=[。！？])')

# 纯确认／应声：整句（去标点）完全命中，不是包含
PURE = {
    '算是', '是', '对', '对的对的', '有的', '没有', '不是', '不是的', '可以', '行', '好',
    '好的', '嗯', ' ok', 'ok', 'ok明白', '明白', '了解', '知道', '不知道', '不清楚',
    '可能', '应该是', '据我了解应该是', '好像是这样', '是这样', '确实', '确实如此',
    '有点忘了', '忘了', '想不起来了', '不确定', '不知道', '没听说', '看看吧',
    '等一下', '等我找一下', '我想一下', '我想想', '我想一下好像是',
}
# 段首应声词：接逗号或句号时是对话过程，不是正文
ACK = ('明白了', '明白', '了解了', '了解', '知道了', '知道', '好的', '好', '是的', '是',
       '对的', '对', '嗯', '哦', '啊', '行', '可以', '没问题', 'ok', 'Ok', 'OK')
# 判断词残片：整句用字全落在这些字里，说明只有判断没有对象
JUDGE = set('应该也可是能好大概的像吧呢啊算对不太确实没估计左右约')
# 回忆过程语：句末落在这些词上，且全句无实义名词
RECALL = ('我想一下', '等我找一下', '我想想', '我忘了', '想不起来', '记不清')
# 句中自我打断：夹在句子中间的回忆动作，去掉后句子才顺
SELF_CUT = ('应该我想想', '那个我想想', '我想一下', '我想想', '让我想一下',
            '我再想想', '等一下我想', '我想想应该是')
# 回忆动作词：句子里带这些词且整句很短，是回忆过程而不是回忆结果
RECALL_WORD = ('想不起来', '想一下', '我想想', '找一下', '记不清', '忘了',
               '记不到', '记不住', '不记得', '没加上', '有点突然')
# 单词复述：整句只有一个词（中文 1–3 字或英文专名），且下句以同一词开头
HAN = re.compile(r'[\u4e00-\u9fff]')
LATIN = re.compile(r'[A-Za-z][A-Za-z0-9]*')
PUNCT = '，。！？、；：,.!?;: '


def norm(s):
    return s.strip().strip('。！？，、；： ').lower()


def has_content(s):
    """句子里有实义内容：两个以上汉字，或一个汉字加一个名词性词。"""
    return len(HAN.findall(s)) >= 4 or len(LATIN.findall(s)) >= 2


def strip_ack(s):
    """剥掉句首一串应声词，返回剩下的部分。"""
    t = s.strip()
    while t:
        for w in ACK:
            if t.startswith(w) and len(t) > len(w) and t[len(w)] in PUNCT:
                t = t[len(w):].lstrip(PUNCT)
                break
        else:
            break
    return t


def load(path):
    ns = {}
    exec(compile(io.open(path, encoding='utf-8').read(), path, 'exec'), ns)
    out = []
    for ci, (title, paras) in enumerate(ns['SECTIONS'], 1):
        seg = 0
        for lab, text, subs in paras:
            for para in [text] + list(subs or []):
                seg += 1
                for z, c in enumerate([q for q in SPLIT.split(para) if q.strip()], 1):
                    out.append((ci, seg, z, c.strip()))
    return out


def main():
    ap = argparse.ArgumentParser(description='碎片短应答扫描')
    ap.add_argument('content')
    ap.add_argument('--gate', action='store_true')
    ap.add_argument('--waive')
    a = ap.parse_args()
    waive = set()
    if a.waive and os.path.exists(a.waive):
        for line in io.open(a.waive, encoding='utf-8').read().rstrip('\n').split('\n')[1:]:
            f = line.split('\t')
            if len(f) >= 2 and f[1].strip():
                waive.add(norm(f[0]))
                waive.add(f[0].strip())

    sents = load(a.content)
    hits = []
    by_seg = {}
    for ci, seg, z, c in sents:
        by_seg.setdefault((ci, seg), []).append((z, c))
    for ci, seg, z, c in sents:
        if norm(c) in waive or c in waive:
            continue
        n = norm(c)
        han = HAN.findall(c)
        if n in PURE:
            hits.append((ci, seg, z, '纯确认／应声', c))
            continue
        # 段首应声词
        rest = strip_ack(c)
        if rest != c.strip():
            if not has_content(rest):
                hits.append((ci, seg, z, '应声串整句', c))
            else:
                hits.append((ci, seg, z, '段首应声词', c))
            continue
        # 判断词残片：只有判断，没有对象
        if 0 < len(han) <= 6 and all(ch in JUDGE for ch in han):
            hits.append((ci, seg, z, '判断词残片', c))
            continue
        # 单词复述：整句只有一个短词，且同段下一句以它开头
        if len(han) <= 3 and len(LATIN.findall(c)) <= 1:
            nxt = [x for zz, x in by_seg[(ci, seg)] if zz > z]
            if nxt and nxt[0].lstrip().startswith(c.rstrip('。！？')):
                hits.append((ci, seg, z, '单词复述', c))
                continue
        # 回忆过程语
        if c.endswith(RECALL) and not has_content(c):
            hits.append((ci, seg, z, '回忆过程语', c))
            continue
        # 回忆动作夹在短句里，只有过程没有结果
        if any(w in c for w in RECALL_WORD) and len(han) <= 18:
            hits.append((ci, seg, z, '回忆残片', c))
            continue
        # 句中自我打断：回忆动作夹在句子中间，整句读得通但口语壳还在
        cut = [w for w in SELF_CUT if w in c]
        if cut:
            hits.append((ci, seg, z, '句中自我打断', c))
            continue
        # 断尾残片：句末停在悬空的「什么」「就」上（「你就一直什么。」「商标就。」）
        tail = re.sub(r'（\d{1,2}:\d{2}）', '', c).strip().rstrip('。！？，；：、 ')
        if tail.endswith('就') or (tail.endswith('什么') and not tail.endswith(('是什么', '没什么', '有什么'))):
            hits.append((ci, seg, z, '断尾残片', c))
            continue
        # 相邻重复残片：短句用字被同段相邻长句全部包含
        if 0 < len(han) <= 10:
            nb = [x for zz, x in by_seg[(ci, seg)] if abs(zz - z) == 1]
            for o in nb:
                oh = set(HAN.findall(o))
                if len(oh) >= len(set(han)) + 3 and set(han) <= oh:
                    hits.append((ci, seg, z, '相邻重复残片', c))
                    break
            else:
                # 同段相邻确认连发：连续两句都短且无实义名词
                if z >= 2:
                    prev = [x for zz, x in by_seg[(ci, seg)] if zz == z - 1]
                    if prev and len(HAN.findall(prev[0])) < 4 and len(han) < 4 \
                            and norm(c) in PURE:
                        hits.append((ci, seg, z, '相邻确认连发', c))

    print('扫描 %d 句，命中 %d 处' % (len(sents), len(hits)))
    for ci, seg, z, kind, c in hits:
        print('  %d-%d-%d [%s] %s' % (ci, seg, z, kind, c[:60]))
    if hits:
        print('碎片句必须展开成完整陈述或标略去并写依据；确需保留的逐条写进 --waive 表。')
        if a.gate:
            sys.exit(1)


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""filler_scan.py —— 口水词三档扫描（S5 用，只定位、按档判）

为什么
    成文阶段允许的动作只有「删水词、删重复、接回半句」，但哪几个算水词一直靠手感：
    同一批稿子，有的单把「对吧？」删干净了，有的单留了十几处，读起来像两份东西。
    这个脚本把「删哪些」变成一张固定的表 + 一条可执行的线。

三档（判据见 SKILL S5「口水词三档」）
    必删 MUST   纯应答、纯求证、纯自问、纯填充，删掉不掉任何信息
    看位置 HEAD 作小句首连接词时删；句中带实义（「然后后来」「那么大的量」）时留
    必留 KEEP   语气转折、程度限定与口吻词，只报数不判罚，也不许换成书面词。
                含其实／比较／大概／基本上／稍微／有点／相对来说／相对而言／还是／也是，
                以及我觉得／好像／应该／挺多的／这块／这种／各种。

用法
    python tools/filler_scan.py content.py            # 只报数
    python tools/filler_scan.py content.py --gate     # 必删、看位置任一非 0 即 exit 1
    python tools/filler_scan.py content.py --show 3   # 每类列前 3 处上下文

判据线
    --gate 下：MUST 全部 0，HEAD 全部 0。KEEP 不计入判定，只用来提醒密度。
"""
import argparse
import io
import re
import sys

MUST = [
    '对，', '对吧', '是吧', '对不对', '叫什么', '就是说', '反正',
    '这个东西', '怎么说呢', '嗯，', '哦，', '好吧',
]
HEAD = ['然后', '那么', '所以说']
KEEP = ['其实', '比较', '大概', '基本上', '稍微', '有点', '相对来说', '相对而言', '还是', '也是',
        '我觉得', '好像', '应该', '挺多的', '这块', '这种', '各种']

HEAD_RE = re.compile(r'(?<=[。！？；，])(' + '|'.join(HEAD) + r')')


def body_text(path):
    """只取 SECTIONS 里的正文，不碰 TITLE／TABLE／HILITE。"""
    ns = {}
    exec(compile(io.open(path, encoding='utf-8').read(), path, 'exec'), ns)
    out = []
    for title, rows in ns['SECTIONS']:
        for item in rows:
            body, subs = item[-2], item[-1]
            out.append(body or '')
            out.extend(subs or [])
    return '\n'.join(out)


def ctx(text, tok, n=3):
    out = []
    for m in re.finditer(re.escape(tok), text):
        out.append(text[max(0, m.start() - 12): m.end() + 12].replace('\n', ''))
        if len(out) >= n:
            break
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('content')
    ap.add_argument('--gate', action='store_true')
    ap.add_argument('--show', type=int, default=0)
    a = ap.parse_args()

    t = body_text(a.content)
    must = {}
    for k in MUST:
        # 「对，」只数独立应答：前面不是汉字/字母/数字（「站位很对，」不计）
        if k == '对，':
            must[k] = len(re.findall(r'(?<![一-龥A-Za-z0-9])对，', t))
        else:
            must[k] = t.count(k)
    head = {k: len(re.findall(r'(?<=[。！？；，])' + k, t)) for k in HEAD}
    keep = {k: t.count(k) for k in KEEP}

    print('正文 %d 字' % len(t))
    print('── 必删档 ──')
    for k, v in must.items():
        print('  %-8s %3d' % (k, v))
    print('── 看位置档（只数小句首）──')
    for k, v in head.items():
        print('  %-8s %3d' % (k, v))
    print('── 必留档（不判罚，只看密度）──')
    for k, v in keep.items():
        print('  %-8s %3d' % (k, v))

    if a.show:
        for k in MUST + HEAD:
            hits = ctx(t, k, a.show)
            for h in hits:
                print('    · %s → %s' % (k, h))

    bad = sum(must.values()) + sum(head.values())
    if a.gate:
        if bad:
            print('!! 水词闸门未过：必删 %d 处 ＋ 小句首 %d 处' % (sum(must.values()), sum(head.values())))
            sys.exit(1)
        print('水词闸门通过：必删 0 ＋ 小句首 0')
    else:
        print('合计（必删＋小句首）%d 处' % bad)


if __name__ == '__main__':
    main()

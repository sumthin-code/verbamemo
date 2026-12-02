# -*- coding: utf-8 -*-
"""核对完成后，生成净版 docx：清标黄、去时间括注、拆超链接，文字一字不动。

用法（一般由同目录的「核对完成_生成净版.bat」双击调起，不带参数）：
    python make_clean.py [目录]

规则：
    - 找目录下 *_访谈Notes.docx，排除 *_净版.docx
    - 原文件只读不改，结果写到 *_净版.docx
    - 不改任何文字，只摘掉 w:highlight、时间括注、w:hyperlink 外壳
    - 括注可能被 run 边界切开（「（不确定，录音 」+「04:37」+「 处）」），
      所以按段落拼成整串再定位，逐 run 扣掉命中的字符
"""
import io
import os
import re
import sys
import zipfile

HL_CUT = re.compile(r'（[^）]{0,24}?录音 \d{1,3}:\d{2} 处）|（\d{1,3}:\d{2}(?::\d{2})?）')


def pick_src(folder):
    cands = []
    for f in os.listdir(folder):
        n = f.lower()
        if not n.endswith('.docx'):
            continue
        if 'notes' not in n or '净版' in f:
            continue
        cands.append(f)
    if not cands:
        sys.exit('这个目录里没有 *_访谈Notes.docx。')
    if len(cands) > 1:
        print('目录里有多份 Notes，取第一份：', cands[0])
    return os.path.join(folder, cands[0])


def strip_para_captions(para):
    """在一个 <w:p> 里删掉时间括注，跨 run 也能正确处理。"""
    texts = list(re.finditer(r'(<w:t\b[^>]*>)(.*?)(</w:t>)', para, re.S))
    if not texts:
        return para, 0
    full = ''.join(m.group(2) for m in texts)
    if '录音 ' not in full and not re.search(r'（\d{1,3}:\d{2}(?::\d{2})?）', full):
        return para, 0
    hits = list(HL_CUT.finditer(full))
    if not hits:
        return para, 0

    # 每段原文在 full 里的起止
    spans, pos = [], 0
    for m in texts:
        ln = len(m.group(2))
        spans.append((pos, pos + ln))
        pos += ln

    # 逐 run 计算保留区间
    pieces = []
    for (a, b), m in zip(spans, texts):
        seg = full[a:b]
        keep = []
        cur = 0
        for h in hits:
            hs, he = max(h.start(), a), min(h.end(), b)
            if hs >= he:
                continue
            keep.append(seg[cur:hs - a])
            cur = he - a
        keep.append(seg[cur:])
        pieces.append(m.group(1) + ''.join(keep) + m.group(3))

    out = []
    last = 0
    for m, new in zip(texts, pieces):
        out.append(para[last:m.start()])
        out.append(new)
        last = m.end()
    out.append(para[last:])
    return ''.join(out), len(hits)


def clean_docx(src, dst):
    zin = zipfile.ZipFile(src)
    doc = zin.read('word/document.xml').decode('utf-8')

    # 1) 括注（先做，此时 run 边界还是原样）
    total = 0
    paras = []
    last = 0
    for m in re.finditer(r'<w:p[ >].*?</w:p>', doc, re.S):
        paras.append(doc[last:m.start()])
        new, n = strip_para_captions(m.group(0))
        total += n
        paras.append(new)
        last = m.end()
    paras.append(doc[last:])
    doc = ''.join(paras)

    # 2) 超链接外壳：拆掉标签，里面的 run 原样留下
    n_link = doc.count('<w:hyperlink ')
    doc = re.sub(r'<w:hyperlink\b[^>]*>', '', doc)
    doc = doc.replace('</w:hyperlink>', '')

    # 3) 标黄与为压超链接样式加的显式格式
    n_hl = doc.count('<w:highlight w:val="yellow"/>')
    doc = doc.replace('<w:highlight w:val="yellow"/>', '')
    doc = doc.replace('<w:u w:val="none"/>', '')
    doc = doc.replace('<w:color w:val="auto"/>', '')

    rels = zin.read('word/_rels/document.xml.rels').decode('utf-8')
    n_rel = rels.count('relationships/hyperlink')
    rels = re.sub(r'<Relationship\b[^>]*relationships/hyperlink"[^>]*/>', '', rels)

    tmp = dst + '.tmp'
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == 'word/document.xml':
                data = doc.encode('utf-8')
            elif item.filename == 'word/_rels/document.xml.rels':
                data = rels.encode('utf-8')
            zout.writestr(item, data)
    zin.close()
    os.replace(tmp, dst)
    return n_hl, total, n_link, n_rel


def main():
    folder = sys.argv[1] if len(sys.argv) > 1 else os.getcwd()
    folder = os.path.abspath(folder)
    src = pick_src(folder)
    base = os.path.splitext(os.path.basename(src))[0]
    dst = os.path.join(folder, base + '_净版.docx')

    if os.path.exists(dst):
        try:
            os.remove(dst)
        except PermissionError:
            sys.exit('旧的净版打不开（可能正被 WPS 占着），先关掉再运行。')

    n_hl, total, n_link, n_rel = clean_docx(src, dst)
    print('源文件：%s' % os.path.basename(src))
    print('净版　：%s' % os.path.basename(dst))
    print('清掉标黄 %d 处 ｜ 时间括注 %d 处 ｜ 超链接 %d 个（关系 %d 条）'
          % (n_hl, total, n_link, n_rel))
    print('原文件没动，核对稿里改过的字都在净版里。')


if __name__ == '__main__':
    main()

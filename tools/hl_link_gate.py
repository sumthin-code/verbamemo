# -*- coding: utf-8 -*-
"""标黄跳转链接硬判：每一处黄底都必须包在 w:hyperlink 内，且能跳到录音秒数。

防两类静默事故：
  1. WPS / Word 回存把 w:hyperlink 剥掉，只留下黄底；
  2. 就地改稿脚本只遍历 p.runs / p._p 的直接 w:r，漏掉 hyperlink 里的 run，
     或清空段落重建时把链接外壳一并拆掉（python-docx 的 p.runs / p.text 也会漏）。
"""
import os
import re
import sys
import zipfile
from lxml import etree

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'


def main(path):
    z = zipfile.ZipFile(path)
    doc = etree.fromstring(z.read('word/document.xml'))
    rels = {}
    if 'word/_rels/document.xml.rels' in z.namelist():
        root = etree.fromstring(z.read('word/_rels/document.xml.rels'))
        for e in root:
            if e.get('Id'):
                rels[e.get('Id')] = e.get('Target', '')
    yellow_runs = 0
    linked_runs = 0
    hl_nodes = doc.findall('.//{%s}hyperlink' % W)
    bad = []
    for h in hl_nodes:
        rid = h.get('{%s}id' % R)
        tgt = rels.get(rid, '')
        if not re.search(r'[?&]t=\d+#t=\d+', tgt):
            bad.append('链接 %s 目标无秒数：%s' % (rid, tgt[:100]))
    for r in doc.iter('{%s}r' % W):
        rPr = r.find('{%s}rPr' % W)
        if rPr is None:
            continue
        h = rPr.find('{%s}highlight' % W)
        if h is None or h.get('{%s}val' % W) != 'yellow':
            continue
        yellow_runs += 1
        # 向上找最近的 w:hyperlink（且在此段落内）
        cur = r.getparent()
        in_hl = False
        while cur is not None and cur.tag != '{%s}p' % W:
            if cur.tag == '{%s}hyperlink' % W:
                in_hl = True
                break
            cur = cur.getparent()
        if in_hl:
            linked_runs += 1
        else:
            txt = ''.join(t.text or '' for t in r.findall('{%s}t' % W))
            bad.append('黄底未挂链接：%r' % txt[:40])
    if yellow_runs and not hl_nodes:
        bad.insert(0, '本稿有 %d 个黄底 run，但整篇 0 个 w:hyperlink（回存或改稿已把链接剥光）' % yellow_runs)
    print('标黄链接 %d 处 ｜ 黄底 run %d（已挂 %d）'
          % (len(hl_nodes), yellow_runs, linked_runs))
    if bad:
        for b in bad[:12]:
            print('!!', b)
        if len(bad) > 12:
            print('!! 其余 %d 处同类型问题' % (len(bad) - 12))
        return 1
    print('标黄链接闸门通过')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))

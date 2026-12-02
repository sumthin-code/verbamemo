# -*- coding: utf-8 -*-
"""批注稿校验：包完整 / 标记配对 / 正文一致 / 锚点同段 / 条数对账。"""
import io
import re
import sys
import zipfile
from xml.etree import ElementTree as ET

SRC, NEW = sys.argv[1], sys.argv[2]
zn = zipfile.ZipFile(NEW)
assert zn.testzip() is None

for n in ('word/document.xml', 'word/comments.xml', 'word/commentsExtended.xml',
          'word/people.xml', 'word/numbering.xml', '[Content_Types].xml',
          'word/_rels/document.xml.rels', 'word/settings.xml'):
    ET.fromstring(zn.read(n))
print('1 包结构：8 个部件 XML 合法，无损坏条目')

doc = zn.read('word/document.xml').decode('utf-8')
cm = zn.read('word/comments.xml').decode('utf-8')

starts = [int(x) for x in re.findall(r'<w:commentRangeStart w:id="(\d+)"/>', doc)]
ends = [int(x) for x in re.findall(r'<w:commentRangeEnd w:id="(\d+)"/>', doc)]
refs = [int(x) for x in re.findall(r'<w:commentReference w:id="(\d+)"/>', doc)]
cids = [int(x) for x in re.findall(r'<w:comment w:id="(\d+)"', cm)]
assert sorted(starts) == sorted(ends) == sorted(refs) == sorted(cids), '★ 标记不配对'
assert len(set(cids)) == len(cids)
print('2 标记：start/end/ref/comment 各 %d，四项一一对应' % len(cids))

# 每条批注的 start 与 end 必须落在同一段落
bad = []
for p in re.findall(r'<w:p\b[^>]*>.*?</w:p>', doc, re.S):
    s = re.findall(r'<w:commentRangeStart w:id="(\d+)"/>', p)
    e = re.findall(r'<w:commentRangeEnd w:id="(\d+)"/>', p)
    if s != e:
        bad.append((s, e))
assert not bad, '★ 有批注跨段：%s' % bad[:3]
print('3 锚点：全部落在单一自然段内')

# 正文与改过版逐段一致
def paras(zf):
    d = zipfile.ZipFile(zf).read('word/document.xml').decode('utf-8')
    out = []
    for p in re.findall(r'<w:p>.*?</w:p>', d, re.S):
        t = ''.join(re.findall(r'<w:t[^>]*>(.*?)</w:t>', p, re.S))
        t = t.replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>')
        if t.strip():
            out.append(t)
    return out


A, B = paras(SRC), paras(NEW)
assert len(A) == len(B), '★ 段数不同 %d vs %d' % (len(A), len(B))
d = [i for i, (a, b) in enumerate(zip(A, B)) if a != b]
assert not d, '★ 第 %d 段与交付版不同：\n  %s\n  %s' % (d[0], A[d[0]], B[d[0]])
print('4 正文：与交付版 %d 段逐字一致' % len(A))

# 条数对账
n_o = n_c = n_d = n_b = 0
for c in re.finditer(r'<w:comment w:id="\d+".*?</w:comment>', cm, re.S):
    ls = [''.join(re.findall(r'<w:t[^>]*>(.*?)</w:t>', x, re.S))
          for x in re.findall(r'<w:p\b[^>]*>.*?</w:p>', c.group(0), re.S)]
    n_o += sum(1 for x in ls if x.startswith('原：'))
    n_c += sum(1 for x in ls if x.startswith('改：'))
    n_d += sum(1 for x in ls if x.startswith('删：'))
    n_b += sum(1 for x in ls if '依据：' in x)
print('5 内容：原 %d / 改 %d / 删 %d ／ 带依据 %d' % (n_o, n_c, n_d, n_b))
assert n_o == n_c, '★ 原句与改句数不等'

print('\n全部通过：%d 条批注，覆盖 %d 处改动与 %d 条删除' % (len(cids), n_c, n_d))

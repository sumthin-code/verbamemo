# -*- coding: utf-8 -*-
"""访谈 Notes 生成器（母本克隆 + 原地换表 + 自动多级编号）。

用法：
    python tools/gen.py <content.py> <输出.docx>

content.py 必须定义四个变量（LINK 可选）：
    TITLE    信源行文本，居中、不加粗、无编号（空串则不输出）
    LINK     录音分享链，纯 URL 一行（本地录音不定义）
    TABLE    元信息表 5 项，顺序＝访谈对象｜访谈者｜访谈时间｜访谈记录｜访谈对象详细背景
    HILITE   标黄词表，归一后的写法；**长串（带括注的形态）必须排在裸词之前**
    SECTIONS [(章标题, [(标签|'', a)正文, [i)子条...]), ...]

约定：
    - a) 标签为空串＝默认形态（直接叙述，不挂小标题）。
    - 正文里不许出现 `**`：需要加粗的只有章标题、`访谈内容`、a) 标签，由本脚本生成。
    - 编号一律 numId=1，靠 ilvl 0/1/2 分层；不要手打编号。
"""
import os
import re
import sys
import shutil
import zipfile
from xml.sax.saxutils import escape
from urllib.parse import quote

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, os.pardir, 'templates', '访谈Notes整理格式模板.docx')

# 由 content.py 定义。两种链接目标，SHARE 优先：
#   SHARE  = 讯飞分享页（不带 #），配合 Tampermonkey 脚本按秒跳——用户默认要这个，
#            文档里不依赖任何本地文件；
#   REPLAY = 本地回听页文件名（如 '某某_回听页.html'），离线备用。
SHARE = ''
REPLAY = ''
OUT_DIR = ''        # 输出 docx 所在目录，REPLAY 是相对名时以它为基准

# 标黄项的时间括注。5.2.0 起统一写「词（H:MM:SS）」或「词（MM:SS）」，
# 旧稿的「（不确定，录音 09:01 处）」等写法仍然兼容。
# 两种都靠 HL_RE 取秒；`hl_time.py` 与 `s6_scan.py` 认同一张表。
HL_RE = re.compile(
    r'（(?:(?P<om>\d{1,3}):(?P<os>\d{2}) 处)'
    r'|(?:(?:不确定|原话如此|转录可疑)，(?:录音 )?(?P<qm>\d{1,3}):(?P<qs>\d{2}) 处)'
    r'|(?:录音作「[^」]*」，(?P<rm>\d{1,3}):(?P<rs>\d{2}) 处)'
    r'|(?P<nm>\d{1,3}):(?P<ns>\d{2})(?::(?P<nsec>\d{2}))?）')


def hl_sec(m):
    """从 HL_RE 的 match 里取秒。
    新格式「1:21:17」= 1 小时 21 分 17 秒；「21:17」= 21 分 17 秒。"""
    if m.group('nm') is not None:
        if m.group('nsec'):
            return int(m.group('nm')) * 3600 + int(m.group('ns')) * 60 + int(m.group('nsec'))
        return int(m.group('nm')) * 60 + int(m.group('ns'))
    mm = m.group('om') or m.group('qm') or m.group('rm')
    ss = m.group('os') or m.group('qs') or m.group('rs')
    return int(mm) * 60 + int(ss)

_HL_SEC = {}        # 裸词 -> 秒
_REL = {}           # href -> rId
_REL_SEQ = [9000]

PPR_RPR = ('<w:rPr><w:rFonts w:ascii="Tahoma" w:hAnsi="Tahoma" w:cs="Tahoma" w:eastAsia="华文楷体"/>'
           '<w:sz w:val="22"/><w:szCs w:val="22"/></w:rPr>')

ASCII = r'[A-Za-z0-9.,;:!?%+/()\'\-~]+'
NEGASCII = r'[^A-Za-z0-9.,;:!?%+/()\'\-~]+'


def hl_times():
    """把 HILITE 里带括注的项拆成 裸词 -> 秒；括注本身就是时间的唯一出处。"""
    _HL_SEC.clear()
    for w in HILITE:
        m = HL_RE.search(w)
        if m:
            # HL_RE 从秒数处起匹配，w[:m.start()] 会带上左括号。
            # 正文里只剩裸词时查的是 _HL_SEC[裸词]，键必须去括号，否则永远查不到。
            _HL_SEC.setdefault(w[:m.start()].rstrip('（').strip(), hl_sec(m))


def sec_of(piece):
    m = HL_RE.search(piece)
    if m:
        return hl_sec(m)
    return _HL_SEC.get(piece)


def href_of(sec):
    """标黄点开去哪。SHARE 给了就直连讯飞分享页。
    秒数写两份：query 里一份、hash 里一份。因为 Word/WPS 打开外部链接时，
    有的版本会把 `#` 之后当文档内锚点截掉；query 那份兜住这种情况。
    页面初始化会 replaceState 洗 query，但用户脚本在 document-start 已抓过地址，不受影响。"""
    if SHARE:
        base = SHARE.split('#')[0]
        sep = '&' if '?' in base else '?'
        return base + sep + 't=' + str(sec) + '#t=' + str(sec)
    base = REPLAY if os.path.isabs(REPLAY) else os.path.join(OUT_DIR, REPLAY)
    base = os.path.abspath(base)
    return 'file:///' + quote(base.replace('\\', '/'), safe='/:') + '#t=' + str(sec)


def replay_path():
    return REPLAY if os.path.isabs(REPLAY) else os.path.abspath(os.path.join(OUT_DIR, REPLAY))


def rid_of(sec):
    href = href_of(sec)
    if href not in _REL:
        _REL_SEQ[0] += 1
        _REL[href] = 'rId%d' % _REL_SEQ[0]
    return _REL[href]


def run_for(chunk, is_bold, hl):
    hint = '' if re.match('^' + ASCII + '$', chunk) else ' w:hint="eastAsia"'
    rpr = ('<w:rPr><w:rFonts' + hint +
           ' w:ascii="Tahoma" w:hAnsi="Tahoma" w:cs="Tahoma" w:eastAsia="华文楷体"/>')
    if is_bold:
        rpr += '<w:b/><w:bCs/>'
    # 直接格式压住超链接样式，别让它变成蓝色下划线（黄色本身就是记号）。
    # rPr 子元素有固定顺序：color 在 sz 之前，highlight／u 在 szCs 之后。
    if hl:
        rpr += '<w:color w:val="auto"/>'
    rpr += '<w:sz w:val="22"/><w:szCs w:val="22"/>'
    if hl:
        rpr += '<w:highlight w:val="yellow"/><w:u w:val="none"/>'
    rpr += '<w:lang w:val="en-US" w:eastAsia="zh-CN"/></w:rPr>'
    return '<w:r>' + rpr + '<w:t xml:space="preserve">' + escape(chunk) + '</w:t></w:r>'


def runs_xml(text, bold=False):
    """先按 ** 分粗体段，再按 HILITE 拆（长串在前，支持跨 ASCII/CJK），最后按 ASCII/CJK 分 run。"""
    out = []
    for i, seg in enumerate(text.split('**')):
        if not seg:
            continue
        is_bold = bold or (i % 2 == 1)
        if HILITE:
            pat = '(' + '|'.join(re.escape(w) for w in HILITE) + ')'
            pieces = [(pc, pc in HILITE) for pc in re.split(pat, seg) if pc]
        else:
            pieces = [(seg, False)]
        for piece, hl in pieces:
            inner = []
            for m in re.finditer(ASCII + '|' + NEGASCII, piece):
                chunk = m.group(0)
                if chunk:
                    inner.append(run_for(chunk, is_bold, hl))
            body = ''.join(inner)
            if not body:
                continue
            if hl and (SHARE or REPLAY):
                sec = sec_of(piece)
                if sec is not None:
                    body = ('<w:hyperlink r:id="%s" w:history="1">%s</w:hyperlink>'
                            % (rid_of(sec), body))
            out.append(body)
    return ''.join(out)


def num_para(text, ilvl, bold=False):
    ppr = ('<w:pPr><w:widowControl w:val="0"/>'
           '<w:numPr><w:ilvl w:val="%d"/><w:numId w:val="1"/></w:numPr>'
           '<w:spacing w:line="400" w:lineRule="exact"/><w:jc w:val="both"/>'
           % ilvl) + PPR_RPR + '</w:pPr>'
    return '<w:p>' + ppr + runs_xml(text, bold) + '</w:p>'


def plain_para(text, bold=False, center=False):
    ppr = ('<w:pPr><w:widowControl w:val="0"/>'
           '<w:spacing w:line="400" w:lineRule="exact"/><w:jc w:val="%s"/>'
           % ('center' if center else 'both')) + PPR_RPR + '</w:pPr>'
    return '<w:p>' + ppr + runs_xml(text, bold) + '</w:p>'


def item_para(label, text):
    """a) 段落：label 为空则直接叙述；否则「加粗标签：+ 正文」。"""
    ppr = ('<w:pPr><w:widowControl w:val="0"/>'
           '<w:numPr><w:ilvl w:val="1"/><w:numId w:val="1"/></w:numPr>'
           '<w:spacing w:line="400" w:lineRule="exact"/><w:jc w:val="both"/>'
           ) + PPR_RPR + '</w:pPr>'
    if label:
        return '<w:p>' + ppr + runs_xml(label + '：', bold=True) + runs_xml(text) + '</w:p>'
    return '<w:p>' + ppr + runs_xml(text) + '</w:p>'


NS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
      '<w:numbering xmlns:wpc="http://schemas.microsoft.com/office/word/2010/wordprocessingCanvas" '
      'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
      'xmlns:o="urn:schemas-microsoft-com:office:office" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" '
      'xmlns:v="urn:schemas-microsoft-com:vml" '
      'xmlns:wp14="http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing" '
      'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
      'xmlns:w10="urn:schemas-microsoft-com:office:word" '
      'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
      'xmlns:wpg="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup" '
      'xmlns:wpi="http://schemas.microsoft.com/office/word/2010/wordprocessingInk" '
      'xmlns:wne="http://schemas.microsoft.com/office/word/2006/wordml" '
      'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
      'xmlns:wpsCustomData="http://www.wps.cn/officeDocument/2013/wpsCustomData" '
      'mc:Ignorable="w14 wp14">'
      '<w:abstractNum w:abstractNumId="0"><w:nsid w:val="2FF515D1"/>'
      '<w:multiLevelType w:val="multilevel"/><w:tmpl w:val="2FF515D1"/>'
      '<w:lvl w:ilvl="0" w:tentative="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/>'
      '<w:lvlText w:val="%1."/><w:lvlJc w:val="left"/>'
      '<w:pPr><w:ind w:left="420" w:hanging="420"/></w:pPr></w:lvl>'
      '<w:lvl w:ilvl="1" w:tentative="0"><w:start w:val="1"/><w:numFmt w:val="lowerLetter"/>'
      '<w:lvlText w:val="%2)"/><w:lvlJc w:val="left"/>'
      '<w:pPr><w:ind w:left="840" w:hanging="420"/></w:pPr></w:lvl>'
      '<w:lvl w:ilvl="2" w:tentative="0"><w:start w:val="1"/><w:numFmt w:val="lowerRoman"/>'
      '<w:lvlText w:val="%3."/><w:lvlJc w:val="right"/>'
      '<w:pPr><w:ind w:left="1260" w:hanging="420"/></w:pPr>'
      '<w:rPr><w:rFonts w:ascii="Tahoma" w:hAnsi="Tahoma" w:eastAsia="华文楷体" '
      'w:cs="Tahoma"/></w:rPr></w:lvl>'
      '<w:lvl w:ilvl="3" w:tentative="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/>'
      '<w:lvlText w:val=""/><w:lvlJc w:val="left"/>'
      '<w:pPr><w:ind w:left="1680" w:hanging="420"/></w:pPr>'
      '<w:rPr><w:rFonts w:hint="default" w:ascii="Wingdings" w:hAnsi="Wingdings"/></w:rPr></w:lvl>'
      '</w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>')


def fill_table(template_tbl):
    """只换第 2 列内容；tblPr 与 tblGrid 原样保留（否则无样式、列宽错乱）。"""
    tblpr = re.search(r'<w:tblPr>.*?</w:tblPr>', template_tbl, re.S)
    tblgrid = re.search(r'<w:tblGrid>.*?</w:tblGrid>', template_tbl, re.S)
    rows = re.findall(r'<w:tr>.*?</w:tr>', template_tbl, re.S)
    assert len(rows) == len(TABLE), \
        '元信息表行数 %d != TABLE %d（会整体串位）' % (len(rows), len(TABLE))
    out_rows = []
    for i, row in enumerate(rows):
        cells = re.findall(r'<w:tc>.*?</w:tc>', row, re.S)
        if len(cells) >= 2:
            new_cell_paras = ('<w:p><w:pPr><w:widowControl w:val="0"/>'
                              '<w:spacing w:line="360" w:lineRule="exact"/>'
                              + PPR_RPR + '</w:pPr>' + runs_xml(TABLE[i]) + '</w:p>')
            c1_new = re.sub(r'<w:p>.*?</w:p>', new_cell_paras, cells[1], flags=re.S)
            row = row.replace(cells[1], c1_new)
        out_rows.append(row)
    return ('<w:tbl>' + (tblpr.group(0) if tblpr else '') +
            (tblgrid.group(0) if tblgrid else '') + ''.join(out_rows) + '</w:tbl>')


def render_body(new_tbl):
    parts = []
    if TITLE:
        saved = HILITE[:]
        if globals().get('TITLE_NO_HL'):
            HILITE.clear()
        parts.append(plain_para(TITLE, center=True))
        HILITE[:] = saved
    parts.append(new_tbl)
    if globals().get('LINK'):
        parts.append(plain_para(LINK))
    parts.append(plain_para('访谈内容', bold=True))
    for sec_title, items in SECTIONS:
        parts.append(num_para(sec_title, 0, bold=True))
        for label, text, subs in items:
            parts.append(item_para(label, text))
            for sub in subs:
                parts.append(num_para(sub, 2))
    return ''.join(parts)


def main():
    if len(sys.argv) == 3 and sys.argv[2] == '--check':
        sys.path.insert(0, HERE)
        import content_guard as cg
        ok, msgs = cg.check_content(sys.argv[1])
        print('\n'.join(msgs))
        print('gen 前置检查：%s（未生成 docx）' % ('通过' if ok else '未通过'))
        sys.exit(0 if ok else 1)
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    content_path, output = sys.argv[1], sys.argv[2]
    global OUT_DIR
    OUT_DIR = os.path.dirname(os.path.abspath(output))
    globals_ns = globals()
    with open(content_path, encoding='utf-8') as fh:
        exec(compile(fh.read(), content_path, 'exec'), globals_ns)

    if SHARE or REPLAY:
        hl_times()
        _miss = [w for w in HILITE if not HL_RE.search(w) and w not in _HL_SEC]
        if _miss:
            print('提示：这些标黄项没有记时间，不做链接 →', '、'.join(_miss))
    elif HILITE:
        print('警告：content.py 未写 SHARE，标黄 %d 项不会挂复听链接（点不开录音）' % len(HILITE))

    for _st, _items in SECTIONS:
        for _it in _items:
            assert len(_it) == 3, '条目不是三元组: %r' % (_it,)
    _alltext = ''.join(t for _, items in SECTIONS for _, t, _ in items)
    assert '**' not in _alltext, '正文残留 ** 加粗标记'

    tz = zipfile.ZipFile(TEMPLATE)
    old_doc = tz.read('word/document.xml').decode('utf-8')
    m = re.search(r'<w:sectPr.*?</w:sectPr>', old_doc, re.S)
    sectpr = m.group(0) if m else ''
    m2 = re.search(r'<w:tbl>.*?</w:tbl>', old_doc, re.S)
    assert m2, '母本里找不到元信息表'

    body = render_body(fill_table(m2.group(0)))
    new_doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
               '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
               'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
               '<w:body>' + body + sectpr + '</w:body></w:document>')

    # 标黄 → 超链接：所有关系写进 word/_rels/document.xml.rels
    rels_name = 'word/_rels/document.xml.rels'
    new_rels = None
    if _REL:
        if REPLAY and not SHARE and not os.path.exists(replay_path()):
            sys.exit('回听页不存在：%s（先跑 audio_replay.py）' % replay_path())
        rels = tz.read(rels_name).decode('utf-8')
        assert '</Relationships>' in rels, '模板 rels 结构异常'
        add = ''.join(
            '<Relationship Id="%s" Type="http://schemas.openxmlformats.org/officeDocument/'
            '2006/relationships/hyperlink" Target="%s" TargetMode="External"/>'
            % (rid, escape(href, {'"': '&quot;'}))
            for href, rid in _REL.items())
        new_rels = rels.replace('</Relationships>', add + '</Relationships>')
        print('标黄链接 %d 处（%d 个不同时间点）' % (len(_REL), len(set(_REL))))

    tmp = output + '.new'
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as zout:
        for item in tz.infolist():
            data = tz.read(item.filename)
            if item.filename == 'word/document.xml':
                data = new_doc.encode('utf-8')
            elif item.filename == 'word/numbering.xml':
                data = NS.encode('utf-8')
            elif item.filename == rels_name and new_rels is not None:
                data = new_rels.encode('utf-8')
            zout.writestr(item, data)
    tz.close()

    os.makedirs(os.path.dirname(os.path.abspath(output)) or '.', exist_ok=True)
    try:
        os.replace(tmp, output)
        print('OK ->', output)
    except PermissionError:
        shutil.copyfile(tmp, output)
        os.remove(tmp)
        print('OK（文件被占用，已复制覆盖；请确认 WPS 里重开）->', output)


if __name__ == '__main__':
    main()

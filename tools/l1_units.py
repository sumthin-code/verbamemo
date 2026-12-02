# -*- coding: utf-8 -*-
"""l1_units.py —— 具体值回查：数字 / 日期 / 百分比 / 英文型号 / 书名号。

**为什么这一层才是"不漏"的主力**

句级覆盖度是**相似度**，比出来的 cov 是连续量、有部分分，所以必然要设阈值，
而阈值必然漏掉一部分。台账（sentence_ledger）解决了"有没有交代"，但它管不了
"交代得对不对"——数字写错量级、区间写成单值、单位漏掉，台账一律看不出来。

**离散单元没有部分分**：一个数字要么在正文里有落点，要么没有。在就是 100%，
不在就是 0%。不需要阈值，不需要标定，而且天然行业无关
（任何行业都会说数字、日期、型号），所以换行业照样能用。

**判据**

录音稿里出现的每一个离散单元，必须在结果稿里找到"有据的落点"。四种落点：

  1. 精确命中    值相等（`4k` = `4000` = `4千` = `#4000`；`1.4K` = `1400`）
  2. 等价换算    单位可换算（`800G` = `0.8T`；`1.6T` = `1600G`）
  3. 语境命中    值相同、写法不同（全角/中文数字/带单位）
  4. 章节归属    值在正文某章出现，给出具体章节名供人工核

找不到落点的，就是 **具体值缺口**——这类缺口不需要判读、不需要讨论，
要么补进正文，要么在交付说明里写清为什么不载入。

**为什么数字必须带上下文**

光看值会误判：录音说"今年超过 6000 台"，正文写"全年出货约 6000 台"，值一样、
语境不同，这不是缺口。反过来，录音说"价格 4k 到 12k"，正文写"价格 1 万左右"，
值对不上，是真缺口。所以每个命中都要附上**值附近 8 个字的语境**，
让人一眼看出是同一个说法还是两个不同的事实。

**中文数字与口语量词**

ASR 稿里数字写法很乱：`六六十天`（其实是"六十天"）、`二十四千三百五十`、
`4千`、`4000`、`四万`。本脚本统一折算到基准值，并对中文数字做最大匹配切分。

**用法**

    python tools/l1_units.py <逐字稿.txt> <结果稿.docx> [--top 40] [--min 1]

输出：标准输出打缺口清单；全量写入结果稿同目录 `_checks/<名>_具体值回查.txt`。
"""
import argparse
import os
import re
import sys
from collections import OrderedDict, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# 2026-09-23：clean_text / parse_transcript 原在 align_check 里。工具收窄后改为
# **从 sentence_ledger.py 逐字复制**，不是凭记忆重写——两份必须共用同一套句号索引，
# 否则台账的句号和具体值回查的对不上。改动切句口径时，两个文件必须同步改。
PUNCT = re.compile(r'[，。！？；：、,.!?;:\s“”"\'（）()《》〈〉【】\[\]—-]+')
SEP_ALL = re.compile(r'(?<=[，,、。！？!?；;])')
SEP_HARD = re.compile(r'(?<=[。！？!?；;])')
TS_LINE = re.compile(r'^\s*\[?(\d{1,2}:\d{2}(?::\d{2})?)\]?\s*$')
SPK_LINE = re.compile(r'^\s*说话人\s*(\d+)\s*$')
IDX_LINE = re.compile(r'^\[(\d+)\]\s*')
# 页面 chrome 一律不过滤（2026-10-09 定，原 JUNK / JUNK_HEAD 已删除，同 sentence_ledger.py）。

def clean_text(s):
    """归一化到可比较形式：全角转半角、去标点、统一小写。"""
    return PUNCT.sub('', norm_chars(s)).lower()

_TERM_JUNK = re.compile(r'[\s\W_]+')

def _term_key(s):
    """专名比对归一：去空白/标点/下划线，转小写（CJK 与字母数字保留）。"""
    return _TERM_JUNK.sub('', s).lower()

def _pack(pieces, min_len=12, soft=40, hard=70):
    """把切出来的小句打包成长度合适的句：短则并、长则再切。无损，只改边界。"""
    fine = []
    for p in pieces:
        if len(p) <= hard:
            fine.append(p)
            continue
        buf = ''
        for q in SEP_ALL.split(p):
            buf += q
            if len(buf) >= soft:
                fine.append(buf)
                buf = ''
        if buf:
            fine.append(buf)
    out = []
    for p in fine:
        if (out and len(out[-1]) < min_len and not out[-1].rstrip().endswith(('。', '！', '？'))):
            out[-1] += p
        else:
            out.append(p)
    return [x for x in (o.strip() for o in out) if x]

def parse_transcript(raw):
    """解析逐字稿为 [(序号, 说话人, 时间戳, 句子)]。

    口吻与全文一致：第一个开口者记为访谈方（访），其余记为专家（专）；
    第一个说话人标记之前的内容（转写软件文件头）整段丢弃。
    """
    lines = raw.split('\n')
    start = 0
    for i, l in enumerate(lines):
        if SPK_LINE.match(IDX_LINE.sub('', l).strip()):
            start = i
            break
    lines = lines[start:]

    turns = []
    cur_spk, cur_ts, buf = None, '', []
    first_id = [None]

    def flush():
        if buf:
            body = norm_chars(''.join(buf))
            if body:
                turns.append((cur_spk or '未知', cur_ts, body))
        del buf[:]

    for line in lines:
        s = IDX_LINE.sub('', line).strip()
        if not s:
            continue
        m = TS_LINE.match(s)
        if m:
            cur_ts = m.group(1)
            continue
        m = SPK_LINE.match(s)
        if m:
            flush()
            if first_id[0] is None:
                first_id[0] = m.group(1)
            cur_spk = '访' if m.group(1) == first_id[0] else '专'
            continue
        buf.append(s)
    flush()

    sents = []
    for spk, ts, text in turns:
        for piece in _pack(SEP_HARD.split(text)):
            sents.append((len(sents) + 1, spk, ts, piece))
    return sents
from common import base_value, fingerprint, norm_chars, print_header, read_notes_text  # noqa: E402

# ---------------------------------------------------------------- 中文数字

_CN_DIGIT = {'零': 0, '〇': 0, '一': 1, '幺': 1, '二': 2, '两': 2, '三': 3, '四': 4,
             '五': 5, '六': 6, '七': 7, '八': 8, '九': 9}
_CN_UNIT = {'十': 10, '百': 100, '千': 1000, '万': 10 ** 4, '亿': 10 ** 8}
_CN_NUM = set(_CN_DIGIT) | set(_CN_UNIT) | {'点'}


def cn_to_value(s):
    """中文数字转基准值。支持 六十 / 一百二十 / 三千五 / 四万 / 一点五 / 二十四千三百五十。

    ASR 常把数字写得极不规范，必须专门处理两类：
      · **重复字**：`六六十天` 实为"六十天"（ASR 复读）→ 连续同字压成一个；
      · **省位**：`三千五` 实为"三千五百"、`一万五` 实为"一万五千"、
        `二十四千三百五十` 是 ASR 把 2.4 万念成"二十四千"→ 交给通用解析。
    解析不出返回 None，交由人去核——不猜。
    """
    s = s.strip()
    if not s or any(ch not in _CN_NUM for ch in s):
        return None
    if '点' in s:
        head, _, tail = s.partition('点')
        hv = cn_to_value(head) if head else 0.0
        if hv is None:
            return None
        frac = ''.join(str(_CN_DIGIT[c]) for c in tail if c in _CN_DIGIT)
        return None if len(frac) != len(tail) or not frac else hv + float('0.' + frac)
    s = re.sub(r'(.)\1+', r'\1', s)          # ASR 复读：六六 -> 六

    # 省位展开（**只在末尾**，且必须真的缺一个单位才补）：
    #   `三千五`  -> `三千五百`   （末尾 5 在千位之后，缺"百"）
    #   `一千二`  -> `一千二百`
    #   `一万五`  -> `一万五千`   （末尾 5 在万位之后，缺"千"）
    #   `三十五`  -> 不动（末尾 5 前面是"十"，位阶本来就对）
    # 早先写成"末尾是数字就补"，把 `三十五` 改成 `三十五五`，全盘算错。
    if len(s) >= 3 and s[-1] in _CN_DIGIT and s[-1] not in ('零', '〇') \
            and s[-2] in ('十', '百', '千', '万'):
        _FILL = {'十': '个', '百': '十', '千': '百', '万': '千'}
        fill = _FILL[s[-2]]
        if fill != '个':
            s = s + fill

    # 标准解析：num 为待处理数字字，遇到单位字先结算（无 num 时按 1，如 `十六`）。
    total, section, num = 0.0, 0.0, 0.0
    for ch in s:
        if ch in _CN_DIGIT:
            num = float(_CN_DIGIT[ch])
        elif ch in ('十', '百', '千'):
            section += (num if num else 1.0) * _CN_UNIT[ch]
            num = 0.0
        else:                                # 万 / 亿：结算并进位
            section = (section + num) * _CN_UNIT[ch]
            total += section
            section, num = 0.0, 0.0
    v = total + section + num
    return v if v else None


# ---------------------------------------------------------------- 单元抽取

# 阿拉伯数字 + 可选单位；单位含信息（台/天/万/亿/%/k/G/T…）
_NUM = re.compile(r'(\d+(?:[.,]\d+)?)\s*'
                  r'(%|％|个点|[kK]|[GgTtMm](?![a-z])|亿|万|千|台|套|条|人|天|周|个月|月|年|'
                  r'倍|微米|纳米|毫米|厘米|米|秒|分钟|小时|块|元|美元|万|成|左右|以上|以下)?')
# 中文数字串
_CNNUM = re.compile(r'[零〇一幺二两三五六七八九十百千万亿点]{2,}')
# 日期
_DATE = re.compile(r'(\d{4}\s*年)?(\d{1,2}\s*月)?(\d{1,2}\s*日|[上下]半年|第[一二三四]季度|Q[1-4])')
# 英文型号：字母+数字混排，长度 >= 3，如 ASMPT / MRSI / X100 / VCSEL
_MODEL = re.compile(r'[A-Za-z][A-Za-z0-9\-]{2,}')
_MODEL_STOP = {'ok', 'okay', 'the', 'and', 'app', 'pdf', 'ppt', 'excel', 'yes', 'no',
               'www', 'com', 'cn', 'http', 'https', 'smt', 'pcb', 'cpo', 'npo'}
# 书名号 / 引号里的专名
_QUOTED = re.compile(r'[《〈]([^》〉]{2,20})[》〉]|["“]([^"”]{2,20})["”]')

_SCALE_UNIT = {'k': 10 ** 3, 'K': 10 ** 3, '万': 10 ** 4, '亿': 10 ** 8, '千': 10 ** 3}


def _num_ctx(t, start, end, w=8):
    return norm_chars(t)[max(0, start - w):min(len(t), end + w)]


def _split_glued(tok):
    """拆分 ASR 粘连的数字串，返回若干组候选拆法（每组是 [(值, 位数)]）。

    实测高频：`202018年`（2020 与 18 粘住）、`600700`（600 与 700 两个价格粘住）、
    `24,0003500`。长度 >= 5 时按 2 到 4 位切。
    """
    d = re.sub(r'\D', '', str(tok))
    if len(d) < 5:
        return []
    groups = []
    for cut in (2, 3, 4):
        if cut < len(d) - 1:
            groups.append([(float(d[:cut]), cut), (float(d[cut:]), len(d) - cut)])
    return groups


def _glued_ok(groups, vals):
    """某组拆分的每一段都能在正文里找到落点（含等价换算），才算粘连已解释。"""
    for g in groups:
        ok = True
        for v, nd in g:
            if nd < 2:                      # 1 位数无区分度（`#0` `#5`），不参与判定
                continue
            if v in vals or any(v * s in vals for s in (1000.0, 0.001, 10.0, 0.1)):
                continue
            ok = False
            break
        if ok:
            return True
    return False


def extract_l1(text):
    """抽出一个句子里所有离散单元，返回 {类型: [(显示key, 基准值或None, 语境)]}。"""
    t = norm_chars(text)
    out = defaultdict(list)

    for m in _NUM.finditer(t):
        raw, unit = m.group(1), (m.group(2) or '')
        try:
            v = float(raw.replace(',', ''))
        except ValueError:
            continue
        if unit in _SCALE_UNIT:
            v *= _SCALE_UNIT[unit]
        out['数字'].append(('#%g' % v, v, _num_ctx(t, m.start(), m.end())))

    for m in _CNNUM.finditer(t):
        v = cn_to_value(m.group(0))
        if v is None:
            continue
        out['中文数字'].append(('#%g' % v, v, _num_ctx(t, m.start(), m.end())))

    for m in _DATE.finditer(t):
        s = m.group(0).strip()
        if len(s) >= 2:
            out['日期'].append((s, None, _num_ctx(t, m.start(), m.end())))

    for m in _MODEL.finditer(t):
        s = m.group(0)
        if s.lower() in _MODEL_STOP or s.isdigit():
            continue
        if re.fullmatch(r'[A-Za-z]+', s) and len(s) < 4:
            continue                     # 纯短英文多半是口语缩写
        out['型号'].append((s.upper(), None, _num_ctx(t, m.start(), m.end())))

    for m in _QUOTED.finditer(t):
        s = m.group(1) or m.group(2)
        if s:
            out['专名'].append((s, None, _num_ctx(t, m.start(), m.end())))
    return out


# ---------------------------------------------------------------- 结果稿索引

def notes_unit_index(npath):
    """结果稿的全部离散单元 + 每个单元落在哪一章。

    关键：正文里的 `130 万` 与 ASR 稿里的 `130` 要能对上，所以**同时索引原值
    和去掉量级后的值**（`130万` -> 同时存 1300000 和 130）。否则像
    「固晶机 150 万至 200 万 / 共晶机 130 万至 180 万」这种正文写法，
    ASR 稿只说了数字没带单位，就会全线误报。
    """
    import docx
    doc = docx.Document(npath)
    chapter = '（开头）'
    values = {}                                   # 基准值 -> set(章节)
    raw_units = defaultdict(set)                  # 原样 key（型号/日期/专名）-> set(章节)

    def add(txt, chapter):
        u = extract_l1(txt)
        for k, v, _ in u['数字'] + u['中文数字']:
            if v is None:
                continue
            values.setdefault(v, set()).add(chapter)
            # 量级去尾：130万 -> 130；1.6T -> 1600（G 基准）等由等价换算在比对侧处理
            for scale in (10 ** 4, 10 ** 3, 10 ** 8):
                if v >= scale and v % scale == 0:
                    values.setdefault(v / scale, set()).add(chapter)
        for kind in ('日期', '型号', '专名'):
            for k, _, _ in u[kind]:
                raw_units[k].add(chapter)

    for p in doc.paragraphs:
        txt = p.text.strip()
        if not txt:
            continue
        runs = [r for r in p.runs if r.text.strip()]
        if runs and len(txt) <= 30 and all(r.bold for r in runs):
            chapter = txt
            continue
        add(txt, chapter)
    for tb in doc.tables:
        for row in tb.rows:
            for c in row.cells:
                txt = c.text.strip()
                if txt:
                    add(txt, chapter)
    return values, raw_units, chapter


# ---------------------------------------------------------------- 主流程

def run(tpath, npath, top=40, min_kind=1, terms=None):
    raw = open(tpath, encoding='utf-8').read()
    notes = read_notes_text(npath)
    sents = parse_transcript(raw)
    vals, raws, last_ch = notes_unit_index(npath)
    terms = terms or []

    print_header('具体值回查（不漏的主力层 · 零阈值 · 行业无关）',
                 tpath, npath, raw, notes,
                 '数字/日期/百分比/型号/专名逐项核对，在即 100%、不在即 0%')
    print('结果稿离散值 %d 个 ｜ 型号日期专名 %d 个 ｜ 录音句 %d 条'
          % (len(vals), len(raws), len(sents)))

    gaps = []          # (类型, key, 值, 句子, 语境, 原因)
    hits = 0
    for idx, spk, ts, text in sents:
        if spk == '访':
            continue                                # 提问侧另有统计，先不混入
        u = extract_l1(text)
        for kind in ('数字', '中文数字'):
            for k, v, ctx in u[kind]:
                if v is None:
                    continue
                if v in vals:
                    hits += 1
                    continue
                # 等价换算：G/T 之间、千/万之间；以及 ASR 丢单位（`130` vs 正文 `130万`）
                alt = None
                for scale in (1000.0, 0.001, 10.0, 0.1, 10 ** 4, 10 ** -4, 10 ** 8):
                    if v * scale in vals:
                        alt = v * scale
                        break
                if alt is not None:
                    hits += 1
                    continue
                # 两位年份补全：ASR 说 `17年` `19年`，正文写 `2017年` `2019年`
                if 0 < v <= 99 and re.search(r'(年|届|版本)', ctx or ''):
                    for base in (2000.0, 1900.0):
                        if base + v in vals:
                            hits += 1
                            alt = base + v
                            break
                    if alt is not None:
                        continue
                # 粘连数字：先看拆分能否解释。**只要有一组拆分的每一段都在正文里有据**，
                # 就认定这句已被覆盖，不再报缺口（`202018` -> 2020+18 都命中）。
                # 早先只判"任一段命中"，`#6007` `#0` 这类无意义段必然不命中，导致误报。
                glued = _split_glued(k)
                if glued and _glued_ok(glued, vals):
                    hits += 1
                    continue
                gaps.append((kind, k, v, (idx, ts, text), ctx, '值在正文中找不到'))
        for kind in ('日期', '型号', '专名'):
            for k, _, ctx in u[kind]:
                if k in raws:
                    hits += 1
                    continue
                gaps.append((kind, k, None, (idx, ts, text), ctx, '原样在正文中找不到'))

    print('命中 %d ｜ 缺口 %d' % (hits, len(gaps)))

    # 清单专名回查（2026-10-11 新增）：用户清单 / pn_scan 自动清单里的名字，
    # 逐个回查正文——这是「英文专名在改写时蒸发」的唯一硬探测点。
    term_gaps = []
    if terms:
        nkeys = _term_key(notes)
        for t in terms:
            if _term_key(t) not in nkeys:
                term_gaps.append(t)
        print('清单专名 %d 项 ｜ 命中 %d ｜ 缺口 %d'
              % (len(terms), len(terms) - len(term_gaps), len(term_gaps)))
        if term_gaps:
            print('\n--- 清单专名缺口（正文里找不到，逐条判「补入」还是「确认不载入」）---')
            for t in term_gaps[:top]:
                print('  [专名] %s' % t)
            if len(term_gaps) > top:
                print('  ...（其余 %d 条从略，全量见侧车文件）' % (len(term_gaps) - top))

    # 按类型汇总
    by = defaultdict(list)
    for g in gaps:
        by[g[0]].append(g)
    print('\n--- 缺口分类 ---')
    for kind in ('数字', '中文数字', '日期', '型号', '专名'):
        if by.get(kind):
            print('  %-5s %d 条' % (kind, len(by[kind])))

    # 数字缺口优先（信息密度最高）
    ordered = (by.get('数字', []) + by.get('中文数字', []) + by.get('日期', [])
               + by.get('型号', []) + by.get('专名', []))
    print('\n--- 具体值缺口清单（数字优先；每条附语境，供判断是漏还是写法差异）---')
    for kind, k, v, (idx, ts, text), ctx, why in ordered[:top]:
        print('  [%s] %s  录音%d句 %s\n      …%s…\n      %s' %
              (kind, k, idx, ts or '-', ctx, text[:100]))
    if len(ordered) > top:
        print('  ...（其余 %d 条从略，全量见侧车文件）' % (len(ordered) - top))

    outdir = os.path.join(os.path.dirname(os.path.abspath(npath)), '_checks')
    os.makedirs(outdir, exist_ok=True)
    base = os.path.splitext(os.path.basename(npath))[0]
    out = os.path.join(outdir, '%s_具体值回查.txt' % base)
    with open(out, 'w', encoding='utf-8') as f:
        f.write('# 具体值回查 —— 全量缺口\n')
        f.write('逐字稿: %s\n结果稿: %s\n' % (os.path.abspath(tpath), os.path.abspath(npath)))
        f.write('命中 %d ｜ 缺口 %d\n\n' % (hits, len(gaps)))
        for kind in ('数字', '中文数字', '日期', '型号', '专名'):
            f.write('=== %s（%d 条）===\n' % (kind, len(by.get(kind, []))))
            for kk, kv, vv, (idx, ts, text), ctx, why in by.get(kind, []):
                f.write('[%s %s] 录音%d句 %s\n    …%s…\n    %s\n    原因: %s\n\n'
                        % (kk, vv if vv is not None else '', idx, ts or '-', ctx, text[:160], why))
        if terms:
            f.write('=== 清单专名（%d 项，缺口 %d）===\n' % (len(terms), len(term_gaps)))
            for t in term_gaps:
                f.write('%s\n' % t)
            f.write('\n')
    print('\n全量缺口已写入：%s' % out)
    return gaps


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('transcript')
    ap.add_argument('notes')
    ap.add_argument('--top', type=int, default=40)
    ap.add_argument('--terms', help='专名清单（pn_scan 自动清单或用户清单），并入回查')
    a = ap.parse_args()
    terms = _load_terms(a.terms)
    run(a.transcript, a.notes, top=a.top, terms=terms)


def _load_terms(path):
    """读专名清单：优先复用 pn_scan.load_terms（统一格式），失败则退化为「第 2 列或第 1 列」。"""
    if not path or not os.path.exists(path):
        return []
    try:
        from pn_scan import load_terms
        return load_terms(path)
    except Exception:
        pass
    out = []
    for line in open(path, encoding='utf-8'):
        line = line.rstrip('\n')
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        cols = line.split('\t')
        out.append(cols[1].strip() if len(cols) > 1 else cols[0].strip())
    return [t for t in out if t]


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""interview-notes 校验工具公共库。

三个校验脚本（extract_check / paragraph_check / reverse_check）共享本模块，
避免同一套归一化与实体抽取逻辑重复实现三遍。

提供的核心能力
  1. 归一化：全角转半角、去空白、去虚字、单位统一
  2. 数值等价：4K / 4000 / 4千 视作同一个数；1.6T 与 1600G 可换算
  3. 实体抽取：数字、英文、行业名词、人名特征
  4. 转写稿格式嗅探：AI 纪要 / 带时间戳 / 问答体 / 纯文本
  5. DOCX 读取与指纹：路径 + mtime + 正文 sha1，防止拿旧版本误判
  6. 候选打分：把 ASR 断句噪声压到列表末尾

配置目录 ../config/ 下的三个文本文件可随时增改，无需改代码：
  suffixes.txt   行业名词后缀（换行业只改这里）
  stopwords.txt  口语引导词（用于扣分和去前缀）
  aliases.txt    已裁决的名字映射，形如  恢复=主体 E4
"""
import os
import re
import hashlib
import datetime

CFG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config')

# ---------------------------------------------------------------- 配置加载

def _load_list(name, default=()):
    path = os.path.join(CFG_DIR, name)
    if not os.path.exists(path):
        return list(default)
    out = []
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.split('#')[0].strip()
            if line:
                out.append(line)
    return out


DEFAULT_SUFFIX = [
    '机', '公司', '厂', '产线', '设备', '工艺', '技术', '芯片', '模组', '器件', '组件',
    '封装', '测试', '检测', '材料', '衬底', '外延', '光刻', '刻蚀', '键合', '贴片',
    '耦合', '固晶', '共晶', '分选', '平台', '方案', '产品', '专利', '论文', '团队',
    '教授', '博士', '大学', '研究院', '集团', '股份', '科技', '智能', '装备', '自动化',
]
SUFFIX = _load_list('suffixes.txt', DEFAULT_SUFFIX)

DEFAULT_STOP = [
    '比如', '包括', '就是', '这个', '那个', '然后', '因为', '所以', '但是', '如果',
    '可能', '大概', '我们', '你们', '他们', '其实', '主要', '像', '跟', '和', '对',
    '您', '你', '我', '他', '那', '这', '还有', '另外', '再', '又', '也', '都', '就',
]
STOPWORD = _load_list('stopwords.txt', DEFAULT_STOP)

# 动词 / 口语字：出现在候选里说明多半是从连续中文里硬切出来的
VERBISH = set('包做看说要能会去来到买卖用给让把被比超带装开关加减整搞弄走进出停候别')
# 硬虚字：候选里含这些字，几乎一定是句子碎片而非专名，直接丢弃
HARD_VWORD = set('的了是在和就都对也不很我们你们他们它们这个那个什么怎么哪样些点时候东西'
                 '情况问题事情方面部分其实然后就是因为所以但是还是可以知道说说等而于有做')
# 软虚字：方位词，可能出现在真实公司名里（如"主体 I0"），只在候选偏长时才丢
SOFT_VWORD = set('中上下前后里外新高')
# 虚字（兼容旧引用）
VWORD = HARD_VWORD | SOFT_VWORD
CN_NUM = set('零一二三四五六七八九十百千万亿两')


def _load_aliases():
    """config/aliases.txt：每行 `录音原词=已裁决定名`，空行与 # 开头忽略。"""
    m = {}
    for line in _load_list('aliases.txt'):
        if '=' in line:
            old, new = line.split('=', 1)
            old, new = old.strip(), new.strip()
            if old and new:
                m[old] = new
    return m


ALIASES = _load_aliases()

# ASR 常凭空吐出的英文碎片，不是访谈内容
DEFAULT_ASCII_NOISE = [
    'ok', 'okay', 'email', 'app', 'gps', 'cpu', 'atm', 'bot', 'it', 'mt', 'spc', 'sp',
    'basis', 'basic', 'ip', 'id', 'no', 'yes', 'so', 'and', 'but', 'this', 'that', 'of',
    'to', 'in', 'is', 'are', 'for', 'with', 'hello', 'hi', 'type', 'usb', 'wifi', 'abc',
    'ab', 'ac', 'ad', 'cm', 'dd', 'ee', 'ff', 'gg', 'hh', 'mm', 'nn', 'oo', 'pp',
]
# 本行业真实存在的英文缩写，长度 <=2 也不降级
DEFAULT_ASCII_TERM = [
    'PE', 'PA', 'CPO', 'NPO', 'TCB', 'OSA', 'UPH', 'COB', 'PCB', 'IC', 'LED', 'OLED',
    'LCD', 'TGV', 'EML', 'DFB', 'VCSEL', 'MOCVD', 'ASMPT', 'BESI', 'MRSI', 'GPU', 'AI',
    'AR', 'VR', 'ROI', 'IPO', 'IDM', 'PLP', 'WLP', 'SMT', 'AOI', 'CT', 'XRAY',
]
ASCII_NOISE = set(x.lower() for x in _load_list('ascii_noise.txt', DEFAULT_ASCII_NOISE))
ASCII_TERM = set(x.upper() for x in _load_list('ascii_terms.txt', DEFAULT_ASCII_TERM))

# ---------------------------------------------------------------- 归一化

_FULL2HALF = str.maketrans(
    '０１２３４５６７８９．％：（）／－＋　',
    '0123456789.%:()/-+ ',
)


def norm_chars(s):
    """全角转半角、去掉全部空白。保留大小写与标点。"""
    return re.sub(r'\s+', '', s.translate(_FULL2HALF))


def norm_match(s):
    """用于匹配的强归一化：半角 + 小写 + 去虚字。"""
    s = norm_chars(s).lower()
    return re.sub(r'[的了在是有和就都对也不很们]', '', s)


# ---------------------------------------------------------------- 数值等价

_NUM_RE = re.compile(r'(\d+(?:\.\d+)?)\s*(亿|万|千|[kK])?')
_SCALE = {'亿': 10 ** 8, '万': 10 ** 4, '千': 10 ** 3, 'k': 10 ** 3, 'K': 10 ** 3}


def base_value(raw):
    """把一个数字写法折算成基准值：4K -> 4000.0，1.5万 -> 15000.0，8 -> 8.0。"""
    m = _NUM_RE.fullmatch(norm_chars(raw))
    if not m:
        m = _NUM_RE.match(norm_chars(raw))
        if not m:
            return None
    try:
        v = float(m.group(1))
    except ValueError:
        return None
    return v * _SCALE.get(m.group(2) or '', 1)


def scan_numbers(text):
    """扫描文本中所有数字，返回 [(start, end, 基准值, 原始写法)]。"""
    out = []
    n = norm_chars(text)
    for m in _NUM_RE.finditer(n):
        v = base_value(m.group(0))
        if v is None:
            continue
        out.append((m.start(), m.end(), v, m.group(0)))
    return out


def _ctx_set(text, start, end, width=8):
    """取数字前后 width 个字符作为语境指纹，剔除数字与标点。"""
    n = norm_chars(text)
    seg = n[max(0, start - width):start] + n[end:end + width]
    return set(ch for ch in seg if ch.isalnum())


# 对外别名：校验脚本按 ctx_set 引用
ctx_set = _ctx_set


# 语境阈值
CTX_HIT = 0.30      # 数值语境的命中阈值
CTX_COVER = 0.60    # 上下文已被 Notes 覆盖的阈值


def plausible_num(tok):
    """过滤 ASR 粘连出来的假数字：0003500 / 202018 / 150300 这类。"""
    d = re.sub(r'\D', '', tok)
    if len(d) >= 5:
        return False
    if len(d) == 4 and not (1900 <= int(d) <= 2100):
        return False
    return True


def collect_ctx(text, cand, width=8):
    """把候选在逐字稿里所有出现位置的语境字符合并成一个集合。"""
    n = norm_chars(text)
    cn = norm_chars(cand)
    ctx = set()
    start = 0
    while True:
        i = n.find(cn, start)
        if i < 0:
            break
        ctx |= _ctx_set(text, i, i + len(cn), width)
        start = i + 1
    return ctx


def classify_numeric(notes, cand, ctx):
    """数值候选的四分判定。

    hit          数值与语境都对得上 -> 已覆盖
    value_only   数值出现了但语境不同 -> 语境不符（可能是别处的同一个数字）
    ctx_covered  数值全文没有、但上下文已被覆盖 -> 大概率是 ASR 数字残缺/换写法，降级
    missing      数值与上下文都没有 -> 真缺失，优先回读
    """
    v = base_value(cand)
    state, ov = num_context_hit(notes, v, ctx, thr=CTX_HIT)
    if state == 'context':
        return 'hit', '数值与语境均命中'
    if state == 'value_only':
        return 'value_only', '数值出现但语境不符（语境重合 %.0f%%）' % (ov * 100)
    nn = norm_match(notes)
    cov = len(ctx & set(nn)) / float(len(ctx)) if ctx else 0.0
    if cov >= CTX_COVER:
        return 'ctx_covered', '数值未见但上下文已覆盖（重合 %.0f%%）' % (cov * 100)
    return 'missing', '数值与上下文均未见（重合 %.0f%%）' % (cov * 100)


def num_context_hit(notes_text, value, ctx, thr=0.30):
    """在 Notes 中找同值数字，比较语境重合度。

    返回 ('context'|'value_only'|'none', 最佳重合度)
      context    语境也对得上，视为命中
      value_only 数值出现了但语境不符（避免"别处的同一个数字"被判为命中）
      none       全文没有这个数值
    """
    if not ctx:
        thr = 0.0
    best = 0.0
    found = False
    for s, e, v, _raw in scan_numbers(notes_text):
        if abs(v - value) > 1e-9:
            continue
        found = True
        other = _ctx_set(notes_text, s, e)
        if not other:
            continue
        ov = len(ctx & other) / float(max(1, len(ctx)))
        best = max(best, ov)
        if ov >= thr:
            return 'context', ov
    if found:
        return 'value_only', best
    return 'none', 0.0


# ---------------------------------------------------------------- 实体抽取

# 转写软件自己带的文件头（"保存文件 新用户 体验APP 猎奇 09-18 20:28 AI纪要"），
# 不是访谈内容，若留着会被当成一段未覆盖内容误报。
NOISE_LINE = re.compile(r'(?:保存文件|AI纪要|录音文件|文件标题|时长[:：])')


def is_noise_line(s):
    s = s.strip()
    return bool(s) and len(s) <= 40 and bool(NOISE_LINE.search(s))


def clean_transcript(raw):
    """去掉逐字稿的文件头、行号、说话人标记、纯时间戳行。"""
    t = '\n'.join('' if is_noise_line(l) else l for l in raw.split('\n'))
    t = re.sub(r'^\[[0-9]+\]\s*', '', t, flags=re.M)
    t = re.sub(r'^说话人\s*[0-9]+\s*$', '\n', t, flags=re.M)
    t = re.sub(r'^\d{1,2}:\d{2}(?::\d{2})?\s*$', '\n', t, flags=re.M)
    return t


def trim_stopword(w):
    """剥掉候选开头的口语引导词。"""
    changed = True
    while changed and len(w) > 2:
        changed = False
        for sw in STOPWORD:
            if w.startswith(sw) and len(w) > len(sw):
                w = w[len(sw):]
                changed = True
    return w


def extract_candidates(text, max_cjk_before=4, with_dropped=False):
    """抽取确定性实体候选，返回 {候选: 类别}；with_dropped=True 时返回 (结果, 被过滤集)。

    类别：num 数字/单位、ascii 英文、term 行业名词、name 人名特征。
    """
    cands = {}
    frag = set()

    # 1) 数字 + 单位
    for m in re.finditer(r'\d+(?:\.\d+)?\s*(?:%|英寸|克|万|亿|年|月|号|人|层|道|片|颗|'
                         r'小时|度|纳米|微米|毫米|米|周|天|分钟|秒|倍|台|次|[kKGT])?', text):
        t = m.group(0).strip()
        if not re.search(r'\d', t):
            continue
        if not plausible_num(t):
            continue
        if (re.search(r'[%英寸克万亿年月号人层道片颗小时度纳米微米毫米米周天分钟秒倍台次kKGT]', t)
                or len(re.sub(r'\D', '', t)) >= 2 or '.' in t):
            cands.setdefault(t, 'num')

    # 2) 英文缩写 / 型号
    for m in re.finditer(r'[A-Za-z][A-Za-z0-9]{1,15}', text):
        cands.setdefault(m.group(0), 'ascii')

    # 3) 行业名词：最长 4 字前缀 + 后缀
    for suf in SUFFIX:
        pat = r'[\u4e00-\u9fff]{1,%d}%s' % (max_cjk_before, re.escape(suf))
        for m in re.finditer(pat, text):
            w = trim_stopword(m.group(0))
            if len(w) < 2:
                continue
            # 含硬虚字 / 动词口语字：多半是句子碎片而非专名。
            # 注意：只标记为 noise 降权，不丢弃 —— 召回优先，噪声靠打分压到低置信。
            if any(ch in HARD_VWORD for ch in w) or any(ch in VERBISH for ch in w):
                frag.add(w)
            elif len(w) > 3 and any(ch in SOFT_VWORD for ch in w):
                frag.add(w)
            cands.setdefault(w, 'term')

    # 4) 人名特征
    for pat in (r'[\u4e00-\u9fff]{1,6}教授', r'[\u4e00-\u9fff]{1,6}博士',
                r'[\u4e00-\u9fff]{1,4}总\b', r'[\u4e00-\u9fff]{2,8}大学'):
        for m in re.finditer(pat, text):
            cands.setdefault(m.group(0), 'name')

    # 去掉长候选被短候选完全包含的冗余（保留长的）
    keys = sorted(cands, key=lambda s: (-len(s), s))
    drop = set()
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            if a != b and b in a and cands[a] == cands[b]:
                drop.add(b)
    result = {k: v for k, v in cands.items() if k not in drop}
    if with_dropped:
        return result, sorted(frag & set(result))
    return result


BUSINESS_UNIT = re.compile(r'(?:台|万|亿|%|微米|纳米|毫米|片|颗|层|年|月|人|度|英寸|分钟)')
WEAK_UNIT = re.compile(r'(?:秒|天|次|米|周|号)$')


def score_cand(c, kind):
    """给候选打分：越高越可能是"真漏"，越低越可能是 ASR 噪声。"""
    s = 0
    if re.search(r'\d', c):
        s += 3
    if re.search(r'[A-Za-z]', c):
        s += 2
    if re.search(r'[\u4e00-\u9fff]', c):
        s += 1
    if any(c.endswith(suf) for suf in SUFFIX):
        s += 1
    if 2 <= len(c) <= 8:
        s += 1
    else:
        s -= 2
    if c and c[0] in CN_NUM:
        s -= 2
    if sum(1 for ch in c if ch in CN_NUM) >= 2:
        s -= 2
    if any(ch in VERBISH for ch in c):
        s -= 2
    for sw in STOPWORD:
        if c.startswith(sw):
            s -= 3
            break
    if kind == 'term' and not any(c.endswith(suf) for suf in SUFFIX):
        s -= 1
    if kind == 'num':
        # 业务性单位（台数、金额、良率、精度）才是访谈重点；秒/天/次/米 这类多半是口语噪声
        if BUSINESS_UNIT.search(c):
            s += 2
        if WEAK_UNIT.search(c):
            s -= 2
    if kind == 'ascii':
        low = c.lower()
        if low in ASCII_NOISE:
            s -= 6
        elif c.upper() in ASCII_TERM:
            s += 1
        elif len(c) <= 2:
            s -= 2
        elif len(c) >= 10:
            s -= 1
    if c in ALIASES:
        s += 1
    return s


def ctx_coverage(notes_norm_set, ctx):
    """候选的上下文有多大比例已经被 Notes 覆盖（0~1）。"""
    if not ctx:
        return 0.0
    return len(ctx & notes_norm_set) / float(len(ctx))


# ---------------------------------------------------------------- 命中判定

def entity_hit(notes_text, notes_norm, cand):
    """字符级命中判定：已裁决别名 -> 归一化后原文包含。

    数值候选的等价比较不在这里做，走 classify_numeric（需要语境），
    否则"1.5米"会被当成 hit，而"4K"会被当成 miss，两边都不准。
    """
    if cand in ALIASES:
        new = ALIASES[cand]
        if norm_match(new) in notes_norm:
            return True, '已裁决为「%s」' % new
    if norm_match(cand) in notes_norm:
        return True, '直接命中'
    return False, ''


# ---------------------------------------------------------------- 转写稿格式

def sniff_format(text):
    """嗅探转写稿格式，返回 ('ai_minutes'|'qa'|'plain', 说明)。"""
    if re.search(r'^\s*说话人\s*\d+', text, re.M):
        return 'ai_minutes', 'AI 纪要（说话人N 分段）'
    if re.search(r'^\s*\d{1,2}:\d{2}(?::\d{2})?\s*$', text, re.M):
        return 'ai_minutes', '带时间戳分行（按空行分段）'
    if re.search(r'^\s*(问|答|Q|A|甲|乙)\s*[:：]', text, re.M):
        return 'qa', '问答体（问/答 前缀）'
    return 'plain', '未识别格式，按空行 + 句数降级切段'


def split_turns(raw, fmt):
    """按说话人切分，返回 [(段号, 说话人, 正文)]。

    说话人取值：访（访谈方）/ 专（专家陈述）/ 未知。
    注意：这里吃"原始稿"，因为说话人标记本身就是切分依据；
    实体抽取才吃 clean_transcript 之后的稿子。
    """
    turns = []
    cur_speaker, cur_lines = None, []

    def flush():
        if cur_lines:
            body = ' '.join(x.strip() for x in cur_lines if x.strip())
            if body:
                turns.append((len(turns) + 1, cur_speaker or '未知', body))
        del cur_lines[:]

    if fmt == 'qa':
        for line in raw.split('\n'):
            line = re.sub(r'^\[[0-9]+\]\s*', '', line).strip()
            if not line or is_noise_line(line) or re.fullmatch(r'\d{1,2}:\d{2}(?::\d{2})?', line):
                continue
            m = re.match(r'^(问|Q|甲)\s*[:：]', line)
            if m:
                flush()
                cur_speaker = '访'
                cur_lines.append(re.sub(r'^(问|Q|甲)\s*[:：]', '', line))
                continue
            m = re.match(r'^(答|A|乙)\s*[:：]', line)
            if m:
                flush()
                cur_speaker = '专'
                cur_lines.append(re.sub(r'^(答|A|乙)\s*[:：]', '', line))
                continue
            cur_lines.append(line)
        flush()
        return turns

    if fmt == 'ai_minutes':
        first_id = None
        for line in raw.split('\n'):
            s = re.sub(r'^\[[0-9]+\]\s*', '', line).strip()
            if not s or is_noise_line(s) or re.fullmatch(r'\d{1,2}:\d{2}(?::\d{2})?', s):
                continue
            m = re.match(r'^说话人\s*(\d+)\s*$', s)
            if m:
                flush()
                # 第一个开口的说话人通常是访谈方（提问方），其余记为专家陈述
                if first_id is None:
                    first_id = m.group(1)
                cur_speaker = '访' if m.group(1) == first_id else '专'
                continue
            cur_lines.append(s)
        flush()
        return turns

    # plain：按空行分段，每段再按长度切块
    for block in re.split(r'\n\s*\n', clean_transcript(raw)):
        block = ' '.join(x.strip() for x in block.split('\n') if x.strip())
        if not block:
            continue
        sents = re.split(r'(?<=[。！？])', block)
        buf = ''
        for s in sents:
            buf += s
            if len(buf) >= 120:
                turns.append((len(turns) + 1, '未知', buf))
                buf = ''
        if buf.strip():
            turns.append((len(turns) + 1, '未知', buf))
    return turns


# 提问特征：用于把访谈方的追问从高危里摘出去
_ASK_TAIL = ('？', '?', '吗', '呢', '吧')
_ASK_HINT = re.compile(r'(是吗|对吧|是不是|您说|您看|你说|是说|能不能|可不可以|那是不是|大概是什么)')


def is_question(p):
    return p.rstrip().endswith(_ASK_TAIL) or bool(_ASK_HINT.search(p))


# ---------------------------------------------------------------- DOCX 读取

def read_notes_text(path):
    """读 docx 正文（段落 + 表格），返回单个字符串。"""
    import docx
    doc = docx.Document(path)
    parts = [p.text for p in doc.paragraphs]
    for tb in doc.tables:
        for row in tb.rows:
            for c in row.cells:
                parts.append(c.text)
    return '\n'.join(parts)


def fingerprint(path, text=None):
    """文件指纹：路径 + mtime + 正文字数 + 正文 sha1 前 12 位。

    报告头必须打印指纹：上次踩的坑就是拿编辑器里挂在旧文件名上的旧版本跑校验，
    结论全错。有指纹就能一眼看出验的是哪一版。
    """
    st = os.stat(path)
    if text is None:
        text = read_notes_text(path)
    digest = hashlib.sha1(text.encode('utf-8')).hexdigest()[:12]
    return {
        'path': os.path.abspath(path),
        'mtime': datetime.datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%d %H:%M:%S'),
        'chars': len(text),
        'sha1': digest,
    }


def print_header(title, transcript_path, notes_path, transcript_raw, notes_text, fmt_note):
    fp_t = (os.path.basename(transcript_path),
            datetime.datetime.fromtimestamp(os.stat(transcript_path).st_mtime).strftime('%Y-%m-%d %H:%M'),
            len(transcript_raw))
    fp_n = fingerprint(notes_path, notes_text)
    print('=' * 72)
    print('%s' % title)
    print('逐字稿: %s  (改动 %s, %d 字)' % fp_t)
    print('Notes : %s' % fp_n['path'])
    print('        mtime %s | 正文 %d 字 | sha1 %s' % (fp_n['mtime'], fp_n['chars'], fp_n['sha1']))
    print('格式  : %s' % fmt_note)
    warn = ''
    if os.stat(notes_path).st_mtime < os.stat(transcript_path).st_mtime:
        warn = '  <<< 注意：Notes 比逐字稿还旧，可能验的不是最终交付版'
    print('=' * 72 + warn)


def emit(title, items, top, out_path, footer):
    """统一输出：stdout 只打 TOP N，全量写 sidecar 文件，避免为省 token 丢召回。"""
    print(title)
    for line in items[:top] if top else items:
        print(line)
    if top and len(items) > top:
        print('  ...（其余 %d 条从略，完整清单见 %s）' % (len(items) - top, out_path))
    if items:
        with open(out_path, 'w', encoding='utf-8') as f:
            f.write(title + '\n')
            f.write('\n'.join(items))
            f.write('\n')
        print('全量清单已写入：%s' % out_path)
    print(footer)

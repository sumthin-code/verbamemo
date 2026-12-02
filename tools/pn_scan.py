#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""pn_scan.py —— 专名保底：英文名词 / 专有名词的自动穷举、裁决与覆盖核对。

**为什么要有这个工具（2026-10-11 新增，来自康先生单事故）**

原稿里的英文论文名被 ASR 转写成畸变串（HiPolicy → 「high policy」、
AgiRealAppliance 一类 → 「realappliance」、另一批 → 「三d半尺」「专Sam」「Esivla」），
整理时认不出这是专名，就在改写环节换成了中文内容描述（「那篇 3D 工作」）或直接删掉。

原有三层校验全部沉默：
  · 句级台账      管「每句有没有交代」——句子标了 S 就算过，不看句里的名字有没有蒸发
  · 具体值回查    词表只有数字 / 型号 / 日期，本单输出「专名（0 条）」，压根没把它当成值
  · 覆盖率         按汉字总数算，与保住哪个词无关

**关键设计：清单不靠用户给，从逐字稿自动穷举；判断由整理者做，不交给用户。**

两件事要分清（2026-10-11 第四轮修订，用户明确指出）：

  · **候选清单是整理者（AI）的工作队列，不是给用户看的待办。**
    用户不会每次都先给清单，所以「清单来源」从「用户提供」改成「工具自动穷举」，
    用户清单只作**可选加料**（`--terms`）并入。
  · **逐条裁决是整理者自己的活。** 能定的直接写进正文（写实 / 标黄），
    确认是 ASR 碎片的用 `mark` 子命令写回第 6 列结案，**判不了的标黄**。
    把清单丢给用户让他逐条看，是把工具该干的活推回去了。
  · **用户只收到两个东西**：交付说明里的「术语裁决清单」（已定写法 + 存疑项汇总），
    以及标黄项（回听确认）。**候选清单全量不进交付**，除非用户明确要审计。

**抽取层零删除，全部保留（2026-10-11 第二轮、第三轮修订）**

早先版本在抽取阶段就用启发式丢掉噪声（口语英文词、短缩略语、句子碎片）。
启发式必然误杀 —— 本工具在康先生单里就把 `Sam` / `Joey` / `vla` 丢掉了，
而这三个恰好既是口语词的形态、又确实是论文 / 模型名（`sam`、`joey` 就在噪声词表里）。
**一旦在抽取层丢掉，它就不会出现在清单里，永远不会被人看见** —— 这才是遗漏的真正来源。

改法：**抽取层一项都不丢**。档位只决定「先看谁」：

    A 核心   拉丁串 ≥3 字母（非噪声词）／书名号引号内／机构后缀／命名触发词后   → 先看
    B 弱     命中口语英文词表（sam/joey/vla/paper/plan/real/pos…）／地名／中英混排   → 也看
    C 碎片   2–3 字母缩略语（非术语表）／纯 ASR 连写 / 功能词 / 通用词   → 最后扫

**清单文件里 A+B+C 全部都在，屏上也全部显示**（`--top 0` 不限）；档位是阅读顺序，不是存废开关。
`check` 的判定线默认 `--gate AB`（A、B 两档的未裁决缺失都必须为 0），
需要连碎片档一起卡可用 `--gate ABC`。

**触发词与后缀表外置**（config/pn_triggers.txt，2026-10-11 第三轮）

硬编码版只有 10 个机构后缀 + 12 个作品触发词 + 5 个命名提示，明显不够 ——
「苏州市」「金溪县」「高新区」「专利」「顶会」「简称」「又称」这些全抓不到。
现在四张表（org / cite / alias / geo）都在 `config/pn_triggers.txt` 里，**改表即生效、不必动代码**，
取向是**宁多勿少**：多抓只多一行待裁决，漏抓才是事故。

成本画像（这份取舍的代价）：内容成本为零（清单不进正文），代价在报警条数，且随英文密度放大 ——
康先生（论文密集）128 项、主体 F2 高先生（型号密集）60+ 项、主体 K1 前同事（几乎无英文）30 项上下。
英文稀疏的稿几乎为零，真正贵的是英文密集稿，而那恰好也是最需要这个机制的场景。

**用法（整理者的三步闭环）**

    # 1) 扫稿，自动出候选清单（写 _ledger/专名候选清单_<稿名>.txt）—— 这是整理者的工作底稿
    python tools/pn_scan.py scan  <逐字稿.txt> [--terms <用户清单.txt>] [--top 0]

    # 2) 整理者自己逐条判断：
    #    该进正文的 —— 直接写进正文（照写 / 标黄），这一步不是「填表」而是「改稿」；
    #    确认是 ASR 碎片的、是写法差异的 —— 用 mark 写回第 6 列结案：
    python tools/pn_scan.py mark  <清单.txt> \
        --noise  三d半尺 专Sam                    # 确认丢弃的碎片/口语词
        --map    FC4038=FC-43 江西国画=主体 F12    # 写法差异，归一到规范名
        --set    HiPolicy=补入正文并标黄            # 任意裁决文本
    #    判不了的 —— 照原稿 + 标黄，它自然成为「交给用户回听」的那些项。
    #    第 6 列重扫时原样保留，同一项永远不用判第二次。

    # 3) 核对（整理者自查的门，不是给用户的）：报「未裁决的缺失」
    #    判据 = A 缺失 ＋ B 缺失 = 0（默认 --gate AB；严格 --gate ABC；放宽 --gate A 须在交付说明写明）
    python tools/pn_scan.py check <逐字稿.txt> <结果稿.docx> [--terms <附加清单.txt>]

    走完全部三步后，交给用户的是**交付说明里的「术语裁决清单」+ 标黄项**，不是这份清单。

清单格式（第 6 列可空）：

    类型<TAB>专名<TAB>句号<TAB>时间<TAB>说话人<TAB>裁决

清单文件同时是 `l1_units.py --terms` / `docx_lint.py --terms` 的输入。
"""
import argparse
import html
import os
import re
import sys
import zipfile
from collections import OrderedDict
from functools import lru_cache

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import ASCII_NOISE, ASCII_TERM, norm_chars  # noqa: E402
from l1_units import parse_transcript                  # noqa: E402  同一套切句，句号与台账对齐

TYPES = ('latin', 'quoted', 'mixed', 'org', 'geo', 'cite', 'alias', 'extra')
TIERS = ('A', 'B', 'C')
TIER_NAME = {'A': '高', 'B': '弱', 'C': '碎片'}
VERDICT_DROP = {'噪声', '噪音', '丢弃', 'noise', 'n', 'd', 'x', '-', 'x噪声'}

LATIN = re.compile(r'[A-Za-z][A-Za-z0-9_\-\.]{1,}')
# 多词短语：每个词 >=3 字母，最多 3 个词（`high policy` 保留，`you supplies` 降档）
LATIN_PHRASE = re.compile(r'[A-Za-z][A-Za-z0-9_\-\.]{2,}(?:\s+[A-Za-z][A-Za-z0-9_\-\.]{2,}){1,2}')
QUOTED = re.compile(r'[《〈]([^》〉\n]{2,24})[》〉]|["“]([^"”\n]{2,24})["”]|[\'‘]([^\'’\n]{2,24})[\'’]')
# ---- 触发词 / 后缀：从 config/pn_triggers.txt 读，改表即生效（2026-10-11 第二轮）----
# 硬编码版只有 10 个机构后缀 + 12 个作品触发词 + 5 个命名提示，明显不够 ——
# 「苏州市」「金溪县」「高新区」「专利」「顶会」「简称」「又称」这些全抓不到。
# 现在四张表都外置，取向是**宁多勿少**：多抓只多一行待裁决，漏抓才是事故。
TRIGGER_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config', 'pn_triggers.txt')

_DEF_TRIG = {
    'org': '股份有限公司 有限公司 科技有限公司 公司 集团 大学 学院 研究所 研究院 实验室',
    'cite': '论文 文章 作品 专利 软著 数据集 榜单 评测 benchmark demo 白皮书 报告',
    'alias': '叫 叫做 名为 简称 代号',
    'geo': '省 市 县 区 开发区 高新区 园区 基地',
}


def load_triggers(path=TRIGGER_FILE):
    """读 pn_triggers.txt → {段名: [词…]}；文件缺失时退回内置最小表。

    段名代码只认 org / cite / alias / geo，多写的段不报错也不参与抽取。
    """
    out = {k: v.split() for k, v in _DEF_TRIG.items()}
    if not os.path.exists(path):
        return out
    cur = None
    for line in open(path, encoding='utf-8'):
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        if s.startswith('[') and s.endswith(']'):
            cur = s[1:-1].strip()
            if cur in out:
                out[cur] = []
            continue
        if cur in out:
            w = s.split()[0]
            if w and w not in out[cur]:
                out[cur].append(w)
    return out


_TRIG = load_triggers()


def _alt(words):
    """构造交替模式，长词在前（长后缀优先，'有限公司' 不被 '公司' 抢走）。"""
    ordered = sorted({w for w in words if w}, key=len, reverse=True)
    return '|'.join(re.escape(w) for w in ordered)


ORG = re.compile(r'[\u4e00-\u9fffA-Za-z0-9]{2,12}(?:' + _alt(_TRIG['org']) + r')')
# 地名后缀必须加「后面不是别的词」的守卫，否则「海外市场」会被切成「海外市」（2026-10-11 实测）
_GEO_GUARD = {'省': '(?![份略会])', '市': '(?![场价区界政民长情])', '县': '(?![城级])',
              '区': '(?![域别分间块隔外部划])', '镇': '(?![压定静长])'}
GEO = re.compile(r'[\u4e00-\u9fff]{2,10}(?:'
                 + '|'.join(re.escape(w) + _GEO_GUARD.get(w, '')
                            for w in sorted({w for w in _TRIG['geo'] if w}, key=len, reverse=True))
                 + r')')
# 触发词之后**必须**出现命名提示（叫/叫做/名为/是/为/冒号），否则抓到的多半是普通短语
_CITE_KW = _alt(_TRIG['cite'])
CITE = re.compile(r'(?:' + _CITE_KW + r')\s*(?:叫|叫做|名为|是|为|：|:)\s*'
                  r'([^\s，。！？；：、,\.!\?;:"“”\'’（）()《》〈〉【】\[\]]{2,24})')
ALIAS = re.compile(r'(?:' + _alt(_TRIG['alias']) + r')\s*'
                   r'([^\s，。！？；：、,\.!\?;:"“”\'’（）()《》〈〉【】\[\]]{2,20})')

_CJK = re.compile(r'[\u4e00-\u9fff]')
_LETTER = re.compile(r'[A-Za-z]')
_LATIN_RUN = re.compile(r'[A-Za-z]+')
TOK_SPLIT = re.compile(r'[，。！？；：、,\.!\?;:"“”\'’（）()《》〈〉【】\[\]\s]+')
_KEY_JUNK = re.compile(r'[\s\W_]+')

# ---- 英文噪声：分「硬」（纯功能词，作候选必为 C）与「软」（形似口语、也可能是专名 → B）----
# 硬噪声：语法功能词，不可能是名字
HARD_NOISE = set('''the and you your us our is are was were so such this that these those
it its of to in on for with at by from as be been am do does did done
if then than there here what which who how why'''.split())
# 软噪声：**只降档、不丢弃**。sam / joey / vla / pos 这些在论文密集的稿里正是真名或术语。
SOFT_NOISE = set('''ok okay hello hi yes no not but or paper real sim vla vlm lm vr ar xr ai app demo
idea place plan use user la joy joey sam miss pos leader plus supplies supply sure don
appliance'''.split())
NOISE_LATIN = HARD_NOISE | SOFT_NOISE          # 兼容旧引用
# 触发词后抓到的泛词，不是专名（降档而非丢弃）
NOISE_CAP = set('''公司 大学 学院 研究所 研究院 实验室 集团 项目 产品 平台 系统 团队 东西 这个 那个
他们 我们 大家 一些 什么 这样 那样 一个 几个 三个 方向 部分 情况 问题 时候 文章 论文 作品 报告
白皮书 数据集 榜单 评测 这块 这一块 类似 这种 那种 很多 很少 有点 之类 等等
调查数据 数据 内容 名字 名称 哪个 哪些 底层 上层 顶层 中台 后台 前台 前端 后端 中间层'''.split())
PRONOUN = ('我们', '你们', '他们', '咱们', '咱', '这个', '那个', '这家', '那家', '一家', '他家', '别人')
# 机构名里混进这些功能词 = 被切碎的句子，不是机构名
ORG_REJECT = re.compile(r'的|就|可能|什么|这个|那个|你们|我们|他们|机构|或者|还是|的话|一个|有些|就是|不是|怎么|跟|'
                        r'他|她|它|你|我|谁|是|在|说|然后|这边|那边|所以|因为|但是|如果|还有|已经|只是|'
                        r'整个|各种|以下|以上|地区|当地|附近|周边|全国|全省|全市|全县|大部|部分|一半|'
                        r'里面|外面|上面|下面|前面|后面|中间|当中|左右|旁边|这种|那种|这些|那些|东西|事情|'
                        r'到|把|被|从|向|往|以为|作为|等于|叫做|一下|一些|多少|'
                        r'加|入|像|说|讲|做|搞|给|让|得|着|搞|弄|'
                        r'这|那|哪|两|几|各|每|别的|其他')
# 机构名的前置功能词（贪婪的 {2,12} 会把「因为北京某某科技有限公司」整段吞下）——
# 只剥**多字**功能词，绝不剥单字：单字会把「主体 I10」的「和」剥掉。
ORG_HEAD = re.compile(r'^(?:因为|所以|但是|然后|如果|就是|不是|还有|以及|这个|那个|这些|那些|'
                      r'什么|怎么|可能|应该|大概|比如|这样|那样|包括|例如|尤其|特别|其实|只是|'
                      r'已经|比较|非常|一个|几个|我们|你们|他们|咱们|有些|很多|一些|所有|各种|'
                      r'这种|那种|同时|另外|此外|并且|而且|或者|而是|主要|就是的话|的话|可以|能够|需要|'
                      r'大概|差不多|其实|反正|毕竟|确实|一般|正常|真的|只是|甚至|反而)+')
# 地名泛称：这些不是地名，是「全省/周边地区」这类量词性说法
GEO_REJECT = re.compile(r'整个|各种|以下|以上|部分|地区|当地|附近|周边|全国|全省|全市|全县|全区|全镇|'
                        r'这|那|哪|你|我|他|她|它|的|了|是|在|和|与|或|个|些|么|样|边|面|里')
# 命名位置抓到的「句子碎片」而非专名
FRAG_HEAD = re.compile(r'^(?:主要|什么|怎么|就是|不是|还有|然后|所以|因为|但是|如果|可能|应该|一定|其实|'
                       r'大概|一个|一些|比较|经常|已经|开始|继续|直接|完全|基本|相关|各种|所有|很多|很少|'
                       r'比如|这样|那样|以|他|她|它|你|我|谁|这|那|哪|啥|怎|多少|为什么|两个|三个|几个|'
                       r'的确|确实|一般|正常|真的|只是|甚至|反而|不仅|而且|并且|或者|还是|以及|同时|'
                       r'意义|意思|概念|定义|逻辑|关系|区别|差异|情况|问题|事情|方面|内容|时候|东西)')
FRAG_TAIL = re.compile(r'[的了吗吧呢嘛]$')
# 命名提示（叫/名为/是）后面抓到的东西若含「不 / 了 / 没 / 的 / 得 / 都 / 也 / 还」
# 这类虚词，说明抓到的是一句话而不是一个名字 —— 人名与公司名里几乎不会出现它们。
FRAG_MID = re.compile(r'[不了没的得都也还就]')
# 命名位置抓到的东西若本就是通用词（底层 / 两个东西 / 效果），不是专名 → 降 C 档
# 复用 config/generic_words.txt（lexicon.py 的通用汉语高频词表），不再另建一份
_GENERIC_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config', 'generic_words.txt')


@lru_cache(maxsize=1)
def _generic_words():
    s = set()
    if os.path.exists(_GENERIC_FILE):
        for line in open(_GENERIC_FILE, encoding='utf-8'):
            s.update(line.split('#')[0].split())
    return s


GENERIC = None       # 延迟载入，见 _is_generic


def _is_generic(s):
    """纯中文且落在通用词表里 → 不是专名。含字母的一律放过（可能是真名）。"""
    if _LETTER.search(s) or _CJK.search(s) is None:
        return False
    global GENERIC
    if GENERIC is None:
        GENERIC = _generic_words()
    return s in GENERIC


def norm_key(s):
    """比对用归一：去空白 / 标点 / 下划线，转小写。CJK 与字母数字保留。"""
    return _KEY_JUNK.sub('', s).lower()


def _strip_pron(s):
    for p in PRONOUN:
        if s.startswith(p) and len(s) > len(p) + 1:
            return s[len(p):]
    return s


def _frag(s):
    """命名位置抓到的是不是句子碎片（含字母的多半是真名，放过）。"""
    if _LETTER.search(s):
        return False
    if FRAG_HEAD.search(s):
        return True
    if FRAG_TAIL.search(s) and len(s) > 4:
        return True
    return len(s) > 8


MIX_STRIP = re.compile(r'^[的和与跟对在是个叫做那这他她它你我谁您了也都]+')
_MIX_BOUND = '的了是不都也还就和跟对在给让把被'
_CAP_TAIL = re.compile(r'[的了的吗吧呢嘛啊呀哦着]+$')
_CAP_CUT = re.compile(r'(?:就是|这个|那个|这些|那些|这样|那样)')
# 末尾噪声单字母：不作为独立候选（其所在混排窗口仍会保留整个串）
_SOLO_LETTER = {'d'}          # ASR 里 3D 常写成「三d」，放行


def _tidy(s):
    """清掉命名位置捕获串的尾巴（「专Sam的」→「专Sam」、「三d半尺就是这个东西」→「三d半尺」）。"""
    s = _CAP_TAIL.sub('', s.strip()).strip()
    m = _CAP_CUT.search(s)
    if m and m.start() >= 2:
        s = s[:m.start()]
    return s.strip()


def tier_of(run, term=None):
    """判 A / B / C 档。**只判档，不丢弃** —— 判错的后果是多看一行，不是漏掉一个名字。"""
    term = term or run
    rl = (run or '').lower()
    if len(run or '') >= 3 and rl not in HARD_NOISE and rl not in SOFT_NOISE \
            and rl not in ASCII_NOISE:
        return 'A'
    if rl in HARD_NOISE:
        return 'C'
    if rl in SOFT_NOISE or rl in ASCII_NOISE:
        return 'B'
    if re.fullmatch(r'[A-Za-z]{2,3}', run or ''):
        return 'C'                     # 短缩略语：非术语表也算碎片，但仍入清单
    if _CJK.search(term):
        return 'B'                     # 中英混排：音译畸变嫌疑
    return 'C'


def _phrase_tier(ph):
    """多词短语定档：全部由噪声词组成（`you supplies sure`）→ B；否则 A（`high policy`）。"""
    parts = [w.lower() for w in re.split(r'[\s\-_\.]+', ph) if w]
    if parts and all(p in HARD_NOISE or p in SOFT_NOISE or p in ASCII_NOISE for p in parts):
        return 'B'
    return 'A'


def _ascii_pat(term):
    """纯 ASCII 词的模式：允许夹杂空格 / 连字符 / 下划线 / 点，并要求词边界。

    没有边界会让 `la` 命中正文里的 `VLA`，把该报的缺失掩盖掉。
    """
    chars = [c for c in term if c.isalnum()]
    return (r'(?<![A-Za-z0-9])'
            + r'[\s\-_\.]*'.join(re.escape(c) for c in chars)
            + r'(?![A-Za-z0-9])')


def _hits(raw, norm, term):
    """候选是否出现在文本里。纯 ASCII 走词边界匹配，含中文的走归一子串匹配。"""
    nk = norm_key(term)
    if not nk:
        return False
    if re.fullmatch(r'[a-z0-9]+', nk):
        return re.search(_ascii_pat(term), raw, re.I) is not None
    return nk in norm


def _mixed_cands(tok):
    """中英混排 token（「三d半尺」「一个叫highpolicy」）→ (候选, 拉丁串) 对。

    只取拉丁串左右各 2 字的最小窗口 —— 整 token 入候选会把
    「您跟他在三m公司有过共事」整句当名字，噪声太大。
    """
    if len(tok) > 24 or not _CJK.search(tok) or not _LETTER.search(tok):
        return []
    out = []
    for m in _LATIN_RUN.finditer(tok):
        r = m.group(0)
        if len(r) == 1 and r.lower() not in _SOLO_LETTER:
            continue
        left = tok[max(0, m.start() - 2):m.start()]
        right = tok[m.end():m.end() + 2]
        # 窗口内跨过虚词说明窗口太宽（「主攻IDC的运」）—— 在虚词处截断
        lm = max([left.rfind(ch) for ch in _MIX_BOUND] + [-1])
        if lm >= 0:
            left = left[lm + 1:]
        rm = min([right.find(ch) for ch in _MIX_BOUND if right.find(ch) >= 0] + [len(right)])
        right = right[:rm]
        cand = MIX_STRIP.sub('', (left + r + right).strip())
        if len(cand) >= 2:
            out.append((cand, r))
    return out


class Cand:
    __slots__ = ('term', 'type', 'tier', 'idx', 'ts', 'spk', 'verdict')

    def __init__(self, term, typ, tier, idx, ts, spk, verdict=''):
        self.term, self.type, self.tier, self.idx, self.ts, self.spk, self.verdict = \
            term, typ, tier, idx, ts, spk, verdict


def scan_candidates(raw, extra_terms=()):
    """按原稿顺序返回候选专名清单（去重，首次出现为准）。**不做任何丢弃。**"""
    sents = parse_transcript(raw)
    keyed = [(i, ts, spk, norm_key(t)) for i, spk, ts, t in sents]

    phrases = OrderedDict()
    for m in LATIN_PHRASE.finditer(raw):
        ph = m.group(0).strip()
        k = norm_key(ph)
        if len(k) >= 4:
            phrases.setdefault(k, ph)

    out = OrderedDict()

    def add(term, typ, tier, idx, ts, spk):
        term = term.strip().strip('《》〈〉“”"\'’‘。，、：:').strip()
        if not term or len(term) < 2:
            return
        k = norm_key(term)
        if not k or k in out:
            return
        out[k] = Cand(term, typ, tier, idx, ts, spk)

    for idx, spk, ts, body in sents:
        nt = norm_key(body)

        for m in QUOTED.finditer(body):
            add(m.group(1) or m.group(2) or m.group(3) or '', 'quoted', 'A', idx, ts, spk)
        for m in ORG.finditer(body):
            s = _strip_pron(m.group(0))
            s = ORG_HEAD.sub('', s).strip()
            tier = 'C' if (len(s) < 3 or s in NOISE_CAP or ORG_REJECT.search(s)) else 'A'
            add(s, 'org', tier, idx, ts, spk)
        for m in GEO.finditer(body):
            s = _strip_pron(m.group(0))
            s = ORG_HEAD.sub('', s).strip()
            if GEO_REJECT.search(s) or s in NOISE_CAP:
                continue                       # 地名噪声极大，这里只**不进候选**，不是「丢弃专名」
            add(s, 'geo', 'B', idx, ts, spk)   # 地名一律 B 档：可能是真地名，也可能只是「全省」这类泛称
        for rgx, typ in ((CITE, 'cite'), (ALIAS, 'alias')):
            for m in rgx.finditer(body):
                s = _tidy(m.group(1))
                tier = 'C' if (s in NOISE_CAP or _frag(s) or _is_generic(s)
                               or FRAG_MID.search(s)) else 'A'
                add(s, typ, tier, idx, ts, spk)
        for tok in TOK_SPLIT.split(body):
            for cand, run in _mixed_cands(tok):
                add(cand, 'mixed', tier_of(run, cand), idx, ts, spk)
        for m in LATIN.finditer(body):
            s = m.group(0).strip('.')
            if s.isdigit() or len(s) < 2:
                continue
            add(s, 'latin', tier_of(s), idx, ts, spk)
        for k, ph in list(phrases.items()):
            if k in nt:
                add(ph, 'latin', _phrase_tier(ph), idx, ts, spk)
                phrases.pop(k, None)

    for k, ph in phrases.items():
        out.setdefault(k, Cand(ph, 'latin', _phrase_tier(ph), None, '?', '?'))

    for t in extra_terms:
        k = norm_key(t)
        if not k or k in out:
            continue
        loc = next(((i, ts, spk) for i, ts, spk, nt in keyed if k in nt), (None, '?', '?'))
        runs = _LATIN_RUN.findall(t)
        out[k] = Cand(t, 'extra', tier_of(runs[0] if runs else t, t),
                      loc[0], loc[1], loc[2])
    return list(out.values())


def default_ledger(transcript):
    return os.path.join(os.path.dirname(os.path.abspath(transcript)),
                        '_ledger', '专名候选清单_%s.txt'
                        % os.path.splitext(os.path.basename(transcript))[0])


def read_ledger(path):
    """读清单文件 → {key: {term,type,idx,ts,spk,verdict}}；兼容手写纯词行。"""
    out = OrderedDict()
    if not path or not os.path.exists(path):
        return out
    for line in open(path, encoding='utf-8'):
        line = line.rstrip('\n')
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        cols = line.split('\t')
        if len(cols) > 1 and cols[0].strip() in TYPES:
            rec = {'type': cols[0].strip(), 'term': cols[1].strip(),
                   'idx': cols[2].strip() if len(cols) > 2 else '',
                   'ts': cols[3].strip() if len(cols) > 3 else '',
                   'spk': cols[4].strip() if len(cols) > 4 else '',
                   'verdict': cols[5].strip() if len(cols) > 5 else ''}
        else:
            rec = {'type': 'extra', 'term': cols[0].strip(), 'idx': '', 'ts': '',
                   'spk': '', 'verdict': cols[1].strip() if len(cols) > 1 else ''}
        k = norm_key(rec['term'])
        if k:
            out.setdefault(k, rec)
    return out


_TERM_SPLIT = re.compile(r'[、，,；;：:\t\n\r]+')


def load_terms(path):
    """读专名清单，两种形态都吃：

    1) pn_scan 自动清单：`类型<TAB>专名<TAB>句号<TAB>时间<TAB>说话人<TAB>裁决` → 取第 2 列；
    2) 手写 / 用户清单（用户习惯的写法是一行一人、冒号顿号分隔）：
       `人物 L2：论文 W3、AdaRPG、LLM奖励设计` → 拆成每一项。
    """
    if not path or not os.path.exists(path):
        return []
    out = []
    for line in open(path, encoding='utf-8'):
        line = line.rstrip('\n')
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        cols = line.split('\t')
        if len(cols) > 1 and cols[0].strip() in TYPES:
            cands = [cols[1]]
        else:
            cands = _TERM_SPLIT.split(line)
        for c in cands:
            c = c.strip()
            if c:
                out.append(c)
    return out


def render(cands, verdicts=None):
    verdicts = verdicts or {}
    lines = []
    for c in sorted(cands, key=lambda c: (TIERS.index(c.tier),
                                          c.idx if isinstance(c.idx, int) else 10 ** 6)):
        c.verdict = verdicts.get(norm_key(c.term), c.verdict)
        lines.append((c.tier, '%s\t%s\t%s\t%s\t%s\t%s'
                      % (c.type, c.term, c.idx if c.idx else '-', c.ts, c.spk, c.verdict)))
    return lines


# ---------------------------------------------------------------- docx

def docx_text_and_hl(path):
    """返回 (全文, 仅标黄 run 的文本)。"""
    z = zipfile.ZipFile(path)
    x = z.read('word/document.xml').decode('utf-8')
    all_t = html.unescape(''.join(re.findall(r'<w:t[^>]*>(.*?)</w:t>', x, re.S)))
    hl = []
    for m in re.finditer(r'<w:r[ >].*?</w:r>', x, re.S):
        seg = m.group(0)
        if '<w:highlight' in seg:
            hl.append(html.unescape(''.join(re.findall(r'<w:t[^>]*>(.*?)</w:t>', seg, re.S))))
    return all_t, ''.join(hl)


# ---------------------------------------------------------------- 子命令

def cmd_scan(a):
    raw = open(a.transcript, encoding='utf-8').read()
    existing = read_ledger(a.out or default_ledger(a.transcript))
    cands = scan_candidates(raw, load_terms(a.terms))
    verdicts = {k: v['verdict'] for k, v in existing.items() if v['verdict']}
    body = render(cands, verdicts)

    cnt = {t: sum(1 for c in cands if c.tier == t) for t in TIERS}
    print('专名候选扫描 —— %s' % os.path.basename(a.transcript))
    print('候选共 %d 项 ｜ A 核心 %d ｜ B 弱 %d ｜ C 碎片 %d（**零删除，全部保留**）'
          % (len(cands), cnt['A'], cnt['B'], cnt['C']))
    if verdicts:
        print('（已保留既有裁决 %d 条，重扫不覆盖）' % len(verdicts))
    print('-' * 72)
    shown = 0
    for tier, ln in body:
        if a.top and shown >= a.top:
            print('  ...（其余 %d 项见清单文件）' % (len(body) - shown))
            break
        print('%s  %s' % (tier, ln.replace('\t', '  |  ')))
        shown += 1
    print('  清单文件含全部 %d 项，档位只决定看的先后，不决定存与不存。' % len(body))

    out = a.out or default_ledger(a.transcript)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, 'w', encoding='utf-8') as f:
        f.write('# 专名候选清单（pn_scan.py scan 自动生成）—— 抽取层零删除，只分档\n')
        f.write('# 这是整理者的工作底稿，不是给用户看的待办；判断由整理者做（mark 子命令落裁决）。\n')
        f.write('# 第 6 列留空 = 整理者还没判；填「噪声」=确认丢弃、填「归一到 XXX」=已改写；'
                '填任何内容都算已判，重扫会保留该列\n')
        f.write('# A 核心（先看）／B 弱（也看）／C 碎片（最后扫）—— 三档全部保留，档位只决定阅读顺序\n')
        f.write('# 类型\t专名\t句号\t时间\t说话人\t裁决\n')
        cur = None
        for tier, ln in body:
            if tier != cur:
                f.write('\n# === %s 档 ===\n' % tier)
                cur = tier
            f.write(ln + '\n')
    print('\n清单已写入：%s' % out)
    return 0


def cmd_check(a):
    raw = open(a.transcript, encoding='utf-8').read()
    ledger = read_ledger(a.terms or default_ledger(a.transcript))
    verdicts = {k: v['verdict'] for k, v in ledger.items()}
    cands = scan_candidates(raw, load_terms(a.terms) if a.terms else ())

    docx_txt, hl_txt = docx_text_and_hl(a.notes)
    dt, ht = norm_key(docx_txt), norm_key(hl_txt)

    stat = {t: {'n': 0, 'hl': 0, 'plain': 0, 'miss': [], 'adjudged': []} for t in TIERS}
    rows = []
    for c in candid_order(cands, verdicts):
        s = stat[c.tier]
        s['n'] += 1
        if _hits(hl_txt, ht, c.term):
            st = '标黄'; s['hl'] += 1
        elif _hits(docx_txt, dt, c.term):
            st = '写实'; s['plain'] += 1
        elif c.verdict:
            # 第 6 列填了任何内容 = 已裁决（「噪声」=确认丢弃；「归一到 X」=已改写）
            st = '已裁决'; s['adjudged'].append(c)
        else:
            st = '★缺失'; s['miss'].append(c)
        rows.append((st, c))

    miss = {t: len(stat[t]['miss']) for t in TIERS}
    gate_miss = {'A': miss['A'], 'AB': miss['A'] + miss['B'],
                 'ABC': miss['A'] + miss['B'] + miss['C']}[a.gate]
    print('专名核对 —— %s' % os.path.basename(a.notes))
    for t in TIERS:
        s = stat[t]
        print('%s %-3s 候选%3d ｜ 标黄%3d ｜ 写实%3d ｜ ★未裁决缺失%3d ｜ 已裁决%3d'
              % (t, TIER_NAME[t], s['n'], s['hl'], s['plain'], len(s['miss']), len(s['adjudged'])))
    print('判定线（--gate %s）：A %d ＋ B %d ＋ C %d = %d，必须为 0'
          % (a.gate, miss['A'], miss['B'], miss['C'], gate_miss))
    print('-' * 72)
    shown = 0
    for st, c in rows:
        if st != '★缺失' and a.top and shown >= a.top:
            continue
        print('%s %s %-6s %-22s 录音%s句 %s %s %s'
              % (st, c.tier, c.type, c.term[:22], c.idx if c.idx else '-',
                 c.ts, c.spk, c.verdict))
        shown += 1
    if a.top and len(rows) > shown:
        print('  ...（其余 %d 项见核对文件；「★缺失」从不省略）' % (len(rows) - shown))

    outdir = os.path.join(os.path.dirname(os.path.abspath(a.notes)), '_checks')
    os.makedirs(outdir, exist_ok=True)
    base = os.path.splitext(os.path.basename(a.notes))[0]
    out = os.path.join(outdir, '%s_专名核对.txt' % base)
    with open(out, 'w', encoding='utf-8') as f:
        f.write('# 专名核对（英文名词 / 专有名词保底）\n')
        f.write('逐字稿: %s\n结果稿: %s\n' % (os.path.abspath(a.transcript), os.path.abspath(a.notes)))
        for t in TIERS:
            s = stat[t]
            f.write('%s %-3s 候选%3d ｜ 标黄%3d ｜ 写实%3d ｜ ★未裁决缺失%3d ｜ 已裁决%3d\n'
                    % (t, TIER_NAME[t], s['n'], s['hl'], s['plain'],
                       len(s['miss']), len(s['adjudged'])))
        f.write('判定线（--gate %s）：A %d ＋ B %d ＋ C %d = %d，必须为 0\n\n'
                % (a.gate, miss['A'], miss['B'], miss['C'], gate_miss))
        for st in ('★缺失', '写实', '标黄', '已裁决'):
            for t in TIERS:
                grp = [(s, c) for s, c in rows if s == st and c.tier == t]
                if not grp:
                    continue
                f.write('=== %s · %s 档（%d 项）===\n' % (st, t, len(grp)))
                for _, c in grp:
                    f.write('%s\t%s\t录音%s句 %s %s\t%s\n'
                            % (c.type, c.term, c.idx if c.idx else '-', c.ts, c.spk, c.verdict))
                f.write('\n')
    print('\n核对文件已写入：%s' % out)
    if gate_miss:
        print('★ %s 档有 %d 项专名既没进正文、也没裁决 —— 逐条过：补入正文，或写明裁决。'
              % (a.gate, gate_miss))
    return 1 if gate_miss else 0


def cmd_mark(a):
    """把裁决写回清单第 6 列 —— 整理者自己判断用，不要把它转成用户的活。"""
    path = a.ledger
    if not os.path.exists(path):
        print('清单不存在：%s（先跑 scan）' % path)
        return 2

    updates = {}
    for s in (a.noise or []):
        updates[norm_key(s)] = '噪声'
    for s in (a.map or []):
        if '=' not in s:
            print('--map 需要「原串=规范名」：%s' % s)
            return 2
        k, v = s.split('=', 1)
        v = v.strip()
        if not (v.startswith('归一到') or v.startswith('归一为') or v.startswith('改写')):
            v = '归一到 %s' % v          # 给的值已是裁决文本时不再套前缀
        updates[norm_key(k)] = v
    for s in (a.set or []):
        if '=' not in s:
            print('--set 需要「原串=裁决文本」：%s' % s)
            return 2
        k, v = s.split('=', 1)
        updates[norm_key(k)] = v.strip()
    if not updates:
        print('没给裁决（--noise / --map / --set 至少给一个）')
        return 2

    lines = open(path, encoding='utf-8').read().split('\n')
    hit, out = set(), []
    for ln in lines:
        if not ln.strip() or ln.lstrip().startswith('#'):
            out.append(ln)
            continue
        cols = ln.split('\t')
        if len(cols) > 1 and cols[0].strip() in TYPES:
            k = norm_key(cols[1].strip())
            if k in updates:
                cols = (cols + [''] * 7)[:5] + [updates[k]]
                hit.add(k)
            out.append('\t'.join(cols))
        else:
            out.append(ln)
    open(path, 'w', encoding='utf-8').write('\n'.join(out))

    miss_arg = [k for k in updates if k not in hit]
    left = 0
    for ln in out:
        if not ln.strip() or ln.lstrip().startswith('#'):
            continue
        cols = ln.split('\t')
        if len(cols) > 1 and cols[0].strip() in TYPES and not (cols[5].strip() if len(cols) > 5 else ''):
            left += 1

    print('已写回裁决 %d 条 → %s' % (len(hit), path))
    if miss_arg:
        print('⚠ 清单里找不到这些项（核对拼写，或先 scan）：%s' % '、'.join(miss_arg))
    print('清单里仍未判：%d 条（判不了的按原稿 + 标黄，自然成为交给用户回听的项）' % left)
    return 0


def candid_order(cands, verdicts):
    """缺失优先、A/B 优先、按句号排序。"""
    for c in cands:
        c.verdict = verdicts.get(norm_key(c.term), '')
    return sorted(cands, key=lambda c: (TIERS.index(c.tier),
                                        c.idx if isinstance(c.idx, int) else 10 ** 6))


def main():
    ap = argparse.ArgumentParser(description='专名保底：英文名词 / 专有名词的自动穷举、裁决与覆盖核对')
    sub = ap.add_subparsers(dest='cmd', required=True)

    s1 = sub.add_parser('scan', help='从逐字稿自动穷举专名候选（零删除，全部保留，按 A/B/C 排序），写清单文件')
    s1.add_argument('transcript')
    s1.add_argument('--out')
    s1.add_argument('--terms', help='附加/用户提供的专名清单（并入候选）')
    s1.add_argument('--top', type=int, default=0, help='屏上显示上限（0=不限；清单文件永远写全部）')
    s1.set_defaults(func=cmd_scan)

    s2 = sub.add_parser('check', help='核对候选在结果稿里写实 / 标黄 / 缺失（报警 = 未裁决缺失）')
    s2.add_argument('transcript')
    s2.add_argument('notes')
    s2.add_argument('--terms', help='清单文件路径（默认取 _ledger/专名候选清单_<稿名>.txt）')
    s2.add_argument('--top', type=int, default=0, help='屏上显示上限（0=不限；「★缺失」从不省略）')
    s2.add_argument('--gate', choices=('A', 'AB', 'ABC'), default='AB',
                    help='判定线：A（只卡核心档）／AB（默认，A+B 缺失都必须为 0）／ABC（连碎片档一起卡）')
    s2.set_defaults(func=cmd_check)

    s3 = sub.add_parser('mark', help='把裁决写回清单第 6 列（整理者自己判断用，不转给用户）')
    s3.add_argument('ledger', help='清单文件（默认 _ledger/专名候选清单_<稿名>.txt）')
    s3.add_argument('--noise', nargs='+', metavar='原串',
                    help='确认是 ASR 碎片/口语词、可丢弃的（可多个）')
    s3.add_argument('--map', nargs='+', metavar='原串=规范名',
                    help='写法差异，归一到规范名（可多个）')
    s3.add_argument('--set', nargs='+', metavar='原串=裁决',
                    help='任意裁决文本（可多个）')
    s3.set_defaults(func=cmd_mark)

    a = ap.parse_args()
    sys.exit(a.func(a))


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""mid_ref_scan.py —— 段中指代悬空扫描（S6 补强，第 45 单定案）

为什么有这一件
    现成的 ref_scan.py / ref_lead.py 都只看「段首句」，可口语里缺指代的位置会落在段的
    任何一句上。第 45 单（某咨询公司-金融行业项目）用户当场指出：「像是不是张总带来的？
    这种缺少指代的句子还是经常出现啊，段落的各个部分可能都出现了」。段首工具一条都没报。
    本脚本把**每一段的每一句**都摊开，按四条规则打标，供人逐句定夺。

四条规则（管的是「句子本身缺东西」，不是「这句是不是在回答」）

    R1 正反问悬空      句首「是不是／有没有／会不会／能不能／要不要」——
                       被问的对象本句里没有，读者不知道在问什么。
                       `是不是张总带来的？` → `这个增长是不是张总带来的？`
    R2 判断句无施事    句首「就是／不是／是／因为／所以／但是／然后」，
                       且全句无代词、无专名、无主体名词。
                       `就是科技，主要是以系统集成…` → `Technology 就是科技，…`
    R3 裸指示词起句    句首「这／那／它／这样／这块」，
                       且段内前两句没有可承接的名词。
    R4 谓语动词起句    句首直接是动词（做／管／看／给／让／靠／按／跟），全句无施事。
                       `不让做的就不做。` → `她不让你做的就不做。`

判据口径
    命中数只是**定位灯、不是判据**：
      · 命中的要逐条人工定夺（`这可能是刻在骨子里的。` 承接上句、放行）；
      · 没命中的也要靠 `--all` 全句读一遍捞漏网的——`合并之后主要就是这两个大`
        `我的板块专做金融行业` 都不带规则字头，机器抓不到。
    补进去的词必须在本篇找得到出处（人名、公司名、业务线名、上文已出现的名词），
    不许补事实、不许补口径；补完记 `_指代补入.tsv`。

用法
    python tools/mid_ref_scan.py content.py _map.json _整理稿.tsv [--all] [--rule R1,R2]
    python tools/mid_ref_scan.py content.py _map.json _整理稿.tsv --names 张总,Robert,Samantha

    输出每行：章-段-句｜句号｜规则｜句子原文
    注：一句里含多个「。」时，段内句序 k 会多于合并组数，此时句号取该段最后一组，
        仅供回台账定位，**以 `--all` 读到的句子本身为准**。
"""
import argparse
import io
import json
import re
import sys

PRON = ['我', '我们', '咱', '你', '你们', '他', '她', '它', '他们', '她们',
        '大家', '自己', '各位', '双方']

# 主体名词：只放 2 字以上、指向明确的名词。放单字（人／事／线／年）会把几乎所有句
# 都判成「有施事」，第 45 单首轮就是这么只报出 4 条的。
SUBJ_N = ['公司', '团队', '业务', '客户', '行业', '部门', '集团', '总部', '老板',
          '领导', '顾问', '员工', '产品', '市场', '收入', '数字', '项目', '机会',
          '位置', '中国', '大陆', '大中华区', '全球', '亚太', '咨询公司', 'IBM',
          '华为', '宝马', '塔塔', 'Technology', 'Operations', 'Song', 'Product',
          'CMT', 'BPO', 'Global', 'Service', 'Industry', 'S&C', 'SB']

R1_HEAD = ['是不是', '有没有', '会不会', '能不能', '要不要', '对不对', '行不行', '好不好']
R2_HEAD = ['就是', '不是', '是', '因为', '所以', '但是', '而且', '然后', '不过',
           '其实', '只是', '还是', '这个']
R3_HEAD = ['这', '那', '它', '这样', '这块', '这些', '那些', '这种', '那个']
R4_HEAD = ['做', '管', '看', '说', '给', '让', '靠', '按', '跟', '从', '对']

MAIN_VERB = re.compile(
    r'^(?:是|不是|就是|有|没有|做|管|看|说|给|让|靠|按|跟|从|对|要|会|能|'
    r'觉得|认为|知道|理解|需要|应该|可能|愿意|希望|喜欢)')

LATIN = re.compile(r'[A-Z][A-Za-z0-9&\.\-]{1,}')


def strip_note(t):
    return re.sub(r'（[^（）]*）', '', t)


def sents(text):
    out, buf = [], ''
    for ch in text:
        buf += ch
        if ch in '。！？':
            if buf.strip():
                out.append(buf.strip())
            buf = ''
    if buf.strip():
        out.append(buf.strip())
    return out


def load(content):
    ns = {}
    exec(compile(io.open(content, encoding='utf-8').read(), content, 'exec'), ns)
    secs = []
    for title, items in ns['SECTIONS']:
        paras = []
        for item in items:
            if item[1]:
                paras.append(item[1])
            for s in item[2]:
                if s:
                    paras.append(s)
        secs.append((title, paras))
    return secs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('content')
    ap.add_argument('mapjson')
    ap.add_argument('tsv')
    ap.add_argument('--rule', default='R1,R2,R3,R4', help='只报这几条规则，逗号分隔')
    ap.add_argument('--all', action='store_true', help='不筛规则，全句摊开逐句读')
    ap.add_argument('--names', default='', help='专名清单，逗号分隔；默认从正文自动抓大写英文词')
    a = ap.parse_args()

    rules = set(a.rule.split(','))
    mp = json.load(io.open(a.mapjson, encoding='utf-8'))
    secs = load(a.content)

    npara = sum(len(p) for _, p in secs)
    if len(mp) != npara:
        sys.stderr.write('段数不符：map %d / content %d\n' % (len(mp), npara))
        sys.exit(2)

    body = ''.join(p for _, ps in secs for p in ps)
    names = [x.strip() for x in a.names.split(',') if x.strip()] or LATIN.findall(body)

    def has_actor(s):
        for p in PRON + SUBJ_N + names:
            if p and p in s:
                return True
        return False

    # 「这个」后面直接跟实词（这个增长／这个事情）就算自带话题，不算裸指示词；
    # 跟的是副词或系词（这个是／这也就／这样的）才是悬空。不区分这两者，
    # 「这个增长是不是张总带来的」补完指代还会继续被报出来。
    BARE_AFTER = '是不也就都还又很太比较可能应该会能要样个些种么'

    def starts_with_topic(s):
        m = re.match(r'^(?:这个|那个|这些|那些|这种|这样|这|那)([\u4e00-\u9fff])', s)
        return bool(m) and m.group(1) not in BARE_AFTER

    def tag_of(s):
        tag = []
        for w in R1_HEAD:
            if s.startswith(w):
                tag.append('R1')
                break
        if not has_actor(s) and not starts_with_topic(s):
            for w in R2_HEAD:
                if s.startswith(w):
                    tag.append('R2')
                    break
            if s[:1] in R3_HEAD:
                tag.append('R3')
            if any(s.startswith(w) for w in R4_HEAD) and not MAIN_VERB.match(s):
                tag.append('R4')
        return [t for t in tag if t in rules]

    idx, hits, nsent = 0, [], 0
    for ci, (title, paras) in enumerate(secs, 1):
        for pi, para in enumerate(paras, 1):
            nos = mp[idx][2]
            idx += 1
            for k, s in enumerate(sents(strip_note(para)), 1):
                nsent += 1
                no = nos[k - 1] if k <= len(nos) else nos[-1]
                tg = tag_of(s)
                if a.all or tg:
                    hits.append((ci, pi, k, no, ','.join(tg) or '-', s))

    print('章 %d ｜ 段 %d ｜ 句 %d ｜ 命中 %d' % (len(secs), npara, nsent, len(hits)))
    for ci, pi, k, no, tg, s in hits:
        print('第%d章第%d段第%d句｜%03d｜%-6s｜%s' % (ci, pi, k, no, tg, s))


if __name__ == '__main__':
    main()

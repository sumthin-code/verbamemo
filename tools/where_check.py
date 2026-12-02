# -*- coding: utf-8 -*-
"""工作表与正文的双向核对（原有 seis 类定位工具，仍可用）。

用途：组章后查工作表有没有「落点不实」：登记进正文的句子正文里读不读得到、
理由是不是批量套的。新流程不要求整表重填两遍，工作表随编辑逐句填写即可。

验四类：
  A 句号连续性   同一段内按原句号排序后，登记的 Z 必须是 1..n。跳号、重号即失败。
  B 登记错段     原句的字在登记段覆盖率过低、在别的段却明显更高。
  C 全文查无     原句的字在所有段里都找不到，等于登记了却没写进正文。
  D 碎片虚报     不到 6 个字的残句被登记进正文：2 字以内一律报，3–5 字看段内有没有这几个字。
                 豁免须逐条登记到 --waive（「参与。」这类两字应答可能正是对上句的纠正）。
  E 批量理由     「未进正文」的理由整句重复出现，或用了不带位号的泛语（工作表逐句填写，不许批量）。
  G 半句断点     长句里有一整段连续字在登记段里找不到（≥12 字）。整句覆盖率可能仍过 0.25，
                 故 C 类抓不到；这里单列成人工抽查清单，不判死。

用法：
  python tools/where_check.py content.py _判定.tsv            # 只报告
  python tools/where_check.py content.py _判定.tsv --gate      # A/B/C/D/E 任一有货即 exit 1
  python tools/where_check.py content.py _判定.tsv --gate --strict   # B/C 也算失败

输出：终端汇总 + _where_check.tsv（明细）+ _where_gaps.tsv（G 类抽查清单）
"""
from __future__ import annotations

import argparse
import io
import os
import re
import sys
from collections import Counter, defaultdict

NOTE = re.compile(r"（\d{1,3}:\d{2}(?::\d{2})?）|\(\d{1,3}:\d{2}(?::\d{2})?\)")
WHERE = re.compile(r"第(\d+)章第(\d+)段第(\d+)句")
SHORT = 6          # 规范字长低于此值算碎片（「他。」「只是在」这级）
# 覆盖率一律用 2-gram（相邻两字的组合）。单字匹配分不开：实测不相干的随机配对，
# 单字覆盖率中位 0.25、99 分位 0.81，与真登记的 1% 分位 0.56 重叠，无论阈值取多少
# 都会同时漏报和误报。2-gram 下不相干中位 0.00、98 分位 0.23，真登记 2% 分位 0.29，可分。
NGRAM = 2
COVER_HERE = 0.25  # 登记段 2-gram 覆盖率下限（不相干 98 分位 0.23 之上一点）
COVER_GAP = 0.20   # 别段高出登记段多少才算错段
COVER_ANY = 0.20   # 全文最佳值都低于此值，才算真查无
BATCH_MIN = 3      # 同一条理由重复达到几次算批量
# 半句断点：整句覆盖率够（C 类不报）但中间丢掉一整段的情形。只查长句——
# 20 字以下的句子整体就是一个断点，没有分辨力。实测本单 404 条登记进正文里，
# 断点 ≥5 字 171 条（压缩改写满屏）、≥12 字 9 条，人工看这 9 条即可。
GAP_LEN = 20       # 只查规范字长 ≥ 此值的原句
GAP_MIN = 12       # 连续未命中的字数达到此值才进清单
VAGUE = ("与相邻句重复", "整句未采用", "内容见同段", "与上句重复",
         "与相邻句同义", "同义，删")
RESIDUAL_STOP = 10  # 有实质内容却未进正文、理由没写到句的条数上限


def norm(s):
    s = NOTE.sub("", s or "")
    return re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", s)


# 理由模板骨架：剥掉引号内容、章段句位号、数字，只留句式。
# 同一模板换字批量生成的理由会落到同一骨架，E 类据此判批量。
CHAP = re.compile(r"第\s*\d+\s*章(?:\s*第\s*\d+\s*段)?(?:\s*第\s*\d+\s*句)?")
QUOTED = re.compile(r"「[^」]*」")


def skeleton(s):
    s = QUOTED.sub("「」", s or "")
    s = CHAP.sub("第某章", s)
    s = re.sub(r"\d+", "#", s)
    return norm(s)


def load_content(path):
    ns = {}
    src = io.open(path, encoding="utf-8").read()
    exec(compile(src, path, "exec"), ns)
    paras = []
    for ci, (title, items) in enumerate(ns["SECTIONS"], 1):
        seg = 0
        for it in items:
            seg += 1
            paras.append((ci, seg, title, it[1]))
            subs = it[2] if len(it) > 2 else []
            for s in (subs or []):
                seg += 1
                paras.append((ci, seg, title, s))
    return paras


def load_judge(path):
    rows = []
    for ln in io.open(path, encoding="utf-8-sig").read().replace("\r\n", "\n").split("\n"):
        if not ln.strip():
            continue
        c = ln.split("\t")
        if len(c) < 6 or not c[0].strip().isdigit():
            continue
        rows.append({"no": int(c[0]), "time": c[1], "role": c[2],
                     "text": c[3], "reason": c[4], "where": c[5]})
    return rows


def grams(s, n=NGRAM):
    s = norm(s)
    if len(s) < n:
        return set(s)
    return set(s[i:i + n] for i in range(len(s) - n + 1))


def cover(a, b, n=NGRAM):
    """a 的 n-gram 有多少出现在 b 里。a 须已 norm 过。"""
    if not a:
        return 1.0
    A = grams(a, n)
    if not A:
        return 1.0
    return len(A & grams(b, n)) / len(A)


def char_cover(a, b):
    """单字包含度，只用于碎片（1–5 字）。碎片只有一两个 n-gram，容错太差。"""
    if not a:
        return 1.0
    return len(set(a) & set(b)) / len(set(a))


def max_gap(a, b, n=NGRAM):
    """a 在 b 里最长的一段连续未命中（按 n-gram 命中标记回推成字）。a 须已 norm。"""
    if len(a) < n or len(b) < n:
        return 0, ""
    B = grams(b, n)
    hit = [a[i:i + n] in B for i in range(len(a) - n + 1)]
    best, bs, i = 0, "", 0
    while i < len(hit):
        if not hit[i]:
            j = i
            while j < len(hit) and not hit[j]:
                j += 1
            seg = a[i:j + n - 1]
            if len(seg) > best:
                best, bs = len(seg), seg
            i = j
        else:
            i += 1
    return best, bs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("content")
    ap.add_argument("judge")
    ap.add_argument("--gate", action="store_true")
    ap.add_argument("--strict", action="store_true", help="B/C 待判项也算失败")
    ap.add_argument("--out", default="_where_check.tsv")
    ap.add_argument("--waive", default="", help="豁免登记：句号<TAB>理由（压缩改写／复述问句等）")
    args = ap.parse_args()

    paras = load_content(args.content)
    pmap = {(ci, seg): body for ci, seg, _t, body in paras}
    pnorm = {k: norm(v) for k, v in pmap.items()}
    rows = load_judge(args.judge)
    waive = {}
    if args.waive and os.path.exists(args.waive):
        for ln in io.open(args.waive, encoding="utf-8-sig").read().replace("\r\n", "\n").split("\n"):
            c = ln.split("\t")
            if len(c) >= 2 and c[0].strip().isdigit():
                waive[int(c[0])] = c[1].strip()

    A, B, C, D, E, G = [], [], [], [], [], []
    byseg = defaultdict(list)

    for r in rows:
        m = WHERE.match(r["where"].strip())
        if not m:
            continue
        key = (int(m.group(1)), int(m.group(2)))
        z = int(m.group(3))
        byseg[key].append((r["no"], z, r))

        body = pmap.get(key)
        a = norm(r["text"])
        if body is None:
            C.append((r["no"], key, z, "段号不存在", r["text"][:60]))
            continue

        if len(a) < SHORT:
            # 两个字以内不可能承载独立语义，登记进正文就是虚报，不看字面；
            # 但「参与。」这种两字应答可能正是纠正上一句的关键答复，允许逐条豁免。
            if len(a) <= 2:
                if r["no"] not in waive:
                    D.append((r["no"], key, z, 0.0, r["text"][:40], "残句不足 3 字"))
                continue
            ch = char_cover(a, pnorm[key])
            if ch < 0.99 and r["no"] not in waive:
                D.append((r["no"], key, z, round(ch, 2), r["text"][:40], body[:40]))
            continue

        here = cover(a, pnorm[key])

        if len(a) >= GAP_LEN:
            gl, gs = max_gap(a, pnorm[key])
            if gl >= GAP_MIN:
                G.append((r["no"], key, z, gl, gs, r["text"][:50]))

        if here < COVER_HERE and r["no"] not in waive:
            best, bk = 0.0, None
            for k, v in pnorm.items():
                if k == key:
                    continue
                cv = cover(a, v)
                if cv > best:
                    best, bk = cv, k
            # 只在跨章或隔两段以上时才判错段，同章相邻段多为压缩改写
            if bk is not None and best - here > COVER_GAP and (bk[0] != key[0] or abs(bk[1] - key[1]) > 2):
                B.append((r["no"], key, z, bk, round(here, 2), round(best, 2), r["text"][:50]))
            elif best < COVER_ANY:
                C.append((r["no"], key, z, "全文查无", r["text"][:60]))

    # A 句号连续性
    for key, items in sorted(byseg.items()):
        items.sort(key=lambda x: x[0])
        zs = [z for _no, z, _r in items]
        if zs != list(range(1, len(zs) + 1)):
            A.append((key, zs, [no for no, _z, _r in items]))

    # E 批量理由（只查专家句，访谈方那句模板本身合法）
    expert_out = [r for r in rows if r["role"].startswith("专家") and r["where"].strip() == "未进正文"]
    # 只把「理由里点了具体章号」的纳入模板批量检测：这类理由声称了一个
    # 可验证的正文对应，套模板必然造假。残片/应答等分类标签句式相同不产生
    # 虚假事实，不判批量，免得逼出「换措辞过闸」。
    grp = defaultdict(list)
    for r in expert_out:
        if not re.search(r"第\s*\d+\s*章", r["reason"]):
            continue
        grp[skeleton(r["reason"])].append((r["text"].strip(), r["reason"].strip()))
    for skel, pairs in grp.items():
        if not skel or len(pairs) < BATCH_MIN:
            continue
        # 原句本身不同却套同一条理由，才算批量填充；同一句「对」重复应答不算
        if len({norm(t) for t, _rs in pairs}) >= BATCH_MIN:
            E.append(("批量理由（模板归一句）", len(pairs),
                      "%s｜原句 %s" % (pairs[0][1][:50],
                                    "／".join(t[:8] for t, _rs in pairs[:3]))))
    for r in expert_out:
        rs = r["reason"].strip()
        if not WHERE.search(rs) and any(v in rs for v in VAGUE):
            E.append((r["no"], "理由未落到句", rs[:70]))

    # F 理由声称跨章：未进正文的理由里写「与第 N 章…同义／并入第 N 章」时，
    # N 须等于该句号按已登记句推断应落的章（±1）。全文相似度找位号会写歪。
    ch_no = defaultdict(list)
    for r in rows:
        m = WHERE.search(r["where"])
        if m:
            ch_no[int(m.group(1))].append(r["no"])
    bounds = sorted((min(v), max(v), c) for c, v in ch_no.items())

    def chapter_of(no):
        hit = [c for lo, hi, c in bounds if lo <= no <= hi]
        if hit:
            return hit[0]
        prev = [(hi, c) for lo, hi, c in bounds if hi < no]
        return max(prev)[1] if prev else None

    F = []
    CLAIM = ("同义", "并入", "正文取", "书面表述见", "内容并入")
    for r in rows:
        if r["where"].strip() != "未进正文":
            continue
        # 只查肯定性的对应声称；理由里引用并否定旧章号不算声称
        if not any(k in r["reason"] for k in CLAIM):
            continue
        m = re.search(r"第\s*(\d+)\s*章", r["reason"])
        if not m:
            continue
        claim, should = int(m.group(1)), chapter_of(r["no"])
        if should is not None and abs(claim - should) >= 2:
            F.append((r["no"], "声称第%d章／应落第%d章" % (claim, should),
                      r["reason"][:70]))

    # ---- 输出 ----
    print("=== where_check ===")
    print("正文段数 %d｜判定行 %d（专家 %d / 其他 %d）｜专家未进正文 %d"
          % (len(paras), len(rows),
             sum(1 for r in rows if r["role"].startswith("专家")),
             sum(1 for r in rows if not r["role"].startswith("专家")),
             len(expert_out)))

    def line(tag, name, items, ok_note="OK", soft=False):
        if not items:
            print("[%s] %-8s %s" % (tag, name, ok_note))
        else:
            print("[%s] %-8s %s %d 处" % (tag, name, "待判" if soft else "失败", len(items)))
        return len(items)

    bad = 0
    bad += line("A", "句号连续性", A)
    nb = line("B", "登记错段", B, "待判 0", soft=True)
    nc = line("C", "低覆盖待判", C, "待判 0", soft=True)
    bad += line("D", "碎片虚报", D)
    bad += line("E", "批量理由", E)
    bad += line("F", "跨章声称", F)
    ng = line("G", "半句断点", G, "OK", soft=True)

    warn = nb + nc
    if warn:
        print("     （B/C 为待判，人工确认后改判；--strict 时判失败）")
    if ng:
        print("     （G 只是抽查清单：长句中间有 %d 字以上对不上。拆段、压缩改写也会命中，逐条看一遍）" % GAP_MIN)

    loose = [r for r in expert_out
             if not WHERE.search(r["reason"]) and len(norm(r["text"])) >= SHORT]
    if len(loose) > RESIDUAL_STOP:
        print("     有实质内容却未进正文、理由又没写到句的 %d 条 > %d，停下逐条定性"
              % (len(loose), RESIDUAL_STOP))

    detail = ["类\t句号\t段/说明\t明细"]
    for key, zs, nos in A:
        detail.append("A\t\t%d-%d\t登记句号 %s（原句 %s）" % (key[0], key[1], zs, nos))
    for no, key, z, bk, h, b2, tx in B:
        detail.append("B\t%d\t%d-%d→%d-%d\t本段覆盖 %.2f，%d-%d 覆盖 %.2f｜%s"
                      % (no, key[0], key[1], bk[0], bk[1], h, bk[0], bk[1], b2, tx))
    for no, key, z, why, tx in C:
        detail.append("C\t%d\t%d-%d\t%s｜%s" % (no, key[0], key[1], why, tx))
    for no, key, z, h, tx, body in D:
        detail.append("D\t%d\t%d-%d\t覆盖率 %.2f｜原句「%s」｜段「%s」"
                      % (no, key[0], key[1], h, tx, body))
    for e in E:
        detail.append("E\t%s\t%s\t%s" % (e[0] if isinstance(e[0], str) else e[0], "", e[-1]))
    for no, why, rs in F:
        detail.append("F\t%d\t%s\t%s" % (no, why, rs))
    for no, key, z, gl, gs, tx in G:
        detail.append("G\t%d\t%d-%d\t断点 %d 字「%s」｜原句 %s" % (no, key[0], key[1], gl, gs, tx))
    io.open(args.out, "w", encoding="utf-8", newline="\n").write("\n".join(detail) + "\n")

    gpath = os.path.join(os.path.dirname(args.out) or ".", "_where_gaps.tsv")
    gd = ["句号\t段\t断点字数\t断点原文\t原句"]
    for no, key, z, gl, gs, tx in G:
        gd.append("%d\t%d-%d\t%d\t%s\t%s" % (no, key[0], key[1], gl, gs, tx))
    io.open(gpath, "w", encoding="utf-8", newline="\n").write("\n".join(gd) + "\n")

    fail = bad > 0 or (args.strict and warn > 0)
    print("明细 → %s｜G 清单 → %s" % (args.out, gpath))
    print("结论：%s" % ("通过" if not fail else "不通过"))
    if args.gate and fail:
        sys.exit(1)


if __name__ == "__main__":
    main()

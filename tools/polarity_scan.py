# -*- coding: utf-8 -*-
"""极性冲突扫描：专家的短应答与紧邻问句的前提相反时报警。

用法：
    python tools/polarity_scan.py _sent_raw.tsv --out _极性待判.tsv
    python tools/polarity_scan.py _sent_raw.tsv --waive _极性已核.tsv --strict

_sent_raw.tsv 列：句号<TAB>时间<TAB>角色<TAB>原句（首行可为表头）

命中：专家句 1–6 字、无否定词；往前 3 句内最近的访谈方话带否定词
（X不X 正反问先抠掉，纯认同应答如「对」「是的」不计）。

**不自动改正文**。每条人工看过：是纠正，正文必须把这个纠正写出来
（「张总是参与的」），不能按上文语气写成「不参与」；是误报，或原话本身含糊
没法替专家算，都要登记到 --waive（句号<TAB>怎么处理的）。--waive 是已核清单，
不是垃圾桶：写「误报」要写清为什么，写「已改」要写清改到哪一段。
"""
import argparse
import io
import os
import re
import sys

CN = re.compile(r"[^\u4e00-\u9fff]")
NEGCH = "不没未别无非否"
AX = re.compile(r"([\u4e00-\u9fff])不\1")          # 参不参与、是不是
AXW = re.compile("是不是|对不对|好不好|行不行|能不能|会不会|要不要|有没有|"
                 "可不可以|算不算|来没来|去没去|该不该")
ACK = {"对", "对呀", "是的", "是", "嗯", "恩", "对的", "是啊", "确实",
       "对你说对了", "是的是的", "对对", "对的呀"}


def norm(s):
    return CN.sub("", s or "")


def has_neg(t):
    """去掉 X不X 正反问之后，还有没有真否定。"""
    return bool(re.search("[%s]" % NEGCH, AXW.sub("", AX.sub("", t or ""))))


def load(path):
    txt = io.open(path, encoding="utf-8-sig").read().replace("\r\n", "\n")
    rows = []
    for ln in txt.split("\n"):
        c = ln.split("\t")
        if len(c) >= 4 and c[0].strip().isdigit():
            rows.append({"no": c[0].strip(), "who": c[2].strip(), "text": c[3]})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sent")
    ap.add_argument("--out", default="_极性待判.tsv")
    ap.add_argument("--waive", default="")
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args()

    waive = set()
    if a.waive and os.path.exists(a.waive):
        for ln in io.open(a.waive, encoding="utf-8-sig").read().replace("\r\n", "\n").split("\n"):
            c = ln.split("\t")
            if c and c[0].strip().isdigit():
                waive.add(c[0].strip())

    rows = load(a.sent)
    hits = []
    for i, r in enumerate(rows):
        if r["who"] != "专家":
            continue
        ans = norm(r["text"])
        if not (1 <= len(ans) <= 6):
            continue
        if ans in ACK or has_neg(ans):
            continue
        q = None
        for j in range(i - 1, max(-1, i - 4), -1):
            if rows[j]["who"] == "访谈方":
                q = rows[j]
                break
        if q is None or not has_neg(q["text"]):
            continue
        hits.append(r["no"])
        print("句%-5s 专家「%s」  ←  问句%s「%s」" % (r["no"], r["text"], q["no"], q["text"][:52]))

    out = ["句号\t专家应答\t问句句号\t问句原话\t处置"]
    for h in hits:
        r = next(x for x in rows if x["no"] == h)
        i = rows.index(r)
        q = None
        for j in range(i - 1, max(-1, i - 4), -1):
            if rows[j]["who"] == "访谈方":
                q = rows[j]
                break
        done = "已核" if h in waive else ""
        out.append("%s\t%s\t%s\t%s\t%s" % (h, r["text"], q["no"], q["text"][:80], done))
    io.open(a.out, "w", encoding="utf-8", newline="\n").write("\n".join(out) + "\n")

    pend = [h for h in hits if h not in waive]
    print("\n命中 %d 条，已核 %d 条，待判 %d 条 → %s"
          % (len(hits), len(hits) - len(pend), len(pend), a.out))
    if a.strict and pend:
        sys.exit(1)


if __name__ == "__main__":
    main()

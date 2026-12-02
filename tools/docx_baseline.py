# -*- coding: utf-8 -*-
"""改稿前取基线：交付的 docx 与 content.py 是否一致。

用途：用户会在 Word 里直接手改交付稿（改标题、删段、填真名、标黄）。
拿 content.py 重新生成会把他的手改冲掉。改任何字之前先跑这个：
  - 无差异 → 可以放心重生成
  - 有差异 → 差异就是用户的手改，先把它并回 content.py，再生成

用法：
  python tools/docx_baseline.py 交付.docx content.py            # 报告
  python tools/docx_baseline.py 交付.docx content.py --gate     # 有差异即 exit 1

输出：终端差异清单（段号｜docx 侧｜content.py 侧）
"""
from __future__ import annotations

import argparse
import difflib
import io
import re
import sys
import zipfile

W = re.compile(r"<w:t[^>]*>(.*?)</w:t>", re.S)


def docx_items(path):
    """取带编号的段落（章标题＋正文段），表头与信源行不在其中。"""
    z = zipfile.ZipFile(path)
    x = z.read("word/document.xml").decode("utf-8")
    out = []
    for pm in re.finditer(r"<w:p\b.*?</w:p>", x, re.S):
        seg = pm.group(0)
        if "<w:numPr" not in seg:
            continue
        t = "".join(W.findall(seg)).strip()
        if t:
            out.append(t)
    return out


def gen_items(path):
    ns = {}
    exec(compile(io.open(path, encoding="utf-8").read(), path, "exec"), ns)
    out = []
    for title, items in ns["SECTIONS"]:
        out.append(title)
        for it in items:
            out.append(it[1])
            for s in (it[2] if len(it) > 2 else []) or []:
                out.append(s)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("docx")
    ap.add_argument("content")
    ap.add_argument("--gate", action="store_true")
    a = ap.parse_args()

    d = docx_items(a.docx)
    g = gen_items(a.content)
    print("=== docx_baseline ===")
    print("docx 编号段 %d｜content.py 编号段 %d" % (len(d), len(g)))

    sm = difflib.SequenceMatcher(None, g, d, autojunk=False)
    n = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        n += max(i2 - i1, j2 - j1)
        where = "content 第 %d 段之后" % i1 if i1 else "开头"
        if tag == "replace":
            for k in range(max(i2 - i1, j2 - j1)):
                gg = g[i1 + k] if i1 + k < i2 else "（无）"
                dd = d[j1 + k] if j1 + k < j2 else "（无）"
                print("  改写 %s｜content.py：%s\n                 docx：%s" % (where, gg[:80], dd[:80]))
        elif tag == "delete":
            for k in range(i1, i2):
                print("  仅 content.py 有 %s：%s" % (where, g[k][:90]))
        else:
            for k in range(j1, j2):
                print("  仅 docx 有（用户手改？）%s：%s" % (where, d[k][:90]))

    if not n:
        print("一致：可以重生成")
        print("结论：通过")
        return
    print("差异 %d 处 —— 这些是用户的手改，先并回 content.py，不许直接重生成" % n)
    print("结论：不通过")
    if a.gate:
        sys.exit(1)


if __name__ == "__main__":
    main()

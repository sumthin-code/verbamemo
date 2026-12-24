# -*- coding: utf-8 -*-
"""改正文的安全入口：替换前先过结构检查，不过不落盘。

用法：
    python tools/edit_content.py content.py --check
    python tools/edit_content.py content.py --old "旧串" --new "新串" \
        [--at 章-段] [--type 写法归一] [--why "依据…"] [--allow-count] [--dry]
    python tools/edit_content.py content.py --old "旧串" --new "新串" --all

规则：
  * 默认「旧串」在 content.py 全文件只能出现 1 次；多处用 --all（慎用）或用 --at 限定到某段。
  * 替换后自动核对：模块可加载、该段（及全篇）小句数 == `_锚定.tsv` 登记句数、
    中英文之间无空格、无元话语。任一项不过就回滚（不写盘）并打印原因。
  * 确实要改小句数（合句／拆句）时加 --allow-count，并自行重排 `_锚定.tsv`。
  * 给了 --type 与 --why 且只改了一段时，自动在 `_改动.tsv` 追一行（去重用 句/原词）。
"""
import argparse
import io
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import content_guard as cg   # noqa: E402


def diff_paras(a, b):
    out = []
    for (c, s, ta, ka, _la), (_, _, tb, kb, _lb) in zip(a, b):
        if ta != tb:
            out.append((c, s, ka, ta, tb))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('content')
    ap.add_argument('--check', action='store_true', help='只做结构与空格检查，不改')
    ap.add_argument('--old', default='')
    ap.add_argument('--new', default='')
    ap.add_argument('--at', default='', help='限定段：章-段，例如 5-2')
    ap.add_argument('--all', action='store_true', help='允许全文件多处替换')
    ap.add_argument('--type', default='', help='改动类型：写法归一/顺句/书面化/更正/用户给过')
    ap.add_argument('--why', default='', help='依据（写到句号或来源）')
    ap.add_argument('--allow-count', action='store_true', help='允许小句数变化（须自行改锚定表）')
    ap.add_argument('--ledger', default='', help='台账目录（默认 content.py 所在目录）')
    ap.add_argument('--no-log', action='store_true', help='不写 _改动.tsv')
    ap.add_argument('--dry', action='store_true', help='只打印差异，不写盘')
    a = ap.parse_args()

    ledger = a.ledger or os.path.dirname(os.path.abspath(a.content))
    anchor = os.path.join(ledger, '_锚定.tsv')

    if a.check or not a.old:
        ok, msgs = cg.check_content(a.content, anchor)
        print('\n'.join(msgs))
        print('结构检查：%s' % ('通过' if ok else '未通过'))
        sys.exit(0 if ok else 1)

    if "'" in a.new or '\n' in a.new or '\r' in a.new or '\\' in a.new:
        sys.exit('!! --new 里不能有单引号、换行或反斜杠（会破坏 content.py 字面量）')
    if a.new == a.old:
        sys.exit('!! --old 与 --new 相同')

    src = io.open(a.content, encoding='utf-8', newline='').read()
    ns = cg.load_sections(a.content)
    paras = cg.paragraphs(ns)
    by_key = {(c, s): (t, k) for c, s, t, k, _ in paras}
    n_hit = src.count(a.old)
    if n_hit == 0:
        sys.exit('!! 找不到「%s」' % a.old)
    if n_hit > 1 and not a.all and not a.at:
        sys.exit('!! 「%s」在文件中出现 %d 次；用 --at 章-段 限定，或加 --all' % (a.old, n_hit))

    new_src = None
    if a.at:
        if a.at not in ('%d-%d' % k for k in by_key):
            sys.exit('!! --at 找不到段 %s' % a.at)
        c0, s0 = map(int, a.at.split('-'))
        t0, _k = by_key[(c0, s0)]
        if a.old not in t0:
            sys.exit('!! 第%s段里没有「%s」' % (a.at, a.old))
        if t0.count(a.old) > 1 and not a.all:
            sys.exit('!! 第%s段内「%s」出现 %d 次；改成唯一串或加 --all' % (a.at, a.old, t0.count(a.old)))
        t1 = t0.replace(a.old, a.new) if a.all else t0.replace(a.old, a.new, 1)
        lit0, lit1 = "'%s'" % t0, "'%s'" % t1
        if src.count(lit0) != 1:
            sys.exit('!! 该段字面量在文件里不唯一（%d 处），请改用 --old 直接替换' % src.count(lit0))
        new_src = src.replace(lit0, lit1)
    else:
        new_src = src.replace(a.old, a.new) if a.all else src.replace(a.old, a.new, 1)

    tmp = tempfile.NamedTemporaryFile('w', suffix='.py', delete=False,
                                      encoding='utf-8', newline='', dir=ledger)
    tmp.write(new_src)
    tmp.close()
    try:
        try:
            ns2 = cg.load_sections(tmp.name)
        except Exception as e:                              # noqa: BLE001
            print('!! 替换后 content.py 加载失败：%s（不写盘）' % e)
            sys.exit(1)
        paras2 = cg.paragraphs(ns2)
        diffs = diff_paras(paras, paras2)
        if not diffs:
            print('!! 没有解析到段改动（替换未生效）')
            sys.exit(1)
        bad = []
        for c, s, k, t0, t1 in diffs:
            n0, n1 = len(cg.clauses(t0)), len(cg.clauses(t1))
            if n0 != n1:
                bad.append('第%d章第%d段(%s) 小句 %d → %d' % (c, s, k, n0, n1))
        anchor_map = cg.read_anchor(anchor)
        ok_struct, msgs = cg.check_content(tmp.name, anchor)
        # 只拦「本次改动引入」的问题：空格/元话语；句数另按 allow-count 处理
        space_bad = [m for m in msgs if '空格' in m and '｜' not in m] + [m for m in msgs if '元话语' in m]
        if space_bad:
            bad.extend(space_bad)
        if bad and not a.allow_count:
            print('!! 替换后结构变差，已回滚（未写盘）：')
            for b in bad:
                print('  -', b)
            sys.exit(1)
        if not ok_struct and a.allow_count:
            print('提示（--allow-count）：')
            for m in msgs[1:]:
                print('  -', m)
        for c, s, k, t0, t1 in diffs:
            print('第%d章第%d段(%s)：替换 %d 处；小句 %d → %d'
                  % (c, s, k, t0.count(a.old) if a.at else 0,
                     len(cg.clauses(t0)), len(cg.clauses(t1))))
            print('   旧：%s' % t0[:80])
            print('   新：%s' % t1[:80])
        if a.dry:
            print('（--dry，未写盘）')
            return
        os.replace(tmp.name, a.content)
        tmp = None
        print('已写入 %s' % a.content)
        if a.type and a.why and len(diffs) == 1 and not a.no_log:
            c, s, _k, _t0, _t1 = diffs[0]
            path = os.path.join(ledger, '_改动.tsv')
            head = '章\t段\t原词\t正词\t类型\t依据'
            exists = os.path.exists(path)
            rows = io.open(path, encoding='utf-8-sig').read().splitlines() if exists else [head]
            key = '%s\t%s\t%s\t%s' % (c, s, a.old, a.new)
            if any(r.startswith(key) for r in rows):
                print('改动登记已存在，未重复写：%s' % key)
            else:
                if not rows or not rows[0].startswith('章'):
                    rows = [head] + rows
                rows.append('%s\t%s\t%s\t%s\t%s\t%s' % (c, s, a.old, a.new, a.type, a.why))
                io.open(path, 'w', encoding='utf-8', newline='\n').write('\n'.join(rows) + '\n')
                print('已登记 _改动.tsv：%s' % key)
        elif a.type and a.why and len(diffs) > 1:
            print('改了多段，未自动登记 _改动.tsv，请逐段补。')
        print('下一步：python tools/gen.py content.py <out.docx> --check ／ python tools/audit_all.py <dir>')
    finally:
        if tmp is not None and os.path.exists(tmp.name):
            os.remove(tmp.name)


if __name__ == '__main__':
    main()

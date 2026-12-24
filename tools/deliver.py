# -*- coding: utf-8 -*-
"""S11 交付收尾一条命令：复制成品 → 追写完成记录 → 归档 _records → INDEX 加行 → 写日志。

用法：
    python tools/deliver.py --ledger <台账目录> --name "弗迪电池-C先生" \
        --minutes 47 --date 12.18 --group Zachary [--index "弗迪电池|硬碳负极-C先生"]

默认值（可用参数覆盖）：
    --notes / --check    台账目录里最新的 _Notes_v*.docx ／ *_逐句核对表*.docx
    --deliver-root       D:/Desktop/访谈纪要/12notes
    --done-doc           D:/Desktop/访谈纪要/完成记录.docx
    --records            <工作区>/_records（由台账目录向上找 .workbuddy 推）
    --backup             <工作区>/backup/完成记录_预更新_<日期>.docx
    --memory             <工作区>/.workbuddy/memory/<今天>.md（追加一段）
重复执行安全：已存在的行、已复制的成品、已有 INDEX 行不会重复写（--force 才覆盖成品）。
加 --dry-run 只打印将要做的事，不写任何文件。
"""
import argparse
import copy
import datetime as _dt
import glob
import io
import os
import re
import shutil
import sys

WORKFILE = ('content.py', 'raw.txt', '_Notes_*.docx', '_s6b_通读.tsv', '_s6_待判.tsv',
            '_sent_re.tsv', '_交付前核对.tsv', '_双向核对.tsv', '_信息点已核.tsv',
            '_工作记录.tsv', '_改动.tsv', '_标黄台账.tsv', '_痕迹.tsv', '_锚定.tsv',
            '*专名对照.tsv', '逐句对读台账.tsv', '_逐句核对表*.docx', '_subj_待判_已判.tsv',
            '_专家未确认.tsv', '_where_waive.tsv', '_where_gaps.tsv', '_极性待判.tsv',
            '_s6_names.txt', '_清理词表.tsv')


def ws_root(ledger):
    p = os.path.abspath(ledger)
    while True:
        if os.path.basename(p) == '.workbuddy':
            return os.path.dirname(p)
        nxt = os.path.dirname(p)
        if nxt == p:
            return os.path.dirname(os.path.abspath(ledger))
        p = nxt


def newest(pat):
    fs = glob.glob(pat)
    return max(fs, key=os.path.getmtime) if fs else ''


def do_copy(ledger, notes, check, name, root, dry, force):
    dest = os.path.join(root, name)
    wf = os.path.join(dest, '_工作文件')
    acts = []
    acts.append(('目录', dest))
    for src, dst in ((notes, os.path.join(dest, name + '_访谈Notes.docx')),
                     (check, os.path.join(dest, name + '_逐句核对表.docx'))):
        acts.append(('复制成品', '%s -> %s' % (os.path.basename(src), dst)))
        if not dry:
            os.makedirs(dest, exist_ok=True)
            if not os.path.exists(dst) or force:
                shutil.copy2(src, dst)
    acts.append(('工作文件', '按清单复制到 %s' % wf))
    if not dry:
        os.makedirs(wf, exist_ok=True)
        for pat in WORKFILE:
            for f in glob.glob(os.path.join(ledger, pat)):
                if os.path.isfile(f):
                    shutil.copy2(f, os.path.join(wf, os.path.basename(f)))
    return dest


def do_done_doc(path, backup, group, minutes, date, done_date, label, dry, force):
    acts = []
    if not path or not os.path.exists(path):
        return ['（跳过完成记录：找不到 %s）' % path]
    if not dry:
        os.makedirs(os.path.dirname(backup), exist_ok=True)
        if not os.path.exists(backup):
            shutil.copy2(path, backup)
            acts.append(('备份完成记录', backup))
    import docx                                            # noqa: WPS433
    d = docx.Document(path)
    ps = d.paragraphs
    if group:
        hit = [i for i, p in enumerate(ps) if p.text.strip() == group]
        if not hit:
            return ['（完成记录里没有分组「%s」，未写）' % group]
        gi = hit[-1]
        j = gi + 1
        block = []
        while j < len(ps) and ps[j].text.strip():
            block.append(ps[j])
            j += 1
        if any(label in p.text for p in block) and not force:
            acts.append(('完成记录', '「%s」已在 %s 组里，跳过' % (label, group)))
            return acts
        seq = 0
        for p in block:
            m = re.match(r'^(\d+)\s', p.text.strip())
            if m:
                seq = max(seq, int(m.group(1)))
        tmpl_no = next((p for p in block if re.match(r'^\d+\s', p.text.strip())), None)
        tmpl_done = next((p for p in block if p.text.strip().endswith('完成')), None)
        if tmpl_no is None or tmpl_done is None:
            return ['（%s 组里找不到条目行/完成行模板，未写）' % group]
        last = block[-1]._p
        acts.append(('完成记录', '在 %s 组追加「%d %s %dmin %s」＋「%s完成」'
                     % (group, seq + 1, date, minutes, label, done_date)))
        if not dry:
            n1 = copy.deepcopy(tmpl_no._p)
            n2 = copy.deepcopy(tmpl_done._p)
            last.addnext(n1)
            n1.addnext(n2)
            from docx.text.paragraph import Paragraph
            p1 = Paragraph(n1, tmpl_no._parent)
            p2 = Paragraph(n2, tmpl_done._parent)
            for pn, txt in ((p1, '%d %s %dmin %s' % (seq + 1, date, minutes, label)),
                            (p2, '%s完成' % done_date)):
                for r in pn.runs[1:]:
                    r._r.getparent().remove(r._r)
                pn.runs[0].text = txt
    txt0 = ps[0].text if ps else ''
    m = re.search(r'总金额：([\d.]+)\s*元（共\s*(\d+)\s*分钟(.*?)）', txt0)
    skipped = any(k == '完成记录' and '跳过' in v for k, v in acts)
    if m and not skipped:
        old_min = int(m.group(2))
        new_min = old_min + minutes
        new_amt = new_min / 60.0 / 3.0 * 200.0
        acts.append(('总金额', '%.2f 元（%d 分钟）→ %.2f 元（%d 分钟）'
                     % (float(m.group(1)), old_min, new_amt, new_min)))
        if not dry and ps[0].runs:
            ps[0].runs[0].text = '总金额：%.2f 元（共 %d 分钟%s）' % (new_amt, new_min, m.group(3))
    if not dry:
        d.save(path)
    return acts


def do_archive(ledger, records, name, index_col, dry, force, count=0):
    acts = []
    dst = os.path.join(records, name)
    acts.append(('归档', '%s -> %s' % (ledger, dst)))
    if not dry:
        os.makedirs(dst, exist_ok=True)
        for fn in os.listdir(ledger):
            s = os.path.join(ledger, fn)
            t = os.path.join(dst, fn)
            if os.path.isdir(s):
                shutil.copytree(s, t, dirs_exist_ok=True)
            elif force or not os.path.exists(t):
                shutil.copy2(s, t)
        n_files = sum(1 for f in os.listdir(dst) if os.path.isfile(os.path.join(dst, f)))
    else:
        n_files = sum(1 for f in os.listdir(ledger) if os.path.isfile(os.path.join(ledger, f)))
    idx = os.path.join(records, 'INDEX.md')
    if index_col and os.path.exists(idx):
        txt = io.open(idx, encoding='utf-8').read()
        if re.search(r'^\|\s*%s\s*\|' % re.escape(index_col.split('|')[0]), txt, re.M):
            acts.append(('INDEX', '已有对应行，跳过'))
        else:
            row = '| %s | %d |' % (index_col, count or n_files)
            pos = txt.find('\n## 三、')
            if pos < 0:
                acts.append(('INDEX', '找不到「## 三、」段，未加行'))
            else:
                head = txt[:pos].rstrip('\n')
                txt2 = head + '\n' + row + '\n' + txt[pos:]
                acts.append(('INDEX', row))
                if not dry:
                    io.open(idx, 'w', encoding='utf-8', newline='\n').write(txt2)
    return acts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ledger', required=True)
    ap.add_argument('--name', required=True, help='交付名，如 弗迪电池-C先生')
    ap.add_argument('--minutes', type=int, required=True)
    ap.add_argument('--date', default='', help='录音日期（写进完成记录），如 12.18')
    ap.add_argument('--done-date', default='', help='完成日期，默认同 --date')
    ap.add_argument('--group', default='', help='完成记录分组，如 Zachary')
    ap.add_argument('--label', default='', help='完成记录里那单的叫法，默认同 --name')
    ap.add_argument('--notes', default='')
    ap.add_argument('--check', default='')
    ap.add_argument('--deliver-root', default=r'D:/Desktop/访谈纪要/12notes')
    ap.add_argument('--done-doc', default=r'D:/Desktop/访谈纪要/完成记录.docx')
    ap.add_argument('--records', default='')
    ap.add_argument('--memory', default='')
    ap.add_argument('--index', default='', help='INDEX 行：公司|角色-对象；空则不加')
    ap.add_argument('--index-count', type=int, default=0, help='覆盖自动计数')
    ap.add_argument('--no-done-doc', action='store_true')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--force', action='store_true')
    a = ap.parse_args()

    L = os.path.abspath(a.ledger)
    name = a.name
    notes = a.notes or newest(os.path.join(L, '_Notes_v*.docx'))
    check = a.check or newest(os.path.join(L, '_逐句核对表*.docx'))
    if not notes or not check:
        sys.exit('!! 找不到成品 docx（--notes / --check 指定）')
    date = a.date or '%d.%d' % (_dt.date.today().month, _dt.date.today().day)
    done_date = a.done_date or date
    label = a.label or name
    ws = ws_root(L)
    records = a.records or os.path.join(ws, '_records')
    backup = os.path.join(ws, 'backup', '完成记录_预更新_%s.docx'
                          % _dt.date.today().strftime('%Y%m%d'))
    memory = a.memory or os.path.join(ws, '.workbuddy', 'memory',
                                      _dt.date.today().strftime('%Y-%m-%d.md'))
    dry = a.dry_run
    force = a.force

    print('== 交付 %s（%s）==%s' % (name, '演练，不写盘' if dry else '写盘', ''))
    acts = []
    dest = do_copy(L, notes, check, name, a.deliver_root, dry, force)
    acts.append(('交付目录', dest + '（成品 2 份 + _工作文件 1 份）'))
    if not a.no_done_doc:
        acts += do_done_doc(a.done_doc, backup, a.group, a.minutes, date, done_date,
                            label, dry, force)
    acts += do_archive(L, records, name, a.index, dry, force, a.index_count)
    for k, v in acts:
        print('  [%s] %s' % (k, v))

    if not dry:
        lines = ['## %s：交付' % name,
                 '- 成品：`%s/%s_访谈Notes.docx`、`%s_逐句核对表.docx`（_工作文件/ 同放）'
                 % (dest.replace('\\', '/'), name, name),
                 '- 完成记录：%s 组 +1 条（%s %s %dmin；总分钟 +%d）'
                 % (a.group or '—', date, label, a.minutes, a.minutes),
                 '- 归档：`%s`；INDEX 行：%s' % (records.replace('\\', '/'), a.index or '未加')]
        os.makedirs(os.path.dirname(memory), exist_ok=True)
        old = io.open(memory, encoding='utf-8').read() if os.path.exists(memory) else '# %s\n' % _dt.date.today()
        if name not in old:
            io.open(memory, 'a', encoding='utf-8', newline='\n').write('\n' + '\n'.join(lines) + '\n')
            print('  [日志] 追加到 %s' % memory)
        else:
            print('  [日志] 已有 %s 的记录，跳过' % name)


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""一条命令跑完 S9/S11 的机械闸门，只打印结论行；明细写 `_checks/_审计报告.md`。

用法：
    python tools/audit_all.py <台账目录> [--docx _Notes_vN.docx] [--names "甲,乙,丙"]
                              [--only 项名,...] [--skip 项名,...] [--line 0.60] [--list]

约定：
  * 台账目录 = 放着 content.py / _工作记录.tsv / 工作表待判表的那一层（_ledger/<公司>）。
  * 成品 docx 默认取目录里最新的 `_Notes_v*.docx`，也可用 --docx 指定。
  * s6 的 --names 取 `_s6_names.txt`（一行一个或逗号分隔），本脚本不再手打。
  * 任何一项「未过」退出码 1；「定位」项（docx_lint / readability / l1_units）只收纳读数，不判过。
  * 每项完整输出在 `_checks/_audit/<项名>.txt`，失败时屏幕上贴最后 12 行。
"""
import argparse
import glob
import hashlib
import io
import os
import re
import subprocess
import sys
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable

TASK_NAMES = ('骨架检查', 'roundtrip', 'baseline', 'docx_lint', '核对表合计', 'filler', 'frag',
              'residue', 'ref', 'subj', 's6', 'polarity', 'diff_gate', '专名', '标黄对账',
              'where', '逐句对读', '信息点', '保留度', 'l1_units', 'readability')


def shape(s):
    return re.sub(r'\s+', '', s)


def mtime_newest(pattern):
    fs = glob.glob(pattern)
    return max(fs, key=os.path.getmtime) if fs else ''


def docx_fp(path):
    h = hashlib.sha1()
    try:
        with zipfile.ZipFile(path) as z:
            h.update(z.read('word/document.xml'))
    except Exception:                                        # noqa: BLE001
        return '?'
    return h.hexdigest()[:12]


def file_fp(path):
    if not os.path.exists(path):
        return '（缺）'
    return hashlib.sha1(io.open(path, 'rb').read()).hexdigest()[:12]


def load_names(ledger, given):
    if given:
        return given
    p = os.path.join(ledger, '_s6_names.txt')
    if os.path.exists(p):
        raw = io.open(p, encoding='utf-8-sig').read()
        names = [x.strip() for x in re.split(r'[,\n，、]+', raw) if x.strip()
                 and not x.startswith('#')]
        return ','.join(names)
    return ''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('ledger')
    ap.add_argument('--docx', default='')
    ap.add_argument('--names', default='')
    ap.add_argument('--line', type=float, default=0.60)
    ap.add_argument('--sub', default='')
    ap.add_argument('--only', default='')
    ap.add_argument('--skip', default='')
    ap.add_argument('--list', action='store_true')
    a = ap.parse_args()

    if a.list:
        print('\n'.join(TASK_NAMES))
        return
    L = os.path.abspath(a.ledger)
    if not os.path.isdir(L):
        sys.exit('!! 台账目录不存在：%s' % L)
    content = os.path.join(L, 'content.py')
    judge = os.path.join(L, '_工作记录.tsv')
    sent_raw = os.path.join(L, '_sent_raw.tsv')
    raw_txt = os.path.join(L, 'raw.txt')
    docx = a.docx if os.path.isabs(a.docx) else os.path.join(L, a.docx or '')
    if not a.docx:
        docx = mtime_newest(os.path.join(L, '_Notes_v*.docx')) or \
               mtime_newest(os.path.join(L, '*.docx'))
    if not docx or not os.path.exists(docx):
        sys.exit('!! 找不到成品 docx（用 --docx 指定）')

    title = '访谈Notes'
    try:
        ns = {}
        exec(compile(io.open(content, encoding='utf-8').read(), content, 'exec'), ns)
        title = ns.get('TITLE') or title
        tb = ns.get('TABLE') or []
        default_sub = '%s｜%s' % (tb[0] if len(tb) > 0 else '', tb[2] if len(tb) > 2 else '')
    except Exception:                                        # noqa: BLE001
        default_sub = ''

    chk = os.path.join(L, '_checks')
    rawdir = os.path.join(chk, '_audit')
    os.makedirs(rawdir, exist_ok=True)

    names = load_names(L, a.names)

    def has(p):
        return os.path.exists(os.path.join(L, p))

    tasks = []

    def add(name, gate, argv, need=()):
        tasks.append((name, gate, argv, need))

    add('骨架检查', True, [os.path.join(HERE, 'edit_content.py'), content, '--check'])
    add('roundtrip', True, [os.path.join(HERE, 'roundtrip_check.py'), docx, content])
    add('baseline', True, [os.path.join(HERE, 'docx_baseline.py'), docx, content, '--gate'])
    add('docx_lint', False, [os.path.join(HERE, 'docx_lint.py'), docx, '--content', content])
    add('标黄链接', True, [os.path.join(HERE, 'hl_link_gate.py'), docx])
    tbl_out = os.path.join(chk, '_核对表_审计.docx')
    add('核对表合计', True, [os.path.join(HERE, 'check_table.py'), '--stage', 'final',
                          '--judge', judge, '--content', content,
                          '--trace', os.path.join(L, '_痕迹.tsv'),
                          '--title', title + ' 访谈逐句核对表',
                          '--sub', a.sub or default_sub, '--out', tbl_out],
        need=('_痕迹.tsv',))
    add('filler', True, [os.path.join(HERE, 'filler_scan.py'), content, '--gate'])
    frag = [os.path.join(HERE, 'frag_scan.py'), content, '--gate']
    if has('_frag_waive.tsv'):
        frag += ['--waive', os.path.join(L, '_frag_waive.tsv')]
    add('frag', True, frag)
    res = [os.path.join(HERE, 'residue_scan.py'), '--content', content, '--gate']
    if has('_清理词表.tsv'):
        res += ['--cleaned', os.path.join(L, '_清理词表.tsv')]
    add('residue', True, res)
    ref = [os.path.join(HERE, 'ref_scan.py'), '--content', content,
           '--script', raw_txt, '--gate']
    if has('_专家未确认.tsv'):
        ref += ['--waive', os.path.join(L, '_专家未确认.tsv')]
    add('ref', True, ref)
    add('subj', True, [os.path.join(HERE, 'subj_scan.py'), content, '--gate',
                       '--out', os.path.join(L, '_subj_待判.tsv')])
    s6 = [os.path.join(HERE, 's6_scan.py'), content]
    if names:
        s6 += ['--names', names]
    if has('_时间表.tsv'):
        s6 += ['--timemap', os.path.join(L, '_时间表.tsv')]
    s6 += ['--strict', '--out', os.path.join(L, '_s6_待判.tsv')]
    add('s6', True, s6)
    pol = [os.path.join(HERE, 'polarity_scan.py'), sent_raw,
           '--out', os.path.join(L, '_极性待判.tsv'), '--strict']
    if has('_极性已核.tsv'):
        pol += ['--waive', os.path.join(L, '_极性已核.tsv')]
    add('polarity', True, pol, need=('_sent_raw.tsv',))
    add('diff_gate', True, [os.path.join(HERE, 'diff_gate.py'), '--content', content,
                            '--judge', judge, '--sent', sent_raw,
                            '--changes', os.path.join(L, '_改动.tsv'), '--docx', docx],
        need=('_sent_raw.tsv', '_改动.tsv'))
    add('专名', True, [os.path.join(HERE, 'pn_scan.py'), 'check', raw_txt, docx, '--gate', 'ABC'])
    add('标黄对账', True, [os.path.join(HERE, 'hl_ledger_check.py'),
                        '--read-log', os.path.join(L, '_s6b_通读.tsv'),
                        '--ledger', os.path.join(L, '_标黄台账.tsv'),
                        '--content', content, '--docx', docx],
        need=('_s6b_通读.tsv', '_标黄台账.tsv'))
    wh = [os.path.join(HERE, 'where_check.py'), content, judge, '--gate',
          '--out', os.path.join(L, '_where_check.tsv')]
    if has('_where_waive.tsv'):
        wh += ['--waive', os.path.join(L, '_where_waive.tsv')]
    add('where', True, wh)
    add('逐句对读', True, [os.path.join(HERE, 'pair_review.py'),
                        os.path.join(L, '逐句对读台账.tsv'), '--gate'],
        need=('逐句对读台账.tsv',))
    ic = [os.path.join(HERE, 'info_cover.py'), content, judge,
          '--changes', os.path.join(L, '_改动.tsv'), '--gate']
    if has('_信息点已核.tsv'):
        ic += ['--waive', os.path.join(L, '_信息点已核.tsv')]
    add('信息点', True, ic, need=('_改动.tsv',))
    add('保留度', True, [os.path.join(HERE, 'retention.py'), content, judge,
                       '--gate', '--line', str(a.line)])
    add('l1_units', False, [os.path.join(HERE, 'l1_units.py'), raw_txt, docx])
    add('readability', False, [os.path.join(HERE, 'readability_scan.py'), '--content', content])

    only = set(x for x in a.only.split(',') if x)
    skip = set(x for x in a.skip.split(',') if x)

    env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUTF8='1', PYTHONPATH=HERE)
    results = []
    for name, gate, argv, need in tasks:
        if (only and name not in only) or name in skip:
            continue
        miss = [n for n in need if not has(n)]
        if not os.path.exists(content) and name not in ('l1_units',):
            miss.append('content.py')
        if name in ('roundtrip', 'baseline', 'docx_lint', '标黄链接', '专名', 'l1_units', '标黄对账') and \
                not os.path.exists(docx):
            miss.append('docx')
        if name == 's6' and not names:
            results.append((name, gate, '未过', '缺 --names 或 _s6_names.txt'))
            continue
        if miss:
            results.append((name, gate, '跳过', '缺文件：' + '、'.join(miss)))
            continue
        t0 = time.time()
        p = subprocess.run([PY] + argv, cwd=L, env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT)
        out = p.stdout.decode('utf-8', 'replace')
        io.open(os.path.join(rawdir, name.replace('/', '_') + '.txt'), 'w',
                encoding='utf-8', newline='\n').write(out)
        rc = p.returncode
        fail = rc != 0 or ('未通过' in out) or ('!!' in out)
        lines = [l.strip() for l in out.splitlines() if l.strip()]
        key = ''
        if name == '专名':
            seg = [l for l in lines if re.match(r'^[ABC]\s', l) and '未裁决缺失' in l]
            if seg:
                key = '；'.join('%s缺失%s' % (x[0], re.search(r'未裁决缺失\s*(\d+)', x).group(1))
                                for x in seg)
        if not key:
            for pat in (r'逐条处置已核', r'逐句对读通过', r'成文专家句', r'四块核对表',
                        r'水词闸门通过', r'扫描 \d+ 句', r'残留扫描通过', r'改动闸门通过',
                        r'结构检查：', r'【判定】', r'^结论：', r'S6b 通过', r'保留度 ',
                        r'^结构\s*:', r'块均', r'小计：', r'^命中 ', r'未处置 0',
                        r'缺失 \d+', r'通过'):
                hit = [l for l in lines if re.search(pat, l)]
                if hit:
                    key = hit[-1]
                    break
        if not key and lines:
            key = lines[-1]
        if ' → ' in key and re.search(r'[\\/]', key.split(' → ')[-1]):
            key = key.split(' → ')[0]
        status = ('过' if not fail else '未过') if gate else '定位'
        results.append((name, gate, status, key[:110]))
        if fail and gate:
            results[-1] = (name, gate, status, key[:110] + '\n' + '\n'.join(lines[-12:]))

    n_ok = sum(1 for r in results if r[2] == '过')
    n_bad = sum(1 for r in results if r[2] == '未过')
    n_skip = sum(1 for r in results if r[2] == '跳过')
    n_info = sum(1 for r in results if r[2] == '定位')
    stamp = time.strftime('%Y-%m-%d %H:%M:%S')

    rep = ['# 审计报告', '',
           '- 时间：%s' % stamp,
           '- 台账：%s' % L,
           '- 成品：%s（document.xml sha1 %s，content.py sha1 %s，锚定 sha1 %s）'
           % (os.path.basename(docx), docx_fp(docx), file_fp(content),
              file_fp(os.path.join(L, '_锚定.tsv'))),
           '- 结论：过 %d ｜ 未过 %d ｜ 跳过 %d ｜ 定位 %d' % (n_ok, n_bad, n_skip, n_info), '',
           '| 项 | 结论 | 读数 / 失败摘录 |', '|---|---|---|']
    for name, gate, status, key in results:
        rep.append('| %s | %s | %s |' % (name, status,
                                         key.replace('\n', '<br>').replace('|', '｜')))
    io.open(os.path.join(chk, '_审计报告.md'), 'w', encoding='utf-8', newline='\n').write(
        '\n'.join(rep) + '\n')

    for name, gate, status, key in results:
        tag = {'过': '[过]  ', '未过': '[未过]', '跳过': '[跳过]', '定位': '[定位]'}[status]
        first = key.split('\n')[0]
        print('%s %-8s %s' % (tag, name, first))
        if status == '未过':
            for l in key.split('\n')[1:]:
                print('        ', l)
    print('过 %d ｜ 未过 %d ｜ 跳过 %d ｜ 定位 %d → _checks/_审计报告.md'
          % (n_ok, n_bad, n_skip, n_info))
    sys.exit(1 if n_bad else 0)


if __name__ == '__main__':
    main()

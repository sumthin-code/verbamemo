# -*- coding: utf-8 -*-
"""
test_clean_bat.py —— 回听页「清理中间产物」脚本的真实删除回归

为什么单独一个
    回听页按钮只负责下载 bat，DOM 层的回归（test_audio_replay.js）看不到
    删除结果；而 bat 里路径含中文、编码是 GBK，必须在 cmd 里真跑一遍才
    能证明「删对了、没误伤」。这里造一份同构目录（含中文路径）实跑。

跑法
    python test_clean_bat.py

两个用例
    A 已出净版：删 录音 mp3／回听页 html／生成净版 bat，留三份 docx
    B 未出净版：删 录音／html，生成净版的 bat 必须留着（否则出不了净版）
"""
import io
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import audio_replay as ar                                      # noqa: E402

NAME = '某咨询公司-金融行业MD-某先生'
MID = [NAME + '_录音.mp3', NAME + '_回听页.html', '核对完成_生成净版.bat']
DOCX = [NAME + '_访谈Notes.docx', NAME + '_逐句核对表.docx']
CLEAN = NAME + '_净版.docx'


def run_case(root, files, expect_keep, tag):
    d = os.path.join(root, tag, NAME)
    os.makedirs(d)
    for f in files:
        io.open(os.path.join(d, f), 'w', encoding='utf-8').write('x')

    raw = ar.clean_bat_bytes(d, NAME)
    # 编码自检：GBK 能解回原文，cmd 里中文路径才不会乱
    if raw.decode('gbk').find(d) < 0:
        print('  [%s] FAIL 脚本里找不到目标目录，GBK 编码可能坏了' % tag)
        return False

    bat = os.path.join(root, tag, '清理中间产物.bat')
    txt = raw.decode('gbk').replace(
        'timeout /t 4 >nul 2>nul || ping -n 5 127.0.0.1 >nul 2>nul', 'rem')  # 别干等
    open(bat, 'wb').write(txt.encode('gbk'))
    subprocess.run(['cmd', '/c', bat], stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=60)

    left = sorted(os.listdir(d))
    if sorted(expect_keep) != left:
        print('  [%s] FAIL 期望留 %s，实际留 %s' % (tag, sorted(expect_keep), left))
        return False
    print('  [%s] OK 留 %d 个：%s' % (tag, len(left), '、'.join(left)))
    return True


def main():
    root = os.path.join(tempfile.gettempdir(), 'cln_regress')
    shutil.rmtree(root, ignore_errors=True)
    ok = True

    # A：已出净版 → 中间产物全清，含生成净版的 bat
    ok &= run_case(root, MID + DOCX + [CLEAN],
                   sorted(DOCX + [CLEAN]), 'A 已出净版')

    # B：未出净版 → bat 留着，否则用户再也出不了净版
    ok &= run_case(root, MID + DOCX,
                   sorted(DOCX + ['核对完成_生成净版.bat']), 'B 未出净版')

    shutil.rmtree(root, ignore_errors=True)
    print('清理键：' + ('全部通过' if ok else '有失败'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())

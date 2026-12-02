#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""讯飞听见分享链 → 本地逐字稿（.txt）

用户直接丢一条 `https://shareaudio.iflyrec.com/appShare/share.html?audioId=XXXX`
时用它取稿，**不要把返回的 JSON 读进上下文**（单份 50 分钟录音的详情 JSON 约 550 KB，
读进来等于烧掉十几万 token）；本工具落盘后只打印统计。

用法：
    python iflyrec_fetch.py <分享URL 或 audioId> --out <逐字稿.txt> [--json <原始.json>]

原理（2026-09-30 实测）：
  * 分享页是 SPA 空壳（约 2.6 KB），数据走
      GET https://shareaudio.iflyrec.com/ShareAudioService/v1/audioShares/{audioId}
    返回 biz.transcriptResult.content —— 一个 JSON 字符串，内含
      ps[]  每个段落：pTime [起,止] 毫秒、role（说话人）、words[]（逐词 text/time）
  * 输出格式对齐既有逐字稿（供 sentence_ledger.py 直接消费）：
      空行 / 音频名 / MM-DD HH:MM / MM:SS / 空行 / AI纪要 / 复制 / 空行
      「说话人N」「MM:SS」「该说话人该段落文本」循环
  * 连续同说话人的 ps 合并成一个发言块，时间戳取块内首段起点。
"""
import argparse
import io
import json
import os
import re
import sys
import urllib.request

API = 'https://shareaudio.iflyrec.com/ShareAudioService/v1/audioShares/'
REFER = 'https://shareaudio.iflyrec.com/appShare/share.html?audioId='


def audio_id(s):
    m = re.search(r'audioId=([0-9A-Za-z]+)', s)
    return m.group(1) if m else s.strip()


def fetch(aid, proxy=None):
    req = urllib.request.Request(API + aid, headers={
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
        'Referer': REFER + aid,
        'Accept': 'application/json',
    })
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({'http': proxy, 'https': proxy}) if proxy
        else urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=60) as r:
        raw = r.read()
    return raw, json.loads(raw.decode('utf-8'))


def mmss(ms):
    s = int(ms // 1000)
    return '%02d:%02d' % (s // 60, s % 60)


def build_blocks(ps):
    blocks = []
    for p in ps:
        role = str(p.get('role') or '1')
        txt = ''.join((w.get('text') or '') for w in (p.get('words') or []))
        if not txt.strip():
            continue
        start = (p.get('pTime') or [0])[0]
        if blocks and blocks[-1][0] == role:
            blocks[-1][2] += txt
        else:
            blocks.append([role, start, txt])
    return blocks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('target', help='分享 URL 或 audioId')
    ap.add_argument('--out', required=True, help='逐字稿输出路径')
    ap.add_argument('--json', dest='json_out', help='原始详情 JSON 落盘路径（可选）')
    ap.add_argument('--proxy', default=os.environ.get('http_proxy') or os.environ.get('https_proxy'))
    a = ap.parse_args()

    aid = audio_id(a.target)
    raw, d = fetch(aid, a.proxy)
    if a.json_out:
        with open(a.json_out, 'wb') as f:
            f.write(raw)

    biz = d['biz']
    cont = biz['transcriptResult']['content']
    cont = json.loads(cont) if isinstance(cont, str) else cont
    ps = cont.get('ps') or []
    blocks = build_blocks(ps)

    name = biz.get('audioName') or 'unknown'
    dur = biz.get('audioDuration') or 0
    head = ['', name, mmss_now(), mmss(dur), '', 'AI纪要', '复制', '']
    lines = list(head)
    for role, start, txt in blocks:
        lines += ['说话人%s' % role, mmss(start), txt, '']

    out = os.path.abspath(a.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with io.open(out, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')

    han = len(re.findall(r'[\u4e00-\u9fff]', ''.join(b[2] for b in blocks)))
    roles = {}
    for role, _, txt in blocks:
        roles[role] = roles.get(role, 0) + 1
    print('音频    : %s' % name)
    print('时长    : %d:%02d' % (dur // 60000, (dur // 1000) % 60))
    print('段落    : 原始 %d 段 → 合并 %d 个发言块  说话人分布 %s' % (len(ps), len(blocks), roles))
    print('汉字    : %d' % han)
    print('逐字稿  : %s' % out)
    print('提示    : 说话人1/2 谁是访谈方需人工判（本工具不猜）')


def mmss_now():
    import datetime
    n = datetime.datetime.now()
    return n.strftime('%m-%d %H:%M')


if __name__ == '__main__':
    main()

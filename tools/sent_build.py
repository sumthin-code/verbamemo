# -*- coding: utf-8 -*-
"""讯飞 openSpeaker=0（无人声分离）时，从词级毫秒时间自建逐句底稿。

用途：S1 取稿后、S2 判角色前。raw.txt 在无分离时没有时间戳、全篇一个说话人，
不能直接喂 S3。本工具只读 raw.json 的词级 time，按句末标点切句，原字不改。

用法：
    python tools/sent_build.py raw.json _sent_raw.tsv

输出四列：句号｜时间｜角色｜原句。角色列在无分离时一律写「未定」，
留给 S2 逐句人工判；有分离时取 ASR 的 role 号。时间取句内第一个实词的
词级起点（MM:SS），不用 ASR 段起点。
"""
import argparse
import json
import re
import sys

END = set("。？！?!")


def mmss(ms):
    return "%02d:%02d" % (int(ms) // 60000, (int(ms) // 1000) % 60)


def build(path, role_mode="auto"):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    tr = data.get("biz", {}).get("transcriptResult", {})
    open_speaker = tr.get("openSpeaker")
    roles = tr.get("roles")
    content = tr.get("content")
    if isinstance(content, str):
        content = json.loads(content)
    ps = content.get("ps") or []
    if not ps:
        raise SystemExit("raw.json 里没有 ps[]，无法建句")

    separated = bool(open_speaker) and (bool(roles) or any(str(p.get("role") or "0") not in ("0", "") for p in ps))
    if role_mode == "auto":
        use_asr = separated
    else:
        use_asr = role_mode == "asr"
    if use_asr and not separated:
        print("警告：raw.json 没有人声分离，role 列写「未定」，须由 S2 逐句判", file=sys.stderr)

    rows = []
    n = 0
    buf = []
    first_ms = None
    p_role = ""

    def flush():
        nonlocal n, buf, first_ms
        text = "".join(buf)
        if re.search(r"[\u4e00-\u9fffA-Za-z0-9]", text):
            n += 1
            role = p_role if use_asr else "未定"
            rows.append((n, mmss(first_ms or 0), role, text))
        buf, first_ms = [], None

    for p in ps:
        new_role = str(p.get("role") or "0")
        if buf and use_asr and new_role != p_role:
            flush()
        p_role = new_role
        for w in p.get("words") or []:
            text = w.get("text") or ""
            start = (w.get("time") or [0, 0])[0]
            for ch in text:
                if ch in END:
                    buf.append(ch)
                    flush()
                    continue
                if first_ms is None and re.match(r"[\u4e00-\u9fffA-Za-z0-9]", ch):
                    first_ms = start
                buf.append(ch)
    flush()
    return rows, separated


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("json", help="讯飞 raw.json")
    ap.add_argument("out", help="输出 _sent_raw.tsv")
    ap.add_argument("--role-mode", choices=["auto", "asr", "blank"], default="auto")
    a = ap.parse_args()
    rows, separated = build(a.json, a.role_mode)
    with open(a.out, "w", encoding="utf-8", newline="") as f:
        for r in rows:
            f.write("\t".join(str(x) for x in r) + "\n")
    han = sum(len(re.findall(r"[\u4e00-\u9fff]", r[3])) for r in rows)
    print("句子 %d｜汉字 %d｜人声分离 %s｜角色列 %s" % (
        len(rows), han, "有" if separated else "无", "ASR" if separated and a.role_mode != "blank" else "未定"))
    if not separated:
        print("提示：S2 必须逐句把「未定」判成专家／访谈方／旁场，不许脚本批量填")


if __name__ == "__main__":
    main()

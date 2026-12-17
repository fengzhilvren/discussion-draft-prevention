#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""read_case.py -- print a digest of a discussion-drafting case input.

Usage:
    python scripts/read_case.py --input /input --out /app/work/digest.json

The input layout is not fixed (keys may be Chinese or English, nested or flat),
so this script walks the whole JSON tree and classifies leaves by key name:
    outline     (提纲 / outline / points ...)  -> items with a detected source status
    record      (研究记录 / record / notes ...) -> facts to copy verbatim
    requirement (文体 / 字数额度 / requirements / style ...) -> style and length limits
    locked      (锁定 / do not change ...)     -> text that must stay verbatim

It also detects word-count range, language and case id.  Everything it could
not classify is kept in `other` so nothing is lost.  Only the standard library
is used.
"""
import argparse
import io
import json
import os
import re
import sys

OUTLINE_TOKENS = ("提纲", "outline", "points", "bullets", "大纲", "要点", "discussionpoints",
                  "sections", "skeleton", "outlinepoints", "discussionpointslist")
RECORD_TOKENS = ("研究记录", "记录", "record", "notes", "log", "results", "数据", "data",
                 "findings", "methods", "设计", "observation", "studyrecord", "rawdata")
REQ_TOKENS = ("要求", "requirement", "style", "文体", "word", "字数", "length", "scope", "范围",
              "format", "genre", "language", "语种", "constraint", "instruction", "spec")
LOCK_TOKENS = ("locked", "锁定", "不改", "donotchange", "fixedtext", "forbidden", "不可修改",
               "verbatim", "保留原文")
TEXT_KEYS = ("text", "内容", "content", "point", "陈述", "statement", "描述", "desc", "title",
             "句", "sentence", "claim", "要点", "item", "名称", "name", "topic")
STATUS_KEYS = ("status", "状态", "来源", "source", "type", "类型", "kind", "level", "可信",
               "confidence", "certain", "support", "依据", "标签", "label", "certainty", "origin")

TO_VERIFY = ("待核", "待验证", "待确认", "未确认", "未核实", "不确定", "存疑", "unknown", "tov",
             "to_verif", "toverif", "open", "question", "待查", "假设", "hypothes", "推测",
             "speculat", "未定", "unverified", "待定", "待研究", "possible", "uncertain")
RECOMMEND = ("建议", "未来", "后续", "展望", "recommend", "future", "next", "followup",
             "follow_up", "further study", "outlook")
CONFIRMED = ("已确认", "已核实", "已证", "确认", "verified", "confirmed", "established", "fact",
             "已报告", "reported", "evidence", "已发表", "已知", "确定", "supported", "实证")


def norm(k):
    return re.sub(r"[\s_\-/]", "", str(k).lower())


def has(nk, tokens):
    return any(t.replace("_", "") in nk for t in tokens)


def walk(obj, path=()):
    """Yield (path_tuple, key, value) for every string/number leaf."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from walk(v, path + (str(k),))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from walk(v, path + ("[%d]" % i,))
    else:
        yield path, (path[-1] if path else ""), obj


def classify_status(raw):
    s = norm(str(raw)) if raw is not None else ""
    if not s:
        return "unknown"
    if has(s, TO_VERIFY):
        return "to_verify"
    if has(s, RECOMMEND):
        return "recommendation"
    if has(s, CONFIRMED):
        return "confirmed"
    return "unknown"


def status_from_text(text):
    """Detect inline markers such as 「（待核实）」 in the outline text itself."""
    t = str(text)
    for m in re.finditer(r"[（(\[【]\s*([^）)\]】]{1,24})\s*[）)\]】]", t):
        s = classify_status(m.group(1))
        if s != "unknown":
            return s, m.group(1)
    for tok, st in (("待核实", "to_verify"), ("待验证", "to_verify"), ("待确认", "to_verify"),
                    ("已确认", "confirmed"), ("已核实", "confirmed"),
                    ("待研究", "to_verify"), ("建议", "recommendation"), ("未来", "recommendation")):
        if tok in t:
            return st, tok
    return "unknown", None


def pick_text(d):
    """Pick the human-readable text of an outline item dict."""
    if isinstance(d, str):
        return d
    if not isinstance(d, dict):
        return None
    for k in d:
        if norm(k) in [norm(x) for x in TEXT_KEYS] or any(t in norm(k) for t in ("text", "content", "内容", "陈述", "描述")):
            v = d[k]
            if isinstance(v, str) and v.strip():
                return v
    parts = [str(v) for k, v in d.items()
             if isinstance(v, (str, int, float)) and not has(norm(k), STATUS_KEYS + ("id", "编号", "no"))]
    return " ".join(parts).strip() or None


def pick_status(d):
    if not isinstance(d, dict):
        return None, None
    for k, v in d.items():
        if has(norm(k), STATUS_KEYS) and isinstance(v, (str, int, float)):
            return str(v), str(k)
    return None, None


def outline_items(val):
    """Return a list of (text, raw_status, detected_from) for an outline value."""
    items = []
    if isinstance(val, list):
        for it in val:
            if isinstance(it, (str, int, float)):
                tx = str(it)
                st, src = status_from_text(tx)
                items.append((tx, None if st == "unknown" else src, "text"))
            elif isinstance(it, dict):
                tx = pick_text(it) or ""
                raw, _k = pick_status(it)
                if raw is not None:
                    st = classify_status(raw)
                    items.append((tx, raw, "field"))
                else:
                    st, src = status_from_text(tx)
                    items.append((tx, src, "text"))
    elif isinstance(val, dict):
        for k, v in val.items():
            if isinstance(v, list):
                for it in v:
                    if isinstance(it, str):
                        st, src = status_from_text(it)
                        items.append((it, None if st == "unknown" else src, "text"))
                    elif isinstance(it, dict):
                        tx = pick_text(it) or ""
                        raw, _ = pick_status(it)
                        if raw is not None:
                            items.append((tx, raw, "field"))
                        else:
                            st, src = status_from_text(tx)
                            items.append((tx, src, "text"))
            elif isinstance(v, str):
                st, src = status_from_text(v)
                items.append((v, None if st == "unknown" else src, "text"))
    return items


def parse_requirements(texts):
    joined = "\n".join(texts)
    req = {"min_chars": None, "max_chars": None, "language": None, "word_window": None}

    m = re.search(r"(\d{2,5})\s*[-–—~～至到]\s*(\d{2,5})\s*(?:个)?\s*(字|词|words?)", joined, re.I)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        req["min_chars"], req["max_chars"] = min(a, b), max(a, b)
        req["word_window"] = [min(a, b), max(a, b)]
    else:
        m = re.search(r"(?:不超过|至多|最多|不多于|≤|<=|under|at most)\s*(\d{2,5})\s*(?:个)?\s*(字|词|words?)", joined, re.I)
        if m:
            req["max_chars"] = int(m.group(1))
        m = re.search(r"(?:至少|不少于|不小于|≥|>=|at least|no less than)\s*(\d{2,5})\s*(?:个)?\s*(字|词|words?)", joined, re.I)
        if m:
            req["min_chars"] = int(m.group(1))

    if re.search(r"中文|汉语|简体|chinese|zh", joined, re.I) and not re.search(r"英文|英语|english", joined, re.I):
        req["language"] = "zh"
    elif re.search(r"英文|英语|english", joined, re.I) and not re.search(r"中文|汉语|chinese", joined, re.I):
        req["language"] = "en"
    return req


def load_json(path):
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            with io.open(path, "r", encoding=enc) as f:
                return json.load(f), enc
        except UnicodeDecodeError:
            continue
        except Exception:
            continue
    return None, None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--out", default="work/digest.json")
    args = ap.parse_args(argv)

    warnings = []
    candidates = []
    if os.path.isdir(args.input):
        for name in ("case.json", "input.json", "case_input.json", "task.json"):
            p = os.path.join(args.input, name)
            if os.path.isfile(p):
                candidates.append(p)
        if not candidates:
            candidates = sorted(glob.glob(os.path.join(args.input, "*.json")))
        # materials dirs
        for sub in ("materials", "材料", "docs"):
            d = os.path.join(args.input, sub)
            if os.path.isdir(d):
                for fn in sorted(os.listdir(d)):
                    fp = os.path.join(d, fn)
                    if os.path.isfile(fp) and fp not in candidates:
                        candidates.append(fp)
    elif os.path.isfile(args.input):
        candidates = [args.input]

    if not candidates:
        print(json.dumps({"error": "no input file found", "input": args.input}, ensure_ascii=False))
        if args.out:
            os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
            with io.open(args.out, "w", encoding="utf-8") as f:
                json.dump({"case_id": None, "warnings": ["no input file found"], "outline": [],
                           "facts": [], "requirements": {}, "locked": [], "other": []}, f,
                          ensure_ascii=False, indent=2)
        return 0

    outline = []
    facts = []
    req_texts = []
    locked = []
    other = []
    case_id = None
    source_files = []

    for p in candidates:
        if p.lower().endswith((".md", ".txt")):
            source_files.append(p)
            try:
                with io.open(p, "r", encoding="utf-8", errors="replace") as f:
                    txt = f.read()
            except Exception as e:
                warnings.append("cannot read %s: %s" % (p, e))
                continue
            if any(t in norm(os.path.basename(p)) for t in ("material", "材料", "record", "记录")):
                facts.append({"path": os.path.basename(p), "text": txt[:4000], "len": len(txt)})
            else:
                other.append({"path": os.path.basename(p), "text": txt[:2000]})
            continue
        data, enc = load_json(p)
        if data is None:
            warnings.append("cannot parse json: %s" % p)
            continue
        source_files.append(p)

        if isinstance(data, dict):
            for k, v in data.items():
                nk = norm(k)
                if case_id is None and nk in ("caseid", "case", "案例", "案例编号", "id", "编号") and isinstance(v, (str, int)):
                    case_id = str(v)

        # classify each top-level key's subtree
        if isinstance(data, dict):
            items = list(data.items())
        else:
            items = [("root", data)]

        for k, v in items:
            nk = norm(k)
            if has(nk, OUTLINE_TOKENS):
                for tx, raw, src in outline_items(v):
                    st = classify_status(raw) if raw is not None else status_from_text(tx)[0]
                    outline.append({"text": tx, "raw_status": raw, "status": st, "detected_from": src})
            elif has(nk, REQ_TOKENS):
                for path, _key, leaf in walk(v, (k,)):
                    if isinstance(leaf, (str, int, float)):
                        req_texts.append(str(leaf))
                    else:
                        req_texts.append(json.dumps(leaf, ensure_ascii=False))
            elif has(nk, LOCK_TOKENS):
                locked.append({"key": k, "value": v})
            elif has(nk, RECORD_TOKENS):
                for path, _key, leaf in walk(v, (k,)):
                    if isinstance(leaf, (str, int, float)) and str(leaf).strip():
                        facts.append({"path": " / ".join(path), "text": str(leaf)})
            elif nk in ("caseid", "case", "id", "案例", "案例编号", "编号", "title", "标题", "name"):
                continue
            else:
                for path, _key, leaf in walk(v, (k,)):
                    if isinstance(leaf, (str, int, float)) and str(leaf).strip():
                        other.append({"path": " / ".join(path), "text": str(leaf)[:1200]})

    # fallback: if no outline found at all, try to find candidate lists in `other`
    if not outline:
        warnings.append("no outline field recognised; see `other` for unclassified text")
    if not facts:
        warnings.append("no research-record field recognised; see `other` for unclassified text")
    if any(it["status"] == "unknown" for it in outline):
        warnings.append("%d outline item(s) have no recognisable source status; treat as to_verify"
                        % sum(1 for it in outline if it["status"] == "unknown"))

    req = parse_requirements(req_texts)
    if not req_texts:
        warnings.append("no requirement field recognised; style/word limits unknown")
    if req["word_window"] is None and req["max_chars"] is None and req["min_chars"] is None and req_texts:
        warnings.append("requirement text has no detectable word-count range")

    digest = {
        "case_id": case_id,
        "source_files": source_files,
        "outline": outline,
        "facts": facts,
        "requirements": {"parsed": req, "raw": req_texts[:40]},
        "locked": locked,
        "other": other[:80],
        "warnings": warnings,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
    with io.open(args.out, "w", encoding="utf-8") as f:
        json.dump(digest, f, ensure_ascii=False, indent=2)

    summary = {
        "case_id": case_id,
        "files": [os.path.basename(x) for x in source_files],
        "n_outline": len(outline),
        "outline_status": {s: sum(1 for it in outline if it["status"] == s)
                           for s in ("confirmed", "to_verify", "recommendation", "unknown")},
        "n_facts": len(facts),
        "requirements": req,
        "n_locked": len(locked),
        "n_other": len(other),
        "warnings": warnings[:8],
        "out": args.out,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

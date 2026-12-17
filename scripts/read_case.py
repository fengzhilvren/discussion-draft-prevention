#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""read_case.py -- build a digest of a discussion-drafting case input.

Usage:
    python scripts/read_case.py --input /input --out /app/work/digest.json

One primary JSON is selected (case.json > input.json > case_input.json >
task.json > the only other JSON); material files are read separately.  Semantic
fields are located recursively, so wrapper objects such as `payload` are fine.
Only the Python standard library is used.  Fatal input errors produce a small
JSON digest and a non-zero exit code instead of a silently empty digest.
"""
import argparse
import glob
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
STATUS_EXACT = ("status", "状态", "来源状态", "certainty", "confidence", "verificationstatus",
                "evidencestatus", "supportstatus")
STATUS_OTHER = ("type", "类型", "kind", "level", "可信", "certain", "support", "依据", "标签", "label")

TO_VERIFY = ("待核", "待验证", "待确认", "未确认", "未核实", "不确定", "存疑", "tov",
             "to_verif", "toverif", "open", "question", "待查", "假设", "hypothes", "推测",
             "speculat", "未定", "unverified", "待定", "待研究", "possible", "uncertain",
             "notconfirmed", "notverified", "unconfirmed", "unsupported", "notreported",
             "notestablished", "未经证实", "尚未确认", "未经验证")
RECOMMEND = ("建议", "未来", "后续", "展望", "recommend", "future", "next", "followup",
             "follow_up", "furtherstudy", "outlook")
CONFIRMED = ("已确认", "已核实", "已证", "确认", "verified", "confirmed", "established", "fact",
             "已报告", "reported", "evidence", "已发表", "已知", "确定", "supported", "实证",
             "研究记录支持", "记录支持", "recordbased", "supportedbyrecord")
ID_KEYS = ("caseid", "case", "案例", "案例编号", "id", "编号")


def norm(k):
    return re.sub(r"[\s_\-/]", "", str(k).lower())


def has(nk, tokens):
    return any(norm(t) in nk for t in tokens)


def walk(obj, path=()):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from walk(v, path + (str(k),))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from walk(v, path + ("[%d]" % i,))
    else:
        yield path, (path[-1] if path else ""), obj


def classify_status(raw):
    s = norm(raw) if raw is not None else ""
    if not s or s in ("unknown", "未知", "状态未知", "none", "null"):
        return "unknown"
    # Negated confirmations must be tested before the positive substrings.
    if has(s, TO_VERIFY):
        return "to_verify"
    if has(s, RECOMMEND):
        return "recommendation"
    if has(s, CONFIRMED):
        return "confirmed"
    return "unknown"


def status_from_text(text):
    t = str(text)
    for m in re.finditer(r"[（(\[【]\s*([^）)\]】]{1,32})\s*[）)\]】]", t):
        st = classify_status(m.group(1))
        if st != "unknown":
            return st, m.group(1)
    for tok, st in (("待核实", "to_verify"), ("待验证", "to_verify"), ("待确认", "to_verify"),
                    ("已确认", "confirmed"), ("已核实", "confirmed"), ("研究记录支持", "confirmed"),
                    ("待研究", "to_verify"), ("建议", "recommendation"), ("未来", "recommendation")):
        if tok in t:
            return st, tok
    return "unknown", None


def pick_text(d):
    if isinstance(d, str):
        return d
    if not isinstance(d, dict):
        return None
    text_norms = {norm(x) for x in TEXT_KEYS}
    for k, v in d.items():
        nk = norm(k)
        if nk in text_norms or any(t in nk for t in ("text", "content", "内容", "陈述", "描述")):
            if isinstance(v, str) and v.strip():
                return v
    parts = [str(v) for k, v in d.items()
             if isinstance(v, (str, int, float))
             and norm(k) not in set(STATUS_EXACT + STATUS_OTHER + ("id", "编号", "no", "source", "来源", "origin"))]
    return " ".join(parts).strip() or None


def pick_status(d):
    if not isinstance(d, dict):
        return None, None
    # Real status/certainty fields beat a generic source/type field.
    for k, v in d.items():
        if norm(k) in STATUS_EXACT or "status" in norm(k) or "状态" in norm(k):
            if isinstance(v, (str, int, float)):
                return str(v), str(k)
    for k, v in d.items():
        if norm(k) in STATUS_OTHER and isinstance(v, (str, int, float)):
            return str(v), str(k)
    for k, v in d.items():
        if norm(k) in ("source", "来源", "origin") and isinstance(v, (str, int, float)):
            if classify_status(v) != "unknown":
                return str(v), str(k)
    return None, None


def _one_outline_item(it):
    tx = pick_text(it) or ""
    raw, key = pick_status(it)
    if raw is not None:
        return tx, raw, "field:" + key
    st, src = status_from_text(tx)
    return tx, src, "text"


def outline_items(val):
    """Return (text, raw_status, detected_from) without splitting one item apart."""
    if isinstance(val, dict):
        # A dict with a text/content field is one outline item, not a mapping.
        if pick_text(val) is not None and any(
                norm(k) in {norm(x) for x in TEXT_KEYS} or "text" in norm(k) or "content" in norm(k)
                for k in val):
            return [_one_outline_item(val)]
        out = []
        for k, v in val.items():
            if isinstance(v, (dict, list)):
                out.extend(outline_items(v))
            elif isinstance(v, (str, int, float)):
                tx = str(v)
                st, src = status_from_text(tx)
                out.append((tx, src, "text"))
        return out
    if isinstance(val, list):
        out = []
        for it in val:
            if isinstance(it, dict):
                out.append(_one_outline_item(it))
            elif isinstance(it, list):
                out.extend(outline_items(it))
            elif isinstance(it, (str, int, float)):
                tx = str(it)
                st, src = status_from_text(tx)
                out.append((tx, src, "text"))
        return out
    if isinstance(val, (str, int, float)):
        tx = str(val)
        st, src = status_from_text(tx)
        return [(tx, src, "text")]
    return []


def _num(s):
    try:
        return int(str(s).replace(",", ""))
    except Exception:
        return None


def parse_requirements(lines):
    joined = "\n".join(lines)
    req = {"min_chars": None, "max_chars": None, "language": None, "word_window": None,
           "unit": None}
    unit_re = r"(字|词|words?|characters?|chars?)"
    num_re = r"(\d[\d,]{1,6})"
    patterns = [
        num_re + r"\s*(?:-|–|—|~|～|至|到|to)\s*" + num_re + r"\s*(?:个)?\s*" + unit_re,
        r"between\s+" + num_re + r"\s+and\s+" + num_re + r"\s*" + unit_re,
    ]
    for pat in patterns:
        m = re.search(pat, joined, re.I)
        if m:
            a, b = _num(m.group(1)), _num(m.group(2))
            if a is not None and b is not None:
                req["min_chars"], req["max_chars"] = min(a, b), max(a, b)
                req["word_window"] = [min(a, b), max(a, b)]
                req["unit"] = "words" if re.search(r"words?|词", m.group(3), re.I) else "chars"
                break

    # Structured keys such as min_words=800 / 最多字数=1200 are inspected with
    # their key names, not just their scalar values.
    for line in lines:
        if "=" not in line:
            continue
        key, val = line.rsplit("=", 1)
        nk = norm(key)
        n = _num(re.search(r"\d[\d,]*", str(val)).group(0)) if re.search(r"\d[\d,]*", str(val)) else None
        if n is None:
            continue
        is_min = any(t in nk for t in ("min", "最少", "至少", "不少于", "下限"))
        is_max = any(t in nk for t in ("max", "最多", "至多", "不超过", "上限"))
        if is_min:
            req["min_chars"] = n
        if is_max:
            req["max_chars"] = n
        if is_min or is_max:
            if any(t in nk for t in ("word", "词")):
                req["unit"] = "words"
            elif any(t in nk for t in ("char", "字")):
                req["unit"] = "chars"
    if req["min_chars"] is not None and req["max_chars"] is not None:
        req["word_window"] = sorted([req["min_chars"], req["max_chars"]])

    if req["min_chars"] is None:
        m = re.search(r"(?:至少|不少于|不小于|≥|>=|at least|no less than)\s*" + num_re + r"\s*(?:个)?\s*" + unit_re,
                      joined, re.I)
        if m:
            req["min_chars"] = _num(m.group(1))
            req["unit"] = "words" if re.search(r"words?|词", m.group(2), re.I) else "chars"
    if req["max_chars"] is None:
        m = re.search(r"(?:不超过|至多|最多|不多于|≤|<=|under|at most)\s*" + num_re + r"\s*(?:个)?\s*" + unit_re,
                      joined, re.I)
        if m:
            req["max_chars"] = _num(m.group(1))
            req["unit"] = "words" if re.search(r"words?|词", m.group(2), re.I) else "chars"

    if re.search(r"中文|汉语|简体|chinese|\bzh\b", joined, re.I) and not re.search(r"英文|英语|english", joined, re.I):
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


def write_json(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with io.open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--out", default="work/digest.json")
    args = ap.parse_args(argv)

    warnings, fatal = [], []
    primary = None
    materials = []
    if os.path.isdir(args.input):
        present = [n for n in ("case.json", "input.json", "case_input.json", "task.json")
                   if os.path.isfile(os.path.join(args.input, n))]
        if present:
            primary = os.path.join(args.input, present[0])
            if len(present) > 1:
                warnings.append("multiple primary JSON names found; using %s only; ignored: %s"
                                % (present[0], ", ".join(present[1:])))
        else:
            hits = sorted(glob.glob(os.path.join(args.input, "*.json")))
            if hits:
                primary = hits[0]
                if len(hits) > 1:
                    warnings.append("multiple JSON files; using %s as primary" % os.path.basename(primary))
        for sub in ("materials", "材料", "docs"):
            d = os.path.join(args.input, sub)
            if os.path.isdir(d):
                for root, _dirs, files in os.walk(d):
                    for fn in sorted(files):
                        materials.append(os.path.join(root, fn))
    elif os.path.isfile(args.input):
        primary = args.input
    else:
        fatal.append("input path does not exist: %s" % args.input)

    outline, facts, req_lines, locked, other, source_files = [], [], [], [], [], []
    case_id = None

    def process_node(key, value, path):
        nonlocal case_id
        nk = norm(key)
        p = path + (str(key),)
        if has(nk, OUTLINE_TOKENS):
            for tx, raw, src in outline_items(value):
                st = classify_status(raw) if raw is not None else status_from_text(tx)[0]
                outline.append({"text": tx, "raw_status": raw, "status": st, "detected_from": src,
                                "path": " / ".join(p)})
        elif has(nk, REQ_TOKENS):
            for lp, lk, leaf in walk(value, p):
                if isinstance(leaf, (str, int, float)):
                    req_lines.append("%s=%s" % (lk, leaf))
                    req_lines.append(str(leaf))
        elif has(nk, LOCK_TOKENS):
            locked.append({"key": " / ".join(p), "value": value})
        elif has(nk, RECORD_TOKENS):
            for lp, _lk, leaf in walk(value, p):
                if isinstance(leaf, (str, int, float)) and str(leaf).strip():
                    facts.append({"path": " / ".join(lp), "text": str(leaf)})
        elif nk in ID_KEYS and isinstance(value, (str, int)):
            if case_id is None:
                case_id = str(value)
        elif isinstance(value, dict):
            for k, v in value.items():
                process_node(k, v, p)
        elif isinstance(value, list):
            for i, v in enumerate(value):
                process_node("[%d]" % i, v, p)
        elif isinstance(value, (str, int, float)) and str(value).strip():
            other.append({"path": " / ".join(p), "text": str(value)})

    if primary:
        data, _enc = load_json(primary)
        if data is None:
            fatal.append("cannot parse primary JSON: %s" % primary)
        else:
            source_files.append(primary)
            if isinstance(data, dict):
                for k, v in data.items():
                    process_node(k, v, ())
            else:
                process_node("root", data, ())

    for p in materials:
        source_files.append(p)
        if p.lower().endswith((".md", ".txt")):
            try:
                with io.open(p, "r", encoding="utf-8", errors="replace") as f:
                    txt = f.read()
            except Exception as e:
                warnings.append("cannot read material %s: %s" % (p, e))
                continue
            if any(t in norm(os.path.basename(p)) for t in ("material", "材料", "record", "记录")):
                facts.append({"path": os.path.relpath(p, args.input), "text": txt, "len": len(txt)})
            else:
                other.append({"path": os.path.relpath(p, args.input), "text": txt})
        elif p.lower().endswith(".json"):
            data, _enc = load_json(p)
            if data is None:
                warnings.append("cannot parse material JSON: %s" % p)
            else:
                # Material JSON is evidence, not another case definition.
                for lp, _lk, leaf in walk(data, (os.path.basename(p),)):
                    if isinstance(leaf, (str, int, float)) and str(leaf).strip():
                        facts.append({"path": " / ".join(lp), "text": str(leaf)})
        else:
            other.append({"path": os.path.relpath(p, args.input), "text": "[binary material: %s]" % p})

    if not outline:
        warnings.append("no outline field recognised; inspect `other` before drafting")
    if not facts:
        warnings.append("no research-record field recognised; inspect `other` before drafting")
    unknown_n = sum(1 for it in outline if it["status"] == "unknown")
    if unknown_n:
        warnings.append("%d outline item(s) have missing/unrecognised status; do not treat as confirmed or automatically add a new doubt" % unknown_n)

    req = parse_requirements(req_lines)
    if not req_lines:
        warnings.append("no requirement field recognised; style/word limits unknown")
    elif req["word_window"] is None and req["max_chars"] is None and req["min_chars"] is None:
        warnings.append("requirement text has no detectable word-count range")

    digest = {"case_id": case_id, "source_files": source_files, "outline": outline, "facts": facts,
              "requirements": {"parsed": req, "raw": req_lines}, "locked": locked, "other": other,
              "warnings": warnings, "fatal_errors": fatal}
    write_json(args.out, digest)

    summary = {"ok": not fatal, "case_id": case_id,
               "files": [os.path.basename(x) for x in source_files], "n_outline": len(outline),
               "outline_status": {s: sum(1 for it in outline if it["status"] == s)
                                  for s in ("confirmed", "to_verify", "recommendation", "unknown")},
               "n_facts": len(facts), "requirements": req, "n_locked": len(locked),
               "n_other": len(other), "warnings": warnings[:12], "fatal_errors": fatal, "out": args.out}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 1 if fatal else 0


if __name__ == "__main__":
    sys.exit(main())

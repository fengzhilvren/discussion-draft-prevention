#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_draft.py -- read-back checks on a drafted discussion section.

Usage:
    python scripts/check_draft.py --draft /app/work/draft.txt --digest /app/work/digest.json
                                  [--min-chars 800 --max-chars 1200] [--json]

Checks (all are hints to be verified against the source materials, never an
automatic rewrite instruction):
  1. length: CJK characters + English word tokens against the word window in
     the requirement text (or --min-chars / --max-chars)
  2. defensive phrases that need a source line (cannot be there without one)
  3. numbers from the research record that do not appear in the draft
  4. negative results reported in the record and whether the draft mentions them
  5. limitation words in the record vs. the draft
  6. outline items marked to_verify: flag if the draft turns them into defects
"""
import argparse
import io
import json
import re
import sys

BANNED = [
    # unsupported doubts / unsupported concessions (never right without a source line)
    "不能排除", "无法排除", "不排除", "可能存在", "可能受", "多种因素", "其他因素", "残余混杂",
    "混杂因素", "尚不能", "仍需进一步", "需要更多研究", "需要进一步验证", "仍待",
    "仍需深入", "仍需谨慎", "谨慎解读", "尚存在一定局限", "存在一定局限", "具有一定局限",
    "样本量偏小", "样本量较小", "样本量有限", "时间有限", "资源有限", "受限于时间",
    "由于样本", "由于时间", "由于资源",
    # filler / boilerplate
    "值得注意的是", "综上所述", "不难看出", "众所周知", "需要强调的是", "值得一提的是",
    "由此可见", "总而言之", "换言之",
    # English
    "it cannot be excluded", "cannot exclude", "cannot be ruled out", "it should be noted",
    "it is worth noting", "may be affected by other", "larger sample",
    "cautious interpretation", "in summary", "taken together",
]

# allowed only when the outline really contains a to_verify item (these are the
# recommended wording for a to_verify sentence)
TO_VERIFY_PHRASES = ["尚不清楚", "尚不明确", "尚待核实", "尚需进一步", "有待进一步", "有待后续",
                     "有待核实", "有待验证", "尚待检验", "remains unclear", "remains unknown",
                     "needs to be verified", "further verification", "to be verified"]

NEG_TOKENS = ["阴性", "未观察到", "未发现", "未见", "无显著", "无差异", "未显著", "未检测到",
              "not significant", "no significant", "did not", "no difference", "failed to"]
NEG_DRAFT = ["未", "无", "没有", "不", "no ", "not ", "fail"]
DEFECT_WORDS = ["缺陷", "局限", "不足", "未测量", "未测量", "未考虑", "未能考虑", "没能",
                "无法评估", "无法排除", "未纳入", "未能纳入", "本研究未"]


def read_text(path):
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            with io.open(path, "r", encoding=enc) as f:
                return f.read(), enc
        except UnicodeDecodeError:
            continue
    with io.open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read(), "utf-8(replace)"


def count_chars(text):
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    words = len(re.findall(r"[A-Za-z]+(?:[-'][A-Za-z]+)*", text))
    nospace = len(re.sub(r"\s+", "", text))
    return {"cjk": cjk, "english_words": words, "count_for_range": cjk + words,
            "nospace": nospace, "chars": len(text)}


def context_of(text, phrase, width=24):
    out = []
    for m in re.finditer(re.escape(phrase), text, re.I):
        a = max(0, m.start() - width)
        b = min(len(text), m.end() + width)
        out.append(text[a:b].replace("\n", " "))
        if len(out) >= 3:
            break
    return out


def numbers_in(text):
    toks = re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?:\s*[%％])?", text)
    seen, out = set(), []
    for t in toks:
        k = t.replace(" ", "")
        if k not in seen:
            seen.add(k)
            out.append(k)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--draft", required=True)
    ap.add_argument("--digest", default=None)
    ap.add_argument("--min-chars", type=int, default=None)
    ap.add_argument("--max-chars", type=int, default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    text, enc = read_text(args.draft)
    counts = count_chars(text)
    digest = {}
    if args.digest:
        try:
            with io.open(args.digest, "r", encoding="utf-8-sig") as f:
                digest = json.load(f)
        except Exception as e:
            print("warning: cannot read digest: %s" % e)

    parsed = (digest.get("requirements") or {}).get("parsed") or {}
    lo = args.min_chars if args.min_chars is not None else parsed.get("min_chars")
    hi = args.max_chars if args.max_chars is not None else parsed.get("max_chars")
    c = counts["count_for_range"]
    if lo is not None and hi is not None:
        in_range = lo <= c <= hi
    elif lo is not None:
        in_range = c >= lo
    elif hi is not None:
        in_range = c <= hi
    else:
        in_range = None

    hits = []
    for ph in BANNED:
        if ph.lower() in text.lower():
            hits.append({"phrase": ph, "count": text.lower().count(ph.lower()),
                         "contexts": context_of(text, ph)})

    to_verify = [it for it in digest.get("outline", []) if it.get("status") == "to_verify"]
    tv_hits = []
    for ph in TO_VERIFY_PHRASES:
        if ph.lower() in text.lower():
            tv_hits.append({"phrase": ph, "count": text.lower().count(ph.lower()),
                            "contexts": context_of(text, ph)})
    # to_verify wording is only legitimate when the outline really has such items
    unsupported_to_verify = [] if to_verify else tv_hits

    facts_text = " \n ".join(str(f.get("text", "")) + " " + str(f.get("path", ""))
                             for f in digest.get("facts", []))
    other_text = " \n ".join(str(f.get("text", "")) for f in digest.get("other", []))
    src = facts_text + "\n" + other_text

    missing_numbers = []
    for tok in numbers_in(facts_text):
        core = tok.replace("%", "").replace("％", "")
        if len(core) < 1:
            continue
        if core not in text and tok not in text:
            missing_numbers.append(tok)

    neg_in_src = any(t.lower() in src.lower() for t in NEG_TOKENS)
    neg_in_draft = any(t.lower() in text.lower() for t in NEG_DRAFT)
    neg_ok = None if not neg_in_src else bool(neg_in_draft)

    limit_words = [w for w in ("局限", "限制", "不足", "不能外推", "外推", "单中心", "观察性",
                               "回顾性", "横断面", "样本量", "随访", "局限", "limitation",
                               "limitations", "generaliz")
                   if w.lower() in src.lower()]
    limit_in_draft = [w for w in limit_words if w.lower() in text.lower()]

    to_verify = [it for it in digest.get("outline", []) if it.get("status") == "to_verify"]
    defect_hits = []
    if to_verify:
        for w in DEFECT_WORDS:
            if w in text:
                defect_hits.append({"word": w, "contexts": context_of(text, w)})

    report = {
        "draft": args.draft,
        "encoding": enc,
        "counts": counts,
        "requirement": {"min": lo, "max": hi, "in_range": in_range},
        "banned_hits": hits,
        "missing_numbers": missing_numbers[:60],
        "negative_result": {"in_record": neg_in_src, "in_draft": bool(neg_in_draft), "ok": neg_ok},
        "limitation_words_in_record": limit_words,
        "limitation_words_in_draft": limit_in_draft,
        "to_verify_items": len(to_verify),
        "to_verify_wording": tv_hits,
        "unsupported_to_verify": unsupported_to_verify,
        "defect_words_found": defect_hits,
        "n_facts": len(digest.get("facts", [])),
        "n_outline": len(digest.get("outline", [])),
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

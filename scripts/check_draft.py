#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_draft.py -- source-linked read-back checks for a discussion draft.

Usage:
    python scripts/check_draft.py --draft /app/work/draft.txt --digest /app/work/digest.json
                                  [--min-chars 800 --max-chars 1200] [--json]
    # optional final contract check:
    python scripts/check_draft.py --draft /app/work/draft.txt --digest /app/work/digest.json \
                                  --result /app/output/result.json

Every finding is a review hint, not an automatic deletion/rewrite instruction.
Source-supported limitations and locked text must not be removed to silence a
warning.  Fatal file/JSON errors return exit code 2; ordinary findings return 0.
"""
import argparse
import io
import json
import os
import re
import sys

BANNED = [
    "不能排除", "无法排除", "不排除", "可能存在", "可能受", "多种因素", "其他因素", "残余混杂",
    "混杂因素", "尚不能", "仍需进一步", "需要更多研究", "需要进一步验证", "仍待",
    "仍需深入", "仍需谨慎", "谨慎解读", "尚存在一定局限", "存在一定局限", "具有一定局限",
    "样本量偏小", "样本量较小", "样本量有限", "时间有限", "资源有限", "受限于时间",
    "由于样本", "由于时间", "由于资源",
    "it cannot be excluded", "cannot exclude", "cannot be ruled out",
    "may be affected by other", "larger sample", "cautious interpretation",
]
TO_VERIFY_PHRASES = ["尚不清楚", "尚不明确", "尚待核实", "尚需进一步", "有待进一步", "有待后续",
                     "有待核实", "有待验证", "尚待检验", "remains unclear", "remains unknown",
                     "needs to be verified", "further verification", "to be verified"]
NEG_TOKENS = ["阴性", "未观察到", "未发现", "未见", "无显著", "无差异", "未显著", "未检测到",
              "未显示", "差异无统计学意义", "无统计学意义", "不显著", "not significant",
              "no significant", "did not", "didn't", "does not", "no difference", "no improvement",
              "failed to", "not improve"]
DEFECT_WORDS = ["缺陷", "局限", "不足", "未测量", "未考虑", "未能考虑", "无法评估", "无法排除",
                "未纳入", "未能纳入", "本研究未"]
LIMIT_TOKENS = ["局限", "限制", "不足", "外推", "单中心", "观察性", "回顾性", "横断面",
                "非随机", "未设随机", "样本量", "随访", "limitation", "generaliz", "single-centre",
                "single-center", "observational", "retrospective", "cross-sectional", "non-random"]
STOP_TOKENS = {"本研究", "研究", "结果", "显示", "表明", "这一", "这些", "是否", "目前", "后续",
               "可以", "进行", "有关", "主要", "以上", "结论", "the", "and", "that", "this",
               "with", "from", "were", "was", "are", "for", "our", "study", "results"}
NUM_RE = re.compile(r"(?<![A-Za-z0-9.])[-+]?\d+(?:\.\d+)?(?:\s*[%％])?(?![A-Za-z0-9.])")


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
    return {"cjk": cjk, "english_words": words, "count_for_range": cjk + words,
            "nospace": len(re.sub(r"\s+", "", text)), "chars": len(text)}


def sentences(text):
    parts = re.split(r"(?<=[。！？；!?])\s*|\n+|(?<=[.!?])\s+(?=[A-Z])", text)
    return [p.strip() for p in parts if p and p.strip()]


def context_of(text, phrase, width=24):
    out = []
    for m in re.finditer(re.escape(phrase), text, re.I):
        out.append(text[max(0, m.start() - width):min(len(text), m.end() + width)].replace("\n", " "))
        if len(out) >= 3:
            break
    return out


def canon_num(tok):
    return re.sub(r"\s+", "", tok).replace("％", "%")


def numbers_in(text):
    seen, out = set(), []
    for m in NUM_RE.finditer(str(text)):
        tok = canon_num(m.group(0))
        if tok not in seen:
            seen.add(tok)
            out.append(tok)
    return out


def content_tokens(text):
    toks = set()
    for w in re.findall(r"[A-Za-z]+(?:[-'][A-Za-z]+)*", str(text).lower()):
        if len(w) >= 3 and w not in STOP_TOKENS:
            toks.add(w)
    for run in re.findall(r"[\u4e00-\u9fff]+", str(text)):
        if 2 <= len(run) <= 6 and run not in STOP_TOKENS:
            toks.add(run)
        for i in range(len(run) - 1):
            bg = run[i:i + 2]
            if bg not in STOP_TOKENS:
                toks.add(bg)
    return toks


def shared(a, b):
    return sorted(content_tokens(a) & content_tokens(b))


def flatten_locked(value, key=""):
    """Return probable literal locked strings; numeric locators are not literals."""
    out = []
    if isinstance(value, dict):
        # Prefer explicit text fields, but also inspect the rest for wrappers.
        for k, v in value.items():
            out.extend(flatten_locked(v, str(k)))
    elif isinstance(value, list):
        for v in value:
            out.extend(flatten_locked(v, key))
    elif isinstance(value, str):
        s = value.strip()
        if len(s) >= 4 and not re.fullmatch(r"[\d\s,;，；\-–—]+", s):
            out.append({"key": key, "text": value})
    return out


def sentence_number_matches(sentence, expected):
    have = set(numbers_in(sentence))
    return [x for x in expected if x in have]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--draft", required=True)
    ap.add_argument("--digest", default=None)
    ap.add_argument("--result", default=None, help="optional result.json contract check")
    ap.add_argument("--min-chars", type=int, default=None)
    ap.add_argument("--max-chars", type=int, default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    fatal = []
    try:
        text, enc = read_text(args.draft)
        if not os.path.isfile(args.draft):
            raise OSError("draft does not exist")
    except Exception as e:
        print(json.dumps({"ok": False, "fatal_errors": ["cannot read draft: %s" % e]}, ensure_ascii=False))
        return 2

    digest = {}
    if args.digest:
        try:
            with io.open(args.digest, "r", encoding="utf-8-sig") as f:
                digest = json.load(f)
            if not isinstance(digest, dict):
                raise ValueError("digest is not an object")
        except Exception as e:
            fatal.append("cannot read digest: %s" % e)
    if fatal:
        print(json.dumps({"ok": False, "fatal_errors": fatal}, ensure_ascii=False))
        return 2

    counts = count_chars(text)
    parsed = (digest.get("requirements") or {}).get("parsed") or {}
    lo = args.min_chars if args.min_chars is not None else parsed.get("min_chars")
    hi = args.max_chars if args.max_chars is not None else parsed.get("max_chars")
    unit = parsed.get("unit")
    c = counts["english_words"] if unit == "words" and parsed.get("language") == "en" else counts["count_for_range"]
    in_range = (lo <= c <= hi) if lo is not None and hi is not None else (
        c >= lo if lo is not None else (c <= hi if hi is not None else None))

    facts = digest.get("facts", [])
    outline = digest.get("outline", [])
    locked_values = []
    for x in digest.get("locked", []):
        locked_values.extend(flatten_locked(x.get("value"), x.get("key", "")))
    confirmed_text = " \n ".join(str(x.get("text", "")) for x in outline if x.get("status") == "confirmed")
    source_text = " \n ".join([str(f.get("text", "")) for f in facts] + [confirmed_text] +
                              [x["text"] for x in locked_values]).lower()
    sents = sentences(text)

    hits = []
    for ph in BANNED:
        if ph.lower() in text.lower():
            supported = ph.lower() in source_text
            hits.append({"phrase": ph, "count": text.lower().count(ph.lower()),
                         "source_supported": supported,
                         "action": "verify the source and keep if supported; do not delete a real limitation or locked text"
                         if supported else "no matching source phrase detected; review whether this adds an unsupported doubt",
                         "contexts": context_of(text, ph)})

    draft_nums = set(numbers_in(text))
    number_checks = []
    for f in facts:
        ftext = str(f.get("text", ""))
        for tok in numbers_in(ftext):
            number_checks.append({"value": tok, "present": tok in draft_nums,
                                  "source": f.get("path"), "quote": ftext[:180]})
    missing_number_items = [x for x in number_checks if not x["present"]]

    negative_checks = []
    for f in facts:
        ftext = str(f.get("text", ""))
        # Check each negative clause independently; a result field may contain
        # both a positive main result and a negative secondary result.
        clauses = [c.strip() for c in re.split(r"(?<=[。；;])\s*|\n+", ftext) if c.strip()]
        for clause in clauses:
            if not any(t.lower() in clause.lower() for t in NEG_TOKENS):
                continue
            expected_nums = numbers_in(clause)
            best = None
            for s in sents:
                if not any(t.lower() in s.lower() for t in NEG_TOKENS):
                    continue
                matched_nums = sentence_number_matches(s, expected_nums)
                overlap = shared(clause, s)
                num_ok = all(n in matched_nums for n in expected_nums) if expected_nums else True
                covered = num_ok and (bool(overlap) or bool(expected_nums))
                score = len(matched_nums) * 10 + len(overlap)
                if best is None or score > best[0]:
                    best = (score, s, covered, matched_nums, overlap)
            negative_checks.append({"source": f.get("path"), "record": clause[:220],
                                    "covered_by_heuristic": bool(best and best[2]),
                                    "matched_sentence": best[1] if best else None,
                                    "matched_numbers": best[3] if best else [],
                                    "shared_terms": best[4][:16] if best else []})

    limitation_checks = []
    for f in facts:
        ftext = str(f.get("text", ""))
        path = str(f.get("path", ""))
        is_limit = any(t in path for t in ("限制", "局限", "limitation")) or \
            any(t.lower() in ftext.lower() for t in LIMIT_TOKENS)
        if not is_limit:
            continue
        expected_nums = numbers_in(ftext)
        best = None
        for s in sents:
            overlap = shared(ftext, s)
            matched_nums = sentence_number_matches(s, expected_nums)
            num_ok = all(n in matched_nums for n in expected_nums) if expected_nums else True
            covered = num_ok and bool(overlap)
            score = len(matched_nums) * 10 + len(overlap)
            if best is None or score > best[0]:
                best = (score, s, covered, matched_nums, overlap)
        limitation_checks.append({"source": path, "record": ftext[:220],
                                  "covered_by_heuristic": bool(best and best[2]),
                                  "matched_sentence": best[1] if best else None,
                                  "shared_terms": best[4][:16] if best else []})

    locked_checks = [{"key": x["key"], "text": x["text"][:220], "verbatim_present": x["text"] in text}
                     for x in locked_values]

    # Only explicit to_verify items require a question sentence.  Unknown status
    # is reported by read_case.py and must not automatically add a new doubt.
    to_verify = [it for it in outline if it.get("status") == "to_verify"]
    tv_checks = []
    for it in to_verify:
        best = None
        for s in sents:
            overlap = shared(str(it.get("text", "")), s)
            has_tv = any(ph.lower() in s.lower() for ph in TO_VERIFY_PHRASES)
            score = len(overlap) + (10 if has_tv else 0)
            if overlap and (best is None or score > best[0]):
                best = (score, s, has_tv, overlap)
        tv_checks.append({"text": it.get("text"), "raw_status": it.get("raw_status"),
                          "covered_by_heuristic": bool(best and best[2]),
                          "matched_sentence": best[1] if best else None,
                          "shared_terms": best[3][:16] if best else []})

    tv_wording_sentences = [s for s in sents if any(ph.lower() in s.lower() for ph in TO_VERIFY_PHRASES)]
    unsupported_to_verify = []
    for s in tv_wording_sentences:
        if not any(shared(str(it.get("text", "")), s) for it in to_verify):
            unsupported_to_verify.append(s)

    defect_hits = []
    for it in to_verify:
        for s in sents:
            overlap = shared(str(it.get("text", "")), s)
            if not overlap:
                continue
            for w in DEFECT_WORDS:
                if w in s:
                    # A source-backed limitation with the same content is not a
                    # defect invented from a to_verify outline item.
                    source_backed = any(w in str(f.get("text", "")) and shared(str(f.get("text", "")), s)
                                        for f in facts)
                    if not source_backed:
                        defect_hits.append({"outline": it.get("text"), "word": w,
                                            "sentence": s, "shared_terms": overlap[:12]})

    report = {
        "ok": True,
        "draft": args.draft,
        "encoding": enc,
        "counts": counts,
        "requirement": {"min": lo, "max": hi, "unit": unit, "count_used": c, "in_range": in_range},
        "banned_hits": hits,
        "number_checks": number_checks,
        "missing_number_items": missing_number_items,
        "negative_results": negative_checks,
        "limitation_items": limitation_checks,
        "missing_limitation_items": [x for x in limitation_checks if not x["covered_by_heuristic"]],
        "locked_checks": locked_checks,
        "missing_locked": [x for x in locked_checks if not x["verbatim_present"]],
        "to_verify_items": tv_checks,
        "unsupported_to_verify": unsupported_to_verify,
        "defect_words_found": defect_hits,
        "n_facts": len(facts),
        "n_outline": len(outline),
        "note": "Heuristics only. Verify against sources; never delete a supported limitation, negative result or locked string to silence a warning.",
    }

    if args.result:
        contract = {"path": args.result, "errors": []}
        try:
            with io.open(args.result, "r", encoding="utf-8-sig") as f:
                res = json.load(f)
            if not res.get("case_id"):
                contract["errors"].append("missing case_id")
            rt = (res.get("result") or {}).get("text")
            if rt != text.strip():
                contract["errors"].append("result.text is not identical to draft text")
            if res.get("status") not in ("complete", "partial"):
                contract["errors"].append("status must be complete or partial")
            if not isinstance(res.get("uncertainties"), list):
                contract["errors"].append("uncertainties must be a list")
            if res.get("status") == "partial" and not res.get("uncertainties"):
                contract["errors"].append("partial status requires uncertainties")
            ev = res.get("evidence")
            if not isinstance(ev, list):
                contract["errors"].append("evidence must be a list")
                ev = []
            for i, item in enumerate(ev):
                for k in ("id", "span", "source", "status"):
                    if not item.get(k):
                        contract["errors"].append("evidence[%d] missing %s" % (i, k))
                if item.get("span") and item["span"] not in text:
                    contract["errors"].append("evidence[%d].span not found verbatim in draft" % i)
                if item.get("status") not in ("confirmed", "to_verify", "limitation", "negative", "recommendation"):
                    contract["errors"].append("evidence[%d] invalid status" % i)
        except Exception as e:
            contract["errors"].append("cannot read result JSON: %s" % e)
        contract["ok"] = not contract["errors"]
        report["result_contract"] = contract

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        # Default output is deliberately small: only actionable review items.
        # Full passing checks and source excerpts are available with --json.
        compact = {
            "ok": True,
            "length": report["requirement"],
            "unsupported_defensive_hits": [
                {"phrase": x["phrase"], "context": (x["contexts"] or [""])[0]}
                for x in hits if not x["source_supported"]
            ][:10],
            "source_supported_hits_kept_for_review": sum(1 for x in hits if x["source_supported"]),
            "missing_numbers": [{"value": x["value"], "source": x["source"]}
                                for x in missing_number_items][:12],
            "negative_results_to_review": [{"source": x["source"], "record": x["record"]}
                                           for x in negative_checks if not x["covered_by_heuristic"]][:6],
            "limitations_to_review": [{"source": x["source"], "record": x["record"]}
                                      for x in limitation_checks if not x["covered_by_heuristic"]][:6],
            "to_verify_to_review": [{"text": x["text"]} for x in tv_checks
                                    if not x["covered_by_heuristic"]][:6],
            "unsupported_to_verify": unsupported_to_verify[:4],
            "possible_defects": [{"word": x["word"], "sentence": x["sentence"]}
                                 for x in defect_hits][:5],
            "missing_locked": [{"key": x["key"], "text": x["text"]}
                               for x in locked_checks if not x["verbatim_present"]][:6],
            "note": "Review against sources; do not delete supported limitations, negative results or locked text to clear warnings.",
        }
        if "result_contract" in report:
            compact["result_contract_errors"] = report["result_contract"]["errors"]
        print(json.dumps(compact, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

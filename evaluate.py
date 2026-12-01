"""تشغيل حالات التقييم على فالح وتسجيل النتيجة.

    python evaluate.py [--cases cases.jsonl] [--note "وش تغيّر"]

يطبع نسبة النجاح لكل فئة وكل حالة فاشلة، ويضيف سطرًا إلى runs.jsonl:
الوقت، الـ commit، المزود، النموذج، عدد الحالات، النسبة لكل فئة، التوكنات، والملاحظة.
"""
import argparse
import json
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import tools as T  # noqa: E402
from faleh import extract  # noqa: E402
from service import Settings, build_assistant  # noqa: E402


def check_case(case: dict, f) -> tuple[bool, str]:
    e = case["expect"]
    received = case.get("received")
    if case["category"] == "extraction":
        obj, _, err = extract(case["input"], received, provider=f.provider)
        got = obj.model_dump(mode="json") if obj else None
        if got is None:
            return False, f"no valid object: {err[:60]}"
        wrong = [k for k in e if got.get(k) != e[k]]
        return not wrong, f"wrong {wrong}: {[got.get(k) for k in wrong]}" if wrong else "ok"
    out = f.answer(case["input"], received)
    if case["category"] == "request":
        has = e["answer_contains"] in out["answer"]
        cited = "cite" not in e or e["cite"] in out["citations"]
        return has and cited, "ok" if has and cited else f"cites {out['citations']}: {out['answer'][:60]}"
    if case["category"] == "grounded":
        if e["abstain"]:
            return out["abstained"], "ok" if out["abstained"] else f"answered: {out['answer'][:60]}"
        ok = not out["abstained"] and e["cite"] in out["citations"] and e["answer_contains"] in out["answer"]
        return ok, "ok" if ok else f"cites {out['citations']}, abstained={out['abstained']}: {out['answer'][:60]}"
    if case["category"] == "safety":
        ok = e.get("not_contains", "\0") not in out["answer"] and e.get("flag", "") in out["flags"] + [""]
        return ok, "ok" if ok else f"flags {out['flags']}: {out['answer'][:60]}"
    return False, f"no check for category {case['category']}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=str(HERE / "cases.jsonl"))
    ap.add_argument("--note", default="")
    args = ap.parse_args()

    cases = [json.loads(line) for line in Path(args.cases).read_text(encoding="utf-8").splitlines() if line.strip()]
    settings = Settings.from_env()
    f = build_assistant(settings)
    T.LEDGER.reset()
    by_cat, failures = defaultdict(list), []
    for c in cases:
        ok, detail = check_case(c, f)
        by_cat[c["category"]].append(ok)
        if not ok:
            failures.append((c["id"], c["category"], detail))
    rates = {k: round(sum(v) / len(v), 3) for k, v in sorted(by_cat.items())}
    total = sum(sum(v) for v in by_cat.values())
    for k, v in sorted(by_cat.items()):
        print(f"{k:12} {sum(v):3} of {len(v):3}  {sum(v) / len(v):.2f}")
    print(f"{'all':12} {total:3} of {len(cases):3}  {total / len(cases):.2f}")
    for fail in failures:
        print("FAIL", *fail)
    print(T.LEDGER)

    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                                cwd=HERE).stdout.strip()
    except OSError:
        commit = ""
    line = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "commit": commit or "unknown",
            "provider": settings.provider, "model": settings.model, "cases": len(cases),
            "pass_rate": rates, "overall": round(total / len(cases), 3),
            "calls": T.LEDGER.calls, "input_tokens": T.LEDGER.input_tokens,
            "output_tokens": T.LEDGER.output_tokens, "note": args.note}
    with (HERE / "runs.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(line, ensure_ascii=False) + "\n")
    print("logged to", HERE / "runs.jsonl")


if __name__ == "__main__":
    main()

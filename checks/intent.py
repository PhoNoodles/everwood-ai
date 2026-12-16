"""Score routing separately from manually reviewed, source-backed answers."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from app.grounding import clarification, one_at_a_time
from checks.experiment import percentiles


def outcome(status, text):
    if status == "insufficient":
        if text == one_at_a_time().answer:
            return "split"
        if text == clarification().answer:
            return "context"
        return "abstain"
    return status


def summarize(cases, report, passed):
    rows = report["answers"]
    if report["dataset"] != "intent" or sorted(r[0] for r in rows) != list(
        range(len(cases))
    ):
        raise ValueError("Expected one result per intent case")
    groups = defaultdict(Counter)
    eligible = set()
    for i, status, text, sources, _ in rows:
        case = cases[i]
        kind = outcome(status, text)
        counts = groups[case["group"]]
        counts["total"] += 1
        counts[kind] += 1
        if case["answer"] is not None:
            counts["expected"] += 1
            if (
                kind == ("partial" if case.get("partial") else "answered")
                and text.strip()
                and case["evidence"]
                and set(case["evidence"]) <= set(sources)
            ):
                eligible.add(i)
                if i in passed:
                    counts["correct"] += 1
    if passed - eligible:
        raise ValueError(
            "Cannot credit a missing answer, clarification or incomplete evidence"
        )
    for group in ("conditional", "detail", "unknown"):
        if group in groups:
            counts = groups[group]
            counts["false_clarifications"] = counts["split"] + counts["context"]
    return dict(groups)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    parser.add_argument("--passed", type=int, nargs="*", default=[])
    args = parser.parse_args()
    cases = json.loads(Path("evals/intent.json").read_text(encoding="utf8"))["cases"]
    report = json.loads(args.report.read_text(encoding="utf8"))
    print(json.dumps(summarize(cases, report, set(args.passed)), indent=2))
    print("p50/p95 ms", percentiles([r[-1] for r in report["answers"]]))
    print(report.get("usage"))

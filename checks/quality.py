"""Before/after grounding study on the blind set. Opt-in, local Ollama only.

One generated draft per question is judged by the original and the current
validator, so model randomness cannot explain a difference between the arms.
Reports hold synthetic text and stay in the ignored evals/results directory.
"""

import argparse
import asyncio
import hashlib
import json
import logging
import math
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from types import ModuleType

import httpx
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import LogLevel, Settings
from app.grounding import merchant_evidence, passages, review
from app.main import create_app
from app.providers.models import ModelError, Models
from app.providers.ollama import OllamaClient
from app.repositories.database import database
from app.repositories.retrieval import Hit
from app.worker import Worker
from checks.pdf import render
from checks.test_workflow import business, create, settings

BASELINE = "dc2d8939b4961e92719ee80793446d71f9a28a5c"
ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "evals/blind.json"
RESULTS = ROOT / "evals/results"
SUBSTANTIVE = ("answered", "partial")


def git(*args):
    return subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        check=True,
        cwd=ROOT,
        capture_output=True,
    ).stdout.decode("utf8")


def baseline_validator():
    """Load the validator as it was before this milestone, from Git history."""
    module = ModuleType("baseline_grounding")
    # Pydantic resolves annotations through sys.modules.
    sys.modules[module.__name__] = module
    source = git("show", f"{BASELINE}:app/grounding.py")
    exec(compile(source, module.__name__, "exec"), module.__dict__)  # noqa: S102
    return module


# Scoring


def flat(text):
    for curly, straight in {"\u2018": "'", "\u2019": "'"}.items():
        text = text.replace(curly, straight)
    return " ".join(text.split()).casefold()


def rate(hits, total):
    """Count, denominator and 95% Wilson interval."""
    if not total:
        return [hits, total, None, None]
    z, p = 1.96, hits / total
    middle = p + z * z / (2 * total)
    spread = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
    scale = 1 + z * z / total
    return [
        hits,
        total,
        round(max(0.0, (middle - spread) / scale), 4),
        round(min(1.0, (middle + spread) / scale), 4),
    ]


def grade_key(case, answer):
    return f"{case:02d}-{hashlib.sha256(flat(answer).encode()).hexdigest()[:12]}"


def grading_sheet(cases, reports, existing=None):
    """List each distinct answer once, without saying which arm produced it."""
    hashes = {r["dataset"]["sha256"] for r in reports}
    if existing:
        hashes.add(existing["dataset"])
    if len(hashes) != 1:
        raise ValueError("Reports and grades must use one dataset")
    grades = dict(existing["grades"]) if existing else {}
    for report in reports:
        for row in report["rows"]:
            for arm in (row["before"], row["after"]):
                if arm["status"] not in SUBSTANTIVE:
                    continue
                case = cases[row["case"]]
                grades.setdefault(
                    grade_key(row["case"], arm["answer"]),
                    {
                        "question": case["question"],
                        "reference": case["answer"],
                        "answer": arm["answer"],
                        "quotes": [c["quote"] for c in arm["citations"]],
                        "correct": None,
                        "unsupported": None,
                    },
                )
    return {"dataset": hashes.pop(), "grades": dict(sorted(grades.items()))}


def accurate(citation, evidence):
    """The quote must show, or be part of, a labelled passage on that page."""
    quote = flat(citation["quote"])
    return any(
        (citation["document"], citation["page"]) == (e["document"], e["page"])
        and (flat(e["text"]) in quote or quote in flat(e["text"]))
        for e in evidence
    )


def score(cases, report, sheet, arm):
    if sheet["dataset"] != report["dataset"]["sha256"]:
        raise ValueError("Grades belong to another dataset")
    counts = Counter()
    reasons, missed = Counter(), Counter()
    waiting = set()
    for row in report["rows"]:
        case, result = cases[row["case"]], row[arm]
        status = result["status"]
        answerable = case["answer"] is not None
        counts["answerable" if answerable else "unanswerable"] += 1
        counts["errors"] += status == "error"
        if status == "insufficient":
            counts["false_refusals" if answerable else "abstentions"] += 1
            counts["refused_with_evidence"] += answerable and row["retrieved"]
        if arm == "after" and row["reason"]:
            reasons[row["reason"]] += 1
            if answerable:
                missed[row["reason"]] += 1
        if status not in SUBSTANTIVE:
            continue
        counts["substantive"] += 1
        counts["citations"] += len(result["citations"])
        counts["accurate"] += sum(
            accurate(c, case["evidence"]) for c in result["citations"]
        )
        key = grade_key(row["case"], result["answer"])
        grade = sheet["grades"].get(key, {})
        if not all(type(grade.get(f)) is bool for f in ("correct", "unsupported")):
            waiting.add(key)
            continue
        counts["unsupported"] += grade["unsupported"]
        expected = "partial" if case.get("partial") else "answered"
        counts["correct"] += (
            answerable
            and status == expected
            and grade["correct"]
            and not grade["unsupported"]
        )
    if waiting:
        raise ValueError(f"{len(waiting)} answers still need a true/false grade")
    return {
        "correct_answers": rate(counts["correct"], counts["answerable"]),
        "false_refusals": rate(counts["false_refusals"], counts["answerable"]),
        "refused_with_evidence": counts["refused_with_evidence"],
        "unsupported_claims": rate(counts["unsupported"], counts["substantive"]),
        "citation_accuracy": rate(counts["accurate"], counts["citations"]),
        "correct_abstentions": rate(counts["abstentions"], counts["unanswerable"]),
        "errors": rate(counts["errors"], len(report["rows"])),
        "reasons": dict(reasons),
        "false_refusal_reasons": dict(missed),
    }


# Running


class Recorder(Models):
    """Keep the raw drafts that production deliberately discards."""

    draft = None

    async def answer(self, system, question):
        self.draft = None
        self.draft = [json.loads(question)["sources"], None]
        raw = await super().answer(system, question)
        self.draft[1] = raw
        return raw


class Reasons(logging.Handler):
    """Read refusal codes from the same log event that production writes."""

    last = None

    def emit(self, record):
        if getattr(record, "route", None) == "grounded_chat":
            self.last = record.refusal


def arm(answer, owners):
    return {
        "status": answer["status"],
        "answer": answer["answer"],
        "citations": [
            {
                "document": owners[str(s["version"])],
                "page": s["page"],
                "quote": s["quote"],
            }
            for s in answer["sources"]
        ],
    }


async def installed(client, url, names):
    response = await client.get(url + "/api/tags")
    response.raise_for_status()
    found = {m["name"]: m.get("digest") for m in response.json()["models"]}
    if missing := [n for n in names if n not in found]:
        raise RuntimeError("Install with ollama pull: " + ", ".join(missing))
    return {n: found[n] for n in names}


async def ingest(versions, models):
    config = settings("everwood_worker")
    async with database(config, "everwood_worker") as pool:
        worker = Worker(pool, models)
        for version in versions:
            for _ in range(100):
                if not await worker.step(version):
                    break


def run(
    tag,
    *,
    dataset=DATASET,
    sampling="fixed",
    k=4,
    model="qwen3.6:latest",
    embedding="all-minilm:latest",
    dimensions=384,
    url="http://127.0.0.1:11434",
    transport=None,
):
    if not tag.isalnum():
        raise ValueError("Use an alphanumeric run name")
    path = RESULTS / f"quality-{tag}.json"
    if path.exists():
        raise FileExistsError("Use a new run name")
    data = dataset.read_bytes()
    source = json.loads(data)
    baseline = baseline_validator()
    config = Settings(
        database_url=SecretStr(settings().database_url.get_secret_value()),
        hosted_synthetic=False,
        embedding_provider="ollama",
        embedding_model=embedding,
        dimensions=dimensions,
        generation_provider="ollama",
        ollama_model=model,
        ollama_base_url=url,
        embedding_rpm=6000,
        generation_rpm=6000,
        request_rpm=6000,
        # MiniLM reads about 256 tokens, so follow the documented window for it.
        chunk_chars=400,
        overlap_chars=60,
        batch_size=16,
        search_mode="semantic",
        top_k=k,
        cache_mode="off",
        single_flight=False,
        early_clarification=False,
        chat_deadline_seconds=180,
        storage_url=None,
        storage_key=None,
        storage_jwt=None,
        log_level=LogLevel.WARNING,
    )
    report = {
        "dataset": {
            "path": dataset.name,
            # Git may check the file out with CRLF on Windows.
            "sha256": hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest(),
        },
        "commit": git("rev-parse", "HEAD").strip(),
        "uncommitted_changes": bool(git("status", "--porcelain", "app").strip()),
        "baseline": BASELINE,
        "sampling": sampling,
        "settings": config.model_dump(
            mode="json",
            include={
                "embedding_model",
                "dimensions",
                "ollama_model",
                "ollama_num_ctx",
                "ollama_num_predict",
                "ollama_think",
                "chunk_chars",
                "overlap_chars",
                "search_mode",
                "top_k",
            },
        ),
        "rows": [],
    }
    reasons = Reasons()
    events = logging.getLogger("app.api.limits")
    with TestClient(
        create_app(config), backend_options={"loop_factory": asyncio.SelectorEventLoop}
    ) as api:
        previous = events.level, events.propagate
        events.setLevel(logging.INFO)
        events.propagate = False
        events.addHandler(reasons)
        client = httpx.AsyncClient(timeout=config.ollama_timeout, transport=transport)
        try:
            report["models"] = api.portal.call(
                installed, client, url, [model, embedding]
            )
            local = OllamaClient(
                base_url=url,
                model=model,
                client=client,
                num_ctx=config.ollama_num_ctx,
                num_predict=config.ollama_num_predict,
                keep_alive=config.ollama_keep_alive,
                think=config.ollama_think,
            )
            if sampling == "default":
                local.grounded_temperature = None
            models = Recorder(config, client, local)
            api.app.state.models = models
            evaluate(api, source, baseline, models, reasons, report)
        finally:
            events.removeHandler(reasons)
            events.setLevel(previous[0])
            events.propagate = previous[1]
            api.portal.call(client.aclose)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2), encoding="utf8")
    return path


def evaluate(api, source, baseline, models, reasons, report):
    tenants = {}
    owners = {}
    for document in source["documents"]:
        name = document["tenant"]
        if name not in tenants:
            admin, customer = business()
            tenants[name] = admin, customer, create(api, admin)
        admin, _, base = tenants[name]
        pdf = "pages" in document
        response = api.post(
            base + "/documents",
            params={"publish": True},
            headers={
                **admin,
                "Content-Type": "application/pdf" if pdf else "text/plain",
                "X-Filename": document["id"] + (".pdf" if pdf else ".txt"),
            },
            content=render(document["title"], document["pages"])
            if pdf
            else document["text"].encode(),
        )
        response.raise_for_status()
        owners[response.json()["version_id"]] = document["id"]
    api.portal.call(ingest, list(owners), models)
    for admin, _, base in tenants.values():
        rows = api.get(base + "/documents", headers=admin).json()
        if any(r["processing_status"] != "ready" for r in rows):
            raise RuntimeError("Ingestion failed")
    for i, case in enumerate(source["cases"]):
        _, customer, base = tenants[case["tenant"]]
        body = {"question": case["question"]}
        search = api.post(base + "/search", headers=customer, json=body)
        search.raise_for_status()
        hits = [Hit.model_validate(h) for h in search.json()]
        models.draft = reasons.last = None
        started = time.perf_counter()
        response = api.post(base + "/chat", headers=customer, json=body)
        elapsed = round(1000 * (time.perf_counter() - started), 1)
        failed = {"status": "error", "answer": "", "citations": []}
        after = failed if response.is_error else arm(response.json(), owners)
        before = after
        raw = None
        if models.draft and models.draft[1] is not None:
            sources, raw = models.draft
            used = merchant_evidence(case["question"], passages(hits))
            if [h.body for h in used] != [s["text"] for s in sources]:
                raise RuntimeError("Replay passages differ from the generated ones")
            before = replay(baseline.verify, raw, used, owners) or failed
            current = replay(lambda *a: review(*a).answer, raw, used, owners) or failed
            if current != after:
                raise RuntimeError("Replay differs from the public answer")
        report["rows"].append(
            {
                "case": i,
                "kind": case.get("kind"),
                "retrieved": bool(case["evidence"])
                and all(
                    any(
                        owners[str(h.version)] == e["document"]
                        and h.page == e["page"]
                        and flat(e["text"]) in flat(h.body)
                        for h in hits
                    )
                    for e in case["evidence"]
                ),
                "http_status": response.status_code,
                "reason": reasons.last,
                "before": before,
                "after": after,
                "elapsed_ms": elapsed,
                "draft": raw,
            }
        )
        print("Completed case", i, flush=True)


def replay(verify, raw, hits, owners):
    try:
        return arm(verify(raw, hits).model_dump(), owners)
    except ModelError:
        return None


def show(cases, report, sheet):
    print(f"commit {report['commit'][:7]}, sampling {report['sampling']}")
    scores = {a: score(cases, report, sheet, a) for a in ("before", "after")}
    print(f"{'measure':24}{'before':>28}{'after':>28}")
    for name, value in scores["before"].items():
        cells = [value, scores["after"][name]]
        if isinstance(value, list):
            cells = [
                f"{h}/{n}" + (f" ({low:.0%}-{high:.0%})" if n else "")
                for h, n, low, high in cells
            ]
        elif isinstance(value, dict):
            continue
        print(f"{name:24}{cells[0]!s:>28}{cells[1]!s:>28}")
    print("refusal reasons", scores["after"]["reasons"])
    print("false refusal reasons", scores["after"]["false_refusal_reasons"])
    changed = [r for r in report["rows"] if r["before"] != r["after"]]
    print("changed cases", [r["case"] for r in changed])
    times = sorted(r["elapsed_ms"] for r in report["rows"])
    print("p50/p95 ms", times[len(times) // 2], times[math.ceil(0.95 * len(times)) - 1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("run")
    start.add_argument("--tag", required=True)
    start.add_argument("--sampling", choices=["fixed", "default"], default="fixed")
    start.add_argument("--k", type=int, default=4)
    start.add_argument("--model", default="qwen3.6:latest")
    for name in ("grade", "score"):
        command = commands.add_parser(name)
        command.add_argument("--grades", type=Path, required=True)
        command.add_argument("reports", type=Path, nargs="+")
    args = vars(parser.parse_args())
    if args.pop("command") == "run":
        print(run(args.pop("tag"), **args))
        return
    cases = json.loads(DATASET.read_text(encoding="utf8"))["cases"]
    reports = [json.loads(p.read_text(encoding="utf8")) for p in args["reports"]]
    path = args["grades"]
    if sys.argv[1] == "grade":
        old = json.loads(path.read_text(encoding="utf8")) if path.exists() else None
        sheet = grading_sheet(cases, reports, old)
        path.write_text(json.dumps(sheet, indent=2), encoding="utf8")
        print(len(sheet["grades"]), "answers listed in", path)
        return
    sheet = json.loads(path.read_text(encoding="utf8"))
    for report in reports:
        show(cases, report, sheet)


if __name__ == "__main__":
    main()

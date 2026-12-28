"""Paired grounding study. Opt-in, synthetic data only.

One generated draft per question is judged by the original and the current
validator, so model randomness cannot explain a difference between the arms.
People grade the answers and citations. The rules are frozen in
evals/qualification.md. Reports quote synthetic text and stay in the ignored
evals/results directory.
"""

import argparse
import asyncio
import hashlib
import json
import logging
import math
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from types import ModuleType

import httpx
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import LogLevel, Settings
from app.grounding import SYSTEM, merchant_evidence, passages, review
from app.main import create_app
from app.providers.models import ModelError, Models, Space
from app.providers.ollama import OllamaClient, OllamaResponseError
from app.repositories.database import database
from app.repositories.retrieval import Hit
from app.worker import Worker
from checks.pdf import render
from checks.test_workflow import business, create, settings

BASELINE = "dc2d8939b4961e92719ee80793446d71f9a28a5c"
ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "evals/results"
FREEZE = ROOT / "evals/freeze.json"
FROZEN = [
    "app",
    "checks",
    "evals",
    ":(exclude)evals/freeze.json",
    "pyproject.toml",
    "supabase",
    "uv.lock",
]
# Passages per question. The earlier sets keep the depth of their own studies.
SETS = {"blind": 4, "independent": 2, "intent": 2}
SUBSTANTIVE = ("answered", "partial")
COMPLETENESS = ("complete", "incomplete", "wrong")
OUTAGE = 3


def git(*args, root=ROOT):
    return subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        check=True,
        cwd=root,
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


def check_freeze(manifest, root=ROOT):
    """Require the frozen paths to match the candidate commit exactly."""
    paths = manifest["paths"]
    changed = git("diff", "--name-only", manifest["candidate"], "--", *paths, root=root)
    new = git("ls-files", "--others", "--exclude-standard", "--", *paths, root=root)
    if names := sorted({*changed.split(), *new.split()}):
        raise RuntimeError("Changed since the freeze: " + ", ".join(names))


def freeze(paths, root=ROOT):
    """Name the current commit as the candidate. Its frozen files must be committed."""
    manifest = {"candidate": git("rev-parse", "HEAD", root=root).strip()}
    manifest["paths"] = list(paths)
    try:
        check_freeze(manifest, root=root)
    except RuntimeError as error:
        raise RuntimeError("Commit these files first. " + str(error)) from None
    return manifest


def fingerprint(source):
    # Hash the parsed content, because Git may change line endings on Windows.
    return hashlib.sha256(json.dumps(source, sort_keys=True).encode()).hexdigest()


def load(name):
    """Read a set. Earlier sets label whole documents instead of passages."""
    source = json.loads((ROOT / f"evals/{name}.json").read_text(encoding="utf8"))
    texts = {d["id"]: d.get("text") for d in source["documents"]}
    for case in source["cases"]:
        case["evidence"] = [
            e
            if isinstance(e, dict)
            else {"document": e, "page": None, "text": texts[e]}
            for e in case["evidence"]
        ]
    return source


def cases_for(report):
    source = load(report["set"])
    if fingerprint(source) != report["dataset"]:
        raise ValueError("The report used another version of this set")
    return source["cases"]


# Scoring


def flat(text):
    for curly, straight in {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
    }.items():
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


def expected(case):
    # ADR 0017 sends independent questions back even when both have answers.
    if case["answer"] is None or case.get("group") == "multi":
        return "insufficient"
    return "partial" if case.get("partial") else "answered"


def coverage(case, hits):
    """Was the labelled evidence retrieved in one chunk, across several, or not?"""
    if not case["evidence"]:
        return None
    pages = defaultdict(dict)
    for h in hits:
        pages[h["document"], h["page"]][h["ordinal"]] = flat(h["body"])
    labels = [((e["document"], e["page"]), flat(e["text"])) for e in case["evidence"]]
    for page, chunks in pages.items():
        if any(all(p == page and t in c for p, t in labels) for c in chunks.values()):
            return "single"
    joined = {page: joins(chunks) for page, chunks in pages.items()}
    if all(any(t in run for run in joined.get(p, [])) for p, t in labels):
        return "distributed"
    return "missing"


def joins(chunks):
    """Merge neighbouring chunks, removing the text that they share."""
    runs = []
    last = None
    for ordinal in sorted(chunks):
        text = chunks[ordinal]
        if last is not None and ordinal == last + 1:
            shared = next(
                (n for n in range(len(text), 4, -1) if runs[-1].endswith(text[:n])), 0
            )
            runs[-1] += text[shared:] if shared else " " + text
        else:
            runs.append(text)
        last = ordinal
    return runs


def grade_key(case, answer):
    # Preserve order, duplicate citations, case and layout. Only the human
    # support flag is editable. Neither validator identity enters the sheet.
    citations = [
        {k: v for k, v in c.items() if k != "supports"} for c in answer["citations"]
    ]
    digest = fingerprint([answer["answer"], citations])
    return f"{case:02d}-{digest}"


def matches_grade(key, grade):
    try:
        return (
            bool(grade["citations"]) and grade_key(int(key.split("-")[0]), grade) == key
        )
    except KeyError, TypeError, ValueError, AttributeError:
        return False


def measured(report):
    return [row for row in report["rows"] if row.get("infrastructure", True) is None]


def grading_sheet(cases, reports, existing=None):
    """List each distinct answer once, without saying which arm produced it."""
    hashes = {r["dataset"] for r in reports}
    if existing:
        hashes.add(existing["dataset"])
    if len(hashes) != 1:
        raise ValueError("Reports and grades must use one dataset")
    grades = dict(existing["grades"]) if existing else {}
    for key, grade in grades.items():
        if not matches_grade(key, grade):
            raise ValueError(f"Changed grading evidence: {key}")
    for report in reports:
        for row in measured(report):
            case = cases[row["case"]]
            for arm in (row["before"], row["after"]):
                if arm["status"] not in SUBSTANTIVE:
                    continue
                grades.setdefault(
                    grade_key(row["case"], arm),
                    {
                        "question": case["question"],
                        "reference": case["answer"],
                        "optional": case.get("note"),
                        "answer": arm["answer"],
                        "completeness": None,
                        "unsupported": None,
                        "fully_cited": None,
                        "citations": [
                            {**c, "supports": None} for c in arm["citations"]
                        ],
                    },
                )
    return {"dataset": hashes.pop(), "grades": dict(sorted(grades.items()))}


def valid(grade):
    return (
        bool(grade)
        and grade.get("completeness") in COMPLETENESS
        and type(grade.get("unsupported")) is bool
        and type(grade.get("fully_cited")) is bool
        and all(type(c.get("supports")) is bool for c in grade["citations"])
    )


def grades_for(report, sheet):
    """Match every shown answer to a finished grade, or stop."""
    if sheet["dataset"] != report["dataset"]:
        raise ValueError("Grades belong to another dataset")
    found, waiting = {}, set()
    for row in measured(report):
        for name in ("before", "after"):
            if row[name]["status"] not in SUBSTANTIVE:
                continue
            key = grade_key(row["case"], row[name])
            grade = sheet["grades"].get(key)
            if not matches_grade(key, grade) or not valid(grade):
                waiting.add(key)
            found[row["case"], name] = grade
    if waiting:
        raise ValueError("Answers that need a valid grade: " + ", ".join(waiting))
    return found


def sound(grade):
    return grade["completeness"] == "complete" and not grade["unsupported"]


def score(cases, report, sheet, arm):
    grades = grades_for(report, sheet)
    n = Counter()
    by_evidence, reasons = Counter(), Counter()
    for row in measured(report):
        want, got = expected(cases[row["case"]]), row[arm]["status"]
        answerable = want != "insufficient"
        n["questions"] += 1
        n["answerable" if answerable else "to_decline"] += 1
        n["partials"] += want == "partial"
        n["malformed"] += got == "malformed"
        if got == "insufficient":
            n["refused" if answerable else "declined"] += 1
            if answerable:
                by_evidence[row["evidence"]] += 1
        if arm == "after" and row["reason"] and answerable:
            reasons[row["reason"]] += 1
        if got not in SUBSTANTIVE:
            continue
        grade = grades[row["case"], arm]
        n["answers"] += 1
        n["unsupported"] += grade["unsupported"]
        n["fully_cited"] += grade["fully_cited"]
        n["citations"] += len(grade["citations"])
        n["supporting"] += sum(c["supports"] for c in grade["citations"])
        if answerable:
            n["correct"] += sound(grade) and got == want
            n["correct_partials"] += sound(grade) and got == want == "partial"
            n["wrong_status"] += sound(grade) and got != want
            n["incomplete"] += (
                grade["completeness"] == "incomplete" and not grade["unsupported"]
            )
    failed = len(report["rows"]) - n["questions"]
    return {
        "correct_answers": rate(n["correct"], n["answerable"]),
        "correct_partials": rate(n["correct_partials"], n["partials"]),
        "incomplete_answers": rate(n["incomplete"], n["answerable"]),
        "wrong_status": rate(n["wrong_status"], n["answerable"]),
        "false_refusals": rate(n["refused"], n["answerable"]),
        "unsupported_claims": rate(n["unsupported"], n["answers"]),
        "citation_accuracy": rate(n["supporting"], n["citations"]),
        "fully_cited": rate(n["fully_cited"], n["answers"]),
        "correct_declines": rate(n["declined"], n["to_decline"]),
        "malformed_drafts": rate(n["malformed"], n["questions"]),
        "infrastructure_errors": rate(failed, len(report["rows"])),
        "refused_by_evidence": dict(by_evidence),
        "false_refusal_reasons": dict(reasons),
    }


def changes(cases, report, sheet):
    """Classify every question whose outcome depends on the validator."""
    grades = grades_for(report, sheet)
    found = defaultdict(list)
    for row in measured(report):
        i = row["case"]
        want = expected(cases[i])
        before, after = (row[a]["status"] in SUBSTANTIVE for a in ("before", "after"))
        if after and not before:
            grade = grades[i, "after"]
            if (
                want == "insufficient"
                or grade["completeness"] == "wrong"
                or grade["unsupported"]
                or not grade["fully_cited"]
            ):
                found["harmful"].append(i)
            elif (
                sound(grade)
                and row["after"]["status"] == want
                and all(c["supports"] for c in grade["citations"])
            ):
                found["corrected"].append(i)
            else:
                found["accepted, not a full correction"].append(i)
        elif before and not after:
            good = want != "insufficient" and sound(grades[i, "before"])
            found["lost" if good else "rejected"].append(i)
    return dict(found)


def valid_index(row, cases):
    return (
        isinstance(row, dict)
        and type(row.get("case")) is int
        and 0 <= row["case"] < len(cases)
    )


def complete_coverage(cases, report):
    rows = report.get("rows")
    return (
        bool(cases)
        and isinstance(rows, list)
        and len(rows) == len(cases)
        and all(valid_index(row, cases) for row in rows)
        and len({row["case"] for row in rows}) == len(cases)
    )


def decide(cases, report, sheet, *, improvement=True):
    """Apply the frozen rules. Harm outranks doubt, and doubt outranks success."""
    if not complete_coverage(cases, report):
        # Grade valid rows separately so duplicate indices cannot overwrite harm.
        rows = report.get("rows")
        for row in rows if isinstance(rows, list) else ():
            if not valid_index(row, cases):
                continue
            try:
                change = changes(cases, report | {"rows": [row]}, sheet)
            except ValueError:
                continue  # An ungraded row cannot establish a correction.
            for kind in ("harmful", "lost"):
                if kind in change:
                    return {
                        "verdict": "fail",
                        "because": [f"{kind}: cases {change[kind]}"],
                    }
        return {"verdict": "inconclusive", "because": ["invalid case coverage"]}
    found = changes(cases, report, sheet)
    harm = [f"{k}: cases {found[k]}" for k in ("harmful", "lost") if k in found]
    if harm:
        return {"verdict": "fail", "because": harm}
    doubt = []
    if report.get("complete") is not True or "pending" in report:
        doubt.append("unfinished run")
    if failed := len(report["rows"]) - len(measured(report)):
        doubt.append(f"{failed} infrastructure errors")
    if report["sampling"] != "fixed":
        doubt.append("sampling was not fixed")
    if improvement and "corrected" not in found:
        doubt.append("no corrected false refusal")
    if doubt:
        return {"verdict": "inconclusive", "because": doubt}
    count = len(found.get("corrected", []))
    return {"verdict": "pass", "because": [f"{count} corrected, none harmful or lost"]}


def overall(results):
    verdicts = {result["verdict"] for _, result in results.values()}
    if "fail" in verdicts:
        return "fail"
    if set(results) != set(SETS) or verdicts != {"pass"}:
        return "inconclusive"
    try:
        candidate = verify_freeze()["candidate"]
    except (
        RuntimeError,
        subprocess.CalledProcessError,
        OSError,
        KeyError,
        TypeError,
        ValueError,
    ):
        return "inconclusive"
    reviewer = results["blind"][0].get("reviewed_by")
    if not isinstance(reviewer, str) or not reviewer.strip():
        return "inconclusive"
    origins = []
    for report, _ in results.values():
        settings = report.get("settings") or {}
        names = [settings.get(k) for k in ("ollama_model", "embedding_model")]
        models = report.get("models")
        if report.get("candidate") != candidate or not valid_models(models, names):
            return "inconclusive"
        origins.append((names, models))
    return "pass" if all(o == origins[0] for o in origins) else "inconclusive"


def valid_models(models, names):
    return (
        isinstance(models, dict)
        and all(isinstance(n, str) and n.strip() for n in names)
        and set(models) == set(names)
        and all(
            isinstance(d, str) and re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", d)
            for d in models.values()
        )
    )


# Running


class FreeBatch:
    """Per-invocation ceilings supplied after checking both provider consoles."""

    def __init__(self, gemini, groq):
        if any(type(n) is not int or n < 1 for n in (gemini, groq)):
            raise ValueError("Supply verified free request budgets for Gemini and Groq")
        self.remaining = {
            "generativelanguage.googleapis.com": gemini,
            "api.groq.com": groq,
        }
        self.throttled = False
        self.stats = {host: Counter() for host in self.remaining}

    async def reserve(self, request):
        host = request.url.host
        if self.throttled or not self.remaining.get(host):
            raise ModelError
        self.remaining[host] -= 1
        self.stats[host]["requests"] += 1

    async def observe(self, response):
        stats = self.stats[response.request.url.host]
        if response.status_code == 429:
            self.throttled = True
            stats["throttled"] += 1
        if response.status_code != 200:
            return
        await response.aread()
        try:
            data = response.json()
        except ValueError:
            return
        if not isinstance(data, dict):
            return
        counts = data.get("usageMetadata") or data.get("usage")
        if isinstance(counts, dict):
            for field in (
                "promptTokenCount",
                "totalTokenCount",
                "prompt_tokens",
                "completion_tokens",
            ):
                value = counts.get(field)
                if type(value) is int and value >= 0:
                    stats[field] += value
                    stats[field + "_samples"] += 1

    def fits_case(self):
        # One search, one chat embedding, at most one generation.
        return (
            not self.throttled
            and self.remaining["generativelanguage.googleapis.com"] >= 2
            and self.remaining["api.groq.com"] >= 1
        )


class Recorder(Models):
    """Keep the raw drafts that production deliberately discards."""

    sources = raw = None
    empty = False

    def reset(self):
        self.sources = self.raw = None
        self.empty = False

    async def answer(self, system, question):
        self.sources = [s["text"] for s in json.loads(question)["sources"]]
        try:
            self.raw = await super().answer(system, question)
        except ModelError as error:
            # The server replied, but the model stopped without any content.
            cause = error.__context__
            self.empty = (
                isinstance(cause, OllamaResponseError)
                and str(cause) == "Incomplete generation"
            )
            raise
        return self.raw


class Reasons(logging.Handler):
    """Read refusal codes from the same log event that production writes."""

    last = None

    def emit(self, record):
        if getattr(record, "route", None) == "grounded_chat":
            self.last = record.refusal


def shown(answer, owners):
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


def malformed():
    return {"status": "malformed", "answer": "", "citations": []}


def replay(verify, raw, hits, owners):
    try:
        return shown(verify(raw, hits).model_dump(), owners)
    except ModelError:
        return malformed()


async def installed(client, url, names):
    response = await client.get(url + "/api/tags")
    response.raise_for_status()
    found = {m["name"]: m.get("digest") for m in response.json()["models"]}
    if missing := [n for n in names if n not in found]:
        raise RuntimeError("Install with ollama pull: " + ", ".join(missing))
    models = {n: found[n] for n in names}
    if not valid_models(models, names):
        raise RuntimeError("Missing or invalid model digest")
    return models


async def warm_up(models):
    """Load both models with text that belongs to no evaluation set."""
    text = "The sample shop is open on Monday."
    question = "Is the sample shop open on Monday?"
    payload = json.dumps(
        {"question": question, "sources": [{"source": 1, "text": text}]}
    )
    for attempt in range(1 if models.settings.hosted_synthetic else 3):
        try:
            space = Space.configured(models.settings)
            await models.encoder(space).embed_query(question)
            await models.generator.generate_answer(payload, system=SYSTEM)
            return
        except Exception as error:
            # A cold model can take longer to load than one request allows.
            print("Warm-up attempt", attempt + 1, type(error).__name__, flush=True)
    raise RuntimeError("The models did not become ready")


async def ingest(versions, models):
    config = settings("everwood_worker")
    async with database(config, "everwood_worker") as pool:
        worker = Worker(pool, models)
        for version in versions:
            for _ in range(100):
                if not await worker.step(version):
                    break


def configuration(k, model, embedding, dimensions, url):
    # Everything that affects answers is explicit, so a local .env cannot change it.
    return Settings(
        database_url=SecretStr(settings().database_url.get_secret_value()),
        hosted_synthetic=False,
        embedding_provider="ollama",
        embedding_model=embedding,
        embedding_revision="alias-1",
        dimensions=dimensions,
        generation_provider="ollama",
        ollama_model=model,
        ollama_base_url=url,
        ollama_num_ctx=4096,
        ollama_num_predict=512,
        ollama_think=False,
        ollama_timeout=120,
        ollama_keep_alive="30m",
        embedding_rpm=6000,
        generation_rpm=6000,
        request_rpm=6000,
        # MiniLM reads about 256 tokens, so follow the documented window for it.
        chunk_chars=400,
        overlap_chars=60,
        batch_size=16,
        search_mode="semantic",
        top_k=k,
        candidates=12,
        rrf=60,
        cache_mode="off",
        single_flight=False,
        early_clarification=False,
        chat_deadline_seconds=180,
        storage_url=None,
        storage_key=None,
        storage_jwt=None,
        log_level=LogLevel.WARNING,
    )


RECORDED = {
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
}


def save(path, report):
    """Replace the file in one step, so an interruption keeps the last state."""
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_suffix(".partial")
    draft.write_text(json.dumps(report, indent=2), encoding="utf8")
    draft.replace(path)


def resumable(path, header):
    old = json.loads(path.read_text(encoding="utf8"))
    if {k: old.get(k) for k in header} != header:
        raise RuntimeError("The saved run used different inputs. Use a new run name")
    if "pending" in old:
        raise RuntimeError(
            f"Case {old['pending']} has uncertain execution. Stop for review"
        )
    return old


def run(
    name,
    tag,
    *,
    source=None,
    sampling="fixed",
    reviewed_by=None,
    resume=False,
    model="qwen3.6:latest",
    embedding="all-minilm:latest",
    dimensions=384,
    url="http://127.0.0.1:11434",
    hosted=False,
    gemini_calls=None,
    groq_calls=None,
    transport=None,
):
    budget = FreeBatch(gemini_calls, groq_calls) if hosted else None
    if hosted and sampling != "fixed":
        raise ValueError("Hosted runs require fixed sampling")
    if name == "blind" and sampling != "fixed":
        raise ValueError("Compare sampling on the regression sets only")
    if name == "blind" and not (isinstance(reviewed_by, str) and reviewed_by.strip()):
        raise ValueError("Record the independent review before using the blind set")
    if not tag.isalnum():
        raise ValueError("Use an alphanumeric run name")
    path = RESULTS / f"quality-{name}-{tag}.json"
    if resume and not path.exists():
        raise FileNotFoundError("Cannot resume without a checkpoint")
    if path.exists() and not resume:
        raise FileExistsError("Use a new run name, or resume this one")
    candidate = None
    if source is None:
        candidate = verify_freeze()["candidate"]
        source = load(name)
    baseline = baseline_validator()
    config = configuration(SETS.get(name, 4), model, embedding, dimensions, url)
    if hosted:
        runtime = Settings()
        if not runtime.hosted_synthetic or not all(
            key and key.get_secret_value().strip()
            for key in (runtime.gemini_key, runtime.groq_key)
        ):
            raise ValueError("Hosted synthetic opt-in and both provider keys required")
        config = config.model_copy(
            update={
                "hosted_synthetic": True,
                "embedding_provider": "gemini",
                "generation_provider": "groq",
                "embedding_model": "gemini-embedding-2",
                "groq_model": "openai/gpt-oss-120b",
                "dimensions": runtime.dimensions,
                "embedding_rpm": min(8, runtime.embedding_rpm),
                "generation_rpm": min(8, runtime.generation_rpm),
                "batch_size": runtime.batch_size,
            }
        )
        Space.configured(config)
    header = {
        "set": name,
        "dataset": fingerprint(source),
        "candidate": candidate,
        "baseline": BASELINE,
        "sampling": sampling,
        "reviewed_by": reviewed_by,
        "settings": config.model_dump(mode="json", include=RECORDED),
    }
    if hosted:
        header["settings"] = config.model_dump(
            mode="json",
            include={k for k in RECORDED if not k.startswith("ollama")}
            | {
                "generation_provider",
                "embedding_provider",
                "groq_model",
                "embedding_rpm",
                "generation_rpm",
                "batch_size",
            },
        )
    checkpoint = resumable(path, header) if resume else None
    if hosted and checkpoint and checkpoint.get("complete") is True:
        raise ValueError("Run already complete")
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
        if budget:
            client.event_hooks["request"].append(budget.reserve)
            client.event_hooks["response"].append(budget.observe)
        try:
            # Hosted aliases are not immutable digests and cannot qualify.
            header["models"] = (
                {"gemini": config.embedding_model, "groq": config.groq_model}
                if hosted
                else api.portal.call(installed, client, url, [model, embedding])
            )
            report = {**header, "complete": False, "retries": {}, "rows": []}
            if checkpoint is not None:
                if checkpoint.get("models") != header["models"]:
                    raise RuntimeError(
                        "The saved run used different inputs. Model digests changed"
                    )
                report = checkpoint
            local = (
                None
                if hosted
                else OllamaClient(
                    base_url=url,
                    model=model,
                    client=client,
                    num_ctx=config.ollama_num_ctx,
                    num_predict=config.ollama_num_predict,
                    keep_alive=config.ollama_keep_alive,
                    think=config.ollama_think,
                )
            )
            if sampling == "default":
                local.grounded_temperature = None
            models = Recorder(config, client, local)
            if hosted:
                # A lost reply may already have consumed the one generation.
                models.generation.max_attempts = 1
                models.embedding.max_attempts = 1
            api.app.state.models = models
            if budget:
                report.setdefault("batches", []).append(budget.stats)
            api.portal.call(warm_up, models)
            models.reset()
            # The database reserves only four Gemini calls/minute for workers.
            gate = models.embedding.gate
            normal_delay = gate.delay
            if hosted:
                gate.delay = max(normal_delay, 15.1)
            try:
                tenants, owners = prepare(api, source, models)
            finally:
                gate.delay = normal_delay
            measure(
                api,
                source,
                baseline,
                models,
                reasons,
                report,
                tenants,
                owners,
                path,
                budget,
            )
        finally:
            events.removeHandler(reasons)
            events.setLevel(previous[0])
            events.propagate = previous[1]
            api.portal.call(client.aclose)
    return path


def prepare(api, source, models):
    tenants, owners = {}, {}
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
    return tenants, owners


def measure(
    api, source, baseline, models, reasons, report, tenants, owners, path, budget
):
    """Ask each question once, saving after every answer."""
    rows = {row["case"]: row for row in report["rows"]}

    def pending(index):
        report["pending"] = index
        save(path, report)

    report["complete"] = False
    outage = 0
    for i, case in enumerate(source["cases"]):
        if i in rows and rows[i]["infrastructure"] is None:
            continue
        if budget and not budget.fits_case():
            print("Batch paused. Verify fresh quota before resuming.")
            break
        if i in rows:
            report["retries"][str(i)] = report["retries"].get(str(i), 0) + 1
        models.reset()
        reasons.last = None
        _, customer, base = tenants[case["tenant"]]
        try:
            row = ask(
                api, case, base, customer, baseline, models, reasons, owners, pending, i
            )
        except Exception as error:
            if "pending" in report:
                raise
            # Keep the type only. Any failure here is the harness or its services.
            row = {"infrastructure": type(error).__name__}
        # Recorder sets sources before dispatch. A provider error, timeout or
        # failed replay after that point cannot establish that no draft ran.
        blocked = row["infrastructure"] and models.sources is not None
        if blocked:
            row["draft"] = models.raw
        else:
            report.pop("pending", None)
        report.setdefault("attempts", {}).setdefault(str(i), []).append(
            row["infrastructure"] or "measured"
        )
        rows[i] = {"case": i, "kind": case.get("kind", case.get("group")), **row}
        report["rows"] = [rows[n] for n in sorted(rows)]
        save(path, report)
        if blocked:
            raise RuntimeError(f"Case {i} has uncertain measurement. Stop for review")
        print("Completed case", i, row["infrastructure"] or "", flush=True)
        outage = outage + 1 if row["infrastructure"] else 0
        if outage == OUTAGE:
            raise RuntimeError("Services are failing. Fix them, then use --resume")
    report["complete"] = len(measured(report)) == len(source["cases"])
    save(path, report)


def ask(api, case, base, customer, baseline, models, reasons, owners, pending, i):
    body = {"question": case["question"]}
    search = api.post(base + "/search", headers=customer, json=body)
    if search.is_error:
        return {"infrastructure": f"search_{search.status_code}"}
    hits = [Hit.model_validate(h) for h in search.json()]
    pending(i)
    started = time.perf_counter()
    transports = {"embedding": models.embedding, "generation": models.generation}
    previous = {key: value.metrics.copy() for key, value in transports.items()}
    response = api.post(base + "/chat", headers=customer, json=body)
    elapsed = round(1000 * (time.perf_counter() - started), 1)
    if response.is_error and not (models.empty or reasons.last == "malformed_draft"):
        return {"infrastructure": f"chat_{response.status_code}"}
    after = malformed() if response.is_error else shown(response.json(), owners)
    before = after
    if models.raw is not None:
        used = merchant_evidence(case["question"], passages(hits))
        if [h.body for h in used] != models.sources:
            return {"infrastructure": "replay_passages_differ"}
        before = replay(baseline.verify, models.raw, used, owners)
        if after != replay(lambda *a: review(*a).answer, models.raw, used, owners):
            return {"infrastructure": "replay_answer_differs"}
    found = [
        {
            "document": owners[str(h.version)],
            "page": h.page,
            "ordinal": h.ordinal,
            "body": h.body,
        }
        for h in hits
    ]
    return {
        "infrastructure": None,
        "evidence": coverage(case, found),
        "reason": reasons.last,
        "before": before,
        "after": after,
        "elapsed_ms": elapsed,
        "chat_metrics": {
            key: dict(value.metrics - previous[key])
            for key, value in transports.items()
        },
        "draft": models.raw,
    }


# Reporting


def table(columns):
    names, scores = zip(*columns.items(), strict=True)
    print(f"{'':24}" + "".join(f"{n:>26}" for n in names))
    for measure_name, value in scores[0].items():
        if isinstance(value, dict):
            continue
        cells = [
            f"{h}/{n}" + (f" ({low:.0%}-{high:.0%})" if n else "")
            for h, n, low, high in (s[measure_name] for s in scores)
        ]
        print(f"{measure_name:24}" + "".join(f"{c:>26}" for c in cells))
    for name, result in columns.items():
        print(name, "refused by evidence", result["refused_by_evidence"])
        if result["false_refusal_reasons"]:
            print(name, "false refusal reasons", result["false_refusal_reasons"])


def show(cases, report, sheet, *, improvement):
    print(f"\n{report['set']}: candidate {report['candidate']}")
    if not complete_coverage(cases, report):
        result = decide(cases, report, sheet, improvement=improvement)
        print("Invalid case coverage", result)
        return result
    table(
        {
            "original validator": score(cases, report, sheet, "before"),
            "current validator": score(cases, report, sheet, "after"),
        }
    )
    grades = grades_for(report, sheet)
    for kind, found in changes(cases, report, sheet).items():
        for i in found:
            grade = grades.get((i, "after")) or grades[i, "before"]
            summary = {k: grade[k] for k in ("completeness", "unsupported")}
            print(f"  {kind}: case {i} {summary} {cases[i]['question']}")
    if report["retries"]:
        print("  retried after infrastructure errors:", report["retries"])
    times = sorted(r["elapsed_ms"] for r in measured(report))
    if times:
        slow = times[math.ceil(0.95 * len(times)) - 1]
        print(f"  p50/p95 ms {times[len(times) // 2]} / {slow}")
    result = decide(cases, report, sheet, improvement=improvement)
    print(f"  verdict {result['verdict']}: {'; '.join(result['because'])}")
    return result


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def sheet_path(name):
    return RESULTS / f"grades-{name}.json"


def grade(reports):
    for name in dict.fromkeys(r["set"] for r in reports):
        path = sheet_path(name)
        old = read(path) if path.exists() else None
        same = [r for r in reports if r["set"] == name]
        cases = cases_for(same[0])
        sheet = grading_sheet(cases, same, old)
        path.write_text(json.dumps(sheet, indent=2), encoding="utf8")
        waiting = sum(not valid(g) for g in sheet["grades"].values())
        print(f"{path}: {waiting} of {len(sheet['grades'])} answers need grades")


def qualify(reports):
    results = {}
    for report in reports:
        name = report["set"]
        if name in results:
            raise ValueError("Give one report for each set")
        results[name] = (
            report,
            show(
                cases_for(report),
                report,
                read(sheet_path(name)),
                improvement=name == "blind",
            ),
        )
    print("\nOverall:", overall(results))


def temperature(reports):
    """Descriptive only. Drafts differ, so this never affects the verdict."""
    if len({r["set"] for r in reports}) != 1:
        raise ValueError("Compare sampling within one set")
    name = reports[0]["set"]
    cases = cases_for(reports[0])
    sheet = read(sheet_path(name))
    print(f"{name}: current validator, different drafts. Not part of the verdict.")
    table(
        {
            f"{i}: {r['sampling']} temperature": score(cases, r, sheet, "after")
            for i, r in enumerate(reports, 1)
        }
    )


def write_freeze():
    manifest = freeze(FROZEN)
    manifest["datasets"] = {name: fingerprint(load(name)) for name in SETS}
    FREEZE.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf8")
    print("Frozen at", manifest["candidate"])


def verify_freeze():
    """Uses no model, so a reviewer can run it at any time."""
    manifest = read(FREEZE)
    if (
        manifest["paths"] != FROZEN
        or set(manifest["datasets"]) != set(SETS)
        or not re.fullmatch("[0-9a-f]{40}", manifest["candidate"] or "")
        or git("cat-file", "-t", manifest["candidate"]).strip() != "commit"
    ):
        raise RuntimeError("Invalid freeze identity")
    check_freeze(manifest)
    for name, digest in manifest["datasets"].items():
        if fingerprint(load(name)) != digest:
            raise RuntimeError(f"The {name} set differs from the freeze")
    print("Matches the freeze at", manifest["candidate"])
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("run")
    start.add_argument("name", choices=SETS)
    start.add_argument("--tag", required=True)
    start.add_argument("--sampling", choices=["fixed", "default"], default="fixed")
    start.add_argument("--reviewed-by")
    start.add_argument("--hosted", action="store_true")
    start.add_argument("--gemini-calls", type=int)
    start.add_argument("--groq-calls", type=int)
    start.add_argument("--resume", action="store_true")
    commands.add_parser("freeze")
    commands.add_parser("check")
    actions = {"grade": grade, "qualify": qualify, "temperature": temperature}
    for name in actions:
        commands.add_parser(name).add_argument("reports", type=Path, nargs="+")
    args = vars(parser.parse_args())
    command = args.pop("command")
    if command == "run":
        print(run(args.pop("name"), args.pop("tag"), **args))
    elif command == "freeze":
        write_freeze()
    elif command == "check":
        verify_freeze()
    else:
        actions[command]([read(p) for p in args["reports"]])


if __name__ == "__main__":
    main()

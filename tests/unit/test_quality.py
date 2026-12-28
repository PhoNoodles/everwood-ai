"""Scoring and verdict rules for the grounding study, with hand-counted totals."""

import json
import os
from typing import Any
from uuid import uuid4

import pytest

from checks import quality

LABEL = {"document": "d", "page": 2, "text": "The fee is $4."}
CASES: list[dict[str, Any]] = [
    {"question": "Fee?", "answer": "$4", "evidence": [LABEL]},
    {
        "question": "Fee and tip?",
        "answer": "$4, tip unknown",
        "partial": True,
        "evidence": [LABEL],
    },
    {"question": "Dogs?", "answer": None, "evidence": []},
    {"question": "Hours?", "answer": "9 AM to 5 PM", "evidence": [LABEL]},
    # Two independent questions should be sent back, although both have answers.
    {
        "question": "Fee? Hours?",
        "answer": "$4, 9 AM",
        "group": "multi",
        "evidence": [LABEL],
    },
]
FEE = {"document": "d", "page": 2, "quote": "The fee\nis $4."}
OTHER = {"document": "d", "page": 1, "quote": "Bye."}
NO = {"status": "insufficient", "answer": "", "citations": []}
BROKEN = {"status": "malformed", "answer": "", "citations": []}


def reply(answer: str, *citations: dict[str, Any], status: str = "answered") -> Any:
    return {"status": status, "answer": answer, "citations": list(citations)}


def report(*pairs: tuple[Any, Any] | str, **changes: Any) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for i, pair in enumerate(pairs):
        row: dict[str, Any] = {"case": i, "evidence": "single", "reason": None}
        if isinstance(pair, str):
            rows.append(row | {"infrastructure": pair})
            continue
        before, after = pair
        if after["status"] == "insufficient":
            row["reason"] = "model_insufficient"
        rows.append(row | {"infrastructure": None, "before": before, "after": after})
    header = {"set": "sample", "dataset": "x", "complete": True, "sampling": "fixed"}
    return header | {"rows": rows} | changes


def graded(rep: dict[str, Any], **verdicts: str) -> dict[str, Any]:
    """Verdict letters: c/i/w completeness, u unsupported, x bad citation."""
    sheet = quality.grading_sheet(CASES, [rep])
    for entry in sheet["grades"].values():
        code = verdicts.get(entry["answer"].replace(" ", "_"), "c")
        entry["completeness"] = {"c": "complete", "i": "incomplete", "w": "wrong"}[
            code[0]
        ]
        entry["unsupported"] = "u" in code
        entry["fully_cited"] = "x" not in code
        for citation in entry["citations"]:
            citation["supports"] = citation["quote"] != "Bye."
    return sheet


MIXED = report(
    (NO, reply("four", FEE)),
    (reply("four", FEE), reply("four", FEE, status="partial")),
    (reply("yes", OTHER), NO),
    (BROKEN, BROKEN),
    (NO, NO),
)


def test_each_quality_measure_has_its_own_denominator() -> None:
    sheet = graded(MIXED, yes="wu")
    before = quality.score(CASES, MIXED, sheet, "before")
    after = quality.score(CASES, MIXED, sheet, "after")
    # Answerable: cases 0, 1 and 3. To decline: cases 2 and 4.
    assert before["correct_answers"][:2] == [0, 3]
    assert after["correct_answers"][:2] == [2, 3]
    assert before["wrong_status"][:2] == [1, 3]
    assert after["wrong_status"][:2] == [0, 3]
    assert before["correct_partials"][:2] == [0, 1]
    assert after["correct_partials"][:2] == [1, 1]
    assert before["false_refusals"][:2] == [1, 3]
    assert after["false_refusals"][:2] == [0, 3]
    assert before["correct_declines"][:2] == [1, 2]
    assert after["correct_declines"][:2] == [2, 2]
    assert before["unsupported_claims"][:2] == [1, 2]
    assert after["unsupported_claims"][:2] == [0, 2]
    assert before["citation_accuracy"][:2] == [1, 2]
    assert after["citation_accuracy"][:2] == [2, 2]
    assert after["fully_cited"][:2] == [2, 2]
    # A broken draft is a model failure: neither an answer nor a refusal.
    assert after["malformed_drafts"][:2] == [1, 5]
    assert after["infrastructure_errors"][:2] == [0, 5]


def test_an_incomplete_answer_is_reported_but_not_correct() -> None:
    rep = report((NO, reply("some", FEE)))
    result = quality.score(CASES, rep, graded(rep, some="i"), "after")
    assert result["correct_answers"][:2] == [0, 1]
    assert result["incomplete_answers"][:2] == [1, 1]


def test_infrastructure_errors_leave_every_quality_denominator() -> None:
    rep = report("search_503", (NO, reply("four", FEE, status="partial")))
    result = quality.score(CASES, rep, graded(rep), "after")
    assert result["infrastructure_errors"][:2] == [1, 2]
    assert result["correct_answers"][:2] == [1, 1]
    assert result["false_refusals"][:2] == [0, 1]


def test_refusals_show_whether_their_evidence_was_retrieved() -> None:
    rep = report((NO, NO), (NO, NO), (NO, NO), (NO, NO))
    for row, found in zip(
        rep["rows"], ("single", "distributed", None, "missing"), strict=True
    ):
        row["evidence"] = found
    result = quality.score(CASES, rep, graded(rep), "after")
    assert result["refused_by_evidence"] == {
        "single": 1,
        "distributed": 1,
        "missing": 1,
    }


HIT = {"document": "d", "page": 2}


@pytest.mark.parametrize(
    ("labels", "bodies", "expected"),
    [
        (["the fee is $4"], [(0, "Note: the fee\nis $4 today.")], "single"),
        (
            ["choose a full refund or a voucher"],
            [(3, "ou can choose a full refund"), (4, "a full refund or a voucher.")],
            "distributed",
        ),
        (
            ["the fee is $4", "books are extra"],
            [(0, "the fee is $4"), (5, "books are extra")],
            "distributed",
        ),
        (
            ["the fee is $4", "books are extra"],
            [(0, "the fee is $4"), (1, "nothing")],
            "missing",
        ),
        # Chunks that are not neighbours cannot form one passage.
        (
            ["choose a full refund or a voucher"],
            [(3, "ou can choose a full refund"), (5, "a full refund or a voucher.")],
            "missing",
        ),
        ([], [(0, "anything")], None),
    ],
)
def test_evidence_can_span_retrieved_chunks(
    labels: list[str], bodies: list[tuple[int, str]], expected: str | None
) -> None:
    case = {"evidence": [HIT | {"text": t} for t in labels]}
    hits = [HIT | {"ordinal": n, "body": b} for n, b in bodies]
    assert quality.coverage(case, hits) == expected


def test_the_sheet_is_blank_and_hides_the_arms() -> None:
    sheet = quality.grading_sheet(CASES, [MIXED])
    assert len(sheet["grades"]) == 3
    text = json.dumps(sheet)
    assert "before" not in text
    assert "after" not in text
    for entry in sheet["grades"].values():
        assert entry["completeness"] is None
        assert entry["unsupported"] is None
        assert entry["fully_cited"] is None
        assert [c["supports"] for c in entry["citations"]] == [None]


def test_optional_detail_is_shown_apart_from_the_required_answer() -> None:
    cases = [{**CASES[0], "note": "Cash only."}]
    sheet = quality.grading_sheet(cases, [report((NO, reply("four", FEE)))])
    (entry,) = sheet["grades"].values()
    assert (entry["reference"], entry["optional"]) == ("$4", "Cash only.")


def test_a_report_is_scored_only_against_its_own_dataset() -> None:
    source = quality.load("intent")
    header = {"set": "intent", "dataset": quality.fingerprint(source)}
    assert quality.cases_for(header) == source["cases"]
    with pytest.raises(ValueError, match="another version"):
        quality.cases_for(header | {"dataset": "old"})


def test_the_same_words_with_other_citations_are_graded_again() -> None:
    rep = report((reply("four", FEE), reply("four", OTHER)))
    assert len(quality.grading_sheet(CASES, [rep])["grades"]) == 2


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("completeness", None),
        ("completeness", "yes"),
        ("unsupported", None),
        ("fully_cited", "true"),
        ("supports", None),
    ],
)
def test_missing_or_invalid_grades_stop_scoring(field: str, value: object) -> None:
    sheet = graded(MIXED)
    entry = next(iter(sheet["grades"].values()))
    (entry["citations"][0] if field == "supports" else entry)[field] = value
    with pytest.raises(ValueError, match="need a valid grade"):
        quality.score(CASES, MIXED, sheet, "after")


def test_grades_belong_to_one_dataset_and_survive_regrading() -> None:
    sheet = graded(MIXED)
    assert quality.grading_sheet(CASES, [MIXED], sheet) == sheet
    with pytest.raises(ValueError, match="dataset"):
        quality.score(CASES, MIXED | {"dataset": "y"}, sheet, "after")


SAME = (reply("four", FEE), reply("four", FEE))
PARTIAL = reply("four", FEE, status="partial")


@pytest.mark.parametrize(
    ("rep", "codes", "verdict", "why"),
    [
        (report((NO, reply("four", FEE))), {}, "pass", "1 corrected"),
        (report(SAME, (PARTIAL, PARTIAL)), {}, "inconclusive", "no corrected"),
        # An accepted answer that is only incomplete is not proof of improvement.
        (
            report((NO, reply("four", FEE))),
            {"four": "i"},
            "inconclusive",
            "no corrected",
        ),
        (report((NO, reply("four", FEE))), {"four": "cu"}, "fail", "harmful"),
        (report((NO, reply("four", FEE))), {"four": "w"}, "fail", "harmful"),
        (report((NO, reply("four", FEE))), {"four": "cx"}, "fail", "harmful"),
        # Nor is one with a citation that has nothing to do with it.
        (
            report((NO, reply("four", FEE, OTHER))),
            {},
            "inconclusive",
            "no corrected",
        ),
        (report((reply("four", FEE), NO)), {}, "fail", "lost"),
        # Refusing an answer that was wrong is not a loss.
        (report((reply("four", FEE), NO)), {"four": "wu"}, "inconclusive", "no corr"),
        (
            report((NO, reply("four", FEE)), "chat_503"),
            {},
            "inconclusive",
            "infrastructure",
        ),
        (
            report((NO, reply("four", FEE)), complete=False),
            {},
            "inconclusive",
            "unfinished",
        ),
        (
            report((NO, reply("four", FEE)), sampling="default"),
            {},
            "inconclusive",
            "sampling",
        ),
        # Harm is reported even when the run also had other problems.
        (
            report((NO, reply("four", FEE)), "chat_503"),
            {"four": "cu"},
            "fail",
            "harmful",
        ),
    ],
)
def test_verdicts(
    rep: dict[str, Any], codes: dict[str, str], verdict: str, why: str
) -> None:
    result = quality.decide(CASES[: len(rep["rows"])], rep, graded(rep, **codes))
    assert result["verdict"] == verdict
    assert why in " ".join(result["because"])


def test_answering_a_question_that_must_be_declined_is_harmful() -> None:
    rep = report(SAME, (PARTIAL, PARTIAL), (NO, reply("yes", FEE)))
    assert quality.decide(CASES, rep, graded(rep))["verdict"] == "fail"


def test_policy_harm_overrides_a_correction() -> None:
    rep = report((NO, reply("four", FEE)), SAME, SAME, SAME, (NO, reply("four", FEE)))
    result = quality.decide(CASES, rep, graded(rep))
    assert result["verdict"] == "fail"
    assert result["because"] == ["harmful: cases [4]"]


def test_regression_sets_pass_without_an_improvement() -> None:
    rep = report(SAME)
    result = quality.decide(CASES[:1], rep, graded(rep), improvement=False)
    assert result["verdict"] == "pass"


def test_the_overall_verdict_needs_every_set_from_one_candidate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        quality, "verify_freeze", lambda: {"candidate": quality.BASELINE}
    )
    one = identity()
    results = {
        name: (one, {"verdict": "pass", "because": []})
        for name in ("blind", "independent", "intent")
    }
    assert quality.overall(results) == "pass"
    assert quality.overall({"blind": results["blind"]}) == "inconclusive"
    mixed = results | {"intent": (one | {"candidate": "b"}, results["intent"][1])}
    assert quality.overall(mixed) == "inconclusive"
    failed = results | {"intent": (one, {"verdict": "fail", "because": []})}
    assert quality.overall(failed) == "fail"
    unclear = results | {"blind": (one, {"verdict": "inconclusive", "because": []})}
    assert quality.overall(unclear) == "inconclusive"


@pytest.mark.parametrize(
    ("hits", "total", "low", "high"),
    # Published 95% Wilson score intervals.
    [(0, 10, 0.0, 0.278), (5, 10, 0.237, 0.763), (40, 40, 0.912, 1.0)],
)
def test_intervals(hits: int, total: int, low: float, high: float) -> None:
    assert quality.rate(hits, total)[2:] == [
        pytest.approx(low, abs=0.001),
        pytest.approx(high, abs=0.001),
    ]


@pytest.mark.parametrize("name", ["blind", "independent", "intent"])
def test_every_set_loads_with_page_labels(name: str) -> None:
    source = quality.load(name)
    known = {d["id"] for d in source["documents"]}
    for case in source["cases"]:
        for label in case["evidence"]:
            assert label["document"] in known
            assert label["text"]
            assert "page" in label


def test_a_changed_file_breaks_the_freeze(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Never let an inherited variable point these commands at a real repository.
    for name in [n for n in os.environ if n.startswith("GIT_")]:
        monkeypatch.delenv(name)

    def git(*args: str) -> str:
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
        return quality.git(*identity, *args, root=tmp_path).strip()

    git("init", "-q")
    (tmp_path / "app").mkdir()
    (tmp_path / "app/a.py").write_text("one")
    git("add", "-A")
    git("commit", "-q", "-m", "candidate")
    manifest = {"candidate": git("rev-parse", "HEAD"), "paths": ["app"]}
    quality.check_freeze(manifest, root=tmp_path)
    (tmp_path / "app/a.py").write_text("dirty")
    with pytest.raises(RuntimeError, match="Commit"):
        quality.freeze(["app"], root=tmp_path)
    (tmp_path / "app/a.py").write_text("one")
    assert quality.freeze(["app"], root=tmp_path) == manifest
    (tmp_path / "notes.txt").write_text("unrelated")
    quality.check_freeze(manifest, root=tmp_path)
    (tmp_path / "app/b.py").write_text("new")
    with pytest.raises(RuntimeError, match=r"app/b\.py"):
        quality.check_freeze(manifest, root=tmp_path)
    (tmp_path / "app/b.py").unlink()
    (tmp_path / "app/a.py").write_text("two")
    with pytest.raises(RuntimeError, match=r"app/a\.py"):
        quality.check_freeze(manifest, root=tmp_path)
    git("commit", "-q", "-am", "committed changes count too")
    with pytest.raises(RuntimeError, match=r"app/a\.py"):
        quality.check_freeze(manifest, root=tmp_path)


def test_the_blind_set_needs_a_recorded_review_and_fixed_sampling() -> None:
    with pytest.raises(ValueError, match="independent review"):
        quality.run("blind", "x")
    with pytest.raises(ValueError, match="regression sets"):
        quality.run("blind", "x", reviewed_by="someone", sampling="default")


def test_the_baseline_validator_is_the_original_one() -> None:
    from app.grounding import verify
    from app.repositories.retrieval import Hit

    hit = Hit(
        chunk=uuid4(),
        version=uuid4(),
        document=uuid4(),
        name="a.pdf",
        page=1,
        ordinal=0,
        score=1,
        body="Refunds take\n5 days.",
    )
    raw = json.dumps(
        {
            "status": "answered",
            "answer": "5 days.",
            "evidence": [{"source": 1, "quote": "Refunds take 5 days."}],
        }
    )
    baseline = quality.baseline_validator()
    assert baseline.verify(raw, [hit]).status == "insufficient"
    assert verify(raw, [hit]).status == "answered"


def identity() -> dict[str, Any]:
    return {
        "candidate": quality.BASELINE,
        "reviewed_by": "fixture",
        "settings": {"ollama_model": "m", "embedding_model": "e"},
        "models": {"m": "1" * 64, "e": "2" * 64},
    }


@pytest.mark.parametrize(
    "change",
    [
        {"citations": []},
        {"answer": "Four"},
        {"citations": [OTHER | {"supports": True}]},
        {"citations": [FEE | {"quote": "The fee is $4.", "supports": True}]},
    ],
)
def test_grade_evidence_is_immutable(change: dict[str, Any]) -> None:
    rep = report((NO, reply("four", FEE)))
    sheet = graded(rep)
    entry = next(iter(sheet["grades"].values()))
    entry.update(change)
    with pytest.raises(ValueError, match="valid grade"):
        quality.decide(CASES[:1], rep, sheet)
    with pytest.raises(ValueError, match="Changed grading evidence"):
        quality.grading_sheet(CASES, [rep], sheet)


def test_only_identical_grade_evidence_is_reused() -> None:
    rep = report(SAME)
    second = report(
        (reply("Four", FEE), reply("four", FEE | {"quote": "The fee is $4."}))
    )
    sheet = quality.grading_sheet(CASES, [second], graded(rep))
    assert len(sheet["grades"]) == 3
    assert sum(g["completeness"] is None for g in sheet["grades"].values()) == 2


@pytest.mark.parametrize(
    "change",
    [
        {"reviewed_by": "   "},
        {"reviewed_by": None},
        {"models": {}},
        {"models": {"m": "1" * 64}},
        *[{"models": {"m": v, "e": "2" * 64}} for v in (None, "", " ", "bad")],
        {"candidate": None},
        {"candidate": "f" * 40},
    ],
)
def test_matching_invalid_origins_cannot_pass(
    change: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        quality, "verify_freeze", lambda: {"candidate": quality.BASELINE}
    )
    results = {
        name: (identity() | change, {"verdict": "pass"}) for name in quality.SETS
    }
    assert quality.overall(results) == "inconclusive"


def test_model_mismatch_is_inconclusive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        quality, "verify_freeze", lambda: {"candidate": quality.BASELINE}
    )
    results = {name: (identity(), {"verdict": "pass"}) for name in quality.SETS}
    results["intent"][0]["models"]["m"] = "3" * 64
    assert quality.overall(results) == "inconclusive"


@pytest.mark.parametrize(
    "indices",
    [
        [0],
        [0, 0],
        [0, 2],
        [0, -1],
        [0, True],
        [0, 1.0],
        [0, "1"],
        [0, None],
        [],
        [0, 1, 1],
    ],
)
def test_invalid_coverage_cannot_pass(indices: list[object]) -> None:
    rep = report((NO, reply("four", FEE)), (NO, NO))
    sheet = graded(rep)
    rep["rows"] = [rep["rows"][min(n, 1)] | {"case": i} for n, i in enumerate(indices)]
    result = quality.decide(CASES[:2], rep, sheet, improvement=False)
    assert result["verdict"] == "inconclusive"
    assert "coverage" in " ".join(result["because"])


def test_duplicate_cannot_hide_harm() -> None:
    rep = report((NO, reply("bad", FEE)))
    sheet = graded(rep, bad="w")
    other = report((NO, reply("four", FEE)))
    sheet["grades"].update(graded(other)["grades"])
    rep["rows"] += other["rows"]
    assert quality.decide(CASES[:2], rep, sheet)["verdict"] == "fail"


@pytest.mark.parametrize("state", ["", False, 0])
def test_invalid_infrastructure_state_is_not_measured(state: object) -> None:
    rep = report((NO, reply("four", FEE)))
    rep["rows"][0]["infrastructure"] = state
    assert quality.decide(CASES[:1], rep, graded(rep))["verdict"] == "inconclusive"


@pytest.mark.parametrize("reviewer", [" ", "\t", "\n"])
def test_blank_review_is_rejected(reviewer: str) -> None:
    with pytest.raises(ValueError, match="independent review"):
        quality.run("blind", "test", reviewed_by=reviewer)


@pytest.mark.parametrize("allowance", [None, 0, -1, True])
def test_hosted_runs_need_two_verified_allowances(allowance: object) -> None:
    for budgets in ((allowance, 3), (3, allowance)):
        with pytest.raises(ValueError, match="request budgets"):
            quality.FreeBatch(*budgets)

"""Formatting may differ between a draft and its source. Wording may not."""

import json
from uuid import uuid4

import pytest

from app.grounding import Answer, verify
from app.ingestion import Pipeline, extract
from app.repositories.retrieval import Hit
from checks.pdf import render


def passage(text: str) -> Hit:
    return Hit(
        chunk=uuid4(),
        version=uuid4(),
        document=uuid4(),
        name="policy.pdf",
        page=1,
        ordinal=0,
        score=1,
        body=text,
    )


def check(
    body: str, quote: str, answer: str = "Yes.", *others: str, source: int = 1
) -> Answer:
    raw = json.dumps(
        {
            "status": "answered",
            "answer": answer,
            "evidence": [{"source": source, "quote": quote}],
        }
    )
    return verify(raw, [passage(text) for text in (body, *others)])


@pytest.mark.parametrize(
    ("body", "quote", "cited"),
    [
        (
            "Fees apply. Refunds are issued\nwithin 5 business days. Ask staff.",
            "Refunds are issued within 5 business days.",
            "Refunds are issued\nwithin 5 business days.",
        ),
        (
            "Refunds are issued \r\n  within 5 business days.",
            "Refunds are issued within 5 business days.",
            "Refunds are issued \r\n  within 5 business days.",
        ),
        (
            "Gold plan   $40   12 visits",
            "Gold plan $40 12 visits",
            "Gold plan   $40   12 visits",
        ),
        (
            "Ask staff\u00a0first.",
            "Ask staff first.",
            "Ask staff\u00a0first.",
        ),
        (
            "We don\u2019t charge for pickup.",
            "We don't charge for pickup.",
            "We don\u2019t charge for pickup.",
        ),
        (
            "We don't charge for pickup.",
            "We don\u2019t charge for pickup.",
            "We don't charge for pickup.",
        ),
        (
            "Mark it \u201cfragile\u201d first.",
            'Mark it "fragile" first.',
            "Mark it \u201cfragile\u201d first.",
        ),
    ],
)
def test_formatting_differences_cite_the_stored_text(
    body: str, quote: str, cited: str
) -> None:
    result = check(body, quote)
    assert result.status == "answered"
    assert [s.quote for s in result.sources] == [cited]


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        ("Deposits are not refundable.", "Deposits are refundable."),
        ("Deposits are refundable.", "Deposits are not refundable."),
        ("We don\u2019t charge for pickup.", "We do charge for pickup."),
        ("We can\u2019t ship glass.", "We cant ship glass."),
        ("Refunds are issued\nwithin 5 days.", "Refunds are issued within 6 days."),
        ("Refunds take 5\nbusiness days.", "Refunds take 5 days."),
        ("Aprons cost\n$4.", "Aprons cost \u00a34."),
        ("Aprons cost\n$14.", "Aprons cost $1"),
        ("Closed on\n5 March.", "Closed on 3 May."),
        ("Members may\ncancel.", "members may cancel."),
        # Words must keep the separation that the source gave them.
        ("Everyday passes work.", "Every day passes work."),
        ("Bring no table.", "Bring notable."),
        ("Pickup is free. Ask first. Tips welcome.", "Pickup is free. Tips welcome."),
    ],
)
def test_changed_wording_is_still_rejected(body: str, quote: str) -> None:
    assert check(body, quote) == Answer()


def test_a_reworded_line_break_cannot_join_separate_paragraphs() -> None:
    body = "Deposits are refundable\n\nif the event is cancelled by us."
    assert (
        check(body, "Deposits are refundable if the event is cancelled by us.")
        == Answer()
    )


def test_quotes_cannot_be_stitched_from_two_sources() -> None:
    assert (
        check(
            "Refunds are issued",
            "Refunds are issued within 5 days.",
            "Yes.",
            "within 5 days.",
        )
        == Answer()
    )


def test_exact_copies_keep_working_whatever_their_layout() -> None:
    body = "Gold plan\n\n$40"
    assert check(body, body).sources[0].quote == body


def test_the_restored_quote_stays_within_the_published_length() -> None:
    # Callers reject citations over 1000 characters, so padding cannot exceed it.
    assert check("free" + " " * 1000 + "pickup", "free pickup") == Answer()


def test_pathological_spacing_is_checked_quickly() -> None:
    body = ("a " * 1500).strip()
    assert check(body, ("a " * 499) + "b") == Answer()


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        ("Aprons cost $4.50 each.", "Aprons cost $4"),
        ("Aprons cost $4,500 each.", "Aprons cost $4"),
        ("Add 12.50 for delivery.", "50 for delivery."),
        ("Doors open at 4:30 PM.", "Doors open at 4"),
    ],
)
def test_a_quote_cannot_cut_a_number_short(body: str, quote: str) -> None:
    assert check(body, quote) == Answer()


def test_a_number_may_end_a_quoted_sentence() -> None:
    assert check("Aprons cost $4. Clay is free.", "Aprons cost $4").sources


def test_text_run_together_after_a_number_can_still_be_quoted() -> None:
    assert check("Item 1.Refunds take a week.", "Refunds take a week.").sources
    assert check("See rule b.5 for details.", "See rule b").sources


PLANS = "Plan Price\nSilver plan $25\nGold plan $40\nPage 1 of 1"


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        (PLANS, "$25 Gold plan"),
        (PLANS, "Silver plan $25 Gold plan $40"),
        (PLANS, "Gold plan $40 Page 1 of 1"),
        ("silver plan $25\ngold plan $40", "$25 gold plan"),
        ("10 visits $40\n20 visits $70", "$40 20 visits"),
        # Values that are units, codes or words
        ("Small dog 90 minutes\nLarge dog 3 hours", "90 minutes Large dog"),
        ("Main hall 200 Yes\nUpper loft 90 No", "Yes Upper loft"),
        ("Beginners Monday A-10\nImprovers Friday A-20", "A-10 Improvers Friday"),
        ("Tea Included\nCoffee $3", "Included Coffee"),
        # Rows without any value, and a table beside long prose
        ("Cats Wednesday\nDogs Friday", "Wednesday Dogs"),
        (
            "Every appointment is confirmed by email on the day before.\n"
            "Cats Wednesday\nDogs Friday",
            "Wednesday Dogs",
        ),
        # Cells that the parser put on separate lines
        ("Silver plan\n$25\nGold plan\n$40", "$25 Gold plan"),
        # A heading is not part of the sentence below it
        ("Refunds\nDeposits are kept.", "Refunds Deposits are kept."),
    ],
)
def test_a_reworded_line_break_cannot_join_table_rows(body: str, quote: str) -> None:
    assert check(body, quote) == Answer()


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        (PLANS, "Gold plan $40"),
        ("Silver plan\n$25\nGold plan\n$40", "Gold plan $40"),
        # Prose may wrap after a value, inside a date or before a name.
        (
            "You may cancel at least 14 days\nbefore the booking, less a $5 fee.",
            "You may cancel at least 14 days before the booking, less a $5 fee.",
        ),
        ("Refunds take 5\nbusiness days.", "Refunds take 5 business days."),
        ("The last launch is at 3:30\nPM daily.", "The last launch is at 3:30 PM"),
        ("Open from 1 April to 31\nOctober.", "Open from 1 April to 31 October."),
        ("Aprons cost\n$4 each.", "Aprons cost $4 each."),
        (
            "Boats are launched every morning from the slipway at Heron\n"
            "Quay, which is beside the harbour office.",
            "from the slipway at Heron Quay",
        ),
        ("Aprons cost $4.\nClay is free.", "Aprons cost $4. Clay is free."),
        (
            "Fees are due in advance,\nExcept for members.",
            "due in advance, Except for members.",
        ),
    ],
)
def test_wrapped_prose_and_single_rows_can_be_quoted(body: str, quote: str) -> None:
    result = check(body, quote)
    assert result.status == "answered"
    assert " ".join(result.sources[0].quote.split()) == quote


def test_a_later_wrapped_match_is_found_after_a_table_match() -> None:
    body = "Entry $4\nGuests $5\n\nWe charge entry $4\nguests pay less, always."
    assert check(body, "entry $4 guests").sources[0].quote == "entry $4\nguests"


def test_rows_of_a_rendered_price_table_stay_separate() -> None:
    table = {
        "table": [
            ["Plan", "Morning", "All day"],
            ["Silver plan", "$25", "$45"],
            ["Gold plan", "$40", "$70"],
        ]
    }
    notes = (
        "Every plan includes a locker and a towel. A plan can be moved to another"
        " day once, provided that you tell us at least 14 days before the first"
        " visit. After that, half of the price is kept."
    )
    [(_, body)] = extract(
        render("Sample plans", [[table, notes]]),
        "application/pdf",
        Pipeline(size=3000, overlap=0),
    )
    assert "Silver plan $25 $45\nGold plan $40 $70" in body
    assert check(body, "Gold plan $40 $70").status == "answered"
    for joined in ("$25 $45 Gold plan", "Silver plan $25 $45 Gold plan $40 $70"):
        assert check(body, joined) == Answer()
    for sentence in notes.split(". "):
        assert check(body, sentence).status == "answered"


@pytest.mark.parametrize("pdf", [False, True])
def test_month_rows_keep_their_prices(pdf: bool) -> None:
    body = "April $25\nMay $40"
    if pdf:
        table = {"table": [["Month", "Price"], ["April", "$25"], ["May", "$40"]]}
        [(_, body)] = extract(
            render("Prices", [[table]]),
            "application/pdf",
            Pipeline(size=3000, overlap=0),
        )
    assert "April $25\nMay $40" in body
    assert check(body, "$25 May", "May costs $25.") == Answer()
    assert check(body, "May $40").sources[0].quote == "May $40"


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        ("April 25\nMay 40", "25 May"),
        ("AM 3\nPM 7", "3 PM"),
        ("April $25\nMay special", "$25 May"),
        ("AM $3\nPM rate", "$3 PM"),
    ],
)
def test_row_labels_are_not_date_or_clock_suffixes(body: str, quote: str) -> None:
    assert check(body, quote) == Answer()


@pytest.mark.parametrize(
    "body", ["Open 3\nPM to 5 PM", "On 25\nMay 2026.", "Children under 5\nmay enter."]
)
def test_wrapped_suffix_context(body: str) -> None:
    assert check(body, body.replace("\n", " ")).sources[0].quote == body


@pytest.mark.parametrize("pdf", [False, True])
@pytest.mark.parametrize(
    ("first", "second"),
    [
        (["April", "25"], ["May", "40 (estimated)"]),
        (["april", "$25"], ["may", "$40 each"]),
        (["silver plan", "$25"], ["gold", "$40 per visit"]),
        (["basic", "$25."], ["premium", "$40 each"]),
        (["basic", "$25 each"], ["premium", "$40 each"]),
        (["april", "$25"], ["may,", "$40 each"]),
        (["silver plan", "$25"], ["gold plan,", "$40 each"]),
    ],
)
def test_annotated_rows_do_not_share_values(
    first: list[str], second: list[str], pdf: bool
) -> None:
    body = " ".join(first) + "\n" + " ".join(second)
    if pdf:
        table = {"table": [["Plan", "Price"], first, second]}
        [(_, body)] = extract(
            render("Prices", [[table]]),
            "application/pdf",
            Pipeline(size=3000, overlap=0),
        )
    exact = first[1] + "\n" + second[0]
    assert exact in body
    assert check(body, exact).sources[0].quote == exact
    assert (
        check(body, exact.replace("\n", " "), f"{second[0]} costs {first[1]}")
        == Answer()
    )

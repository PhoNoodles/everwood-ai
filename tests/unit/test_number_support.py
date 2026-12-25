"""An answer may reformat a cited quantity. It may not change it."""

import json

import pytest

from app.grounding import Answer, verify
from tests.unit.test_quote_matching import passage


def check(cited: str, answer: str) -> Answer:
    raw = json.dumps(
        {
            "status": "answered",
            "answer": answer,
            "evidence": [{"source": 1, "quote": cited}],
        }
    )
    return verify(raw, [passage(cited)])


@pytest.mark.parametrize(
    ("cited", "answer"),
    [
        ("Pickup ends at 4 PM.", "Pickup ends at 4PM."),
        ("Pickup ends at 4PM.", "Pickup ends at 4 pm."),
        ("Pickup ends at 4 p.m. daily.", "Pickup ends at 4 PM."),
        ("Pickup ends at 4 PM.", "Pickup ends at 4:00 PM."),
        ("Pickup ends at 4:30 PM.", "Pickup ends at 4:30pm."),
        ("Repairs have a 14 day warranty.", "The warranty is 14 days."),
        ("Repairs have a 14-day warranty.", "The warranty is 14 days."),
        ("The warranty is 14 days.", "It is a 14-day warranty."),
        ("Allow 5 business days.", "Allow 5\nbusiness days."),
        ("Aprons cost $4.", "Aprons cost $4.00."),
        ("Aprons cost $4.00.", "Aprons cost $4."),
        ("Hire costs $1,200.", "Hire costs $1200."),
        ("Hire costs $1200.00.", "Hire costs $1,200."),
        ("Members save 15%.", "Members save 15 %."),
        ("Members save 15 percent.", "Members save 15%."),
    ],
)
def test_equivalent_formats_are_supported(cited: str, answer: str) -> None:
    result = check(cited, answer)
    assert result.status == "answered"
    assert result.answer == answer
    assert result.sources[0].quote == cited


@pytest.mark.parametrize(
    ("cited", "answer"),
    [
        # Amounts and currencies
        ("Aprons cost $4.", "Aprons cost $4.50."),
        ("Aprons cost $4.50.", "Aprons cost $4."),
        ("Aprons cost $4.50.", "Aprons cost $45.0."),
        ("Aprons cost $4.", "Aprons cost \u00a34."),
        ("Aprons cost $4.", "Aprons cost \u20ac4."),
        ("Hire costs $1,200.", "Hire costs $1.20."),
        ("Hire costs $1,200.", "Hire costs $12,00."),
        # A dot can group thousands in euro prices, so it is never reinterpreted.
        ("Hire costs \u20ac1.200.", "Hire costs \u20ac1.20."),
        ("Hire costs \u20ac1,200.", "Hire costs \u20ac1200."),
        # Units
        ("Allow 14 days.", "Allow 14 weeks."),
        ("Allow 14-day delivery.", "Allow 14-hour delivery."),
        ("Allow 5 business days.", "Allow 5 days."),
        ("Allow 5 days.", "Allow 5 business days."),
        ("Members save 15%.", "Members save $15."),
        ("Members save 15 percent.", "Members save 15 days."),
        # Times
        ("Pickup ends at 4 PM.", "Pickup ends at 4 AM."),
        ("Pickup ends at 4 p.m. daily.", "Pickup ends at 4 a.m. daily."),
        ("Pickup ends at 4:30 PM.", "Pickup ends at 4 PM."),
        ("Pickup runs 10:15 to 11:45.", "Pickup runs 10:45 to 11:15."),
        # Plain numbers and identifiers keep every digit.
        ("Install version 3.1.", "Install version 3.10."),
        ("Kit WP-04 has mint.", "Kit WP-4 has mint."),
        ("Closed on 5 March 2027.", "Closed on 6 March 2027."),
    ],
)
def test_changed_quantities_are_rejected(cited: str, answer: str) -> None:
    assert check(cited, answer) == Answer()


def test_a_number_from_the_question_alone_is_not_evidence() -> None:
    # Deliberate: a customer can state a false number and invite agreement.
    cited = "Cancel at least 24 hours before."
    assert check(cited, "Yes, 30 hours is enough for the 24 hours needed.") == Answer()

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


@pytest.mark.parametrize(
    ("cited", "answer"),
    [
        # Accepted before this milestone and must stay accepted
        ("We open 9am-5pm.", "We are open from 9 to 5pm."),
        ("We open 9am to 5pm.", "Opening is at 9."),
        ("Doors open at 9:00 AM.", "Doors open at 9."),
        ("A 14-day limit applies.", "The limit in days is 14."),
        ("Members save 15 percent.", "The percentage saved is 15."),
        ("Entry is $50 - day pass only.", "Entry costs $50."),
        ("A $50-day pass is sold.", "The pass costs $50."),
        # One suffix covers a range
        ("Open 10-4pm.", "Open 10am to 4pm."),
        ("Open 10-4pm.", "Open 10 AM to 4 PM."),
        ("Open 9-11am.", "Open 9am to 11am."),
        ("Open 9\u201311 AM.", "Open 9 AM to 11 AM."),
        ("Open 1 to 5 PM.", "Open 1 PM to 5 PM."),
        ("Open 12-4pm.", "Open 12pm to 4pm."),
        ("Open 10-12pm.", "Open 10am to 12pm."),
        ("Open 10:00-4:30 pm.", "Open 10am to 4:30pm."),
    ],
)
def test_supported_times_and_amounts_stay_accepted(cited: str, answer: str) -> None:
    assert check(cited, answer).status == "answered"


@pytest.mark.parametrize(
    ("cited", "answer"),
    [
        ("Open 10-4pm.", "Open 10pm to 4pm."),
        ("Open 10-4pm.", "Open 10am to 4am."),
        ("Open 9-11am.", "Open 9pm to 11am."),
        ("Open 1-5pm.", "Open 1am to 5pm."),
        ("Open 12-4pm.", "Open 12am to 4pm."),
        ("Rooms 10 and 4pm.", "Room 10am."),
        ("A 14-day limit applies.", "The limit is 14 hours."),
        ("A 14-day limit applies.", "The limit is $14."),
        ("Doors open at 9:00 AM.", "Doors open at 9 PM."),
        ("Doors open at 9:30 AM.", "Doors open at 9."),
        # A unit or AM/PM that the source never gives is not supported.
        ("Doors open at 5:30.", "Doors open at 5:30 PM."),
        ("See rule 14.", "The limit is 14-day."),
    ],
)
def test_inferred_times_and_units_are_bounded(cited: str, answer: str) -> None:
    assert check(cited, answer) == Answer()


MEANINGS = [
    ["9 AM", "9am", "9 a.m.", "9:00 AM", "9:00am"],
    ["9 PM", "9pm", "9 p.m.", "9:00 PM"],
    ["9:30 AM", "9:30am", "9:30 a.m."],
    ["14 days", "14 day", "14-day"],
    ["14 business days", "14-business-day", "14 business-day"],
    ["14 hours", "14-hour"],
    ["14%", "14 %", "14 percent"],
    ["$14", "$14.00"],
    ["$14.50"],
    ["\u00a314", "\u00a314.00"],
    ["\u20ac14"],
    ["$1,400", "$1400", "$1,400.00"],
    ["\u20ac1.400"],
    ["\u20ac1,400"],
]


@pytest.mark.parametrize("source", [f for forms in MEANINGS for f in forms])
def test_every_format_supports_its_own_meaning_and_no_other(source: str) -> None:
    for forms in MEANINGS:
        for form in forms:
            result = check(f"The value is {source} here.", f"It is {form} here.")
            expected = "answered" if source in forms else "insufficient"
            assert result.status == expected, form


@pytest.mark.parametrize(
    ("source", "answer"),
    [
        ("0:00-4pm", "0 PM"),
        ("9:75-5pm", "9:75 AM"),
        ("9-5:60pm", "9 AM"),
        ("9-0pm", "9 AM"),
        ("13-5pm", "13 AM"),
        ("9-13pm", "9 PM"),
        ("9-9pm", "9 AM"),
        ("9:00:30-5pm", "30 AM"),
    ],
)
def test_invalid_ranges_imply_no_suffix(source: str, answer: str) -> None:
    assert check(source, answer) == Answer()


@pytest.mark.parametrize(
    ("source", "answer"),
    [
        ("10-4pm", "10 AM to 4 PM"),
        ("1-5pm", "1 PM to 5 PM"),
        ("12-4pm", "12 PM to 4 PM"),
        ("11:59-12pm", "11:59 AM"),
    ],
)
def test_valid_range_boundaries(source: str, answer: str) -> None:
    assert check(source, answer).status == "answered"

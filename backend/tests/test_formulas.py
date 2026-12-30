"""LaTeX formulas in questions and explanations: the clean-up of a chatbot's Markdown must leave
them exactly as written."""

import pytest
from test_question_banks import _upload
from test_review import concept, item
from test_review import course as course

from app.services.learning.choices import detect, tidy

API = "/api/v1"
FORMULAS = [
    r"Vale \(x_1 = \frac{a}{b}\), con \(y\) fisso.",
    r"$$\left\{ a \, \middle| \, b \right\} = \{1, 2\}$$",
    "Prima.\n$$\\begin{aligned} a &= b \\\\\n c &= d \\end{aligned}$$\nDopo.",
    r"\(\$100 \times (1 + r)^{2} = \$121\)",
    r"\(a__b__c\)",
    "$$NIM = \\frac{a}{b}$$\nHere \\(NIM\\) is the margin, \\(FCInv\\) the investment.",
]


@pytest.mark.parametrize("text", FORMULAS)
def test_tidying_keeps_formulas_as_written(text):
    assert tidy(text) == text


def test_tidying_still_cleans_the_text_around_a_formula():
    assert tidy(r"**Tasso\:** 1\. vale \(r_f\) \(art. 5\)\ ") == r"Tasso\: 1. vale \(r_f\) (art. 5)"
    # A set of initials alone is a pair of escaped brackets, not a formula.
    assert tidy(r"Il testo unico \(TUIR\)") == "Il testo unico (TUIR)"
    assert tidy(r"**Con \(x_1\) dentro**") == r"Con \(x_1\) dentro"


def test_looking_for_multiple_choice_leaves_the_courses_formulas_alone(client, course):
    headers, course_id, _, topic_id = course
    text = FORMULAS[0]
    made = item(
        client,
        headers,
        concept(client, headers, topic_id)["id"],
        expected_knowledge=text,
        essential_points=[r"\(x_1\) e \(\frac{a}{b}\)"],
    )
    done = client.post(f"{API}/courses/{course_id}/learning-items/detect-choices", headers=headers)
    assert done.status_code == 200
    [after] = client.get(
        f"{API}/concepts/{made['concept_id']}/learning-items", headers=headers
    ).json()
    assert after["expected_knowledge"] == text
    assert after["essential_points"] == [r"\(x_1\) e \(\frac{a}{b}\)"]


def test_options_keep_their_formulas_and_escaped_letters_are_still_read():
    found = detect(
        "Quanto vale?\n\\(A\\) \\(x_1^*\\)\n\\(B\\) \\(\\frac{a}{b}\\)\n**C\\)** zero", r"\(B\)"
    )
    assert found is not None
    stem, options = found
    assert stem == "Quanto vale?"
    assert [o["text"] for o in options] == [r"\(x_1^*\)", r"\(\frac{a}{b}\)", "zero"]
    assert [o["correct"] for o in options] == [False, True, False]


def test_an_imported_bank_keeps_its_formulas(client, course):
    headers, course_id, _, _ = course
    bank = (
        "Domanda: Quanto vale \\(x_1\\)?\n"
        "Risposta: Vale \\(x_1 = \\frac{a}{b}\\) \\*sempre\\*.\n"
        "$$\n\\left\\{ a \\right\\} \\\\\n= \\{1\\}\n$$\n"
    )
    document = _upload(client, headers, course_id, "b.md", bank.encode())
    assert document["status"] == "READY", document["error_message"]
    [made] = client.get(f"{API}/courses/{course_id}/learning-items", headers=headers).json()
    assert made["questions"][0]["text"] == r"Quanto vale \(x_1\)?"
    assert made["expected_knowledge"] == (
        r"Vale \(x_1 = \frac{a}{b}\) *sempre*. $$ \left\{ a \right\} \\ = \{1\} $$"
    )

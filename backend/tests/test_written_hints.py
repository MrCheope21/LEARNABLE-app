"""A hint written by the question's author: uploaded with the question ("Suggerimento:"), edited
by hand, and shown by "Show hint" instead of the automatic cues (2026-12-03)."""

import io

from docx import Document
from test_question_banks import _outline  # noqa: F401
from test_review import FULL, answer, concept, item
from test_xp_consolidation import course, hint, studied  # noqa: F401

from app.services.documents.blocks import Block
from app.services.question_banks.converting import Card, _as_text
from app.services.question_banks.parsing import parse_question_bank


def pairs(text):
    return parse_question_bank([Block(text=text)]).pairs


def test_the_hint_line_is_read_wherever_it_is_after_the_question():
    [after] = pairs(
        "Domanda: Che cos'è l'IRES?\nRisposta: Un'imposta.\n"
        "Suggerimento: pensa a chi la paga.\nPriorità: 1"
    )
    assert after.hint.startswith("pensa a chi la paga.")
    assert after.answer == "Un'imposta."
    [before] = pairs("Question: Q?\nHint: think of who.\n\nAnswer: A long\nanswer.")
    assert (before.hint, before.answer) == ("think of who.", "A long answer.")
    [none] = pairs("Domanda: Q?\nRisposta: Il suggerimento del testo resta nella risposta.")
    assert none.hint == ""


def test_converted_cards_keep_their_hint():
    text = _as_text([Card("Q?", "A.", hint="una pista")])
    [pair] = pairs(text)
    assert (pair.answer, pair.hint) == ("A.", "una pista")


def upload_bank(client, headers, course_id, lines):
    document = Document()
    for line in lines:
        document.add_paragraph(line)
    data = io.BytesIO()
    document.save(data)
    return client.post(
        f"/api/v1/courses/{course_id}/documents",
        files={"file": ("banca.docx", data.getvalue())},
        data={"purpose": "QUESTION_BANK"},
        headers=headers,
    )


def items_of(client, headers, course_id):
    outline = client.get(f"/api/v1/courses/{course_id}/learning-items", headers=headers)
    assert outline.status_code == 200, outline.text
    body = outline.json()
    return body["items"] if isinstance(body, dict) else body


def test_an_uploaded_hint_with_a_priority_line_is_stored(client, course):  # noqa: F811
    headers, course_id, _ = course
    response = upload_bank(
        client,
        headers,
        course_id,
        [
            "Domanda: Qual è il presupposto dell'IRES?",
            "Risposta: Il possesso di redditi da parte di società ed enti.",
            "Suggerimento: parti da chi sono i soggetti passivi.",
            "Priorità: 3",
        ],
    )
    assert response.status_code in (200, 201, 202), response.text
    [stored] = items_of(client, headers, course_id)
    assert stored["hint"] == "parti da chi sono i soggetti passivi."
    assert stored["priority"] == 3
    assert "Suggerimento" not in stored["expected_knowledge"]


def test_show_hint_gives_the_authors_words(client, course, db_session):  # noqa: F811
    headers, _, topic_id = course
    c = concept(client, headers, topic_id)
    it = item(client, headers, c["id"], hint="Pensa a chi deve restituire.")
    session = studied(client, headers, c["id"]).json()
    shown = hint(client, headers, session["id"]).json()
    assert (shown["revealed"], shown["text"], shown["terms"], shown["point_count"]) == (
        True,
        "Pensa a chi deve restituire.",
        [],
        None,
    )
    assert answer(client, headers, session["id"], FULL).json()["hint_used"] is True

    # Cleared by hand: the automatic cues come back.
    patched = client.patch(f"/api/v1/learning-items/{it['id']}", json={"hint": ""}, headers=headers)
    assert patched.json()["hint"] is None

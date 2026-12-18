"""
Reading statistics endpoint.
"""

from datetime import date

import pytest

from lute.db import db
from tests.utils import make_book


def _read_new_book(client, language, text):
    book = make_book("Hola", text, language)
    db.session.add(book)
    db.session.commit()
    response = client.post(f"/api/v1/books/{book.id}/pages/1/read", json={})
    assert response.status_code == 204


@pytest.mark.usefixtures("empty_db")
def test_no_reads(client):
    "No languages and no streak."
    response = client.get("/api/v1/stats")
    assert response.status_code == 200
    assert response.json == {"readingStreak": 0, "languages": []}


@pytest.mark.usefixtures("empty_db")
def test_stats_after_reading(client, spanish, english):
    "Languages with reads, by name, with today's words and the day."
    _read_new_book(client, spanish, "Hola gato amigo.")
    _read_new_book(client, english, "Hello cat.")
    body = client.get("/api/v1/stats").json
    assert body["readingStreak"] == 1
    assert [lang["name"] for lang in body["languages"]] == ["English", "Spanish"]
    spanish_stats = body["languages"][1]
    assert spanish_stats["languageId"] == spanish.id
    assert spanish_stats["wordsRead"] == {
        "today": 3,
        "week": 3,
        "month": 3,
        "year": 3,
        "total": 3,
    }
    today = date.today().isoformat()
    assert spanish_stats["days"] == [{"date": today, "words": 3, "runningTotal": 3}]

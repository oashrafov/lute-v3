"""
Language endpoints.
"""

import pytest

from lute.db import db
from tests.utils import make_book, add_terms
from tests.api.utils import assert_problem, problem_fields


@pytest.mark.usefixtures("empty_db")
def test_list_languages_with_counts(client, spanish, english):
    "Languages by name, with book counts and non-unknown term counts."
    db.session.add(make_book("Hola", "Hola.", spanish))
    terms = add_terms(spanish, ["gato", "perro"])
    terms[0].status = 0
    db.session.add(terms[0])
    db.session.commit()

    body = client.get("/api/languages").json
    assert body == [
        {
            "id": english.id,
            "name": "English",
            "textDirection": "ltr",
            "bookCount": 0,
            "termCount": 0,
        },
        {
            "id": spanish.id,
            "name": "Spanish",
            "textDirection": "ltr",
            "bookCount": 1,
            "termCount": 1,
        },
    ]


def test_get_language(client, spanish):
    "Saved language with its dictionaries."
    body = client.get(f"/api/languages/{spanish.id}").json
    assert body["id"] == spanish.id
    assert body["name"] == "Spanish"
    assert body["parserType"] == "spacedel"
    assert body["textDirection"] == "ltr"
    d = body["dictionaries"][0]
    assert set(d.keys()) == {
        "id",
        "usedFor",
        "type",
        "url",
        "isActive",
        "hostname",
        "label",
    }
    assert d["type"] in ("embedded", "popup")
    assert d["usedFor"] in ("terms", "sentences")


def test_get_missing_language_is_404(client):
    "No such language."
    assert_problem(client.get("/api/languages/9999"), 404)


@pytest.mark.usefixtures("empty_db", "spanish")
def test_presets_exclude_existing_languages(client):
    "Spanish is already added."
    names = client.get("/api/languages/presets").json
    assert "English" in names
    assert "Spanish" not in names


def test_get_preset(client):
    "Settings of a predefined language; no ids, it isn't saved."
    body = client.get("/api/languages/presets/English").json
    assert body["name"] == "English"
    assert "id" not in body
    assert all(d["id"] is None for d in body["dictionaries"])


def test_get_unknown_preset_is_404(client):
    "No such preset."
    assert_problem(client.get("/api/languages/presets/Klingon"), 404)


def test_defaults(client):
    "Domain defaults for a new language."
    body = client.get("/api/languages/defaults").json
    assert body["name"] == ""
    assert body["parserType"] == "spacedel"
    assert body["dictionaries"] == []


def test_parsers(client):
    "Parsers available here."
    body = client.get("/api/languages/parsers").json
    assert {"type": "spacedel", "name": "Space Delimited"} in body


@pytest.mark.usefixtures("empty_db")
def test_create_language_with_stories(client):
    "Adds the language and its sample books."
    response = client.post("/api/languages", json={"name": "Spanish"})
    assert response.status_code == 201
    assert response.json["name"] == "Spanish"
    listed = client.get("/api/languages").json
    assert listed[0]["id"] == response.json["id"]
    assert listed[0]["bookCount"] > 0


@pytest.mark.usefixtures("empty_db")
def test_create_language_without_stories(client):
    "Adds only the language."
    response = client.post(
        "/api/languages", json={"name": "Spanish", "loadStories": False}
    )
    assert response.status_code == 201
    assert client.get("/api/languages").json[0]["bookCount"] == 0


def test_create_unknown_preset_is_404(client):
    "No such predefined language."
    assert_problem(client.post("/api/languages", json={"name": "Klingon"}), 404)


def test_create_existing_language_is_409(client, spanish):
    "Already added."
    assert_problem(client.post("/api/languages", json={"name": spanish.name}), 409)


@pytest.mark.parametrize(
    "body,field",
    [
        ({"name": ""}, "name"),
        ({}, "name"),
        ({"name": "Spanish", "loadStories": "maybe"}, "loadStories"),
        ({"name": "Spanish", "loadStories": 1}, "loadStories"),
        ({"name": 3}, "name"),
        ({"name": "Spanish", "extra": 1}, "extra"),
    ],
)
def test_create_language_validation(client, body, field):
    "Invalid bodies are 422 with the invalid field."
    response = client.post("/api/languages", json=body)
    assert_problem(response, 422)
    assert ("json", field) in problem_fields(response)

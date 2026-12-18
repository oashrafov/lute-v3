"""
Language endpoints.
"""

import pytest

from lute.db import db
from lute.models.book import BookStats
from lute.models.repositories import UserSettingRepository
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

    body = client.get("/api/v1/languages").json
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
    body = client.get(f"/api/v1/languages/{spanish.id}").json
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
    assert_problem(client.get("/api/v1/languages/9999"), 404)


@pytest.mark.usefixtures("empty_db", "spanish")
def test_presets_exclude_existing_languages(client):
    "Spanish is already added."
    names = client.get("/api/v1/languages/presets").json
    assert "English" in names
    assert "Spanish" not in names


def test_get_preset(client):
    "Settings of a predefined language; no ids, it isn't saved."
    body = client.get("/api/v1/languages/presets/English").json
    assert body["name"] == "English"
    assert "id" not in body
    assert all(d["id"] is None for d in body["dictionaries"])


def test_get_unknown_preset_is_404(client):
    "No such preset."
    assert_problem(client.get("/api/v1/languages/presets/Klingon"), 404)


def test_defaults(client):
    "Domain defaults for a new language."
    body = client.get("/api/v1/languages/defaults").json
    assert body["name"] == ""
    assert body["parserType"] == "spacedel"
    assert body["dictionaries"] == []


def test_parsers(client):
    "Parsers available here."
    body = client.get("/api/v1/languages/parsers").json
    assert {"type": "spacedel", "name": "Space Delimited"} in body


## Add a predefined language


def _load_preset(client, name, **body):
    return client.post(f"/api/v1/languages/presets/{name}", json=body)


@pytest.mark.usefixtures("empty_db")
def test_load_preset_with_stories(client):
    "Adds the language and its sample books."
    response = _load_preset(client, "Spanish")
    assert response.status_code == 201
    assert response.json["name"] == "Spanish"
    listed = client.get("/api/v1/languages").json
    assert listed[0]["id"] == response.json["id"]
    assert listed[0]["bookCount"] > 0


@pytest.mark.usefixtures("empty_db")
def test_load_preset_without_stories(client):
    "Adds only the language."
    response = _load_preset(client, "Spanish", loadStories=False)
    assert response.status_code == 201
    assert client.get("/api/v1/languages").json[0]["bookCount"] == 0


@pytest.mark.usefixtures("empty_db")
def test_load_preset_without_a_body(client):
    "The stories are loaded by default."
    response = client.post("/api/v1/languages/presets/Spanish")
    assert response.status_code == 201
    assert client.get("/api/v1/languages").json[0]["bookCount"] > 0


def test_load_unknown_preset_is_404(client):
    "No such predefined language."
    assert_problem(_load_preset(client, "Klingon"), 404)


def test_load_existing_preset_is_409(client, spanish):
    "Already added."
    assert_problem(_load_preset(client, spanish.name), 409)


@pytest.mark.parametrize(
    "body,field",
    [
        ({"loadStories": "maybe"}, "loadStories"),
        ({"loadStories": 1}, "loadStories"),
        ({"extra": 1}, "extra"),
    ],
)
def test_load_preset_validation(client, body, field):
    "Invalid bodies are 422 with the invalid field."
    response = _load_preset(client, "Spanish", **body)
    assert_problem(response, 422)
    assert ("json", field) in problem_fields(response)


## Create, update, delete


def _dictionary(used_for="terms", url="https://example.com/###", **fields):
    return {"usedFor": used_for, "type": "embedded", "url": url, **fields}


_DICTIONARIES = [_dictionary("terms"), _dictionary("sentences")]


def _saved_dictionaries(client, language):
    "The language's dictionaries as input: without the read-only fields."
    dicts = client.get(f"/api/v1/languages/{language.id}").json["dictionaries"]
    return [
        {k: v for k, v in d.items() if k not in ("hostname", "label")} for d in dicts
    ]


def _create(client, **fields):
    "POST a new language, return the response."
    body = {"name": "Klingon", "dictionaries": _DICTIONARIES}
    body.update(fields)
    return client.post("/api/v1/languages", json=body)


@pytest.mark.usefixtures("empty_db")
def test_create_language(client):
    "Every setting is saved; dictionaries keep their order."
    response = _create(
        client,
        name="  Klingon ",
        showPronunciation=True,
        textDirection="rtl",
        parserType="spacedel",
        characterSubstitutions="a=b",
        splitSentencesAt=".!",
        splitSentencesExceptions="Dr.",
        wordCharacters="a-z",
        dictionaries=[
            _dictionary("sentences", "https://s.example.com/###"),
            _dictionary("terms", "https://www.t.example.com/###", type="popup"),
            _dictionary("terms", "https://off.example.com/###", isActive=False),
        ],
    )
    assert response.status_code == 201, response.json
    body = response.json
    assert client.get(f"/api/v1/languages/{body['id']}").json == body
    assert {k: v for k, v in body.items() if k not in ("id", "dictionaries")} == {
        "name": "Klingon",
        "showPronunciation": True,
        "textDirection": "rtl",
        "parserType": "spacedel",
        "characterSubstitutions": "a=b",
        "splitSentencesAt": ".!",
        "splitSentencesExceptions": "Dr.",
        "wordCharacters": "a-z",
    }
    dicts = [
        (d["usedFor"], d["type"], d["label"], d["isActive"])
        for d in body["dictionaries"]
    ]
    assert dicts == [
        ("sentences", "embedded", "s.example.com", True),
        ("terms", "popup", "t.example.com", True),
        ("terms", "embedded", "off.example.com", False),
    ]
    assert all(isinstance(d["id"], int) for d in body["dictionaries"])


@pytest.mark.usefixtures("empty_db")
def test_create_language_with_defaults(client):
    "Settings that aren't given are the defaults of a new language."
    defaults = client.get("/api/v1/languages/defaults").json
    response = _create(client)
    assert response.status_code == 201, response.json
    expected = {k: v for k, v in defaults.items() if k not in ("name", "dictionaries")}
    assert {k: response.json[k] for k in expected} == expected


@pytest.mark.usefixtures("empty_db")
def test_create_language_resets_the_current_language(client, spanish):
    "The old UI shows all languages again."
    repo = UserSettingRepository(db.session)
    repo.set_value("current_language_id", spanish.id)
    db.session.commit()
    assert _create(client).status_code == 201
    assert repo.get_value("current_language_id") == "0"


@pytest.mark.usefixtures("empty_db")
def test_create_language_ignores_dictionary_ids(client, spanish):
    "The dictionaries of a new language are new, e.g. when copied from another."
    spanish_dicts = _saved_dictionaries(client, spanish)
    response = _create(client, dictionaries=spanish_dicts)
    assert response.status_code == 201, response.json
    new_ids = {d["id"] for d in response.json["dictionaries"]}
    assert new_ids.isdisjoint({d["id"] for d in spanish_dicts})
    assert len(
        client.get(f"/api/v1/languages/{spanish.id}").json["dictionaries"]
    ) == len(spanish_dicts)


def test_create_existing_language_is_409(client, spanish):
    "Names are unique."
    assert_problem(_create(client, name=spanish.name), 409)
    assert_problem(_create(client, name=f" {spanish.name} "), 409)


@pytest.mark.parametrize(
    "fields,field",
    [
        ({"name": ""}, "name"),
        ({"name": "  "}, "name"),
        ({"name": "x" * 41}, "name"),
        ({"name": None}, "name"),
        ({"dictionaries": []}, "dictionaries"),
        ({"dictionaries": [_dictionary("terms")]}, "dictionaries"),
        (
            {
                "dictionaries": [
                    _dictionary("terms"),
                    _dictionary("sentences", isActive=False),
                ]
            },
            "dictionaries",
        ),
        (
            {"dictionaries": [_dictionary(url=" "), _dictionary("sentences")]},
            "dictionaries.0.url",
        ),
        (
            {"dictionaries": [_dictionary(type="tab"), _dictionary("sentences")]},
            "dictionaries.0.type",
        ),
        (
            {"dictionaries": [_dictionary("words"), _dictionary("sentences")]},
            "dictionaries.0.usedFor",
        ),
        ({"textDirection": "up"}, "textDirection"),
        ({"parserType": "klingon"}, "parserType"),
        ({"showPronunciation": "yes"}, "showPronunciation"),
        ({"wordCharacters": "x" * 501}, "wordCharacters"),
        ({"wordCharacters": "a-z\\"}, "wordCharacters"),
        ({"wordCharacters": "z-a"}, "wordCharacters"),
        ({"splitSentencesExceptions": "Mr.|(Dr."}, "splitSentencesExceptions"),
        ({"rightToLeft": True}, "rightToLeft"),
    ],
)
@pytest.mark.usefixtures("empty_db")
def test_create_language_validation(client, fields, field):
    "Invalid fields are 422s naming the field."
    response = _create(client, **fields)
    assert_problem(response, 422)
    assert ("json", field) in problem_fields(response)
    assert client.get("/api/v1/languages").json == []


@pytest.mark.usefixtures("empty_db")
def test_create_language_its_parser_cannot_use_is_422(client):
    "The Classical Chinese parser needs word characters."
    response = _create(client, parserType="classicalchinese", wordCharacters="")
    assert_problem(response, 422)
    assert problem_fields(response) == {("json", "wordCharacters")}
    assert client.get("/api/v1/languages").json == []


def test_update_language_its_parser_cannot_use_is_422(client, classical_chinese):
    "Nothing is saved."
    before = client.get(f"/api/v1/languages/{classical_chinese.id}").json
    response = _update(client, classical_chinese.id, wordCharacters="")
    assert_problem(response, 422)
    assert problem_fields(response) == {("json", "wordCharacters")}
    assert client.get(f"/api/v1/languages/{classical_chinese.id}").json == before


@pytest.mark.parametrize("missing", ["name", "dictionaries"])
def test_create_language_requires(client, missing):
    "The name and the dictionaries are required."
    body = {"name": "Klingon", "dictionaries": _DICTIONARIES}
    del body[missing]
    response = client.post("/api/v1/languages", json=body)
    assert_problem(response, 422)
    assert ("json", missing) in problem_fields(response)


def _update(client, language_id, **fields):
    return client.patch(f"/api/v1/languages/{language_id}", json=fields)


def test_update_language(client, spanish):
    "Only the given fields change."
    before = client.get(f"/api/v1/languages/{spanish.id}").json
    response = _update(client, spanish.id, name="Español", textDirection="rtl")
    assert response.status_code == 200, response.json
    assert response.json == {**before, "name": "Español", "textDirection": "rtl"}
    assert client.get(f"/api/v1/languages/{spanish.id}").json == response.json


def test_update_language_with_no_changes(client, spanish):
    "An empty body changes nothing."
    before = client.get(f"/api/v1/languages/{spanish.id}").json
    response = client.patch(f"/api/v1/languages/{spanish.id}")
    assert response.status_code == 200, response.json
    assert response.json == before


def test_update_language_dictionaries(client, spanish):
    "Given ids are kept and updated, others are added, missing ones are deleted."
    dicts = _saved_dictionaries(client, spanish)
    kept = {**dicts[0], "url": "https://changed.example.com/###"}
    new = _dictionary("sentences", "https://new.example.com/###")
    response = _update(client, spanish.id, dictionaries=[new, kept])
    assert response.status_code == 200, response.json
    after = response.json["dictionaries"]
    assert [d["url"] for d in after] == [new["url"], kept["url"]]
    assert after[1]["id"] == kept["id"]
    assert after[0]["id"] not in {d["id"] for d in dicts}


@pytest.mark.parametrize(
    "dictionary_ids,message",
    [([99999], "no dictionary"), (["first", "first"], "twice")],
)
def test_update_language_with_bad_dictionary_ids(
    client, spanish, english, dictionary_ids, message
):
    "Ids must be the language's own, once."
    english_dict = _saved_dictionaries(client, english)[0]
    dicts = _saved_dictionaries(client, spanish)
    ids = [dicts[0]["id"] if i == "first" else i for i in dictionary_ids]
    body = [_dictionary("terms", id=i) for i in ids] + [_dictionary("sentences")]
    response = _update(client, spanish.id, dictionaries=body)
    assert_problem(response, 422)
    errors = response.json["errors"]
    field = f"dictionaries.{len(ids) - 1}.id"
    assert any(e["field"] == field and message in e["message"] for e in errors)

    response = _update(client, spanish.id, dictionaries=[english_dict, *body[1:]])
    assert_problem(response, 422)
    assert ("json", "dictionaries.0.id") in problem_fields(response)


def test_update_language_to_an_existing_name_is_409(client, spanish, english):
    "Names are unique; a language keeps its own."
    assert_problem(_update(client, spanish.id, name=english.name), 409)
    assert _update(client, spanish.id, name=spanish.name).status_code == 200


def test_update_language_keeps_an_unavailable_parser(client, spanish):
    "A language whose parser isn't available here can keep it."
    spanish.parser_type = "klingon"
    db.session.add(spanish)
    db.session.commit()
    assert _update(client, spanish.id, parserType="klingon").status_code == 200
    response = _update(client, spanish.id, parserType="other")
    assert_problem(response, 422)
    assert problem_fields(response) == {("json", "parserType")}


def test_update_missing_language_is_404(client):
    "No such language."
    assert_problem(_update(client, 99999, name="X"), 404)


@pytest.mark.usefixtures("empty_db")
def test_update_language_refreshes_its_book_stats(client, spanish, english):
    "The settings change how its books are parsed."
    spanish_book = make_book("Hola", "Hola.", spanish)
    english_book = make_book("Hi", "Hi.", english)
    db.session.add_all([spanish_book, english_book])
    db.session.commit()
    client.get(f"/api/v1/books/{spanish_book.id}/stats")
    client.get(f"/api/v1/books/{english_book.id}/stats")

    assert _update(client, spanish.id, wordCharacters="a-z").status_code == 200
    saved = {s.BkID for s in db.session.query(BookStats).all()}
    assert saved == {english_book.id}


@pytest.mark.usefixtures("empty_db")
def test_delete_language(client, spanish, english):
    "Its books and terms are deleted too; other languages keep theirs."
    db.session.add_all(
        [make_book("Hola", "Hola.", spanish), make_book("Hi", "Hi.", english)]
    )
    db.session.commit()
    add_terms(spanish, ["gato"])
    add_terms(english, ["cat"])
    repo = UserSettingRepository(db.session)
    repo.set_value("current_language_id", spanish.id)
    db.session.commit()

    response = client.delete(f"/api/v1/languages/{spanish.id}")
    assert response.status_code == 204
    assert response.data == b""
    assert_problem(client.get(f"/api/v1/languages/{spanish.id}"), 404)
    assert [
        (l["name"], l["bookCount"]) for l in client.get("/api/v1/languages").json
    ] == [("English", 1)]
    assert [t["text"] for t in client.get("/api/v1/terms").json["data"]] == ["cat"]
    assert repo.get_value("current_language_id") == "0"


def test_delete_missing_language_is_404(client):
    "No such language."
    assert_problem(client.delete("/api/v1/languages/99999"), 404)

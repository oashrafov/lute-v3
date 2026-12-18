"""
Term endpoints.
"""

import csv
import io
import os
from io import BytesIO
import pytest
import requests
from flask import current_app

from lute.db import db
from lute.models.book import BookStats
from lute.api.terms import routes as term_routes
from tests.utils import add_terms, make_book
from tests.api.utils import assert_problem, problem_fields


def _create(client, language, text, **fields):
    "POST a new term, return the response."
    body = {"languageId": language.id, "text": text}
    body.update(fields)
    return client.post("/api/v1/terms", json=body)


def _term_id(client, language, text, **fields):
    response = _create(client, language, text, **fields)
    assert response.status_code == 201, response.json
    return response.json["id"]


def _list(client, query=""):
    response = client.get(f"/api/v1/terms?{query}")
    assert response.status_code == 200, response.json
    return response.json


def _texts(body):
    return [t["text"] for t in body["data"]]


## Create, get, update, delete


@pytest.mark.usefixtures("empty_db")
def test_create_term(client, spanish):
    "Created with its fields; parents are created too."
    response = _create(
        client,
        spanish,
        " gatos\n",
        status=3,
        translation="cats",
        pronunciation="GAH-tos",
        tags=["noun", " animal "],
        parents=["\tgato"],
    )
    assert response.status_code == 201
    body = response.json
    assert body == {
        "id": body["id"],
        "languageId": spanish.id,
        "text": "gatos",
        "status": 3,
        "translation": "cats",
        "pronunciation": "GAH-tos",
        "tags": ["animal", "noun"],
        "parents": ["gato"],
        "syncStatus": False,
        "image": None,
        "imageUrl": None,
    }
    assert client.get(f"/api/v1/terms/{body['id']}").json == body
    parent = client.get(f"/api/v1/terms/lookup?languageId={spanish.id}&text=gato").json
    assert parent["id"] is not None
    assert parent["translation"] == "cats"


@pytest.mark.usefixtures("empty_db")
def test_parents_are_distinct(client, spanish):
    "Parents differing only in case are one parent; the term isn't its own."
    response = _create(
        client, spanish, "gatos", parents=["Gato", "gato", " GATO", "Gatos"]
    )
    assert response.status_code == 201
    assert response.json["parents"] == ["Gato"]
    term_id = response.json["id"]
    response = client.patch(
        f"/api/v1/terms/{term_id}", json={"parents": ["Perro", "perro"]}
    )
    assert response.json["parents"] == ["Perro"]


@pytest.mark.usefixtures("empty_db")
def test_create_duplicate_term_is_409(client, spanish):
    "Already exists, whatever the case."
    _term_id(client, spanish, "gato")
    assert_problem(_create(client, spanish, "Gato"), 409)


@pytest.mark.usefixtures("empty_db")
def test_create_term_that_parses_to_an_existing_term_is_409(client, classical_chinese):
    "Parsed twice, as saving does, the text is the saved term's text."
    _term_id(client, classical_chinese, "\u00e4")
    text = "\u2002\u2007\u00b6\u2006\u00e4"
    assert_problem(_create(client, classical_chinese, text), 409)


@pytest.mark.usefixtures("empty_db")
def test_create_term_in_missing_language_is_404(client, spanish):
    "No such language."
    response = client.post("/api/v1/terms", json={"languageId": 9999, "text": "x"})
    assert_problem(response, 404)
    assert spanish


@pytest.mark.parametrize(
    "fields,field",
    [
        ({"text": ""}, "text"),
        ({"text": "   "}, "text"),
        ({"text": "\u200b\u00b6\x1f"}, "text"),
        ({"status": 0}, "status"),
        ({"status": "1"}, "status"),
        ({"tags": [""]}, "tags.0"),
        ({"parents": "gato"}, "parents"),
        ({"syncStatus": 1}, "syncStatus"),
        ({"notes": "x"}, "notes"),
    ],
)
@pytest.mark.usefixtures("empty_db")
def test_create_term_validation(client, spanish, fields, field):
    "Invalid fields are 422s naming the field."
    body = {"languageId": spanish.id, "text": "gato"}
    body.update(fields)
    response = client.post("/api/v1/terms", json=body)
    assert_problem(response, 422)
    assert ("json", field) in problem_fields(response)


def test_get_missing_term_is_404(client):
    "No such term."
    assert_problem(client.get("/api/v1/terms/99999"), 404)


@pytest.mark.usefixtures("empty_db")
def test_get_term_keeps_status_0(client, spanish):
    "Unknown terms are reported as such, and not changed."
    term = add_terms(spanish, ["perro"])[0]
    term.status = 0
    db.session.commit()
    assert client.get(f"/api/v1/terms/{term.id}").json["status"] == 0
    db.session.refresh(term)
    assert term.status == 0


@pytest.mark.usefixtures("empty_db")
def test_update_term(client, spanish):
    "Only the given fields change."
    term_id = _term_id(client, spanish, "gato", translation="cat", tags=["a"])
    response = client.patch(
        f"/api/v1/terms/{term_id}",
        json={"status": 5, "tags": ["b"], "translation": None},
    )
    assert response.status_code == 200
    body = response.json
    assert body["status"] == 5
    assert body["tags"] == ["b"]
    assert body["translation"] == ""
    assert client.patch(f"/api/v1/terms/{term_id}").json == body


@pytest.mark.usefixtures("empty_db")
def test_update_term_text_case_only(client, spanish):
    "The case of the text can change, nothing else."
    term_id = _term_id(client, spanish, "gato")
    url = f"/api/v1/terms/{term_id}"
    assert client.patch(url, json={"text": "Gato"}).json["text"] == "Gato"
    response = client.patch(url, json={"text": "gata"})
    assert_problem(response, 422)
    assert ("json", "text") in problem_fields(response)
    assert client.get(url).json["text"] == "Gato"
    assert client.patch(url, json={"text": "  gato\n"}).json["text"] == "gato"


def test_update_missing_term_is_404(client):
    "No such term."
    assert_problem(client.patch("/api/v1/terms/99999", json={"status": 1}), 404)


@pytest.mark.usefixtures("empty_db")
def test_delete_term(client, spanish):
    "Gone."
    term_id = _term_id(client, spanish, "gato")
    response = client.delete(f"/api/v1/terms/{term_id}")
    assert response.status_code == 204
    assert response.data == b""
    assert_problem(client.get(f"/api/v1/terms/{term_id}"), 404)
    assert_problem(client.delete(f"/api/v1/terms/{term_id}"), 404)


@pytest.mark.usefixtures("empty_db")
def test_bulk_update(client, spanish):
    "All or nothing."
    ids = [_term_id(client, spanish, t) for t in ("gato", "perro")]
    response = client.post(
        "/api/v1/terms/bulk-update", json={"ids": ids, "changes": {"status": 99}}
    )
    assert response.status_code == 204
    assert {client.get(f"/api/v1/terms/{i}").json["status"] for i in ids} == {99}

    response = client.post(
        "/api/v1/terms/bulk-update",
        json={"ids": [ids[0], 99999], "changes": {"status": 1}},
    )
    assert_problem(response, 404)
    assert client.get(f"/api/v1/terms/{ids[0]}").json["status"] == 99


@pytest.mark.usefixtures("empty_db")
def test_bulk_delete(client, spanish):
    "The terms are deleted; repeated ids are fine."
    gato = _term_id(client, spanish, "gato")
    perro = _term_id(client, spanish, "perro")
    keep = _term_id(client, spanish, "pez")
    response = client.post(
        "/api/v1/terms/bulk-delete", json={"ids": [gato, perro, gato]}
    )
    assert response.status_code == 204
    assert_problem(client.get(f"/api/v1/terms/{gato}"), 404)
    assert_problem(client.get(f"/api/v1/terms/{perro}"), 404)
    assert client.get(f"/api/v1/terms/{keep}").status_code == 200


@pytest.mark.usefixtures("empty_db")
def test_bulk_delete_term_and_parent(client, spanish):
    "A term and its parent can go together."
    gatos = _term_id(client, spanish, "gatos", parents=["gato"])
    gato = client.get(f"/api/v1/terms/lookup?languageId={spanish.id}&text=gato").json
    response = client.post(
        "/api/v1/terms/bulk-delete", json={"ids": [gato["id"], gatos]}
    )
    assert response.status_code == 204
    assert _list(client)["totalCount"] == 0


@pytest.mark.usefixtures("empty_db")
def test_bulk_delete_with_missing_term_deletes_nothing(client, spanish):
    "One missing id is a 404."
    gato = _term_id(client, spanish, "gato")
    response = client.post("/api/v1/terms/bulk-delete", json={"ids": [gato, 9999]})
    assert_problem(response, 404)
    assert client.get(f"/api/v1/terms/{gato}").status_code == 200


@pytest.mark.parametrize(
    "body", [{}, {"ids": []}, {"ids": ["1"]}, {"ids": [0]}, {"ids": 1}]
)
def test_bulk_delete_validation(client, body):
    "A list of ids is required."
    response = client.post("/api/v1/terms/bulk-delete", json=body)
    assert_problem(response, 422)
    assert any(field.startswith("ids") for _, field in problem_fields(response))


@pytest.mark.usefixtures("empty_db")
def test_bulk_delete_refreshes_the_book_stats(client, spanish):
    "The deleted terms are unknown again."
    book_id = _book_id(spanish, "Hola gato.")
    gato = _term_id(client, spanish, "gato", status=99)
    assert _stats_counts(client, book_id) == {0: 1, 99: 1}
    client.post("/api/v1/terms/bulk-delete", json={"ids": [gato]})
    assert _stats_counts(client, book_id) == {0: 2}


## Book stats


def _book_id(language, text):
    book = make_book("A book", text, language)
    db.session.add(book)
    db.session.commit()
    return book.id


def _stats_counts(client, book_id):
    "Term counts by status, from the book's stats."
    response = client.get(f"/api/v1/books/{book_id}/stats")
    assert response.status_code == 200, response.json
    return {s["status"]: s["wordCount"] for s in response.json if s["wordCount"]}


@pytest.mark.usefixtures("empty_db")
def test_term_changes_refresh_the_book_stats(client, spanish):
    "Saved stats are recalculated after a term of the language changes."
    book_id = _book_id(spanish, "Hola gato.")
    assert _stats_counts(client, book_id) == {0: 2}

    term_id = _term_id(client, spanish, "gato", status=1)
    assert _stats_counts(client, book_id) == {0: 1, 1: 1}

    client.patch(f"/api/v1/terms/{term_id}", json={"status": 5})
    assert _stats_counts(client, book_id) == {0: 1, 5: 1}

    client.post(
        "/api/v1/terms/bulk-update", json={"ids": [term_id], "changes": {"status": 99}}
    )
    assert _stats_counts(client, book_id) == {0: 1, 99: 1}

    client.delete(f"/api/v1/terms/{term_id}")
    assert _stats_counts(client, book_id) == {0: 2}


@pytest.mark.usefixtures("empty_db")
def test_term_changes_keep_other_languages_stats(client, spanish, english):
    "Only the stats of the term's language are recalculated."
    spanish_book = _book_id(spanish, "Hola gato.")
    english_book = _book_id(english, "Hi cat.")
    _stats_counts(client, spanish_book)
    _stats_counts(client, english_book)

    _term_id(client, spanish, "gato", status=1)
    saved = {s.BkID for s in db.session.query(BookStats).all()}
    assert saved == {english_book}


@pytest.mark.usefixtures("empty_db")
def test_bulk_update_to_unknown(client, spanish):
    "Status 0 makes terms unknown again; they keep their other fields."
    term_id = _term_id(client, spanish, "gato", translation="cat")
    response = client.post(
        "/api/v1/terms/bulk-update", json={"ids": [term_id], "changes": {"status": 0}}
    )
    assert response.status_code == 204
    term = client.get(f"/api/v1/terms/{term_id}").json
    assert term["status"] == 0
    assert term["translation"] == "cat"


@pytest.mark.parametrize(
    "body,field",
    [
        ({"ids": [], "changes": {"status": 1}}, "ids"),
        ({"ids": [1], "changes": {"status": 6}}, "changes.status"),
        ({"ids": [1], "changes": {}}, "changes.status"),
        ({"ids": [1]}, "changes"),
        ({"ids": ["1"], "changes": {"status": 1}}, "ids.0"),
    ],
)
def test_bulk_update_validation(client, body, field):
    "Invalid bodies are 422s."
    response = client.post("/api/v1/terms/bulk-update", json=body)
    assert_problem(response, 422)
    assert ("json", field) in problem_fields(response)


## Lookups


@pytest.mark.usefixtures("empty_db")
def test_lookup(client, spanish):
    "An existing term, or a new unsaved one."
    term_id = _term_id(client, spanish, "gato")
    url = f"/api/v1/terms/lookup?languageId={spanish.id}"
    assert client.get(f"{url}&text=GATO").json["id"] == term_id
    new = client.get(f"{url}&text=perro").json
    assert new["id"] is None
    assert new["text"] == "perro"
    assert new["status"] == 1
    assert client.get(f"{url}&text=perro").json["id"] is None


@pytest.mark.parametrize(
    "query,status",
    [
        ("languageId=9999&text=gato", 404),
        ("text=gato", 400),
        ("languageId=1&text=", 400),
        ("languageId=1&text=%20", 400),
    ],
)
def test_lookup_errors(client, query, status):
    "Missing language, missing or blank text."
    assert_problem(client.get(f"/api/v1/terms/lookup?{query}"), status)


@pytest.mark.usefixtures("empty_db")
def test_search(client, spanish):
    "Best matches first."
    for t in ("gatito", "gato", "perro"):
        _term_id(client, spanish, t)
    body = client.get(f"/api/v1/terms/search?languageId={spanish.id}&q=gat").json
    assert [m["text"] for m in body] == ["gatito", "gato"]
    assert set(body[0].keys()) == {"id", "text", "translation", "status"}
    limited = client.get(f"/api/v1/terms/search?languageId={spanish.id}&q=gat&limit=1")
    assert len(limited.json) == 1


def _read_book(client, spanish, text):
    "Add a one page book and mark it read."
    data = {"title": "Libro", "text": text, "languageId": spanish.id}
    book = client.post("/api/v1/books", data=data, content_type="multipart/form-data")
    url = f"/api/v1/books/{book.json['id']}/pages/1/read"
    assert client.post(url, json={}).status_code == 204
    return book.json["id"]


@pytest.mark.usefixtures("empty_db")
def test_references(client, spanish):
    "Sentences of read pages, the term in bold."
    book_id = _read_book(client, spanish, "Tengo un gato. Hola.")
    body = client.get(
        f"/api/v1/terms/references?languageId={spanish.id}&text=gato"
    ).json
    assert body["text"] == "gato"
    ref = body["inflections"][0]["references"][0]
    assert ref["sentence"] == "Tengo un <b>gato</b>."
    assert ref["bookId"] == book_id
    assert ref["pageNumber"] == 1

    none = client.get(f"/api/v1/terms/references?languageId={spanish.id}&text=perro")
    assert none.json == {"text": "perro", "inflections": []}


@pytest.mark.usefixtures("empty_db")
def test_references_of_text_with_regex_characters(client, spanish):
    "The term text is matched literally."
    _read_book(client, spanish, "Hola (gato).")
    url = f"/api/v1/terms/references?languageId={spanish.id}&text=gato)."
    response = client.get(url)
    assert response.status_code == 200
    sentence = response.json["inflections"][0]["references"][0]["sentence"]
    assert sentence == "Hola (<b>gato).</b>"


## Popup


@pytest.mark.usefixtures("empty_db")
def test_popup(client, spanish):
    "Translation, parents, images."
    term_id = _term_id(
        client, spanish, "gatos", translation="cats", parents=["gato"], image="g.jpg"
    )
    lookup = f"/api/v1/terms/lookup?languageId={spanish.id}&text=gato"
    parent_id = client.get(lookup).json["id"]
    client.patch(f"/api/v1/terms/{parent_id}", json={"translation": "cat"})
    body = client.get(f"/api/v1/terms/{term_id}/popup").json
    assert body["text"] == "gatos (gato)"
    assert body["translation"] == "cats"
    assert body["parents"] == [
        {"text": "gato", "translation": "cat", "pronunciation": "", "tags": []}
    ]
    # The new parent got the term's image.
    assert body["images"] == [
        {"url": f"/api/v1/userimages/{spanish.id}/g.jpg", "terms": ["gatos", "gato"]}
    ]


@pytest.mark.usefixtures("empty_db")
def test_popup_with_nothing_to_show(client, spanish):
    "Null."
    term_id = _term_id(client, spanish, "gato")
    response = client.get(f"/api/v1/terms/{term_id}/popup")
    assert response.status_code == 200
    assert response.json is None


def test_popup_of_missing_term_is_404(client):
    "No such term."
    assert_problem(client.get("/api/v1/terms/99999/popup"), 404)


## Lists


@pytest.fixture(name="vocab")
def fixture_vocab(client, empty_db, spanish, english):
    "A few terms."
    return {
        "gatos": _term_id(client, spanish, "gatos", parents=["gato"], status=2),
        "perro": _term_id(client, spanish, "perro", translation="dog", tags=["pet"]),
        "cat": _term_id(client, english, "cat", status=99),
        "pct": _term_id(client, english, "100%", translation="all"),
    }


def test_list_item(client, vocab, spanish):
    "Item fields."
    item = _list(client, f"ids={vocab['perro']}")["data"][0]
    created = item.pop("createdAt")
    assert created.endswith("+00:00")
    assert item == {
        "id": vocab["perro"],
        "text": "perro",
        "languageId": spanish.id,
        "languageName": "Spanish",
        "textDirection": "ltr",
        "parents": [],
        "translation": "dog",
        "pronunciation": "",
        "status": 1,
        "tags": ["pet"],
        "imageUrl": None,
    }


@pytest.mark.parametrize(
    "query,expected",
    [
        ("sort=text:asc", ["100%", "cat", "gato", "gatos", "perro"]),
        ("sort=text:desc", ["perro", "gatos", "gato", "cat", "100%"]),
        ("sort=status:desc&sort=text:asc", ["cat", "gato", "gatos", "100%", "perro"]),
        ("q=gat&sort=text:asc", ["gato", "gatos"]),
        ("q=dog", ["perro"]),
        ("q=english&sort=text:asc", ["100%", "cat"]),
        ("text=ga&textMode=startsWith&sort=text:asc", ["gato", "gatos"]),
        ("text=gato&textMode=equals", ["gato"]),
        ("text=%25", ["100%"]),
        ("text=' OR 1=1 --", []),
        ("parents=gato", ["gatos"]),
        ("translation=do&translationMode=startsWith", ["perro"]),
        ("tags=pet&tagsMode=equals", ["perro"]),
        ("status=99", ["cat"]),
        ("status=1&status=99&sort=text:asc", ["100%", "cat", "perro"]),
        ("parentsOnly=true&sort=text:asc", ["100%", "cat", "gato", "perro"]),
        ("createdFrom=2000-01-01&createdTo=2000-12-31", []),
    ],
)
def test_list_filters_and_sorts(client, vocab, query, expected):
    "Filters are combined; LIKE wildcards in values are literal."
    assert vocab
    assert _texts(_list(client, query)) == expected


def test_list_ids_include_parents(client, vocab):
    "The terms and their parents."
    body = _list(client, f"ids={vocab['gatos']}&sort=text:asc")
    assert _texts(body) == ["gato", "gatos"]


def test_list_counts_and_pages(client, vocab):
    "totalCount is all terms; filteredCount covers all pages."
    assert vocab
    body = _list(client, "sort=text:asc&pageSize=1&page=2&q=gat")
    assert _texts(body) == ["gatos"]
    assert body["totalCount"] == 5
    assert body["filteredCount"] == 2


@pytest.mark.parametrize(
    "query,field",
    [
        ("sort=text", "sort.0"),
        ("status=7", "status.0"),
        ("pageSize=0", "pageSize"),
        ("textMode=regex", "textMode"),
        ("createdFrom=today", "createdFrom"),
        ("parentsOnly=maybe", "parentsOnly"),
        ("ids=x", "ids.0"),
    ],
)
def test_list_parameter_validation(client, query, field):
    "Invalid parameters are 400s naming the parameter."
    response = client.get(f"/api/v1/terms?{query}")
    assert_problem(response, 400)
    assert ("query", field) in problem_fields(response)


def test_export(client, vocab):
    "All filtered terms, in the term import format."
    assert vocab
    response = client.get("/api/v1/terms/export?sort=text:asc")
    assert response.status_code == 200
    assert response.mimetype == "text/csv"
    assert "attachment" in response.headers["Content-Disposition"]
    rows = list(csv.reader(io.StringIO(response.get_data(as_text=True))))
    assert rows[0] == [
        "term",
        "parent",
        "translation",
        "language",
        "tags",
        "added",
        "status",
        "link_status",
        "pronunciation",
    ]
    assert [r[0] for r in rows[1:]] == ["100%", "cat", "gato", "gatos", "perro"]
    gatos = rows[4]
    assert gatos[1:5] == ["gato", "", "Spanish", ""]
    assert gatos[6:] == ["2", "", ""]

    filtered = client.get("/api/v1/terms/export?q=dog").get_data(as_text=True)
    assert [r[0] for r in csv.reader(io.StringIO(filtered))] == ["term", "perro"]


## Import


def _import(client, content, **flags):
    data = {"file": (BytesIO(content.encode("utf-8")), "terms.csv")}
    data.update(flags)
    return client.post(
        "/api/v1/terms/import", data=data, content_type="multipart/form-data"
    )


def _get_by_text(client, language, text):
    query = f"languageId={language.id}&text={text}"
    return client.get(f"/api/v1/terms/lookup?{query}").json


_CSV_HEADER = "language,term,translation,parent,status,tags\n"


@pytest.mark.usefixtures("empty_db")
def test_import_terms(client, english):
    "New terms and their parents are created; the counts are returned."
    content = _CSV_HEADER + "English,cats,gatos,cat,2,noun\nEnglish,cat,gato,,3,\n"
    response = _import(client, content)
    assert response.status_code == 200
    assert response.json == {"created": 2, "updated": 0, "skipped": 0}
    cats = _get_by_text(client, english, "cats")
    assert (cats["translation"], cats["status"]) == ("gatos", 2)
    assert (cats["parents"], cats["tags"]) == (["cat"], ["noun"])
    cat = _get_by_text(client, english, "cat")
    assert (cat["translation"], cat["status"]) == ("gato", 3)


@pytest.mark.usefixtures("empty_db")
def test_import_new_terms_as_unknown(client, english):
    "Status 0."
    response = _import(client, _CSV_HEADER + "English,cat,,,3,\n", newAsUnknown="true")
    assert response.json["created"] == 1
    assert _get_by_text(client, english, "cat")["status"] == 0


@pytest.mark.usefixtures("empty_db")
def test_import_updates_existing_terms_only_if_asked(client, english):
    "Existing terms are skipped, unless updateTerms."
    _term_id(client, english, "cat", translation="old")
    content = _CSV_HEADER + "English,cat,new,,,\nEnglish,dog,perro,,,\n"

    response = _import(client, content)
    assert response.json == {"created": 1, "updated": 0, "skipped": 1}
    assert _get_by_text(client, english, "cat")["translation"] == "old"

    response = _import(client, content, createTerms="false", updateTerms="true")
    assert response.json == {"created": 0, "updated": 2, "skipped": 0}
    assert _get_by_text(client, english, "cat")["translation"] == "new"


@pytest.mark.parametrize(
    "content",
    [
        _CSV_HEADER + "Klingon,cat,,,,\n",
        "language,term,colour\nEnglish,cat,red\n",
        "",
        _CSV_HEADER,
        _CSV_HEADER + "English,cat,,,9,\n",
        "language,term\nEnglish,cat,extra\n",
    ],
)
@pytest.mark.usefixtures("empty_db")
def test_import_bad_file_is_422(client, content):
    "The file's problem is the file field's error; nothing is imported."
    response = _import(client, content)
    assert_problem(response, 422)
    assert ("form", "file") in problem_fields(response)
    assert _list(client)["totalCount"] == 0


@pytest.mark.usefixtures("empty_db")
def test_import_non_utf8_file_is_422(client):
    "The file must be UTF-8."
    data = {"file": (BytesIO("language,term\nEnglish,café\n".encode("latin-1")), "a")}
    response = client.post(
        "/api/v1/terms/import", data=data, content_type="multipart/form-data"
    )
    assert_problem(response, 422)
    assert ("form", "file") in problem_fields(response)


@pytest.mark.usefixtures("empty_db")
def test_import_needs_create_or_update(client):
    "Doing neither is a 422."
    response = _import(client, _CSV_HEADER + "English,cat,,,,\n", createTerms="false")
    assert_problem(response, 422)
    assert ("form", "createTerms") in problem_fields(response)


def test_import_needs_a_file(client):
    "The file is required."
    response = client.post(
        "/api/v1/terms/import", data={}, content_type="multipart/form-data"
    )
    assert_problem(response, 422)
    assert ("form", "file") in problem_fields(response)


@pytest.mark.usefixtures("empty_db")
def test_import_refreshes_the_book_stats(client, english):
    "Imported terms change the books' status counts."
    book_id = _book_id(english, "The cat.")
    assert _stats_counts(client, book_id) == {0: 2}
    _import(client, _CSV_HEADER + "English,cat,,,W,\n")
    assert _stats_counts(client, book_id) == {0: 1, 99: 1}


## Tags


@pytest.mark.usefixtures("empty_db")
def test_tags(client, spanish):
    "Tags with their term counts; suggestions are the texts."
    _term_id(client, spanish, "gato", tags=["noun", "pet"])
    _term_id(client, spanish, "perro", tags=["pet"])
    body = client.get("/api/v1/terms/tags").json
    assert [(t["text"], t["termCount"]) for t in body] == [("noun", 1), ("pet", 2)]
    assert client.get("/api/v1/terms/tags/suggestions").json == ["noun", "pet"]


def _tags_by_text(client):
    return {t["text"]: t for t in client.get("/api/v1/terms/tags").json}


@pytest.mark.usefixtures("empty_db")
def test_create_tag(client, spanish):
    "Created with its comment; listed with a term count."
    response = client.post(
        "/api/v1/terms/tags", json={"text": " noun ", "comment": "Nouns"}
    )
    assert response.status_code == 201
    tag = response.json
    assert tag == {"id": tag["id"], "text": "noun", "comment": "Nouns", "termCount": 0}
    _term_id(client, spanish, "gato", tags=["noun"])
    assert _tags_by_text(client)["noun"]["termCount"] == 1

    response = client.post("/api/v1/terms/tags", json={"text": "verb"})
    assert response.json["comment"] == ""


@pytest.mark.usefixtures("empty_db")
def test_create_existing_tag_is_409(client):
    "Tag texts are unique."
    client.post("/api/v1/terms/tags", json={"text": "noun"})
    assert_problem(client.post("/api/v1/terms/tags", json={"text": " noun"}), 409)


@pytest.mark.parametrize("body", [{}, {"text": ""}, {"text": " \u200b"}])
def test_tag_validation(client, body):
    "The text is required and not blank."
    response = client.post("/api/v1/terms/tags", json=body)
    assert_problem(response, 422)
    assert ("json", "text") in problem_fields(response)


@pytest.mark.usefixtures("empty_db")
def test_update_tag(client, spanish):
    "Renamed tags show on their terms; absent fields are unchanged."
    term_id = _term_id(client, spanish, "gato", tags=["noun"])
    tag_id = _tags_by_text(client)["noun"]["id"]
    url = f"/api/v1/terms/tags/{tag_id}"

    response = client.patch(url, json={"text": "sustantivo"})
    assert response.status_code == 200
    assert response.json == {
        "id": tag_id,
        "text": "sustantivo",
        "comment": "",
        "termCount": 1,
    }
    assert client.get(f"/api/v1/terms/{term_id}").json["tags"] == ["sustantivo"]

    response = client.patch(url, json={"comment": "Nouns"})
    assert response.json["text"] == "sustantivo"
    assert response.json["comment"] == "Nouns"
    assert client.patch(url, json={"text": "sustantivo"}).status_code == 200


@pytest.mark.usefixtures("empty_db")
def test_rename_tag_to_existing_tag_is_409(client, spanish):
    "Another tag has the text."
    _term_id(client, spanish, "gato", tags=["noun", "pet"])
    tag_id = _tags_by_text(client)["noun"]["id"]
    response = client.patch(f"/api/v1/terms/tags/{tag_id}", json={"text": "pet"})
    assert_problem(response, 409)


@pytest.mark.usefixtures("empty_db")
def test_delete_tag(client, spanish):
    "The tag's terms lose it."
    term_id = _term_id(client, spanish, "gato", tags=["noun", "pet"])
    tag_id = _tags_by_text(client)["noun"]["id"]
    response = client.delete(f"/api/v1/terms/tags/{tag_id}")
    assert response.status_code == 204
    assert list(_tags_by_text(client)) == ["pet"]
    assert client.get(f"/api/v1/terms/{term_id}").json["tags"] == ["pet"]
    assert _list(client, "tags=noun")["filteredCount"] == 0


@pytest.mark.usefixtures("empty_db")
def test_missing_tag_is_404(client):
    "No such tag."
    url = "/api/v1/terms/tags/9999"
    assert_problem(client.patch(url, json={"text": "x"}), 404)
    assert_problem(client.delete(url), 404)


## Images


@pytest.mark.usefixtures("empty_db")
def test_user_image(client, spanish):
    "Served from the language's user images; missing or outside is 404."
    image_dir = os.path.join(current_app.env_config.userimagespath, str(spanish.id))
    os.makedirs(image_dir, exist_ok=True)
    with open(os.path.join(image_dir, "g.jpg"), "wb") as f:
        f.write(b"JPEG")
    response = client.get(f"/api/v1/userimages/{spanish.id}/g.jpg")
    assert response.status_code == 200
    assert response.data == b"JPEG"
    assert_problem(client.get(f"/api/v1/userimages/{spanish.id}/nope.jpg"), 404)
    assert_problem(client.get(f"/api/v1/userimages/{spanish.id}/../g.jpg"), 404)


_PNG = b"\x89PNG\r\n\x1a\n fake png"


def test_image_search(client, monkeypatch):
    "The urls of the images found."
    images = [{"html": "<img>", "src": "https://x.com/a.jpg"}]
    monkeypatch.setattr(term_routes, "search_bing_images", lambda text: (images, ""))
    response = client.get("/api/v1/userimages/search?text=gato")
    assert response.status_code == 200
    assert response.json == [{"url": "https://x.com/a.jpg"}]


def test_image_search_failure_is_502(client, monkeypatch):
    "Bing didn't answer."
    monkeypatch.setattr(
        term_routes, "search_bing_images", lambda text: ([], "timed out")
    )
    response = client.get("/api/v1/userimages/search?text=gato")
    body = assert_problem(response, 502)
    assert "timed out" in body["detail"]


def test_image_search_needs_text(client):
    "The text is required."
    response = client.get("/api/v1/userimages/search")
    assert_problem(response, 400)
    assert ("query", "text") in problem_fields(response)


def _upload(client, language_id, name, content=_PNG):
    return client.post(
        f"/api/v1/userimages/{language_id}",
        data={"file": (BytesIO(content), name), "text": "gato"},
        content_type="multipart/form-data",
    )


@pytest.mark.usefixtures("empty_db")
def test_upload_image(client, spanish):
    "Saved with its type's extension, and served at its url."
    response = _upload(client, spanish.id, "Cat.PNG")
    assert response.status_code == 201
    body = response.json
    assert body["filename"].endswith(".png")
    assert body["url"] == f"/api/v1/userimages/{spanish.id}/{body['filename']}"
    image = client.get(body["url"])
    assert (image.data, image.mimetype) == (_PNG, "image/png")

    term_id = _term_id(client, spanish, "gato", image=body["filename"])
    assert client.get(f"/api/v1/terms/{term_id}").json["imageUrl"] == body["url"]


@pytest.mark.parametrize(
    "name,mimetype",
    [("a.webp", "image/webp"), ("a.JPG", "image/jpeg"), ("a.gif", "image/gif")],
)
@pytest.mark.usefixtures("empty_db")
def test_uploaded_image_types(client, spanish, name, mimetype):
    "Served with their type."
    url = _upload(client, spanish.id, name).json["url"]
    assert client.get(url).mimetype == mimetype


@pytest.mark.parametrize("name", ["x.svg", "x.txt", "x.html", "png"])
@pytest.mark.usefixtures("empty_db")
def test_upload_image_type_is_422(client, spanish, name):
    "Only image types that can't run scripts."
    response = _upload(client, spanish.id, name)
    assert_problem(response, 422)
    assert ("form", "file") in problem_fields(response)


def test_upload_image_for_missing_language_is_404(client):
    "No such language."
    assert_problem(_upload(client, 9999, "x.png"), 404)


class _FakeImageResponse:
    "A streamed requests.Response stand-in."

    def __init__(self, content=_PNG, content_type="image/png", status_code=200):
        self.content = content
        self.headers = {"Content-Type": content_type}
        self.status_code = status_code

    def iter_content(self, chunk_size):
        "The content in chunks."
        for i in range(0, len(self.content), chunk_size):
            yield self.content[i : i + chunk_size]

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def _import_image(client, language_id, url="https://x.com/a.png"):
    return client.post(
        f"/api/v1/userimages/{language_id}/import", json={"url": url, "text": "gato"}
    )


@pytest.mark.usefixtures("empty_db")
def test_import_image(client, spanish, monkeypatch):
    "Saved with the extension of its content type."
    calls = []

    def _get(url, **kwargs):
        calls.append((url, kwargs))
        return _FakeImageResponse(content_type="image/png; charset=binary")

    monkeypatch.setattr(requests, "get", _get)
    response = _import_image(client, spanish.id)
    assert response.status_code == 201
    assert response.json["filename"].endswith(".png")
    assert client.get(response.json["url"]).data == _PNG
    assert calls[0][0] == "https://x.com/a.png"
    assert calls[0][1]["timeout"] == 20


@pytest.mark.parametrize(
    "fake",
    [
        _FakeImageResponse(content=b"<html>", content_type="text/html"),
        _FakeImageResponse(content=b"<svg>", content_type="image/svg+xml"),
        _FakeImageResponse(status_code=404),
        _FakeImageResponse(content=b"x" * (10 * 1024 * 1024 + 1)),
    ],
)
@pytest.mark.usefixtures("empty_db")
def test_import_image_that_is_not_an_image_is_422(client, spanish, monkeypatch, fake):
    "Not an image Lute keeps, or no image."
    monkeypatch.setattr(requests, "get", lambda url, **_kwargs: fake)
    response = _import_image(client, spanish.id)
    assert_problem(response, 422)
    assert ("json", "url") in problem_fields(response)


@pytest.mark.usefixtures("empty_db")
def test_import_image_connection_error_is_422(client, spanish, monkeypatch):
    "The site didn't answer."

    def _fail(url, **_kwargs):
        raise requests.exceptions.ConnectionError(f"no {url}")

    monkeypatch.setattr(requests, "get", _fail)
    response = _import_image(client, spanish.id)
    assert_problem(response, 422)
    assert ("json", "url") in problem_fields(response)


@pytest.mark.parametrize("url", ["ftp://x.com/a.png", "file:///etc/passwd", ""])
@pytest.mark.usefixtures("empty_db")
def test_import_image_url_validation(client, spanish, url):
    "http(s) urls only."
    response = _import_image(client, spanish.id, url)
    assert_problem(response, 422)
    assert ("json", "url") in problem_fields(response)


def test_import_image_for_missing_language_is_404(client):
    "No such language."
    assert_problem(_import_image(client, 9999), 404)

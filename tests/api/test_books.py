"""
Book endpoints.
"""

from io import BytesIO
import pytest
import requests

from lute.db import db
from lute.models.book import Book
from lute.models.term import Term
from tests.api.utils import assert_problem, problem_fields


def _create(client, language, **fields):
    "POST a new book, return the response."
    data = {"title": "Hola", "text": "Hola. Adiós amigo.", "languageId": language.id}
    data.update(fields)
    return client.post("/api/v1/books", data=data, content_type="multipart/form-data")


def _book_id(client, language, **fields):
    response = _create(client, language, **fields)
    assert response.status_code == 201, response.json
    return response.json["id"]


def _audio(name="a.mp3", content=b"ID3 fake mp3 data"):
    return (BytesIO(content), name)


def _list(client, query=""):
    response = client.get(f"/api/v1/books?{query}")
    assert response.status_code == 200, response.json
    return response.json


def _titles(body):
    return [b["title"] for b in body["data"]]


## Create, get


@pytest.mark.usefixtures("empty_db")
def test_create_book(client, spanish):
    "Created with its pages, tags and settings."
    response = _create(
        client,
        spanish,
        title="Cuento",
        text="Uno.\n---\nDos.\n---\nTres.",
        sourceUri="https://example.com",
        tags=["b", "a"],
        wordsPerPage="100",
    )
    assert response.status_code == 201
    body = response.json
    assert body == {
        "id": body["id"],
        "title": "Cuento",
        "languageId": spanish.id,
        "languageName": "Spanish",
        "textDirection": "ltr",
        "sourceUri": "https://example.com",
        "pageCount": 3,
        "currentPage": 1,
        "tags": ["a", "b"],
        "archived": False,
        "audio": None,
    }
    assert client.get(f"/api/v1/books/{body['id']}").json == body


@pytest.mark.usefixtures("empty_db")
def test_create_book_with_audio(client, spanish):
    "The audio is saved and served."
    response = _create(client, spanish, audioFile=_audio())
    assert response.status_code == 201
    audio = response.json["audio"]
    assert audio["filename"].endswith(".mp3")
    assert audio["position"] == 0
    assert audio["bookmarks"] == []

    book_id = response.json["id"]
    served = client.get(f"/api/v1/books/{book_id}/audio")
    assert served.status_code == 200
    assert served.data == b"ID3 fake mp3 data"
    ranged = client.get(
        f"/api/v1/books/{book_id}/audio", headers={"Range": "bytes=0-2"}
    )
    assert ranged.status_code == 206
    assert ranged.data == b"ID3"


@pytest.mark.parametrize(
    "fields,field",
    [
        ({"title": ""}, "title"),
        ({"text": ""}, "text"),
        ({"languageId": "x"}, "languageId"),
        ({"splitBy": "chapters"}, "splitBy"),
        ({"wordsPerPage": "0"}, "wordsPerPage"),
        ({"extra": "1"}, "extra"),
        ({"audioFile": _audio("notes.txt")}, "audioFile"),
    ],
)
@pytest.mark.usefixtures("empty_db")
def test_create_book_validation(client, spanish, fields, field):
    "Invalid fields are 422s naming the field."
    response = _create(client, spanish, **fields)
    assert_problem(response, 422)
    assert ("form", field) in problem_fields(response)


@pytest.mark.usefixtures("empty_db")
def test_create_book_in_missing_language_is_404(client, spanish):
    "No such language."
    assert_problem(_create(client, spanish, languageId="9999"), 404)


def test_get_missing_book_is_404(client):
    "No such book."
    assert_problem(client.get("/api/v1/books/9999"), 404)


## Update, delete


@pytest.mark.usefixtures("empty_db")
def test_update_book(client, spanish):
    "Only the given fields change."
    book_id = _book_id(client, spanish, sourceUri="https://example.com", tags=["a"])
    response = client.patch(
        f"/api/v1/books/{book_id}",
        json={"title": "Nuevo", "sourceUri": None, "tags": ["z", "y"]},
    )
    assert response.status_code == 200
    body = response.json
    assert body["title"] == "Nuevo"
    assert body["sourceUri"] is None
    assert body["tags"] == ["y", "z"]
    assert body["archived"] is False


@pytest.mark.usefixtures("empty_db")
def test_update_audio_position_and_bookmarks(client, spanish):
    "Position 0 and bookmarks round trip."
    book_id = _book_id(client, spanish, audioFile=_audio())
    url = f"/api/v1/books/{book_id}"
    client.patch(url, json={"audioPosition": 12.5, "audioBookmarks": [1.5, 3]})
    assert client.get(url).json["audio"]["bookmarks"] == [1.5, 3.0]
    body = client.patch(url, json={"audioPosition": 0}).json
    assert body["audio"]["position"] == 0
    assert body["audio"]["bookmarks"] == [1.5, 3.0]


@pytest.mark.parametrize(
    "changes,field",
    [
        ({"title": ""}, "title"),
        ({"archived": "maybe"}, "archived"),
        ({"archived": 0}, "archived"),
        ({"audioPosition": "1"}, "audioPosition"),
        ({"tags": "a"}, "tags"),
        ({"tags": [1]}, "tags.0"),
        ({"audioBookmarks": [True]}, "audioBookmarks.0"),
        ({"audioPosition": -1}, "audioPosition"),
        ({"audioBookmarks": ["x"]}, "audioBookmarks.0"),
        ({"id": 3}, "id"),
    ],
)
@pytest.mark.usefixtures("empty_db")
def test_update_book_validation(client, spanish, changes, field):
    "Invalid changes are 422s."
    book_id = _book_id(client, spanish)
    response = client.patch(f"/api/v1/books/{book_id}", json=changes)
    assert_problem(response, 422)
    assert ("json", field) in problem_fields(response)


@pytest.mark.usefixtures("empty_db")
def test_delete_book(client, spanish):
    "Gone."
    book_id = _book_id(client, spanish)
    response = client.delete(f"/api/v1/books/{book_id}")
    assert response.status_code == 204
    assert response.data == b""
    assert_problem(client.get(f"/api/v1/books/{book_id}"), 404)
    assert_problem(client.delete(f"/api/v1/books/{book_id}"), 404)


## Audio


@pytest.mark.usefixtures("empty_db")
def test_replace_and_remove_audio(client, spanish):
    "PUT replaces the audio and resets the position; DELETE removes it."
    book_id = _book_id(client, spanish)
    url = f"/api/v1/books/{book_id}/audio"
    assert_problem(client.get(url), 404)

    response = client.put(
        url,
        data={"audioFile": _audio("b.ogg", b"OggS")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 200
    assert response.json["audio"]["filename"].endswith(".ogg")
    assert client.get(url).data == b"OggS"

    assert client.delete(url).status_code == 204
    assert client.get(f"/api/v1/books/{book_id}").json["audio"] is None
    assert_problem(client.get(url), 404)


@pytest.mark.usefixtures("empty_db")
def test_put_audio_accepts_m4b(client, spanish):
    "Audiobook files are accepted like the other audio formats."
    book_id = _book_id(client, spanish)
    response = client.put(
        f"/api/v1/books/{book_id}/audio",
        data={"audioFile": _audio("book.m4b", b"m4b data")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 200, response.json
    assert response.json["audio"]["filename"].endswith(".m4b")


@pytest.mark.usefixtures("empty_db")
def test_put_audio_requires_a_file(client, spanish):
    "422 without the file."
    book_id = _book_id(client, spanish)
    response = client.put(
        f"/api/v1/books/{book_id}/audio", data={}, content_type="multipart/form-data"
    )
    assert_problem(response, 422)
    assert ("form", "audioFile") in problem_fields(response)


## Lists


@pytest.fixture(name="library")
def fixture_library(client, empty_db, spanish, english):
    "A few books."
    return {
        "gato": _book_id(client, spanish, title="El gato", tags=["animal"]),
        "perro": _book_id(client, spanish, title="El perro", tags=["animal", "fav"]),
        "cat": _book_id(client, english, title="The cat", text="The cat sat."),
        "pct": _book_id(client, english, title="100% fun_stuff", text="Fun."),
    }


def test_list_active_shelf_by_default(client, library):
    "Active books, newest first by id when unsorted; shelf counts."
    client.patch(f"/api/v1/books/{library['cat']}", json={"archived": True})
    body = _list(client)
    assert sorted(_titles(body)) == ["100% fun_stuff", "El gato", "El perro"]
    assert body["totalCount"] == 4
    assert body["filteredCount"] == 3
    assert body["activeCount"] == 3
    assert body["archivedCount"] == 1
    assert _titles(_list(client, "shelf=archived")) == ["The cat"]
    assert len(_list(client, "shelf=all")["data"]) == 4


def test_list_item(client, library, spanish):
    "Item fields."
    item = _list(client, f"ids={library['perro']}")["data"][0]
    assert item == {
        "id": library["perro"],
        "title": "El perro",
        "languageId": spanish.id,
        "languageName": "Spanish",
        "textDirection": "ltr",
        "sourceUri": None,
        "audioFilename": None,
        "wordCount": 3,
        "pageCount": 1,
        "currentPage": 1,
        "tags": ["animal", "fav"],
        "archived": False,
        "completed": False,
        "unknownPercent": None,
        "lastRead": None,
    }


@pytest.mark.parametrize(
    "query,expected",
    [
        ("sort=title:asc", ["100% fun_stuff", "El gato", "El perro", "The cat"]),
        ("sort=title:desc", ["The cat", "El perro", "El gato", "100% fun_stuff"]),
        (
            "sort=languageName:asc&sort=title:desc",
            ["The cat", "100% fun_stuff", "El perro", "El gato"],
        ),
        ("q=cat&sort=title:asc", ["The cat"]),
        ("q=spanish&sort=title:asc", ["El gato", "El perro"]),
        ("q=fav", ["El perro"]),
        ("title=el&titleMode=startsWith&sort=title:asc", ["El gato", "El perro"]),
        ("title=cat&titleMode=endsWith", ["The cat"]),
        ("title=the cat&titleMode=equals", ["The cat"]),
        ("title=%25", ["100% fun_stuff"]),
        ("title=_&sort=title:asc", ["100% fun_stuff"]),
        ("title=' OR 1=1 --", []),
        ("tags=anim&tagsMode=startsWith&sort=title:asc", ["El gato", "El perro"]),
        ("tags=fav&tagsMode=equals", ["El perro"]),
        ("wordCountMin=3&sort=title:asc", ["El gato", "El perro", "The cat"]),
        ("wordCountMax=1", ["100% fun_stuff"]),
        ("lastReadFrom=2000-01-01", []),
    ],
)
def test_list_filters_and_sorts(client, library, query, expected):
    "Filters are combined; LIKE wildcards in values are literal."
    assert library
    assert _titles(_list(client, query)) == expected


def test_list_language_and_ids_filters(client, library, english):
    "By language, by ids."
    body = _list(client, f"languageId={english.id}&sort=title:asc")
    assert _titles(body) == ["100% fun_stuff", "The cat"]
    body = _list(client, f"ids={library['gato']}&ids={library['cat']}&sort=title:asc")
    assert _titles(body) == ["El gato", "The cat"]


def test_list_pages(client, library):
    "page and pageSize; filteredCount covers all pages."
    assert library
    body = _list(client, "sort=title:asc&pageSize=3&page=2")
    assert _titles(body) == ["The cat"]
    assert body["filteredCount"] == 4
    assert _list(client, "pageSize=3&page=9")["data"] == []


def test_list_without_page_size_is_all(client, library):
    "No pageSize: every book, and page is ignored."
    assert library
    assert len(_list(client, "page=2")["data"]) == 4


@pytest.mark.parametrize(
    "query,field",
    [
        ("sort=title", "sort.0"),
        ("sort=BkID:asc", "sort.0"),
        ("shelf=trash", "shelf"),
        ("pageSize=0", "pageSize"),
        ("pageSize=501", "pageSize"),
        ("page=0", "page"),
        ("titleMode=like", "titleMode"),
        ("wordCountMin=-1", "wordCountMin"),
        ("wordCountMin=99999999999999999999", "wordCountMin"),
        ("ids=0", "ids.0"),
        ("lastReadFrom=yesterday", "lastReadFrom"),
    ],
)
def test_list_parameter_validation(client, query, field):
    "Invalid parameters are 400s naming the parameter."
    response = client.get(f"/api/v1/books?{query}")
    assert_problem(response, 400)
    assert ("query", field) in problem_fields(response)


## Pages


@pytest.mark.usefixtures("empty_db")
def test_get_page_is_read_only(client, spanish):
    "Text items; words carry their term, other items have word null."
    book_id = _book_id(client, spanish, text="Hola gato.\n---\nAdiós.")
    response = client.get(f"/api/v1/books/{book_id}/pages/1")
    assert response.status_code == 200
    page = response.json
    assert page["pageNum"] == 1
    assert page["text"] == "Hola gato."
    items = [ti for para in page["paragraphs"] for sentence in para for ti in sentence]
    words = [ti for ti in items if ti["word"] is not None]
    assert [ti["text"] for ti in words] == ["Hola", "gato"]
    assert words[0]["word"] == {"id": None, "status": 0, "languageId": spanish.id}
    assert all(ti["word"] is None for ti in items if ti["text"] in (" ", "."))
    assert db.session.query(Term).count() == 0
    assert client.get(f"/api/v1/books/{book_id}").json["currentPage"] == 1


@pytest.mark.usefixtures("empty_db")
def test_open_page(client, spanish):
    "Opening makes it the current page and saves its new terms."
    book_id = _book_id(client, spanish, text="Hola gato.\n---\nAdiós.")
    response = client.post(f"/api/v1/books/{book_id}/pages/2/open")
    assert response.status_code == 200
    words = [
        ti["word"]
        for para in response.json["paragraphs"]
        for sentence in para
        for ti in sentence
        if ti["word"] is not None
    ]
    assert len(words) == 1
    assert words[0]["id"] is not None
    assert client.get(f"/api/v1/books/{book_id}").json["currentPage"] == 2
    item = _list(client, f"ids={book_id}")["data"][0]
    assert item["currentPage"] == 2
    assert item["lastRead"] is not None


@pytest.mark.usefixtures("empty_db")
def test_page_out_of_range_is_404(client, spanish):
    "No such page."
    book_id = _book_id(client, spanish)
    assert_problem(client.get(f"/api/v1/books/{book_id}/pages/2"), 404)
    assert_problem(client.post(f"/api/v1/books/{book_id}/pages/2/open"), 404)
    assert_problem(client.post(f"/api/v1/books/{book_id}/pages/2/read", json={}), 404)
    assert_problem(client.get(f"/api/v1/books/{book_id}/pages/0"), 404)


@pytest.mark.usefixtures("empty_db")
def test_mark_page_read(client, spanish):
    "Read; the rest as known if asked; the last page read completes the book."
    book_id = _book_id(client, spanish, text="Hola gato.")
    url = f"/api/v1/books/{book_id}/pages/1/read"
    response = client.post(url, json={"markRestAsKnown": True})
    assert response.status_code == 204
    statuses = {t.text_lc: t.status for t in db.session.query(Term).all()}
    assert statuses == {"hola": 99, "gato": 99}
    assert _list(client, f"ids={book_id}")["data"][0]["completed"] is True
    assert client.post(url, json={}).status_code == 204


@pytest.mark.usefixtures("empty_db")
def test_stats(client, spanish):
    "Distinct terms by status, 98 counted as 99."
    book_id = _book_id(client, spanish, text="Hola gato. Hola perro.")
    client.post(f"/api/v1/books/{book_id}/pages/1/open")
    gato = db.session.query(Term).filter(Term.text_lc == "gato").one()
    gato.status = 98
    db.session.commit()

    response = client.get(f"/api/v1/books/{book_id}/stats")
    assert response.status_code == 200
    counts = {s["status"]: s["wordCount"] for s in response.json}
    assert counts[0] == 2
    assert counts[99] == 1
    assert 98 not in counts
    assert sum(s["percentage"] for s in response.json) == pytest.approx(100)
    item = _list(client, f"ids={book_id}")["data"][0]
    assert item["unknownPercent"] == 67


def _stats_counts(client, book_id):
    "Term counts by status, from the book's stats."
    response = client.get(f"/api/v1/books/{book_id}/stats")
    assert response.status_code == 200, response.json
    return {s["status"]: s["wordCount"] for s in response.json if s["wordCount"]}


@pytest.mark.usefixtures("empty_db")
def test_marking_the_rest_known_refreshes_the_language_stats(client, spanish):
    "Other books of the language count the new known terms."
    book_id = _book_id(client, spanish, text="Hola gato.")
    other_id = _book_id(client, spanish, text="Hola perro.")
    assert _stats_counts(client, other_id) == {0: 2}

    url = f"/api/v1/books/{book_id}/pages/1/read"
    client.post(url, json={"markRestAsKnown": True})
    assert _stats_counts(client, other_id) == {0: 1, 99: 1}


@pytest.mark.usefixtures("empty_db")
def test_export_unknown_terms(client, spanish):
    "The book's words without a term, lowercase, sorted, one per line."
    book_id = _book_id(client, spanish, text="Hola amigo.\n---\nAdiós Hola.")
    client.post("/api/v1/terms", json={"languageId": spanish.id, "text": "hola"})
    response = client.get(f"/api/v1/books/{book_id}/unknown-terms")
    assert response.status_code == 200
    assert response.mimetype == "text/plain"
    assert "attachment" in response.headers["Content-Disposition"]
    assert response.get_data(as_text=True) == "adiós\namigo"


@pytest.mark.usefixtures("empty_db")
def test_export_unknown_terms_errors(client, spanish, monkeypatch):
    "A missing book is a 404; a book Lute can't parse is a 409."
    book_id = _book_id(client, spanish)
    assert_problem(client.get(f"/api/v1/books/{book_id + 1}/unknown-terms"), 404)
    monkeypatch.setattr(Book, "is_supported", property(lambda _book: False))
    assert_problem(client.get(f"/api/v1/books/{book_id}/unknown-terms"), 409)


## Page editing


def _page_texts(client, book_id):
    count = client.get(f"/api/v1/books/{book_id}").json["pageCount"]
    return [
        client.get(f"/api/v1/books/{book_id}/pages/{n}").json["text"]
        for n in range(1, count + 1)
    ]


def _words(page):
    return [
        ti["text"]
        for para in page["paragraphs"]
        for sentence in para
        for ti in sentence
        if ti["word"] is not None
    ]


@pytest.mark.usefixtures("empty_db")
def test_update_page(client, spanish):
    "The new text is parsed and returned, and GET shows it."
    book_id = _book_id(client, spanish, text="Uno.\n---\nDos.")
    url = f"/api/v1/books/{book_id}/pages/2"
    response = client.patch(url, json={"text": "Tres gatos."})
    assert response.status_code == 200
    assert response.json["pageNum"] == 2
    assert response.json["text"] == "Tres gatos."
    assert _words(response.json) == ["Tres", "gatos"]
    assert client.get(url).json == response.json
    assert _page_texts(client, book_id) == ["Uno.", "Tres gatos."]


@pytest.mark.usefixtures("empty_db")
def test_update_read_page_updates_its_sentences(client, spanish):
    "References come from a read page's sentences, so they follow the text."
    book_id = _book_id(client, spanish, text="Hola gato.")
    client.post(f"/api/v1/books/{book_id}/pages/1/read", json={})
    client.patch(f"/api/v1/books/{book_id}/pages/1", json={"text": "Hola perro."})
    query = f"languageId={spanish.id}&text=perro"
    refs = client.get(f"/api/v1/terms/references?{query}").json
    assert refs["inflections"][0]["references"][0]["sentence"] == "Hola <b>perro</b>."


@pytest.mark.parametrize("text", ["", "   ", "\n\u200b"])
@pytest.mark.usefixtures("empty_db")
def test_page_text_must_not_be_blank(client, spanish, text):
    "Blank text is a 422, for an edit and a new page."
    book_id = _book_id(client, spanish)
    response = client.patch(f"/api/v1/books/{book_id}/pages/1", json={"text": text})
    assert_problem(response, 422)
    assert ("json", "text") in problem_fields(response)
    response = client.post(
        f"/api/v1/books/{book_id}/pages", json={"pageNum": 1, "text": text}
    )
    assert_problem(response, 422)
    assert ("json", "text") in problem_fields(response)


@pytest.mark.usefixtures("empty_db")
def test_add_page_before_and_after(client, spanish):
    "Pages from the new page's number on move up one."
    book_id = _book_id(client, spanish, text="Uno.\n---\nDos.")
    url = f"/api/v1/books/{book_id}/pages"

    response = client.post(url, json={"pageNum": 1, "text": "Cero."})
    assert response.status_code == 201
    assert response.json["pageNum"] == 1
    assert response.json["text"] == "Cero."
    assert _page_texts(client, book_id) == ["Cero.", "Uno.", "Dos."]

    response = client.post(url, json={"pageNum": 4, "text": "Tres."})
    assert response.status_code == 201
    assert response.json["pageNum"] == 4
    assert _page_texts(client, book_id) == ["Cero.", "Uno.", "Dos.", "Tres."]

    response = client.post(url, json={"pageNum": 3, "text": "Uno y medio."})
    assert response.json["pageNum"] == 3
    assert _page_texts(client, book_id) == [
        "Cero.",
        "Uno.",
        "Uno y medio.",
        "Dos.",
        "Tres.",
    ]
    assert client.get(f"/api/v1/books/{book_id}").json["currentPage"] == 1


@pytest.mark.usefixtures("empty_db")
def test_add_page_past_the_end_is_422(client, spanish):
    "The new page can only follow the last page."
    book_id = _book_id(client, spanish, text="Uno.\n---\nDos.")
    response = client.post(
        f"/api/v1/books/{book_id}/pages", json={"pageNum": 4, "text": "Cuatro."}
    )
    assert_problem(response, 422)
    assert ("json", "pageNum") in problem_fields(response)
    assert _page_texts(client, book_id) == ["Uno.", "Dos."]


@pytest.mark.usefixtures("empty_db")
def test_delete_page(client, spanish):
    "Pages after it move down one."
    book_id = _book_id(client, spanish, text="Uno.\n---\nDos.\n---\nTres.")
    response = client.delete(f"/api/v1/books/{book_id}/pages/2")
    assert response.status_code == 204
    assert _page_texts(client, book_id) == ["Uno.", "Tres."]
    client.delete(f"/api/v1/books/{book_id}/pages/2")
    assert _page_texts(client, book_id) == ["Uno."]


@pytest.mark.usefixtures("empty_db")
def test_delete_only_page_is_409(client, spanish):
    "A book needs a page."
    book_id = _book_id(client, spanish, text="Uno.")
    assert_problem(client.delete(f"/api/v1/books/{book_id}/pages/1"), 409)
    assert _page_texts(client, book_id) == ["Uno."]


@pytest.mark.usefixtures("empty_db")
def test_page_editing_stales_the_book_stats(client, spanish):
    "The stats count the new text."
    book_id = _book_id(client, spanish, text="Hola.")
    assert _stats_counts(client, book_id) == {0: 1}
    client.patch(f"/api/v1/books/{book_id}/pages/1", json={"text": "Hola gato."})
    assert _stats_counts(client, book_id) == {0: 2}
    client.post(
        f"/api/v1/books/{book_id}/pages", json={"pageNum": 2, "text": "Adiós perro."}
    )
    assert _stats_counts(client, book_id) == {0: 4}
    client.delete(f"/api/v1/books/{book_id}/pages/1")
    assert _stats_counts(client, book_id) == {0: 2}


@pytest.mark.usefixtures("empty_db")
def test_page_editing_without_the_parser_is_409(client, spanish, monkeypatch):
    "The text can't be parsed."
    book_id = _book_id(client, spanish)
    monkeypatch.setattr(Book, "is_supported", property(lambda _book: False))
    page = {"text": "Uno."}
    assert_problem(client.patch(f"/api/v1/books/{book_id}/pages/1", json=page), 409)
    page = {"pageNum": 1, "text": "Uno."}
    assert_problem(client.post(f"/api/v1/books/{book_id}/pages", json=page), 409)


@pytest.mark.usefixtures("empty_db")
def test_page_editing_missing_book_or_page_is_404(client, spanish):
    "No such book or page."
    book_id = _book_id(client, spanish)
    page = {"text": "Uno."}
    assert_problem(client.patch(f"/api/v1/books/{book_id}/pages/2", json=page), 404)
    assert_problem(client.delete(f"/api/v1/books/{book_id}/pages/2"), 404)
    missing = book_id + 1000
    assert_problem(client.patch(f"/api/v1/books/{missing}/pages/1", json=page), 404)
    assert_problem(client.delete(f"/api/v1/books/{missing}/pages/1"), 404)
    response = client.post(
        f"/api/v1/books/{missing}/pages", json={"pageNum": 1, "text": "Uno."}
    )
    assert_problem(response, 404)


## Import


def test_import_text_file(client):
    "The file's text."
    response = client.post(
        "/api/v1/books/import/file",
        data={"file": (BytesIO("Hola.\n".encode("utf-8")), "hola.txt")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 200
    assert response.json == {"text": "Hola.", "notice": None}


@pytest.mark.parametrize(
    "name,content", [("hola.doc", b"Hola"), ("empty.txt", b"  "), (None, b"x")]
)
def test_import_bad_file_is_422(client, name, content):
    "Unsupported or empty."
    data = {"file": (BytesIO(content), name)} if name else {}
    response = client.post(
        "/api/v1/books/import/file", data=data, content_type="multipart/form-data"
    )
    assert_problem(response, 422)
    assert ("form", "file") in problem_fields(response)


class _FakeResponse:
    "A requests.Response stand-in: UTF-8 bytes, no charset declared."

    content = (
        "<html><title>Una página</title><body><p>Hola.</p><p>Adiós.</p></body></html>"
    ).encode("utf-8")

    def raise_for_status(self):
        "OK."


def test_import_url(client, monkeypatch):
    "Title and text of the page."
    monkeypatch.setattr(requests, "get", lambda url, **_kwargs: _FakeResponse())
    response = client.post("/api/v1/books/import/url", json={"url": "https://x.com/a"})
    assert response.status_code == 200
    assert response.json == {
        "title": "Una página",
        "sourceUri": "https://x.com/a",
        "text": "Hola.\n\nAdiós.",
    }


def test_import_url_failure_is_422(client, monkeypatch):
    "Couldn't get the page."

    def _fail(url, **_kwargs):
        raise requests.exceptions.ConnectionError(f"no {url}")

    monkeypatch.setattr(requests, "get", _fail)
    response = client.post("/api/v1/books/import/url", json={"url": "https://x.com/a"})
    assert_problem(response, 422)


@pytest.mark.parametrize("url", ["", "ftp://x.com/a", "not a url"])
def test_import_url_validation(client, url):
    "http(s) urls only."
    response = client.post("/api/v1/books/import/url", json={"url": url})
    assert_problem(response, 422)
    assert ("json", "url") in problem_fields(response)

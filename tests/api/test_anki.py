"""
Anki export endpoints.
"""

import pytest

from lute.db import db
from tests.utils import add_terms
from tests.api.utils import assert_problem, problem_fields

_ANKI = {
    "deckNames": ["Spanish"],
    "noteTypes": {"Basic": ["Front", "Back", "Picture"]},
}


def _spec(**fields):
    body = {
        "name": "Basic cards",
        "deckName": "Spanish",
        "noteType": "Basic",
        "fieldMapping": {"Front": "{ term }", "Back": "{ translation }"},
    }
    body.update(fields)
    return body


def _create(client, **fields):
    return client.post("/api/v1/anki/specs", json=_spec(**fields))


def _spec_id(client, **fields):
    response = _create(client, **fields)
    assert response.status_code == 201, response.json
    return response.json["id"]


## Specs


@pytest.mark.usefixtures("empty_db")
def test_create_spec(client):
    "Saved with its defaults: active, for all terms."
    response = _create(client, name="  Basic cards ")
    assert response.status_code == 201, response.json
    body = response.json
    assert body == {
        "id": body["id"],
        "name": "Basic cards",
        "deckName": "Spanish",
        "noteType": "Basic",
        "fieldMapping": {"Front": "{ term }", "Back": "{ translation }"},
        "criteria": "",
        "active": True,
    }
    assert client.get(f"/api/v1/anki/specs/{body['id']}").json == body
    assert client.get("/api/v1/anki/specs").json == [body]


@pytest.mark.usefixtures("empty_db")
def test_create_spec_with_a_taken_name_is_409(client):
    "Names are unique."
    _spec_id(client)
    assert_problem(_create(client), 409)
    assert_problem(_create(client, name=" Basic cards"), 409)


@pytest.mark.parametrize(
    "fields,field",
    [
        ({"name": ""}, "name"),
        ({"name": " "}, "name"),
        ({"deckName": "x" * 201}, "deckName"),
        ({"noteType": None}, "noteType"),
        ({"fieldMapping": {}}, "fieldMapping"),
        ({"fieldMapping": {"Front": 1}}, "fieldMapping.Front.value"),
        ({"fieldMapping": {" ": "{ term }"}}, "fieldMapping"),
        ({"fieldMapping": {"Front": "{ nope }"}}, "fieldMapping"),
        ({"fieldMapping": {f"F{i}": "x" * 99 for i in range(10)}}, "fieldMapping"),
        ({"criteria": "tags:"}, "criteria"),
        ({"criteria": 'tags:["a"] and'}, "criteria"),
        ({"active": "yes"}, "active"),
        ({"other": 1}, "other"),
    ],
)
@pytest.mark.usefixtures("empty_db")
def test_create_spec_validation(client, fields, field):
    "Invalid fields are 422s naming the field; nothing is saved."
    response = _create(client, **fields)
    assert_problem(response, 422)
    assert ("json", field) in problem_fields(response)
    assert client.get("/api/v1/anki/specs").json == []


@pytest.mark.usefixtures("empty_db")
def test_update_spec(client):
    "Only the given fields change."
    spec_id = _spec_id(client)
    before = client.get(f"/api/v1/anki/specs/{spec_id}").json
    changes = {
        "criteria": "status<=3",
        "active": False,
        "fieldMapping": {"Front": "{ term }"},
    }
    response = client.patch(f"/api/v1/anki/specs/{spec_id}", json=changes)
    assert response.status_code == 200, response.json
    assert response.json == {**before, **changes}

    response = client.patch(f"/api/v1/anki/specs/{spec_id}")
    assert response.status_code == 200, response.json
    assert response.json == {**before, **changes}


@pytest.mark.usefixtures("empty_db")
def test_update_spec_errors(client):
    "Missing, a taken name, invalid criteria; a spec keeps its own name."
    spec_id = _spec_id(client)
    other_id = _spec_id(client, name="Other")
    assert_problem(client.patch("/api/v1/anki/specs/99999", json={}), 404)
    url = f"/api/v1/anki/specs/{other_id}"
    assert_problem(client.patch(url, json={"name": "Basic cards"}), 409)
    assert client.patch(url, json={"name": "Other"}).status_code == 200
    response = client.patch(url, json={"criteria": "("})
    assert_problem(response, 422)
    assert problem_fields(response) == {("json", "criteria")}
    assert client.get(f"/api/v1/anki/specs/{spec_id}").json["name"] == "Basic cards"


@pytest.mark.usefixtures("empty_db")
def test_delete_spec(client):
    "Gone."
    spec_id = _spec_id(client)
    response = client.delete(f"/api/v1/anki/specs/{spec_id}")
    assert response.status_code == 204
    assert client.get("/api/v1/anki/specs").json == []
    assert_problem(client.get(f"/api/v1/anki/specs/{spec_id}"), 404)
    assert_problem(client.delete(f"/api/v1/anki/specs/{spec_id}"), 404)


@pytest.mark.usefixtures("empty_db")
def test_validate_specs(client):
    "Errors of the active specs that don't match the user's Anki."
    good = _spec_id(client)
    bad = _spec_id(client, name="Bad", deckName="Nope", fieldMapping={"X": "{ term }"})
    _spec_id(client, name="Inactive", deckName="Nope", active=False)

    response = client.post("/api/v1/anki/specs/validate", json=_ANKI)
    assert response.status_code == 200, response.json
    assert [e["specId"] for e in response.json] == [bad]
    errors = response.json[0]["errors"]
    assert 'No deck name "Nope"' in errors
    assert "Note type Basic does not have field(s): X" in errors
    assert good not in [e["specId"] for e in response.json]


## Cards


@pytest.mark.usefixtures("empty_db")
def test_cards(client, spanish):
    "One AnkiConnect action per term and matching active spec."
    terms = add_terms(spanish, ["gato", "perro"])
    gato, perro = terms[0], terms[1]
    gato.translation = "cat"
    gato.status = 1
    perro.status = 5
    db.session.add_all([gato, perro])
    db.session.commit()
    _spec_id(client, criteria="status<=3")
    _spec_id(client, name="All", fieldMapping={"Front": "{ sentence }"})

    body = {
        **_ANKI,
        "termIds": [gato.id, perro.id],
        "sentences": [{"termId": gato.id, "sentence": "Un gato negro."}],
        "baseUrl": "http://localhost:5173/api/v1",
    }
    response = client.post("/api/v1/anki/cards", json=body)
    assert response.status_code == 200, response.json
    cards = {(c["termId"], c["exportName"]): c["action"] for c in response.json}
    assert set(cards) == {(gato.id, "Basic cards"), (gato.id, "All"), (perro.id, "All")}

    action = cards[(gato.id, "Basic cards")]
    assert action["action"] == "multi"
    note = action["params"]["actions"][-1]["params"]["note"]
    assert note["deckName"] == "Spanish"
    assert note["modelName"] == "Basic"
    assert note["fields"] == {"Front": "gato", "Back": "cat"}
    assert "lute" in note["tags"]
    sentence_note = cards[(gato.id, "All")]["params"]["actions"][-1]["params"]["note"]
    assert sentence_note["fields"]["Front"] == "Un gato negro."


@pytest.mark.usefixtures("empty_db")
def test_card_images_are_downloaded_from_the_base_url(client, spanish):
    "Anki gets a term's image from the api, as the browser reaches it."
    gato = add_terms(spanish, ["gato"])[0]
    gato.set_current_image("gato.jpg")
    db.session.add(gato)
    db.session.commit()
    _spec_id(client, fieldMapping={"Front": "{ term }", "Picture": "{ image }"})

    body = {**_ANKI, "termIds": [gato.id], "baseUrl": "http://localhost:5173/api/v1/"}
    response = client.post("/api/v1/anki/cards", json=body)
    assert response.status_code == 200, response.json
    actions = response.json[0]["action"]["params"]["actions"]
    store = [a for a in actions if a["action"] == "storeMediaFile"]
    assert store[0]["params"]["url"] == (
        f"http://localhost:5173/api/v1/userimages/{spanish.id}/gato.jpg"
    )


@pytest.mark.usefixtures("empty_db")
def test_cards_with_specs_that_dont_match_anki_is_409(client, spanish):
    "The specs must be valid for the user's Anki."
    gato = add_terms(spanish, ["gato"])[0]
    _spec_id(client, deckName="Nope")
    body = {**_ANKI, "termIds": [gato.id], "baseUrl": "http://localhost/api/v1"}
    body_response = client.post("/api/v1/anki/cards", json=body)
    problem = assert_problem(body_response, 409)
    assert 'No deck name "Nope"' in problem["detail"]


@pytest.mark.usefixtures("empty_db")
def test_cards_of_missing_terms_is_404(client, spanish):
    "Every term must exist."
    gato = add_terms(spanish, ["gato"])[0]
    body = {**_ANKI, "termIds": [gato.id, 99999], "baseUrl": "http://localhost/api/v1"}
    assert_problem(client.post("/api/v1/anki/cards", json=body), 404)


@pytest.mark.parametrize(
    "fields,field",
    [
        ({"termIds": []}, "termIds"),
        ({"termIds": [0]}, "termIds.0"),
        ({"baseUrl": "localhost"}, "baseUrl"),
        ({"baseUrl": "ftp://localhost/api/v1"}, "baseUrl"),
        ({"baseUrl": "http://"}, "baseUrl"),
        ({"baseUrl": "http://localhost?"}, "baseUrl"),
        ({"sentences": [{"termId": 1}]}, "sentences.0.sentence"),
        ({"deckNames": "Spanish"}, "deckNames"),
        ({"noteTypes": {"Basic": "Front"}}, "noteTypes.Basic.value"),
    ],
)
def test_cards_validation(client, fields, field):
    "Invalid fields are 422s naming the field."
    body = {**_ANKI, "termIds": [1], "baseUrl": "http://localhost/api/v1", **fields}
    response = client.post("/api/v1/anki/cards", json=body)
    assert_problem(response, 422)
    assert ("json", field) in problem_fields(response)

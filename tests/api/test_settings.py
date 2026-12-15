"""
App state, settings and maintenance endpoints.
"""

import gzip
import pytest

from lute.db import db
from lute.models.repositories import SystemSettingRepository
from tests.utils import make_book
from tests.api.utils import assert_problem, problem_fields


@pytest.fixture(name="demo_flag")
def fixture_demo_flag(app_context):
    "Mark the database as holding demo data."
    repo = SystemSettingRepository(db.session)
    repo.set_value("IsDemoData", True)
    db.session.commit()


def test_app_state_empty_db(client, empty_db):
    "Nothing loaded."
    response = client.get("/api/app/state")
    assert response.status_code == 200
    assert response.json == {
        "hasLanguages": False,
        "hasBooks": False,
        "isDemoData": False,
        "tutorialBookId": None,
        "languageChoices": [],
        "bookTags": [],
        "readingStreak": 0,
    }


def test_app_state_with_data(client, empty_db, spanish):
    "Languages and books are reported."
    b = make_book("Hola", "Hola. Adios amigo.", spanish)
    db.session.add(b)
    db.session.commit()
    body = client.get("/api/app/state").json
    assert body["hasLanguages"] is True
    assert body["hasBooks"] is True
    assert body["languageChoices"] == [{"id": spanish.id, "name": "Spanish"}]
    assert body["readingStreak"] == 0


def test_app_state_reading_streak(client, empty_db, spanish):
    "Reading a page today starts a streak."
    b = make_book("Hola", "Hola. Adios amigo.", spanish)
    db.session.add(b)
    db.session.commit()
    response = client.post(f"/api/books/{b.id}/pages/1/read", json={})
    assert response.status_code == 204
    assert client.get("/api/app/state").json["readingStreak"] == 1


def test_app_info(client):
    "Version and paths."
    body = client.get("/api/appinfo").json
    assert set(body.keys()) == {"version", "luteDbDirectory", "luteDb", "isDocker"}
    assert body["luteDb"].endswith(".db")


def test_settings(client):
    "Settings have the documented types."
    body = client.get("/api/settings/form").json
    assert isinstance(body["openDictionaryPopupInNewTab"], bool)
    assert body["showStreakOnHome"] is False
    assert isinstance(body["statsCalculationSampleSize"], int)
    assert body["japaneseScript"] in ("hiragana", "katakana", "alphabet")
    assert isinstance(body["backupCount"], int)


def test_theme(client):
    "One highlight per status."
    body = client.get("/api/theme/form").json
    statuses = [h["status"] for h in body["highlights"]["status"]]
    assert statuses == [0, 1, 2, 3, 4, 5, 98, 99]


def test_shortcuts(client):
    "Every hotkey is listed, with its category."
    body = client.get("/api/shortcuts").json
    by_id = {s["id"]: s for s in body}
    assert by_id["hotkey_NextWord"]["category"] == "Navigation"
    assert by_id["hotkey_NextWord"]["key"] == "ArrowRight"
    assert all(set(s.keys()) == {"id", "key", "category", "description"} for s in body)


def test_shortcuts_post_not_allowed(client):
    "Shortcuts are saved with PUT."
    assert_problem(client.post("/api/shortcuts"), 405)


def _keys(client):
    "Shortcut ids to their keys."
    return {s["id"]: s["key"] for s in client.get("/api/shortcuts").json}


def test_update_shortcuts(client):
    "Given shortcuts change, others don't, and every shortcut is returned."
    before = _keys(client)
    response = client.put(
        "/api/shortcuts",
        json={
            "keys": {"hotkey_NextWord": "shift+KeyN", "hotkey_PrevWord": "KeyG KeyG"}
        },
    )
    assert response.status_code == 200, response.json
    returned = {s["id"]: s["key"] for s in response.json}
    assert returned == _keys(client)
    assert returned["hotkey_NextWord"] == "shift+KeyN"
    assert returned["hotkey_PrevWord"] == "KeyG KeyG"
    assert returned["hotkey_Status1"] == before["hotkey_Status1"]


@pytest.mark.parametrize("cleared", [None, ""])
def test_update_shortcuts_unsets(client, cleared):
    "Null or an empty string unsets a shortcut."
    response = client.put("/api/shortcuts", json={"keys": {"hotkey_Status1": cleared}})
    assert response.status_code == 200, response.json
    assert _keys(client)["hotkey_Status1"] is None


def test_update_shortcuts_unknown_id(client):
    "Only known shortcuts can be set, and nothing changes otherwise."
    before = _keys(client)
    response = client.put(
        "/api/shortcuts",
        json={"keys": {"hotkey_NextWord": "KeyX", "hotkey_Nope": "KeyY"}},
    )
    assert_problem(response, 422)
    assert problem_fields(response) == {("json", "keys")}
    assert _keys(client) == before


@pytest.mark.parametrize(
    "body", [{}, {"keys": []}, {"keys": {"hotkey_NextWord": 1}}, {"other": {}}]
)
def test_update_shortcuts_invalid_body(client, body):
    "The body is an object of string keys."
    assert_problem(client.put("/api/shortcuts", json=body), 422)


def test_backups_create_list_download(client, app_context):
    "A manual backup is created, listed and downloadable."
    response = client.post("/api/backups")
    assert response.status_code == 201, response.json
    created = response.json
    assert created["name"].startswith("manual_lute_backup_")
    assert created["isManual"] is True

    listed = client.get("/api/backups").json
    assert created["name"] in [b["name"] for b in listed["backups"]]

    download = client.get(f"/api/backups/{created['name']}/download")
    assert download.status_code == 200
    assert download.mimetype == "application/gzip"
    assert gzip.decompress(download.data).startswith(b"SQLite format 3")


@pytest.mark.parametrize("name", ["nope.db.gz", "..", "lute_backup_missing"])
def test_download_unknown_backup_is_404(client, name):
    "Only files in the backup list can be downloaded."
    assert_problem(client.get(f"/api/backups/{name}/download"), 404)


def test_delete_demo_data_requires_demo(client, empty_db):
    "Real data is never wiped."
    assert_problem(client.delete("/api/demo"), 409)


@pytest.mark.usefixtures("empty_db", "spanish", "demo_flag")
def test_delete_demo_data(client):
    "Demo data is wiped."
    response = client.delete("/api/demo")
    assert response.status_code == 204
    assert response.data == b""
    body = client.get("/api/app/state").json
    assert body["hasLanguages"] is False
    assert body["isDemoData"] is False


@pytest.mark.usefixtures("empty_db", "spanish", "demo_flag")
def test_dismiss_demo(client):
    "Demo data is kept, but is no longer demo data."
    assert client.post("/api/demo/dismiss").status_code == 204
    body = client.get("/api/app/state").json
    assert body["hasLanguages"] is True
    assert body["isDemoData"] is False
    assert_problem(client.post("/api/demo/dismiss"), 409)

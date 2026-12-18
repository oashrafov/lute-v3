"""
App state, settings and maintenance endpoints.
"""

import gzip
import os
import pytest
from flask import current_app

from lute.db import db
from lute.models.book import BookStats
from lute.models.repositories import SystemSettingRepository, UserSettingRepository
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
    response = client.get("/api/v1/app/state")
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
    body = client.get("/api/v1/app/state").json
    assert body["hasLanguages"] is True
    assert body["hasBooks"] is True
    assert body["languageChoices"] == [{"id": spanish.id, "name": "Spanish"}]
    assert body["readingStreak"] == 0


def test_app_state_reading_streak(client, empty_db, spanish):
    "Reading a page today starts a streak."
    b = make_book("Hola", "Hola. Adios amigo.", spanish)
    db.session.add(b)
    db.session.commit()
    response = client.post(f"/api/v1/books/{b.id}/pages/1/read", json={})
    assert response.status_code == 204
    assert client.get("/api/v1/app/state").json["readingStreak"] == 1


def test_app_info(client):
    "Version and paths."
    body = client.get("/api/v1/appinfo").json
    assert set(body.keys()) == {"version", "luteDbDirectory", "luteDb", "isDocker"}
    assert body["luteDb"].endswith(".db")


def test_settings(client):
    "Settings have the documented types."
    body = client.get("/api/v1/settings").json
    assert isinstance(body["openDictionaryPopupInNewTab"], bool)
    assert body["showStreakOnHome"] is False
    assert isinstance(body["statsCalculationSampleSize"], int)
    assert body["japaneseScript"] in ("hiragana", "katakana", "alphabet")
    assert isinstance(body["backupCount"], int)
    assert body["useAnkiconnect"] is False
    assert body["ankiconnectUrl"] == "http://127.0.0.1:8765"


def _patch_settings(client, **fields):
    "PATCH the settings, return the response."
    return client.patch("/api/v1/settings", json=fields)


def test_update_settings(client, app_context, tmp_path):
    "The given settings change and are saved; the others are unchanged."
    before = client.get("/api/v1/settings").json
    changes = {
        "openDictionaryPopupInNewTab": not before["openDictionaryPopupInNewTab"],
        "stopAudioOnTermSelection": not before["stopAudioOnTermSelection"],
        "showStreakOnHome": True,
        "statsCalculationSampleSize": 9,
        "termPopupPromoteParentTranslation": False,
        "termPopupShowComponents": False,
        "japaneseScript": "katakana",
        "isBackupEnabled": True,
        "backupDirectory": str(tmp_path),
        "shouldBackupWarn": False,
        "backupCount": 3,
        "shouldAutoBackup": False,
        "useAnkiconnect": True,
        "ankiconnectUrl": "http://localhost:8765",
    }
    response = _patch_settings(client, **changes)
    assert response.status_code == 200, response.json
    expected = {**before, **changes}
    assert {k: response.json[k] for k in expected} == expected
    assert client.get("/api/v1/settings").json == response.json

    repo = UserSettingRepository(db.session)
    assert repo.get_value("open_popup_in_new_tab") in ("0", "1")
    assert repo.get_value("backup_dir") == str(tmp_path)
    assert repo.get_backup_settings().backup_count == 3


def test_update_settings_with_no_changes(client):
    "An empty body changes nothing."
    before = client.get("/api/v1/settings").json
    response = client.patch("/api/v1/settings")
    assert response.status_code == 200, response.json
    assert response.json == before


def test_mecab_path_can_be_cleared(client):
    "Null or blank finds MeCab automatically."
    response = _patch_settings(client, mecabPath="  ")
    assert response.status_code == 200, response.json
    assert response.json["mecabPath"] is None
    assert _patch_settings(client, mecabPath=None).json["mecabPath"] is None


@pytest.mark.parametrize(
    "fields,field",
    [
        ({"statsCalculationSampleSize": 0}, "statsCalculationSampleSize"),
        ({"statsCalculationSampleSize": 501}, "statsCalculationSampleSize"),
        ({"backupCount": 0}, "backupCount"),
        ({"japaneseScript": "kanji"}, "japaneseScript"),
        ({"showStreakOnHome": 1}, "showStreakOnHome"),
        ({"ankiconnectUrl": ""}, "ankiconnectUrl"),
        ({"ankiconnectUrl": "ftp://localhost:8765"}, "ankiconnectUrl"),
        ({"ankiconnectUrl": "http://"}, "ankiconnectUrl"),
        ({"ankiconnectUrl": "http://\u00cf:8765"}, "ankiconnectUrl"),
        ({"mecabPath": "a\x00b"}, "mecabPath"),
        ({"backupDirectory": "/tmp/\x00"}, "backupDirectory"),
        ({"theme": "dark"}, "theme"),
    ],
)
def test_update_settings_validation(client, fields, field):
    "Invalid fields are 422s naming the field."
    response = client.patch("/api/v1/settings", json=fields)
    assert_problem(response, 422)
    assert ("json", field) in problem_fields(response)


@pytest.mark.parametrize("backup_dir", ["", "relative/dir", "/no/such/dir", "FILE"])
def test_backup_directory_must_be_an_existing_absolute_dir(
    client, tmp_path, backup_dir
):
    "While backups are enabled; nothing is saved on an error."
    if backup_dir == "FILE":
        backup_dir = str(tmp_path / "a_file")
        with open(backup_dir, "w", encoding="utf-8") as f:
            f.write("x")
    before = client.get("/api/v1/settings").json
    response = _patch_settings(
        client, isBackupEnabled=True, backupDirectory=backup_dir, backupCount=2
    )
    assert_problem(response, 422)
    assert problem_fields(response) == {("json", "backupDirectory")}
    assert client.get("/api/v1/settings").json == before


def test_backup_directory_can_be_blank_while_backups_are_disabled(client):
    "Backups can't be enabled until it is set; a given directory must exist."
    response = _patch_settings(client, isBackupEnabled=False, backupDirectory="")
    assert response.status_code == 200, response.json
    assert response.json["backupDirectory"] is None
    assert_problem(_patch_settings(client, isBackupEnabled=True), 422)

    response = _patch_settings(client, backupDirectory="/no/such/dir")
    assert_problem(response, 422)
    assert problem_fields(response) == {("json", "backupDirectory")}


def test_backups_of_a_removed_directory(client, app_context, tmp_path):
    "A backup directory that is gone has no backups."
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()
    response = _patch_settings(client, backupDirectory=str(backup_dir))
    assert response.status_code == 200, response.json
    backup_dir.rmdir()
    assert client.get("/api/v1/backups").json["backups"] == []


def test_backup_directory_cannot_change_in_docker(client, app_context, tmp_path):
    "Docker mounts the backup directory."
    current_dir = client.get("/api/v1/settings").json["backupDirectory"]
    current_app.env_config.is_docker = True
    try:
        response = _patch_settings(client, backupDirectory=str(tmp_path))
        assert_problem(response, 422)
        assert problem_fields(response) == {("json", "backupDirectory")}
        response = _patch_settings(client, backupDirectory=current_dir, backupCount=4)
        assert response.status_code == 200, response.json
    finally:
        current_app.env_config.is_docker = False


@pytest.mark.usefixtures("empty_db")
def test_changing_the_stats_sample_size_refreshes_book_stats(client, spanish):
    "Saved book stats are recalculated from the new number of pages."
    book = make_book("Hola", "Hola gato.", spanish)
    db.session.add(book)
    db.session.commit()
    client.get(f"/api/v1/books/{book.id}/stats")
    size = client.get("/api/v1/settings").json["statsCalculationSampleSize"]

    _patch_settings(client, statsCalculationSampleSize=size)
    assert db.session.query(BookStats).count() == 1
    _patch_settings(client, statsCalculationSampleSize=size + 1)
    assert db.session.query(BookStats).count() == 0


@pytest.mark.skipif(
    os.environ.get("MECAB_PATH") is None, reason="MECAB_PATH is not set"
)
def test_mecab_test_parses_the_sample(client):
    "MeCab at the path parses a Japanese sentence; the path isn't saved."
    before = client.get("/api/v1/settings").json["mecabPath"]
    response = client.post(
        "/api/v1/settings/mecab/test", json={"mecabPath": os.environ["MECAB_PATH"]}
    )
    assert response.status_code == 200, response.json
    assert response.json["ok"] is True
    assert "元気" in response.json["message"]
    assert client.get("/api/v1/settings").json["mecabPath"] == before


def test_mecab_test_with_a_bad_path(client):
    "The error says why; the environment is unchanged."
    old_path = os.environ.get("MECAB_PATH")
    response = client.post(
        "/api/v1/settings/mecab/test", json={"mecabPath": "/no/such/libmecab.so"}
    )
    assert response.status_code == 200, response.json
    assert response.json["ok"] is False
    assert "/no/such/libmecab.so" in response.json["message"]
    assert os.environ.get("MECAB_PATH") == old_path


@pytest.mark.parametrize("body", [{}, {"mecabPath": "a\x00b"}])
def test_mecab_test_validation(client, body):
    "The path is required (null is allowed) and can't contain NUL."
    response = client.post("/api/v1/settings/mecab/test", json=body)
    assert_problem(response, 422)
    assert problem_fields(response) == {("json", "mecabPath")}


def test_theme(client):
    "One highlight per status."
    body = client.get("/api/v1/theme/form").json
    statuses = [h["status"] for h in body["highlights"]["status"]]
    assert statuses == [0, 1, 2, 3, 4, 5, 98, 99]


def test_shortcuts(client):
    "Every hotkey is listed, with its category."
    body = client.get("/api/v1/shortcuts").json
    by_id = {s["id"]: s for s in body}
    assert by_id["hotkey_NextWord"]["category"] == "Navigation"
    assert by_id["hotkey_NextWord"]["key"] == "ArrowRight"
    assert all(set(s.keys()) == {"id", "key", "category", "description"} for s in body)


def test_shortcuts_post_not_allowed(client):
    "Shortcuts are saved with PUT."
    assert_problem(client.post("/api/v1/shortcuts"), 405)


def _keys(client):
    "Shortcut ids to their keys."
    return {s["id"]: s["key"] for s in client.get("/api/v1/shortcuts").json}


def test_update_shortcuts(client):
    "Given shortcuts change, others don't, and every shortcut is returned."
    before = _keys(client)
    response = client.put(
        "/api/v1/shortcuts",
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
    response = client.put(
        "/api/v1/shortcuts", json={"keys": {"hotkey_Status1": cleared}}
    )
    assert response.status_code == 200, response.json
    assert _keys(client)["hotkey_Status1"] is None


def test_update_shortcuts_unknown_id(client):
    "Only known shortcuts can be set, and nothing changes otherwise."
    before = _keys(client)
    response = client.put(
        "/api/v1/shortcuts",
        json={"keys": {"hotkey_NextWord": "KeyX", "hotkey_Nope": "KeyY"}},
    )
    assert_problem(response, 422)
    assert problem_fields(response) == {("json", "keys.hotkey_Nope")}
    assert _keys(client) == before


@pytest.mark.parametrize(
    "body", [{}, {"keys": []}, {"keys": {"hotkey_NextWord": 1}}, {"other": {}}]
)
def test_update_shortcuts_invalid_body(client, body):
    "The body is an object of string keys."
    assert_problem(client.put("/api/v1/shortcuts", json=body), 422)


def test_backups_create_list_download(client, app_context):
    "A manual backup is created, listed and downloadable."
    response = client.post("/api/v1/backups")
    assert response.status_code == 201, response.json
    created = response.json
    assert created["name"].startswith("manual_lute_backup_")
    assert created["isManual"] is True

    listed = client.get("/api/v1/backups").json
    assert created["name"] in [b["name"] for b in listed["backups"]]

    download = client.get(f"/api/v1/backups/{created['name']}/download")
    assert download.status_code == 200
    assert download.mimetype == "application/gzip"
    assert gzip.decompress(download.data).startswith(b"SQLite format 3")


@pytest.mark.parametrize("name", ["nope.db.gz", "..", "lute_backup_missing"])
def test_download_unknown_backup_is_404(client, name):
    "Only files in the backup list can be downloaded."
    assert_problem(client.get(f"/api/v1/backups/{name}/download"), 404)


def test_delete_demo_data_requires_demo(client, empty_db):
    "Real data is never wiped."
    assert_problem(client.delete("/api/v1/demo"), 409)


@pytest.mark.usefixtures("empty_db", "spanish", "demo_flag")
def test_delete_demo_data(client):
    "Demo data is wiped."
    response = client.delete("/api/v1/demo")
    assert response.status_code == 204
    assert response.data == b""
    body = client.get("/api/v1/app/state").json
    assert body["hasLanguages"] is False
    assert body["isDemoData"] is False


@pytest.mark.usefixtures("empty_db", "spanish", "demo_flag")
def test_dismiss_demo(client):
    "Demo data is kept, but is no longer demo data."
    assert client.post("/api/v1/demo/dismiss").status_code == 204
    body = client.get("/api/v1/app/state").json
    assert body["hasLanguages"] is True
    assert body["isDemoData"] is False
    assert_problem(client.post("/api/v1/demo/dismiss"), 409)

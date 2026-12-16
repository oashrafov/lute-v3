"App state, settings and maintenance (demo data, backups)."

import os
from flask import current_app, send_file
from flask_smorest import abort
from natto.api import MeCabError
from sqlalchemy import select

from lute import __version__
from lute.db import db
from lute.models.book import Book
from lute.models.language import Language
from lute.models.setting import UserSetting
from lute.models.repositories import UserSettingRepository
from lute.book.model import Repository as BookRepository
from lute.db.demo import Service as DemoService
from lute.backup.service import Service as BackupService, BackupException
from lute.book.stats import Service as StatsService
from lute.parse.mecab_parser import JapaneseParser
from lute.settings.current import current_settings, refresh_global_settings
from lute.settings.hotkey_data import categorized_hotkeys, hotkey_descriptions
from lute.stats.service import get_reading_streak
from lute.api.blueprint import api_blueprint
from lute.api.settings.schemas import (
    AppInfoOut,
    AppStateOut,
    BackupListOut,
    BackupOut,
    MecabPathIn,
    MecabTestOut,
    SettingsUpdateIn,
    SettingsOut,
    ShortcutOut,
    ShortcutsIn,
    ThemeOut,
)

bp = api_blueprint(
    "Settings",
    __name__,
    url_prefix="",
    description="App state, settings and maintenance (demo data, backups).",
)


@bp.route("/app/state", methods=["GET"])
@bp.response(200, AppStateOut)
def get_app_state():
    "What the app needs on startup."
    demo = DemoService(db.session)
    languages = db.session.execute(
        select(Language.id, Language.name).order_by(Language.name)
    ).all()
    return {
        "has_languages": len(languages) > 0,
        "has_books": db.session.scalar(select(select(Book.id).exists())),
        "is_demo_data": demo.contains_demo_data(),
        "tutorial_book_id": demo.tutorial_book_id(),
        "language_choices": languages,
        "book_tags": BookRepository(db.session).get_book_tags(),
        "reading_streak": get_reading_streak(db.session),
    }


@bp.route("/appinfo", methods=["GET"])
@bp.response(200, AppInfoOut)
def get_app_info():
    "Version and data location."
    ac = current_app.env_config
    return {
        "version": __version__,
        "lute_db_directory": ac.datapath,
        "lute_db": ac.dbfilename,
        "is_docker": ac.is_docker,
    }


def _backup_settings():
    return UserSettingRepository(db.session).get_backup_settings()


def _settings():
    "SettingsOut data."
    s = current_settings
    bs = _backup_settings()
    return {
        "open_dictionary_popup_in_new_tab": s["open_popup_in_new_tab"],
        "stop_audio_on_term_selection": s["stop_audio_on_term_form_open"],
        "show_streak_on_home": s["show_streak_on_home"],
        "stats_calculation_sample_size": int(s["stats_calc_sample_size"] or 5),
        "term_popup_promote_parent_translation": s[
            "term_popup_promote_parent_translation"
        ],
        "term_popup_show_components": s["term_popup_show_components"],
        "mecab_path": s.get("mecab_path") or None,
        "japanese_script": s.get("japanese_reading") or "hiragana",
        "is_backup_enabled": bs.backup_enabled,
        "backup_directory": bs.backup_dir or None,
        "backup_last_date": bs.last_backup_display_date,
        "backup_time_since_last": bs.time_since_last_backup,
        "should_backup_warn": bs.backup_warn,
        "backup_count": bs.backup_count,
        "should_auto_backup": bs.backup_auto,
        "use_ankiconnect": s["use_ankiconnect"],
        "ankiconnect_url": s.get("ankiconnect_url") or "",
    }


# The UserSetting key of each SettingsUpdateIn field.
_SETTING_KEYS = {
    "open_dictionary_popup_in_new_tab": "open_popup_in_new_tab",
    "stop_audio_on_term_selection": "stop_audio_on_term_form_open",
    "show_streak_on_home": "show_streak_on_home",
    "stats_calculation_sample_size": "stats_calc_sample_size",
    "term_popup_promote_parent_translation": "term_popup_promote_parent_translation",
    "term_popup_show_components": "term_popup_show_components",
    "mecab_path": "mecab_path",
    "japanese_script": "japanese_reading",
    "is_backup_enabled": "backup_enabled",
    "backup_directory": "backup_dir",
    "should_backup_warn": "backup_warn",
    "backup_count": "backup_count",
    "should_auto_backup": "backup_auto",
    "use_ankiconnect": "use_ankiconnect",
    "ankiconnect_url": "ankiconnect_url",
}


def _stored(value):
    "A setting value as UserSettings store it."
    if isinstance(value, bool):
        return "1" if value else "0"
    if value is None:
        return ""
    return str(value).strip()


def _backup_directory_error(backup_dir):
    "Why the backup directory can't be used, or None."
    if backup_dir == "":
        return "Backups need a backup directory."
    if not os.path.isabs(backup_dir):
        return f'Use an absolute path, e.g. "{os.path.abspath(backup_dir)}".'
    if not os.path.isdir(backup_dir):
        return f"{backup_dir} isn't an existing directory."
    return None


def _backup_errors(args):
    "Errors of the backup settings in a SettingsUpdateIn."
    bs = _backup_settings()
    current_dir = bs.backup_dir or ""
    backup_dir = _stored(args.get("backup_directory", current_dir))
    if current_app.env_config.is_docker and backup_dir != current_dir:
        return ["The backup directory is mounted by Docker and can't change here."]
    enabled = args.get("is_backup_enabled", bs.backup_enabled)
    # A given directory must exist; it can be blank while backups are disabled.
    touched = "is_backup_enabled" in args or "backup_directory" in args
    given = "backup_directory" in args and backup_dir != ""
    error = (
        _backup_directory_error(backup_dir) if given or (enabled and touched) else None
    )
    return [error] if error else []


@bp.route("/settings", methods=["GET"])
@bp.response(200, SettingsOut)
def get_settings():
    "User settings."
    return _settings()


@bp.route("/settings", methods=["PATCH"])
@bp.arguments(SettingsUpdateIn, required=False)
@bp.response(200, SettingsOut)
def update_settings(args):
    "Change user settings. Returns every setting."
    errors = _backup_errors(args)
    if errors:
        abort(422, errors={"json": {"backupDirectory": errors}})

    repo = UserSettingRepository(db.session)
    old_sample_size = repo.get_value("stats_calc_sample_size")
    for field, value in args.items():
        repo.set_value(_SETTING_KEYS[field], _stored(value))
    db.session.commit()
    refresh_global_settings(db.session)

    if "stats_calculation_sample_size" in args:
        if _stored(args["stats_calculation_sample_size"]) != str(old_sample_size):
            # The stats are calculated from that many pages.
            StatsService(db.session).mark_all_stale()
    return _settings()


_MECAB_SAMPLE = "私は元気です"


def _parse_sample_with_mecab(mecab_path):
    "Tokens of the sample, parsed by MeCab at the path (blank: found by natto)."
    # Natto loads MeCab from MECAB_PATH, or looks for it if that isn't set.
    old_path = os.environ.get("MECAB_PATH")
    try:
        if mecab_path:
            os.environ["MECAB_PATH"] = mecab_path
        else:
            os.environ.pop("MECAB_PATH", None)
        tokens = JapaneseParser().get_parsed_tokens(_MECAB_SAMPLE, Language())
    finally:
        if old_path is None:
            os.environ.pop("MECAB_PATH", None)
        else:
            os.environ["MECAB_PATH"] = old_path
    return [t.token for t in tokens if t.token != "¶"]


@bp.route("/settings/mecab/test", methods=["POST"])
@bp.arguments(MecabPathIn)
@bp.response(200, MecabTestOut)
def try_mecab(args):
    "Parse a Japanese sentence with MeCab at a path, without saving the path."
    try:
        tokens = _parse_sample_with_mecab(_stored(args["mecab_path"]))
    except MeCabError as e:
        return {"ok": False, "message": str(e)}
    return {"ok": True, "message": f"{_MECAB_SAMPLE} parsed to [{', '.join(tokens)}]"}


def _status_highlight(status, light, dark, typ="bg"):
    return {"status": status, "light": light, "dark": dark, "type": typ}


def _color(c):
    return {"light": c, "dark": c}


@bp.route("/theme/form", methods=["GET"])
@bp.response(200, ThemeOut)
def get_theme():
    """
    Theme highlights.

    These are the default colors: themes are not stored in the backend yet.
    """
    return {
        "highlights": {
            "status": [
                _status_highlight(0, "#addfff", "#5cacf3"),
                _status_highlight(1, "#f5b8a9", "#e68f79"),
                _status_highlight(2, "#f5cca9", "#efa96d"),
                _status_highlight(3, "#f5e1a9", "#f3cd64"),
                _status_highlight(4, "#f5f3a9", "#fcac67"),
                _status_highlight(5, "#ddffdd", "#7ae07a"),
                _status_highlight(98, "#ee8577", "#ee8577", "none"),
                _status_highlight(99, "#51cf66", "#51cf66", "none"),
            ],
            "general": {
                "marked": _color("#228be6"),
                "hovered": _color("#f56767"),
                "selected": _color("#ffe066"),
                "flash": _color("#ff6868"),
            },
        }
    }


def _shortcuts():
    "Every shortcut, by category, with its key combination."
    descriptions = hotkey_descriptions()
    query = select(UserSetting.key, UserSetting.value).where(
        UserSetting.key.in_(descriptions.keys())
    )
    keys = dict(db.session.execute(query).all())
    return [
        {
            "id": hotkey,
            "key": keys.get(hotkey) or None,
            "category": category,
            "description": descriptions[hotkey],
        }
        for category, hotkeys in categorized_hotkeys().items()
        for hotkey in hotkeys
    ]


@bp.route("/shortcuts", methods=["GET"])
@bp.response(200, ShortcutOut(many=True))
def get_shortcuts():
    "Keyboard shortcuts, by category."
    return _shortcuts()


@bp.route("/shortcuts", methods=["PUT"])
@bp.arguments(ShortcutsIn)
@bp.response(200, ShortcutOut(many=True))
def update_shortcuts(args):
    "Set the key combinations of shortcuts. Returns every shortcut."
    keys = args["keys"]
    unknown = sorted(set(keys) - set(hotkey_descriptions()))
    if unknown:
        abort(422, errors={"json": {"keys": [f"Unknown shortcuts: {unknown}."]}})
    repo = UserSettingRepository(db.session)
    for hotkey, key in keys.items():
        # The old UI stores an unset shortcut as "".
        repo.set_value(hotkey, (key or "").strip())
    db.session.commit()
    refresh_global_settings(db.session)
    return _shortcuts()


def _list_backups(backup_dir):
    "Backups, newest first."
    if not backup_dir:
        return []
    try:
        backups = BackupService(db.session).list_backups(backup_dir)
    except OSError:
        # e.g. the directory was removed.
        return []
    backups.sort(reverse=True)
    return backups


def _find_backup(backup_dir, name):
    "The backup with the file name, or None."
    return next((b for b in _list_backups(backup_dir) if b.name == name), None)


@bp.route("/backups", methods=["GET"])
@bp.response(200, BackupListOut)
def get_backups():
    "Backups in the backup directory, newest first."
    backup_dir = _backup_settings().backup_dir or None
    return {"backups": _list_backups(backup_dir), "directory": backup_dir}


@bp.route("/backups", methods=["POST"])
@bp.response(201, BackupOut)
@bp.alt_response(409, response="CONFLICT")
def create_backup():
    "Back up the database now (a manual backup, kept until deleted)."
    bs = _backup_settings()
    if not bs.backup_dir:
        abort(409, message="The backup directory is not set.")
    service = BackupService(db.session)
    try:
        filename = service.create_backup(current_app.env_config, bs, is_manual=True)
    except BackupException as e:
        abort(409, message=str(e))
    name = os.path.basename(filename)
    return next(b for b in _list_backups(bs.backup_dir) if b.name == name)


@bp.route("/backups/<name>/download", methods=["GET"])
@bp.response(
    200,
    {"type": "string", "format": "binary"},
    content_type="application/gzip",
    description="The gzipped database.",
)
@bp.alt_response(404, response="NOT_FOUND")
def download_backup(name):
    "Download a backup."
    backup = _find_backup(_backup_settings().backup_dir, name)
    if backup is None:
        abort(404, message=f"No backup named {name}.")
    return send_file(backup.filepath, as_attachment=True, mimetype="application/gzip")


def _demo_or_409():
    demo = DemoService(db.session)
    if not demo.contains_demo_data():
        abort(409, message="The database doesn't hold the demo data.")
    return demo


@bp.route("/demo", methods=["DELETE"])
@bp.response(204)
@bp.alt_response(409, response="CONFLICT")
def delete_demo_data():
    "Delete the demo data: all languages, books and terms."
    _demo_or_409().delete_demo_data()


@bp.route("/demo/dismiss", methods=["POST"])
@bp.response(204)
@bp.alt_response(409, response="CONFLICT")
def dismiss_demo():
    "Keep the demo data, and stop treating it as demo data."
    _demo_or_409().remove_flag()

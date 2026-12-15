"Language endpoints."

from urllib.parse import urlparse
from flask import jsonify
from flask_smorest import abort
from sqlalchemy import select

from lute.db import db
from lute.models.language import Language
from lute.language.service import Service as LanguageService
from lute.parse.registry import supported_parsers
from lute.api.blueprint import api_blueprint
from lute.api.schemas.common import text_direction
from lute.api.languages.queries import language_list
from lute.api.languages.schemas import (
    LanguageCreateIn,
    LanguageListItemOut,
    LanguageOut,
    LanguageSettingsOut,
    ParserOut,
)

bp = api_blueprint("Languages", __name__, url_prefix="/languages")


def _dictionary(d):
    hostname = urlparse(d.dicturi).hostname
    label = hostname
    if hostname and hostname.startswith("www."):
        label = hostname[len("www.") :]
    return {
        "id": d.id,
        "used_for": d.usefor,
        "type": d.dicttype.replace("html", ""),
        "url": d.dicturi,
        "is_active": bool(d.is_active),
        "hostname": hostname,
        "label": label,
    }


def language_settings(lang):
    "Settings of a Language model (saved or not)."
    return {
        "id": lang.id,
        "name": lang.name or "",
        "show_pronunciation": bool(lang.show_romanization),
        "text_direction": text_direction(lang),
        "parser_type": lang.parser_type,
        "character_substitutions": lang.character_substitutions or "",
        "split_sentences_at": lang.regexp_split_sentences or "",
        "split_sentences_exceptions": lang.exceptions_split_sentences or "",
        "word_characters": lang.word_characters or "",
        "dictionaries": [_dictionary(d) for d in lang.dictionaries],
    }


def get_language_or_404(language_id):
    "The language, or abort with 404."
    lang = db.session.get(Language, language_id)
    if lang is None:
        abort(404, message=f"No language with id {language_id}.")
    return lang


def _presets():
    "Supported predefined languages, by name."
    return LanguageService(db.session).supported_predefined_languages()


def _existing_names():
    return set(db.session.scalars(select(Language.name)).all())


@bp.route("", methods=["GET"])
@bp.response(200, LanguageListItemOut(many=True))
def list_languages():
    "All languages, by name."
    return [
        {
            "id": row.id,
            "name": row.name,
            "text_direction": "rtl" if row.right_to_left else "ltr",
            "book_count": row.book_count,
            "term_count": row.term_count,
        }
        for row in language_list(db.session)
    ]


@bp.route("", methods=["POST"])
@bp.arguments(LanguageCreateIn)
@bp.response(201, LanguageOut)
@bp.alt_response(404, response="NOT_FOUND")
@bp.alt_response(409, response="CONFLICT")
def create_language(args):
    "Add a predefined language, and optionally its sample books."
    name = args["name"]
    presets = {lang.name: lang for lang in _presets()}
    if name not in presets:
        abort(404, message=f"No predefined language named {name}.")
    if name in _existing_names():
        abort(409, message=f"Language {name} already exists.")

    service = LanguageService(db.session)
    if args["load_stories"]:
        language_id = service.load_language_def(name)
    else:
        lang = service.get_language_def(name).language
        db.session.add(lang)
        db.session.commit()
        language_id = lang.id
    return language_settings(get_language_or_404(language_id))


@bp.route("/presets", methods=["GET"])
@bp.response(
    200,
    {"type": "array", "items": {"type": "string"}},
    description="Names of the predefined languages that haven't been added yet.",
)
def list_presets():
    "Predefined languages that can be added."
    existing = _existing_names()
    return jsonify([lang.name for lang in _presets() if lang.name not in existing])


@bp.route("/presets/<name>", methods=["GET"])
@bp.response(200, LanguageSettingsOut)
@bp.alt_response(404, response="NOT_FOUND")
def get_preset(name):
    "Settings of a predefined language."
    matches = [lang for lang in _presets() if lang.name == name]
    if not matches:
        abort(404, message=f"No predefined language named {name}.")
    return language_settings(matches[0])


@bp.route("/defaults", methods=["GET"])
@bp.response(200, LanguageSettingsOut)
def get_defaults():
    "Settings for a new language."
    return language_settings(Language())


@bp.route("/parsers", methods=["GET"])
@bp.response(200, ParserOut(many=True))
def list_parsers():
    "Parsers available on this system."
    return [{"type": t, "name": p.name()} for t, p in supported_parsers()]


@bp.route("/<id:languageId>", methods=["GET"])
@bp.response(200, LanguageOut)
@bp.alt_response(404, response="NOT_FOUND")
def get_language(language_id):
    "A language."
    return language_settings(get_language_or_404(language_id))

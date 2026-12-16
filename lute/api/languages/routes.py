"Language endpoints."

import re
from urllib.parse import urlparse
from flask import jsonify
from flask_smorest import abort
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from lute.db import db
from lute.book.stats import Service as StatsService
from lute.models.language import Language, LanguageDictionary
from lute.models.repositories import UserSettingRepository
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
    LanguageUpdateIn,
    ParserOut,
    PresetLoadIn,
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


def _preset_def_or_404(service, name):
    "The definition of the supported predefined language, or abort with 404."
    for langdef in service.get_supported_defs():
        if langdef.language_name == name:
            return langdef
    abort(404, message=f"No predefined language named {name}.")
    return None


def _language_exists(name, other_than=None):
    "True if a language (other than the one with id other_than) has the name."
    query = select(Language.id).where(Language.name == name)
    if other_than is not None:
        query = query.where(Language.id != other_than)
    return db.session.scalar(select(query.exists()))


def _abort_if_name_taken(name, other_than=None):
    if _language_exists(name, other_than):
        abort(409, message=f"Language {name} already exists.")


def _dictionary_errors(dictionaries, lang):
    "Errors of the dictionaries of a LanguageCreateIn or LanguageUpdateIn."
    errors = {}
    for used_for in ("terms", "sentences"):
        if not any(d["used_for"] == used_for and d["is_active"] for d in dictionaries):
            message = f"Add an active dictionary for {used_for}."
            errors.setdefault("_schema", []).append(message)
    if lang is not None:
        saved = {d.id for d in lang.dictionaries}
        seen = set()
        for i, d in enumerate(dictionaries):
            dict_id = d.get("id")
            if dict_id is None:
                continue
            if dict_id not in saved:
                message = f"The language has no dictionary {dict_id}."
                errors[i] = {"id": [message]}
            elif dict_id in seen:
                errors[i] = {"id": [f"Dictionary {dict_id} is listed twice."]}
            seen.add(dict_id)
    return errors


def _pattern_error(pattern):
    "Why the regular expression doesn't compile, or None."
    try:
        re.compile(pattern)
    except re.error as e:
        return f"Not usable in a regular expression: {e}."
    return None


def _parsing_errors(args):
    "Errors of the settings that the parsers put in regular expressions."
    errors = {}
    word_characters = args.get("word_characters", "").strip()
    if word_characters:
        # As the parsers use them (lute/parse), after Lute converts them.
        probe = Language()
        probe.word_characters = word_characters
        error = _pattern_error(f"[{probe.word_characters}]")
        if error:
            errors["wordCharacters"] = [error]
    exceptions = args.get("split_sentences_exceptions", "").strip()
    if exceptions:
        escaped = exceptions.replace(".", "\\.")
        error = _pattern_error(f"({escaped}|x)")
        if error:
            errors["splitSentencesExceptions"] = [error]
    return errors


_PARSE_SAMPLE = "Hello, Dr. Smith. ¿Qué tal? 你好。日本語です。"


def _abort_if_unparseable(lang):
    "The parser must work with the language's settings."
    if not lang.is_supported:
        return
    try:
        lang.get_parsed_tokens(_PARSE_SAMPLE)
    except re.error as e:
        db.session.rollback()
        message = f"The {lang.parser_type} parser can't use these settings: {e}."
        abort(422, errors={"json": {"wordCharacters": [message]}})


def _abort_if_invalid(args, lang=None):
    "Check a LanguageCreateIn (lang None) or a LanguageUpdateIn for lang."
    errors = _parsing_errors(args)
    parser_type = args.get("parser_type")
    if parser_type is not None:
        available = [t for t, _ in supported_parsers()]
        unchanged = lang is not None and parser_type == lang.parser_type
        if parser_type not in available and not unchanged:
            message = f"Use an available parser: {', '.join(available)}."
            errors["parserType"] = [message]
    if "dictionaries" in args:
        dict_errors = _dictionary_errors(args["dictionaries"], lang)
        if dict_errors:
            errors["dictionaries"] = dict_errors
    if errors:
        abort(422, errors={"json": errors})


# Language attributes of the LanguageCreateIn and LanguageUpdateIn fields.
_ATTRIBUTES = {
    "name": "name",
    "show_pronunciation": "show_romanization",
    "parser_type": "parser_type",
    "character_substitutions": "character_substitutions",
    "split_sentences_at": "regexp_split_sentences",
    "split_sentences_exceptions": "exceptions_split_sentences",
    "word_characters": "word_characters",
}


def _set_dictionaries(lang, dictionaries):
    "Replace the dictionaries, keeping the saved ones that are given by id."
    saved = {d.id: d for d in lang.dictionaries if d.id is not None}
    result = []
    for sort_order, d in enumerate(dictionaries, start=1):
        ld = saved.get(d.get("id")) or LanguageDictionary()
        ld.usefor = d["used_for"]
        ld.dicttype = f"{d['type']}html"
        ld.dicturi = d["url"].strip()
        ld.is_active = d["is_active"]
        ld.sort_order = sort_order
        result.append(ld)
    lang.dictionaries = result


def _apply(lang, args):
    "Set the fields given in a LanguageCreateIn or LanguageUpdateIn."
    for field, attribute in _ATTRIBUTES.items():
        if field in args:
            value = args[field]
            setattr(lang, attribute, value.strip() if field == "name" else value)
    if "text_direction" in args:
        lang.right_to_left = args["text_direction"] == "rtl"
    if "dictionaries" in args:
        _set_dictionaries(lang, args["dictionaries"])


def _commit_language(lang):
    "Save the language; a name that's taken (e.g. differing in case) is a 409."
    try:
        db.session.add(lang)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        abort(409, message=f"Language {lang.name} already exists.")


def _reset_current_language(deleted_id=None):
    """
    Show all languages in the old UI, which filters by the current language:
    after a language is added, so the user chooses again, or if the current
    language is deleted.
    """
    repo = UserSettingRepository(db.session)
    current = repo.get_value("current_language_id")
    if deleted_id is None or current == str(deleted_id):
        repo.set_value("current_language_id", "0")
        db.session.commit()


@bp.route("", methods=["GET"])
@bp.response(200, LanguageListItemOut(many=True))
def list_languages():
    "All languages, by name."
    return [
        {
            "id": row.id,
            "name": row.name,
            "text_direction": text_direction(row),
            "book_count": row.book_count,
            "term_count": row.term_count,
        }
        for row in language_list(db.session)
    ]


@bp.route("", methods=["POST"])
@bp.arguments(LanguageCreateIn)
@bp.response(201, LanguageOut)
@bp.alt_response(409, response="CONFLICT")
def create_language(args):
    "Add a language with the given settings."
    _abort_if_invalid(args)
    name = args["name"].strip()
    _abort_if_name_taken(name)
    lang = Language()
    _apply(lang, args)
    _abort_if_unparseable(lang)
    _commit_language(lang)
    _reset_current_language()
    return language_settings(lang)


@bp.route("/presets", methods=["GET"])
@bp.response(
    200,
    {"type": "array", "items": {"type": "string"}},
    description="Names of the predefined languages that haven't been added yet.",
)
def list_presets():
    "Predefined languages that can be added."
    existing = set(db.session.scalars(select(Language.name)).all())
    defs = LanguageService(db.session).get_supported_defs()
    return jsonify([d.language_name for d in defs if d.language_name not in existing])


@bp.route("/presets/<name>", methods=["GET"])
@bp.response(200, LanguageSettingsOut)
@bp.alt_response(404, response="NOT_FOUND")
def get_preset(name):
    "Settings of a predefined language."
    service = LanguageService(db.session)
    return language_settings(_preset_def_or_404(service, name).language)


@bp.route("/presets/<name>", methods=["POST"])
@bp.arguments(PresetLoadIn, required=False)
@bp.response(201, LanguageOut)
@bp.alt_response(404, response="NOT_FOUND")
@bp.alt_response(409, response="CONFLICT")
def load_preset(args, name):
    "Add a predefined language, and optionally its sample books."
    service = LanguageService(db.session)
    preset = _preset_def_or_404(service, name)
    _abort_if_name_taken(name)

    if args["load_stories"]:
        language_id = service.load_language_def(name)
    else:
        lang = preset.language
        db.session.add(lang)
        db.session.commit()
        language_id = lang.id
    _reset_current_language()
    return language_settings(get_language_or_404(language_id))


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


@bp.route("/<id:languageId>", methods=["PATCH"])
@bp.arguments(LanguageUpdateIn, required=False)
@bp.response(200, LanguageOut)
@bp.alt_response(404, response="NOT_FOUND")
@bp.alt_response(409, response="CONFLICT")
def update_language(args, language_id):
    "Change a language's settings."
    lang = get_language_or_404(language_id)
    _abort_if_invalid(args, lang)
    if "name" in args:
        _abort_if_name_taken(args["name"].strip(), other_than=lang.id)
    _apply(lang, args)
    _abort_if_unparseable(lang)
    _commit_language(lang)
    # The settings change how the books are parsed.
    StatsService(db.session).mark_language_stale(lang.id)
    return language_settings(lang)


@bp.route("/<id:languageId>", methods=["DELETE"])
@bp.response(204)
@bp.alt_response(404, response="NOT_FOUND")
def delete_language(language_id):
    "Delete a language, with its books and terms."
    lang = get_language_or_404(language_id)
    db.session.delete(lang)
    db.session.commit()
    _reset_current_language(language_id)

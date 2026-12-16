"Language schemas."

from marshmallow import fields, validate

from lute.api.schemas.common import (
    JsonInSchema,
    OutSchema,
    id_field,
    text_direction_field,
)

_NOT_BLANK = validate.Regexp(r"^\s*\S", error="Must not be blank.")
_USED_FOR = ["terms", "sentences"]
_DICTIONARY_TYPES = ["embedded", "popup"]


class LanguageListItemOut(OutSchema):
    "A language, with usage counts."

    id = fields.Integer()
    name = fields.String()
    text_direction = text_direction_field()
    book_count = fields.Integer()
    term_count = fields.Integer(
        metadata={"description": "Terms with a status other than unknown (0)."}
    )


class DictionaryOut(OutSchema):
    "A dictionary used to look up terms or sentences."

    id = fields.Integer(allow_none=True, metadata={"description": "Null if unsaved."})
    used_for = fields.String(validate=validate.OneOf(_USED_FOR))
    type = fields.String(
        validate=validate.OneOf(_DICTIONARY_TYPES),
        metadata={"description": "Shown in the page, or in a popup window."},
    )
    url = fields.String(
        metadata={
            "description": "Lookup url, with [LUTE] (or the older ###) for the text."
        }
    )
    is_active = fields.Boolean()
    hostname = fields.String(allow_none=True)
    label = fields.String(
        allow_none=True, metadata={"description": "Hostname without www."}
    )


class LanguageSettingsOut(OutSchema):
    "How a language is parsed and looked up."

    name = fields.String()
    show_pronunciation = fields.Boolean()
    text_direction = text_direction_field()
    parser_type = fields.String()
    character_substitutions = fields.String()
    split_sentences_at = fields.String()
    split_sentences_exceptions = fields.String()
    word_characters = fields.String()
    dictionaries = fields.List(fields.Nested(DictionaryOut))


class LanguageOut(LanguageSettingsOut):
    "A saved language."

    id = fields.Integer()


class ParserOut(OutSchema):
    "A parser that can be used for a language."

    type = fields.String(metadata={"description": "Value of a language's parserType."})
    name = fields.String()


class PresetLoadIn(JsonInSchema):
    "Options for adding a predefined language."

    load_stories = fields.Boolean(
        load_default=True,
        metadata={"description": "Also add the predefined language's sample books."},
    )


class LanguageDictionaryIn(JsonInSchema):
    "A dictionary of a language. The list order is the order of the dictionaries."

    id = id_field(
        allow_none=True,
        metadata={
            "description": "A saved dictionary of the language, or null for a "
            "new one. Ignored when creating a language."
        },
    )
    used_for = fields.String(required=True, validate=validate.OneOf(_USED_FOR))
    type = fields.String(
        required=True,
        validate=validate.OneOf(_DICTIONARY_TYPES),
        metadata={"description": "Shown in the page, or in a popup window."},
    )
    url = fields.String(
        required=True,
        validate=[validate.Length(max=200), _NOT_BLANK],
        metadata={
            "description": "Lookup url, with [LUTE] (or the older ###) for the text."
        },
    )
    is_active = fields.Boolean(load_default=True)


_DICTIONARIES_DESCRIPTION = (
    "All the dictionaries: at least one active for terms and one active for "
    "sentences."
)


class LanguageUpdateIn(JsonInSchema):
    "Changes to a language; absent fields are unchanged."

    name = fields.String(validate=[validate.Length(max=40), _NOT_BLANK])
    show_pronunciation = fields.Boolean()
    text_direction = text_direction_field()
    parser_type = fields.String(
        validate=validate.Length(max=20),
        metadata={"description": "Type of an available parser (see /parsers)."},
    )
    character_substitutions = fields.String(validate=validate.Length(max=500))
    split_sentences_at = fields.String(validate=validate.Length(max=500))
    split_sentences_exceptions = fields.String(validate=validate.Length(max=500))
    word_characters = fields.String(validate=validate.Length(max=500))
    dictionaries = fields.List(
        fields.Nested(LanguageDictionaryIn),
        metadata={"description": _DICTIONARIES_DESCRIPTION},
    )


class LanguageCreateIn(LanguageUpdateIn):
    "A new language. Absent settings get Lute's defaults."

    name = fields.String(required=True, validate=[validate.Length(max=40), _NOT_BLANK])
    dictionaries = fields.List(
        fields.Nested(LanguageDictionaryIn),
        required=True,
        metadata={"description": _DICTIONARIES_DESCRIPTION},
    )

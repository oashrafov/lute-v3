"Language schemas."

from marshmallow import fields, validate

from lute.api.schemas.common import JsonInSchema, OutSchema, text_direction_field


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
    used_for = fields.String(validate=validate.OneOf(["terms", "sentences"]))
    type = fields.String(
        validate=validate.OneOf(["embedded", "popup"]),
        metadata={"description": "Shown in the page, or in a popup window."},
    )
    url = fields.String(metadata={"description": "Lookup url, with ### for the text."})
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


class LanguageCreateIn(JsonInSchema):
    "Create a language from a predefined language."

    name = fields.String(
        required=True,
        validate=validate.Length(min=1),
        metadata={"description": "Name of a predefined language (see /presets)."},
    )
    load_stories = fields.Boolean(
        load_default=True,
        metadata={"description": "Also add the predefined language's sample books."},
    )

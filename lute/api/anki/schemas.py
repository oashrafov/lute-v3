"Anki export schemas."

from marshmallow import fields, validate

from lute.api.schemas.common import JsonInSchema, OutSchema, id_field

_NOT_BLANK = validate.Regexp(r"^\s*\S", error="Must not be blank.")
_NAME = [validate.Length(max=200), _NOT_BLANK]


class AnkiSpecOut(OutSchema):
    "How terms are exported to Anki notes."

    id = fields.Integer()
    name = fields.String()
    deck_name = fields.String()
    note_type = fields.String()
    field_mapping = fields.Dict(
        keys=fields.String(),
        values=fields.String(),
        metadata={
            "description": 'Note field to its value, e.g. {"Front": "{ term }"}.'
        },
    )
    criteria = fields.String(
        metadata={"description": "Which terms are exported; blank for all."}
    )
    active = fields.Boolean()


class AnkiSpecUpdateIn(JsonInSchema):
    "Changes to an export spec; absent fields are unchanged."

    name = fields.String(validate=_NAME)
    deck_name = fields.String(validate=_NAME)
    note_type = fields.String(validate=_NAME)
    field_mapping = fields.Dict(
        keys=fields.String(),
        values=fields.String(validate=validate.Length(max=1000)),
        validate=validate.Length(min=1),
        metadata={
            "description": 'Note field to its value, e.g. {"Front": "{ term }"}. '
            "Field names are at most 200 characters, and not blank."
        },
    )
    criteria = fields.String(
        validate=validate.Length(max=1000),
        metadata={"description": "Which terms are exported; blank for all."},
    )
    active = fields.Boolean()


class AnkiSpecCreateIn(AnkiSpecUpdateIn):
    "A new export spec."

    name = fields.String(required=True, validate=_NAME)
    deck_name = fields.String(required=True, validate=_NAME)
    note_type = fields.String(required=True, validate=_NAME)
    field_mapping = fields.Dict(
        required=True,
        keys=fields.String(),
        values=fields.String(validate=validate.Length(max=1000)),
        validate=validate.Length(min=1),
        metadata={
            "description": 'Note field to its value, e.g. {"Front": "{ term }"}.'
        },
    )
    criteria = fields.String(
        load_default="",
        validate=validate.Length(max=1000),
        metadata={"description": "Which terms are exported; blank for all."},
    )
    active = fields.Boolean(load_default=True)


class AnkiCollectionIn(JsonInSchema):
    "The decks and note types of the user's Anki, from AnkiConnect."

    deck_names = fields.List(fields.String(), required=True)
    note_types = fields.Dict(
        keys=fields.String(),
        values=fields.List(fields.String()),
        required=True,
        metadata={"description": "Note type to its field names."},
    )


class AnkiSpecErrorsOut(OutSchema):
    "Why an active spec can't export to the user's Anki."

    spec_id = fields.Integer()
    errors = fields.List(fields.String())


class TermSentenceIn(JsonInSchema):
    "The sentence a term was seen in."

    term_id = id_field(required=True)
    sentence = fields.String(required=True, validate=validate.Length(max=5000))


class AnkiCardsIn(AnkiCollectionIn):
    "Terms to make Anki notes for."

    term_ids = fields.List(
        id_field(), required=True, validate=validate.Length(min=1, max=500)
    )
    sentences = fields.List(
        fields.Nested(TermSentenceIn),
        load_default=list,
        metadata={
            "description": "Sentences for the terms; a term without one gets a "
            "sentence it is used in."
        },
    )
    base_url = fields.String(
        required=True,
        validate=validate.URL(schemes={"http", "https"}, require_tld=False),
        metadata={
            "description": "Url of this api as the browser reaches it, e.g. "
            '"http://localhost:5173/api/v1": Anki downloads term images from it.'
        },
    )


class AnkiCardOut(OutSchema):
    "An Anki note for a term, from one export spec."

    term_id = fields.Integer()
    export_name = fields.String()
    action = fields.Dict(
        metadata={
            "description": 'An AnkiConnect "multi" action that stores the media '
            "and adds the note: post it to AnkiConnect as it is."
        }
    )

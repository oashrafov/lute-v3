"""
Base schemas and field conventions shared by every api resource.

Conventions:

- JSON keys are camelCase.  Schemas declare snake_case python fields
  (matching the domain objects) and CamelSchema derives the data_key.

- Every field of a response schema (OutSchema) is required: it is
  present in every response.  A value that can be missing is null, and
  its field is declared with allow_none=True.  This gives clients
  non-optional generated types.
"""

from marshmallow import Schema, fields, validate

# Term statuses: 0 unknown, 1-5 learning, 98 ignored, 99 well known.
STATUSES = [0, 1, 2, 3, 4, 5, 98, 99]

# Statuses a user can give a term.  0 (unknown) is only set by Lute.
USER_STATUSES = [1, 2, 3, 4, 5, 98, 99]

TEXT_DIRECTIONS = ["ltr", "rtl"]


def camelcase(s):
    "snake_case to camelCase."
    first, *rest = s.split("_")
    return first + "".join(word.capitalize() for word in rest)


class CamelSchema(Schema):
    "Schema whose JSON keys are the camelCase field names."

    def on_bind_field(self, field_name, field_obj):
        if field_obj.data_key is None:
            field_obj.data_key = camelcase(field_name)


class InSchema(CamelSchema):
    "Request schema (body, query or form)."


class OutSchema(CamelSchema):
    """
    Response schema.

    Every field is required, so that it is documented as always
    present.  Use allow_none=True for fields that can be null.
    """

    def on_bind_field(self, field_name, field_obj):
        super().on_bind_field(field_name, field_obj)
        field_obj.required = True


def status_field(**kwargs):
    "A term status."
    return fields.Integer(validate=validate.OneOf(STATUSES), **kwargs)


def text_direction_field(**kwargs):
    "Text direction of a language."
    return fields.String(validate=validate.OneOf(TEXT_DIRECTIONS), **kwargs)


def text_direction(language):
    "Text direction of a Language model."
    return "rtl" if language.right_to_left else "ltr"


def page_of(item_schema, name=None, description=None):
    """
    Response schema for one page of a list: {data, totalCount, filteredCount}.

    The counts are in the body (not in headers) so that the generated
    client types them.
    """
    item_name = item_schema.__name__
    if item_name.endswith("Out"):
        item_name = item_name[: -len("Out")]
    name = name or f"{item_name}PageOut"
    attrs = {
        "data": fields.List(fields.Nested(item_schema)),
        "total_count": fields.Integer(
            metadata={"description": "Number of items before any filter."}
        ),
        "filtered_count": fields.Integer(
            metadata={
                "description": "Number of items matching the filters, across all pages."
            }
        ),
        "__doc__": description or f"One page of {item_name} items.",
    }
    return type(name, (OutSchema,), attrs)


class ProblemErrorOut(OutSchema):
    "One invalid request field."

    field = fields.String(
        allow_none=True,
        metadata={
            "description": "Dotted path of the field, or null for the whole request."
        },
    )
    location = fields.String(
        metadata={"description": "Where the field is: json, query, form, files, path."}
    )
    message = fields.String()


class ProblemOut(OutSchema):
    "Error response (RFC 9457 problem details)."

    type = fields.String(metadata={"description": 'Always "about:blank".'})
    title = fields.String(metadata={"description": "HTTP status phrase."})
    status = fields.Integer()
    detail = fields.String(
        allow_none=True, metadata={"description": "Human-readable explanation."}
    )
    errors = fields.List(
        fields.Nested(ProblemErrorOut),
        metadata={"description": "Invalid request fields (validation errors)."},
    )

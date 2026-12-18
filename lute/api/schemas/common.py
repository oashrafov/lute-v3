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

import re

from marshmallow import EXCLUDE, Schema, ValidationError, fields, pre_load, validate

# SQLite integers are signed 64 bit: larger values can't be bound.
SQLITE_MAX_INT = 2**63 - 1

# Term statuses: 0 unknown, 1-5 learning, 98 ignored, 99 well known.
STATUSES = [0, 1, 2, 3, 4, 5, 98, 99]

# Statuses a user can give a term.  0 (unknown) is only set by Lute.
USER_STATUSES = [1, 2, 3, 4, 5, 98, 99]

TEXT_DIRECTIONS = ["ltr", "rtl"]

# What Lute's parsing removes from a text: whitespace (as python's
# str.isspace), zero-width spaces and paragraph marks.  An explicit
# class, so that clients' regex engines agree.
_BLANK = (
    r"\t\n\v\f\r\x1c-\x1f \x85\xa0\u1680\u2000-\u200b\u2028\u2029\u202f\u205f"
    r"\u3000\u00b6"
)
NOT_BLANK = validate.Regexp(f"^[{_BLANK}]*[^{_BLANK}]", error="Must not be blank.")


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
    """
    Request schema for query parameters or a multipart form.

    Their values are strings, converted to the field types.
    """


def _json_type_error(field, value):
    "Message if value isn't of the JSON type of the field, else None."
    if isinstance(field, fields.Boolean):
        ok, name = isinstance(value, bool), "boolean"
    elif isinstance(field, fields.Integer):
        ok = isinstance(value, int) or (isinstance(value, float) and value.is_integer())
        ok, name = ok and not isinstance(value, bool), "integer"
    elif isinstance(field, fields.Number):
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        name = "number"
    elif isinstance(field, fields.List):
        ok, name = isinstance(value, list), "array"
    elif isinstance(field, (fields.Nested, fields.Dict)):
        ok, name = isinstance(value, dict), "object"
    else:
        ok, name = isinstance(value, str), "string"
    return None if ok else f"Not a valid {name}."


def _json_type_errors(field, value):
    "Type errors of value (and its items) for field, as marshmallow messages."
    message = _json_type_error(field, value)
    if message is not None:
        return [message]
    if isinstance(field, fields.List):
        items = {}
        for i, item in enumerate(value):
            if item is not None:
                item_errors = _json_type_errors(field.inner, item)
                if item_errors:
                    items[i] = item_errors
        return items or None
    return None


class JsonInSchema(CamelSchema):
    """
    Request schema for a JSON body.

    Values must already have the JSON type of their field: they aren't
    converted (no "1" for 1, or 0 for false).
    """

    @pre_load
    def _check_json_types(self, data, **_kwargs):
        if not isinstance(data, dict):
            return data
        errors = {}
        for field in self.load_fields.values():
            value = data.get(field.data_key, None)
            if value is not None:
                field_errors = _json_type_errors(field, value)
                if field_errors:
                    errors[field.data_key] = field_errors
        if errors:
            raise ValidationError(errors)
        return data


class OutSchema(CamelSchema):
    """
    Response schema.

    Every field is required, so that it is documented as always
    present.  Use allow_none=True for fields that can be null.

    Responses are documented without additionalProperties: false, so
    a new response field is a compatible (minor) change for clients
    that validate responses.  Request schemas stay closed.
    """

    class Meta:
        "Document responses as open to new fields (apispec reads unknown)."

        unknown = EXCLUDE

    def on_bind_field(self, field_name, field_obj):
        super().on_bind_field(field_name, field_obj)
        field_obj.required = True


class LocalDateTime(fields.DateTime):
    """
    A date and time with its UTC offset.

    Lute stores naive local times; they are output with the local
    offset, as RFC 3339 requires.
    """

    def _serialize(self, value, attr, obj, **kwargs):
        if value is not None and value.tzinfo is None:
            value = value.astimezone()
        return super()._serialize(value, attr, obj, **kwargs)


def id_field(**kwargs):
    "An id (of a book, language, term...)."
    return fields.Integer(validate=validate.Range(min=1, max=SQLITE_MAX_INT), **kwargs)


def count_field(**kwargs):
    "A non-negative integer that fits in SQLite."
    return fields.Integer(validate=validate.Range(min=0, max=SQLITE_MAX_INT), **kwargs)


def status_field(**kwargs):
    "A term status."
    return fields.Integer(validate=validate.OneOf(STATUSES), **kwargs)


_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
_HOST = (
    r"(?:[0-9]{1,3}(?:\.[0-9]{1,3}){3}"
    rf"|(?:{_LABEL}\.)+[A-Za-z0-9][A-Za-z0-9-]{{0,61}}[A-Za-z0-9]"
    rf"|{_LABEL})"
)
_URL_CHAR = r"(?:[A-Za-z0-9\-._~!$&'()*+,;=:@]|%[0-9A-Fa-f]{2})"

# An http(s) url, in the spec and as the api checks it, so they agree.
# ASCII only (a valid RFC 3986 uri): a host name, IPv4 address or
# localhost, an optional port, then a path, query and fragment.  Not
# a lone "?" or "#" after the host.
HTTP_URL_PATTERN = (
    rf"^https?://{_HOST}(?::[0-9]{{1,5}})?(?![?#]$)"
    rf"(?:/(?:{_URL_CHAR}|/)*)?"
    rf"(?:\?(?:{_URL_CHAR}|[/?])*)?"
    rf"(?:#(?:{_URL_CHAR}|[/?])*)?$"
)
_HTTP_URL = re.compile(HTTP_URL_PATTERN)


def validate_http_url(value):
    "Raises unless value is an http(s) url (HTTP_URL_PATTERN)."
    if not _HTTP_URL.fullmatch(value):
        raise ValidationError("Not a valid URL.")


def http_url_field(description=None, **kwargs):
    "An http(s) url, such as a url the browser reaches."
    metadata = {"format": "uri", "pattern": HTTP_URL_PATTERN}
    if description:
        metadata["description"] = description
    return fields.String(validate=validate_http_url, metadata=metadata, **kwargs)


def text_direction_field(**kwargs):
    "Text direction of a language."
    return fields.String(validate=validate.OneOf(TEXT_DIRECTIONS), **kwargs)


def text_direction(language):
    "Text direction of a Language, or of a query row with right_to_left."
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

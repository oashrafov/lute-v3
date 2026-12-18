"Reading statistics schemas."

from marshmallow import fields

from lute.api.schemas.common import OutSchema, count_field, id_field


class WordsReadOut(OutSchema):
    "Words read in a language, in the periods that end today."

    today = count_field()
    week = count_field(metadata={"description": "The last 7 days."})
    month = count_field(metadata={"description": "The last 30 days."})
    year = count_field(metadata={"description": "The last 365 days."})
    total = count_field(metadata={"description": "The last 10 years."})


class ReadingDayOut(OutSchema):
    "Words read in a language on a day."

    date = fields.Date(metadata={"description": "Local date."})
    words = count_field()
    running_total = count_field(
        metadata={"description": "Words read on this day and the days before."}
    )


class LanguageStatsOut(OutSchema):
    "Reading statistics of a language."

    language_id = id_field()
    name = fields.String()
    words_read = fields.Nested(WordsReadOut)
    days = fields.List(
        fields.Nested(ReadingDayOut),
        metadata={"description": "The days with reads, oldest first."},
    )


class StatsOut(OutSchema):
    "Reading statistics."

    reading_streak = count_field(
        metadata={"description": "Days in a row with reads, up to today or yesterday."}
    )
    languages = fields.List(
        fields.Nested(LanguageStatsOut),
        metadata={"description": "The languages with reads, by name."},
    )

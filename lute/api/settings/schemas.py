"Schemas for app state, settings and maintenance."

from marshmallow import Schema, fields, validate

from lute.api.schemas.common import (
    JsonInSchema,
    LocalDateTime,
    OutSchema,
    count_field,
    status_field,
)
from lute.settings.hotkey_data import hotkey_descriptions


class LanguageChoiceOut(OutSchema):
    "A language, for pickers."

    id = fields.Integer()
    name = fields.String()


class AppStateOut(OutSchema):
    "What the app needs on startup."

    has_languages = fields.Boolean()
    has_books = fields.Boolean()
    is_demo_data = fields.Boolean(
        metadata={"description": "True while the database holds the demo data."}
    )
    tutorial_book_id = fields.Integer(
        allow_none=True,
        metadata={"description": "The demo tutorial book, if it exists."},
    )
    language_choices = fields.List(fields.Nested(LanguageChoiceOut))
    book_tags = fields.List(fields.String())
    reading_streak = count_field(
        metadata={
            "description": "Consecutive days with a page read, up to today "
            "(or yesterday, if nothing is read yet today)."
        }
    )


class AppInfoOut(OutSchema):
    "Version and data location."

    version = fields.String()
    lute_db_directory = fields.String()
    lute_db = fields.String(metadata={"description": "Path of the database file."})
    is_docker = fields.Boolean()


_JAPANESE_SCRIPTS = ["hiragana", "katakana", "alphabet"]


def _path_field(**kwargs):
    "A file system path."
    return fields.String(
        validate=[
            validate.Length(max=1000),
            validate.ContainsNoneOf(["\x00"], error="A path can't contain NUL."),
        ],
        **kwargs,
    )


class SettingsOut(OutSchema):
    "User settings."

    open_dictionary_popup_in_new_tab = fields.Boolean()
    stop_audio_on_term_selection = fields.Boolean()
    show_streak_on_home = fields.Boolean()
    stats_calculation_sample_size = fields.Integer()
    term_popup_promote_parent_translation = fields.Boolean()
    term_popup_show_components = fields.Boolean()
    mecab_path = fields.String(allow_none=True)
    japanese_script = fields.String(validate=validate.OneOf(_JAPANESE_SCRIPTS))
    is_backup_enabled = fields.Boolean()
    backup_directory = fields.String(allow_none=True)
    backup_last_date = fields.String(
        allow_none=True,
        metadata={"description": "Last backup time, YYYY-MM-DD HH:MM:SS."},
    )
    backup_time_since_last = fields.String(
        allow_none=True, metadata={"description": 'e.g. "3 days ago".'}
    )
    should_backup_warn = fields.Boolean()
    backup_count = fields.Integer()
    should_auto_backup = fields.Boolean()
    use_ankiconnect = fields.Boolean(
        metadata={"description": "Terms can be exported to Anki with AnkiConnect."}
    )
    ankiconnect_url = fields.String()


class SettingsUpdateIn(JsonInSchema):
    "Changes to the user settings; absent fields are unchanged."

    open_dictionary_popup_in_new_tab = fields.Boolean()
    stop_audio_on_term_selection = fields.Boolean()
    show_streak_on_home = fields.Boolean()
    stats_calculation_sample_size = fields.Integer(
        validate=validate.Range(min=1, max=500),
        metadata={"description": "Pages sampled to calculate a book's stats."},
    )
    term_popup_promote_parent_translation = fields.Boolean()
    term_popup_show_components = fields.Boolean()
    mecab_path = _path_field(
        allow_none=True,
        metadata={"description": "Null or blank finds MeCab automatically."},
    )
    japanese_script = fields.String(validate=validate.OneOf(_JAPANESE_SCRIPTS))
    is_backup_enabled = fields.Boolean()
    backup_directory = _path_field(
        allow_none=True,
        metadata={
            "description": "An existing directory, as an absolute path. "
            "Required while backups are enabled; it can't change in Docker."
        },
    )
    should_backup_warn = fields.Boolean()
    backup_count = fields.Integer(validate=validate.Range(min=1))
    should_auto_backup = fields.Boolean()
    use_ankiconnect = fields.Boolean()
    ankiconnect_url = fields.String(
        validate=validate.URL(schemes={"http", "https"}, require_tld=False),
        metadata={"description": 'e.g. "http://127.0.0.1:8765".'},
    )


class MecabPathIn(JsonInSchema):
    "A MeCab path to try."

    mecab_path = _path_field(
        required=True,
        allow_none=True,
        metadata={"description": "Null or blank finds MeCab automatically."},
    )


class MecabTestOut(OutSchema):
    "The result of parsing a sample sentence with MeCab."

    ok = fields.Boolean()
    message = fields.String(
        metadata={"description": "The parsed sample, or why MeCab failed."}
    )


class HighlightColorOut(OutSchema):
    "A color for the light and dark themes."

    light = fields.String()
    dark = fields.String()


class StatusHighlightOut(HighlightColorOut):
    "Highlight of words with a status."

    status = status_field()
    type = fields.String(validate=validate.OneOf(["bg", "none"]))


class GeneralHighlightsOut(OutSchema):
    "Highlights not tied to a status."

    marked = fields.Nested(HighlightColorOut)
    hovered = fields.Nested(HighlightColorOut)
    selected = fields.Nested(HighlightColorOut)
    flash = fields.Nested(HighlightColorOut)


class HighlightsOut(OutSchema):
    "Reading pane highlights."

    status = fields.List(fields.Nested(StatusHighlightOut))
    general = fields.Nested(GeneralHighlightsOut)


class ThemeOut(OutSchema):
    "Theme settings."

    highlights = fields.Nested(HighlightsOut)


class ShortcutOut(OutSchema):
    "A keyboard shortcut."

    id = fields.String(metadata={"description": 'e.g. "hotkey_NextWord".'})
    key = fields.String(
        allow_none=True, metadata={"description": "Key combination, if set."}
    )
    category = fields.String()
    description = fields.String()


# Shortcut id to its key combination.  A plain Schema, so the ids
# aren't camelCased, and it rejects unknown ids, so the spec lists the
# ids a client can send.
ShortcutKeysIn = Schema.from_dict(
    {
        hotkey: fields.String(
            allow_none=True,
            validate=validate.Length(max=100),
            metadata={"description": description},
        )
        for hotkey, description in hotkey_descriptions().items()
    },
    name="ShortcutKeysIn",
)


class ShortcutsIn(JsonInSchema):
    "New key combinations for some shortcuts."

    keys = fields.Nested(
        ShortcutKeysIn,
        required=True,
        metadata={
            "description": (
                'Shortcut id to its key combination, e.g. {"hotkey_NextWord":'
                ' "ArrowRight"}. Null or "" unsets it. Shortcuts not given are'
                " unchanged."
            )
        },
    )


class BackupOut(OutSchema):
    "A database backup file."

    name = fields.String()
    size = fields.String(metadata={"description": 'Human readable, e.g. "4 kB".'})
    last_modified = LocalDateTime()
    is_manual = fields.Boolean()


class BackupListOut(OutSchema):
    "Backups in the backup directory."

    backups = fields.List(fields.Nested(BackupOut))
    directory = fields.String(allow_none=True)

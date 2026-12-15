"Schemas for app state, settings and maintenance."

from marshmallow import fields, validate

from lute.api.schemas.common import (
    JsonInSchema,
    LocalDateTime,
    OutSchema,
    count_field,
    status_field,
)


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


class SettingsOut(OutSchema):
    "User settings."

    open_dictionary_popup_in_new_tab = fields.Boolean()
    stop_audio_on_term_selection = fields.Boolean()
    show_streak_on_home = fields.Boolean()
    stats_calculation_sample_size = fields.Integer()
    term_popup_promote_parent_translation = fields.Boolean()
    term_popup_show_components = fields.Boolean()
    mecab_path = fields.String(allow_none=True)
    japanese_script = fields.String(
        validate=validate.OneOf(["hiragana", "katakana", "alphabet"])
    )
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


class ShortcutsIn(JsonInSchema):
    "New key combinations for some shortcuts."

    keys = fields.Dict(
        keys=fields.String(),
        values=fields.String(allow_none=True, validate=validate.Length(max=100)),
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

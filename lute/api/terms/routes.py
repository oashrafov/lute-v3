"Term endpoints."

import csv
import io
import os
import tempfile
from collections import defaultdict

from flask import Response, current_app, jsonify, send_from_directory
from flask_smorest import abort
from sqlalchemy import delete

from lute.db import db
from lute.book.stats import Service as StatsService
from lute.models.repositories import TermTagRepository
from lute.models.term import (
    Term as DBTerm,
    TermTag,
    TermTextChangedException,
    wordtags,
)
from lute.read.service import Service as ReadService
from lute.term.model import Repository, ReferencesRepository
from lute.termimport.service import Service as ImportService, BadImportFileError
from lute.api.blueprint import api_blueprint
from lute.api.languages.routes import get_language_or_404
from lute.api.terms.queries import image_url, term_page, term_rows, term_tags
from lute.api.terms.schemas import (
    BulkUpdateIn,
    ReferencesOut,
    TermCreateIn,
    TermFilterArgsIn,
    TermImportIn,
    TermImportResultOut,
    TermListArgsIn,
    TermLookupArgsIn,
    TermMatchOut,
    TermOut,
    TermPageOut,
    TermPopupOut,
    TermSearchArgsIn,
    TermTagCreateIn,
    TermTagOut,
    TermTagUpdateIn,
    TermUpdateIn,
)

bp = api_blueprint("Terms", __name__, url_prefix="/terms")

images_bp = api_blueprint(
    "Images", __name__, url_prefix="/userimages", description="Term images."
)

_STRING_LIST = {"type": "array", "items": {"type": "string"}}
_ZWS = "\u200B"


## Helpers


def _language_or_404(language_id):
    "The language, if its parser is available here."
    lang = get_language_or_404(language_id)
    if not lang.is_supported:
        abort(409, message=f"The {lang.parser_type} parser isn't available.")
    return lang


def _load_or_404(repo, term_id):
    "The Term business object, or abort with 404."
    try:
        return repo.load(term_id)
    except ValueError:
        abort(404, message=f"No term with id {term_id}.")
    return None


def term_detail(term):
    "TermOut data for a Term business object."
    return {
        "id": term.id,
        "language_id": term.language_id,
        "text": term.text or "",
        "status": term.status,
        "translation": term.translation or "",
        "pronunciation": term.romanization or "",
        "tags": sorted(term.term_tags),
        "parents": list(term.parents),
        "sync_status": bool(term.sync_status),
        "image": term.current_image or None,
        "image_url": image_url(term.language_id, term.current_image),
    }


def _distinct_parents(term, parents):
    "The parents as Lute parses them, without case duplicates or the term."
    lang = _language_or_404(term.language_id)
    distinct = {}
    for text in parents:
        parent = DBTerm(lang, text)
        if parent.text_lc not in ("", term.text_lc):
            distinct.setdefault(parent.text_lc, parent.text)
    return list(distinct.values())


def _set_fields(term, fields):
    "Set the user fields given in a TermCreateIn or TermUpdateIn."
    if "status" in fields:
        term.status = fields["status"]
    if "translation" in fields:
        term.translation = fields["translation"] or ""
    if "pronunciation" in fields:
        term.romanization = fields["pronunciation"] or ""
    if "tags" in fields:
        term.term_tags = [t.strip() for t in fields["tags"]]
    if "parents" in fields:
        term.parents = _distinct_parents(term, fields["parents"])
    if "sync_status" in fields:
        term.sync_status = fields["sync_status"]
    if "image" in fields:
        term.current_image = fields["image"]


def _mark_stats_stale(language_ids):
    "Book stats count terms by status, so a term change makes them stale."
    svc = StatsService(db.session)
    for language_id in set(language_ids):
        svc.mark_language_stale(language_id)


def _save(repo, term):
    "Save the term and mark its language's book stats stale, return it reloaded."
    dbterm = repo.add(term)
    repo.commit()
    _mark_stats_stale([term.language_id])
    return _load_or_404(repo, dbterm.id)


def _clean(s):
    return (s or "").replace(_ZWS, "")


def _popup_term(p):
    return {
        "text": p.term_text,
        "translation": p.translation,
        "pronunciation": p.romanization,
        "tags": p.tags,
    }


def _popup_images(dbterm):
    "Images of the term and its parents, with the terms they're for."
    terms_by_url = defaultdict(list)
    for t in [dbterm, *dbterm.parents]:
        image = t.get_current_image()
        if image:
            terms_by_url[image_url(t.language_id, image)].append(_clean(t.text))
    return [{"url": url, "terms": terms} for url, terms in terms_by_url.items()]


## Terms


@bp.route("", methods=["GET"])
@bp.arguments(TermListArgsIn, location="query")
@bp.response(200, TermPageOut)
def list_terms(args):
    "Terms, filtered, sorted and paged."
    return term_page(args)


@bp.route("", methods=["POST"])
@bp.arguments(TermCreateIn)
@bp.response(201, TermOut)
@bp.alt_response(404, response="NOT_FOUND")
@bp.alt_response(409, response="CONFLICT")
def create_term(fields):
    "Add a term."
    _language_or_404(fields["language_id"])
    repo = Repository(db.session)
    term = repo.find_or_new(fields["language_id"], fields["text"])
    if term.id is not None:
        abort(409, message=f"Term {fields['text']} already exists.")
    _set_fields(term, fields)
    try:
        saved = _save(repo, term)
    except TermTextChangedException:
        # Saving looks the term up by its text parsed again, which for some
        # texts (e.g. with unusual spaces) is an existing term's text.
        abort(409, message=f"Term {fields['text']} already exists.")
    return term_detail(saved)


@bp.route("/<id:termId>", methods=["GET"])
@bp.response(200, TermOut)
@bp.alt_response(404, response="NOT_FOUND")
def get_term(term_id):
    "A term."
    return term_detail(_load_or_404(Repository(db.session), term_id))


@bp.route("/<id:termId>", methods=["PATCH"])
@bp.arguments(TermUpdateIn, required=False)
@bp.response(200, TermOut)
@bp.alt_response(404, response="NOT_FOUND")
def update_term(fields, term_id):
    "Change a term."
    repo = Repository(db.session)
    term = _load_or_404(repo, term_id)
    if "text" in fields:
        # Compare and save the text as Lute parses it.
        parsed = DBTerm(_language_or_404(term.language_id), fields["text"])
        if parsed.text_lc != term.text_lc:
            message = "Only the case of the text can change."
            abort(422, errors={"json": {"text": [message]}})
        term.text = parsed.text
    _set_fields(term, fields)
    return term_detail(_save(repo, term))


@bp.route("/<id:termId>", methods=["DELETE"])
@bp.response(204)
@bp.alt_response(404, response="NOT_FOUND")
def delete_term(term_id):
    "Delete a term."
    repo = Repository(db.session)
    term = _load_or_404(repo, term_id)
    repo.delete(term)
    repo.commit()
    _mark_stats_stale([term.language_id])


@bp.route("/bulk-update", methods=["POST"])
@bp.arguments(BulkUpdateIn)
@bp.response(204)
@bp.alt_response(404, response="NOT_FOUND")
def bulk_update(args):
    "Make the same changes to many terms."
    repo = Repository(db.session)
    terms = [_load_or_404(repo, term_id) for term_id in args["ids"]]
    for term in terms:
        term.status = args["changes"]["status"]
        repo.add(term)
    repo.commit()
    _mark_stats_stale([term.language_id for term in terms])


@bp.route("/<id:termId>/popup", methods=["GET"])
@bp.response(
    200,
    {"allOf": [TermPopupOut], "nullable": True},
    description="Null if the term has nothing to show.",
)
@bp.alt_response(404, response="NOT_FOUND")
def get_popup(term_id):
    "What to show when hovering the term, or null if there's nothing to show."
    dbterm = db.session.get(DBTerm, term_id)
    if dbterm is None:
        abort(404, message=f"No term with id {term_id}.")
    popup = ReadService(db.session).get_popup_data(term_id)
    if popup is None:
        return jsonify(None)
    return jsonify(
        TermPopupOut().dump(
            {
                "text": popup.term_and_parents_text(),
                "translation": popup.translation,
                "pronunciation": popup.romanization,
                "tags": popup.tags,
                "parents": [_popup_term(p) for p in popup.parents],
                "components": [_popup_term(c) for c in popup.components],
                "images": _popup_images(dbterm),
            }
        )
    )


## Lookups


@bp.route("/lookup", methods=["GET"])
@bp.arguments(TermLookupArgsIn, location="query")
@bp.response(200, TermOut)
@bp.alt_response(404, response="NOT_FOUND")
def lookup_term(args):
    "The term with this text, or a new unsaved one (id null)."
    _language_or_404(args["language_id"])
    term = Repository(db.session).find_or_new(args["language_id"], args["text"])
    return term_detail(term)


@bp.route("/references", methods=["GET"])
@bp.arguments(TermLookupArgsIn, location="query")
@bp.response(200, ReferencesOut)
@bp.alt_response(404, response="NOT_FOUND")
def get_references(args):
    "Sentences in read pages using the term, its children and its parents."
    _language_or_404(args["language_id"])
    text = args["text"]
    term = Repository(db.session).find_or_new(args["language_id"], text)
    refs = ReferencesRepository(db.session).find_references(term)
    groups = [(f'"{text}"', refs["term"]), (f'"{text}" child terms', refs["children"])]
    groups += [(f"\"{p['term']}\"", p["refs"]) for p in refs["parents"]]
    if not any(r for _, r in groups):
        return {"text": text, "inflections": []}
    return {
        "text": text,
        "inflections": [
            {
                "inflection": label,
                "references": [
                    {
                        "sentence": r.sentence,
                        "book_id": r.book_id,
                        "book_title": r.title,
                        "page_number": r.page_number,
                        "sentence_id": r.sentence_id,
                    }
                    for r in references
                ],
            }
            for label, references in groups
        ],
    }


@bp.route("/search", methods=["GET"])
@bp.arguments(TermSearchArgsIn, location="query")
@bp.response(200, TermMatchOut(many=True))
@bp.alt_response(404, response="NOT_FOUND")
def search_terms(args):
    "Terms containing the text, best matches first."
    _language_or_404(args["language_id"])
    matches = Repository(db.session).find_matches(
        args["language_id"], args["q"], max_results=args["limit"]
    )
    return [
        {
            "id": m.id,
            "text": m.text,
            "translation": m.translation or "",
            "status": m.status,
        }
        for m in matches
    ]


## Tags, export and import


@bp.route("/tags", methods=["GET"])
@bp.response(200, TermTagOut(many=True))
def list_tags():
    "Term tags, by text."
    return term_tags()


def _tag_or_404(tag_id):
    tag = TermTagRepository(db.session).find(tag_id)
    if tag is None:
        abort(404, message=f"No term tag with id {tag_id}.")
    return tag


def _abort_if_tag_text_taken(text, except_tag_id=None):
    other = TermTagRepository(db.session).find_by_text(text)
    if other is not None and other.id != except_tag_id:
        abort(409, message=f"Term tag {text} already exists.")


@bp.route("/tags", methods=["POST"])
@bp.arguments(TermTagCreateIn)
@bp.response(201, TermTagOut)
@bp.alt_response(409, response="CONFLICT")
def create_tag(fields):
    "Add a term tag."
    text = fields["text"].strip()
    _abort_if_tag_text_taken(text)
    tag = TermTag(text, fields["comment"])
    db.session.add(tag)
    db.session.commit()
    return term_tags(tag.id)[0]


@bp.route("/tags/<id:tagId>", methods=["PATCH"])
@bp.arguments(TermTagUpdateIn, required=False)
@bp.response(200, TermTagOut)
@bp.alt_response(404, response="NOT_FOUND")
@bp.alt_response(409, response="CONFLICT")
def update_tag(fields, tag_id):
    "Rename a term tag or change its comment."
    tag = _tag_or_404(tag_id)
    if "text" in fields:
        text = fields["text"].strip()
        _abort_if_tag_text_taken(text, except_tag_id=tag.id)
        tag.text = text
    if "comment" in fields:
        tag.comment = fields["comment"]
    db.session.add(tag)
    db.session.commit()
    return term_tags(tag.id)[0]


@bp.route("/tags/<id:tagId>", methods=["DELETE"])
@bp.response(204)
@bp.alt_response(404, response="NOT_FOUND")
def delete_tag(tag_id):
    "Delete a term tag; its terms lose it."
    tag = _tag_or_404(tag_id)
    db.session.delete(tag)
    # The relationship doesn't always delete the tag's wordtags rows
    # (GitHub issue 455).
    db.session.execute(delete(wordtags).where(wordtags.c.WtTgID == tag_id))
    db.session.commit()


@bp.route("/tags/suggestions", methods=["GET"])
@bp.response(200, _STRING_LIST, description="Tag texts, sorted.")
def tag_suggestions():
    "Texts of all term tags."
    return jsonify(Repository(db.session).get_term_tags())


@bp.route("/export", methods=["GET"])
@bp.arguments(TermFilterArgsIn, location="query")
@bp.response(200, {"type": "string"}, content_type="text/csv")
def export_terms(args):
    "The filtered terms as a csv file, in Lute's term import format."
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(
        [
            "term",
            "parent",
            "translation",
            "language",
            "tags",
            "added",
            "status",
            "link_status",
            "pronunciation",
        ]
    )
    for t in term_rows(args):
        added = t["created_at"].astimezone().strftime("%Y-%m-%d %H:%M:%S")
        writer.writerow(
            [
                t["text"],
                ", ".join(t["parents"]),
                t["translation"],
                t["language_name"],
                ", ".join(t["tags"]),
                added,
                t["status"],
                "y" if t["sync_status"] else "",
                t["pronunciation"],
            ]
        )
    return Response(
        out.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=Terms.csv"},
    )


@bp.route("/import", methods=["POST"])
@bp.arguments(TermImportIn, location="multipart")
@bp.response(200, TermImportResultOut)
def import_terms(form):
    "Create or update terms from a csv file, in the format that export writes."
    if not form["create_terms"] and not form["update_terms"]:
        message = "Create new terms, update existing terms, or both."
        abort(422, errors={"multipart": {"createTerms": [message]}})
    temppath = current_app.env_config.temppath
    os.makedirs(temppath, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=temppath, suffix=".csv", delete=False) as f:
        form["file"].save(f)
    try:
        counts = ImportService(db.session).import_file(
            f.name, form["create_terms"], form["update_terms"], form["new_as_unknown"]
        )
    except (BadImportFileError, csv.Error) as e:
        abort(422, errors={"multipart": {"file": [str(e)]}})
    except UnicodeDecodeError:
        abort(422, errors={"multipart": {"file": ["Not a UTF-8 file."]}})
    finally:
        os.remove(f.name)
    StatsService(db.session).mark_all_stale()
    return counts


## Images


@images_bp.route("/<id:languageId>/<path:filename>", methods=["GET"])
@images_bp.response(200, {"type": "string", "format": "binary"}, content_type="image/*")
@images_bp.alt_response(404, response="NOT_FOUND")
def get_image(language_id, filename):
    "A term image."
    directory = os.path.join(current_app.env_config.userimagespath, str(language_id))
    return send_from_directory(directory, filename, max_age=0)

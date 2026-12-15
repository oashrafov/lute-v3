"Term endpoints"

import os
import csv

from flask import Blueprint, abort, jsonify, send_file, current_app, request
from sqlalchemy import text as SQLText

from lute.db import db
from lute.read.service import Service as ReadService
from lute.term.model import Repository, ReferencesRepository
from lute.utils.data_tables import supported_parser_type_criteria
from lute.models.language import Language
from lute.api.utils.utils import (
    SqlConditions,
    add_filter,
    escape_like,
    in_clause,
    order_by_sql,
    parse_id_list,
    parse_url_params,
)
from lute.api.sql.term import terms as terms_base_sql
from lute.api.sql.term import tags as tags_base_sql


bp = Blueprint("api_terms", __name__, url_prefix="/api/terms")


_TERM_FIELDS = {
    "text": "WoText",
    "parents": "ParentText",
    "translation": "WoTranslation",
    "languageName": "LgName",
    "status": "StID",
    "createdAt": "WoCreated",
    "tags": "TagList",
}

_STATUSES = [0, 1, 2, 3, 4, 5, 99, 98]


def _two_values(value, field):
    "A [from, to] filter value."
    if not isinstance(value, list) or len(value) != 2:
        abort(400, description=f"{field} filter must be a [from, to] pair.")
    return value


def _term_query_parts():
    "WHERE conditions and ORDER BY for the terms list, from the request."
    _, _, filters, filter_modes, global_filter, sorting = parse_url_params(request)

    conds = SqlConditions()
    conds.add(f"LgParserType in ({ supported_parser_type_criteria() })")

    if request.args.get("parentsOnly", "false") == "true":
        conds.add("ParentText IS NULL")

    ids = parse_id_list(request.args.get("ids", "[]"), "ids")
    if ids:
        ids_sql = in_clause(conds, ids)
        # FIX - parent terms don't get filtered (for status specifically)
        parentsql = f"select WpParentWoID from wordparents where WpWoID in ({ids_sql})"
        conds.add(f"WordID IN ({ids_sql}) OR WordID IN ({parentsql})")

    for flt in filters:
        field = flt.get("id")
        value = flt.get("value", "")
        if field not in _TERM_FIELDS:
            abort(400, description=f"Unknown filter field: {field}")

        if field == "status":
            # value is a [from, to] pair of indexes into _STATUSES.
            lo, hi = _two_values(value, field)
            valid = all(
                isinstance(i, int) and 0 <= i < len(_STATUSES) for i in (lo, hi)
            )
            if not valid:
                abort(400, description="status filter indexes are out of range.")
            status_range = _STATUSES[lo : hi + 1]
            if not status_range:
                abort(400, description="status filter range is empty.")
            conds.add(f"StID IN ({in_clause(conds, status_range)})")

        elif field == "createdAt":
            date_from, date_to = _two_values(value, field)
            if date_from:
                conds.add(f"WoCreated >= {conds.param(str(date_from))}")
            if date_to:
                conds.add(f"WoCreated <= {conds.param(str(date_to))}")

        else:
            mode = filter_modes.get(field, "contains")
            add_filter(conds, mode, _TERM_FIELDS[field], value)

    if global_filter:
        if global_filter.isdigit():
            pattern = conds.param(f"%{escape_like(global_filter)}%")
            status = conds.param(int(global_filter))
            conds.add(f"WoCreated LIKE {pattern} ESCAPE '\\' OR StID = {status}")
        else:
            pattern = conds.param(f"%{escape_like(global_filter)}%")
            conds.add(
                " OR ".join(
                    f"{col} LIKE {pattern} ESCAPE '\\'"
                    for col in ("WoText", "ParentText", "WoTranslation", "LgName")
                )
            )

    # initial sorting (status filtering messes up default sorting)
    order_by = order_by_sql(sorting, _TERM_FIELDS) or " ORDER BY WoCreated DESC"

    return conds, order_by


def _term_rows(paginate=True):
    "Filtered, sorted rows for the terms list."
    start, size, _, _, _, _ = parse_url_params(request)
    conds, order_by = _term_query_parts()
    limit = ""
    if paginate and size != -1:
        limit = f" LIMIT {conds.param(size)} OFFSET {conds.param(start)}"
    query = f"SELECT * FROM ({terms_base_sql}) realbase {conds.where_sql()}"
    filtered = f"SELECT COUNT(*) FROM ({query})"
    filtered_count = db.session.execute(SQLText(filtered), conds.params).scalar()
    rows = db.session.execute(
        SQLText(f"{query} {order_by} {limit}"), conds.params
    ).fetchall()
    return rows, filtered_count


def _split_list(s):
    "Split a GROUP_CONCAT(x, ', ') list."
    return s.split(", ") if s else []


@bp.route("/", methods=["GET"])
def get_terms():
    "term json data for table."

    results, filtered_count = _term_rows()
    total_count = db.session.execute(SQLText("SELECT COUNT(*) FROM words")).scalar()

    response = []
    for row in results:
        response.append(
            {
                "id": row.WordID,
                "languageName": row.LgName,
                "languageId": row.LgID,
                "textDirection": "rtl" if row.LgRightToLeft == 1 else "ltr",
                "text": row.WoText,
                "parents": _split_list(row.ParentText),
                "translation": row.WoTranslation or "",
                "pronunciation": row.WoRomanization or "",
                "status": row.StID,
                "imageSource": row.WiSource or "",
                "createdAt": row.WoCreated,
                "tags": _split_list(row.TagList),
                # "statusLabel": row.StText,
            }
        )

    return {
        "data": response,
        "totalCount": total_count,
        "filteredCount": filtered_count,
    }


@bp.route("/tags", methods=["GET"])
def get_term_tags():
    "json data for term tags."

    results = db.session.execute(SQLText(tags_base_sql)).fetchall()

    response = []
    for row in results:
        response.append(
            {
                "id": row.TgID,
                "text": row.TgText,
                "termCount": row.TermCount,
                "comment": row.TgComment,
            }
        )

    return response


@bp.route("/export", methods=["GET"])
def export_terms():
    "Generate export file of terms."
    # Exports every term matching the current filters, not just one page.
    export_file = os.path.join(current_app.env_config.temppath, "terms.csv")
    rows, _ = _term_rows(paginate=False)
    headings = [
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
    output_data = [
        [
            r.WoText,
            r.ParentText,
            r.WoTranslation,
            r.LgName,
            r.TagList,
            r.WoCreated,
            r.StID,
            r.SyncStatus,
            r.WoRomanization,
        ]
        for r in rows
    ]
    with open(export_file, "w", encoding="utf-8", newline="") as f:
        csv_writer = csv.writer(f)
        csv_writer.writerow(headings)
        csv_writer.writerows(output_data)

    return send_file(export_file, as_attachment=True, download_name="Terms.csv")


@bp.route("/<int:termid>", methods=["GET"])
def get_term_by_id(termid):
    "single word term"

    repo = Repository(db.session)
    try:
        term = repo.load(termid)
    except ValueError:
        abort(404, description=f"No term with id {termid}.")

    return _term_to_dict(term)


@bp.route("/<text>/<int:langid>", methods=["GET"])
def get_term_by_text(langid, text):
    "multi word term"

    _language_or_404(langid)
    usetext = text.replace("LUTESLASH", "/")
    repo = Repository(db.session)
    term = repo.find_or_new(langid, usetext)

    return _term_to_dict(term)


@bp.route("/", methods=["POST"])
def create_term():
    "create term (not implemented yet)"
    abort(501, description="Creating terms is not implemented yet.")


@bp.route("/<int:termid>", methods=["PATCH"])
def edit_term(termid):
    "edit term (not implemented yet)"
    abort(501, description=f"Editing terms (term {termid}) is not implemented yet.")


@bp.route("/", methods=["PATCH"])
def bulk_edit():
    """
    bulk edit (update status)
    """
    repo = Repository(db.session)

    data = request.get_json(silent=True)
    valid = isinstance(data, list) and all(
        isinstance(t, dict)
        and isinstance(t.get("id"), int)
        and t.get("status") in (1, 2, 3, 4, 5, 98, 99)
        for t in data
    )
    if not valid:
        abort(400, description="Expected a list of {id, status}.")

    for term in data:
        term_id = term["id"]
        status = term["status"]
        try:
            term = repo.load(term_id)
        except ValueError:
            abort(404, description=f"No term with id {term_id}.")
        term.status = status
        repo.add(term)

    repo.commit()

    return jsonify("ok")


@bp.route("/<int:termid>", methods=["DELETE"])
def delete_term(termid):
    "delete term (not implemented yet)"
    abort(501, description=f"Deleting terms (term {termid}) is not implemented yet.")


@bp.route("<int:termid>/popup", methods=["GET"])
def get_term_popup(termid):
    """
    get popup content for the given term id
    """
    service = ReadService(db.session)
    d = service.get_popup_data(termid)

    if d is None:
        return jsonify(None)

    return {
        "text": d.term_and_parents_text(),
        "parents": [
            {
                "text": item.term_text,
                "translation": item.translation,
                "pronunciation": item.romanization,
                "tags": item.tags,
            }
            for item in d.parents
        ],
        "components": [
            {
                "text": item.term_text,
                "translation": item.translation,
                "pronunciation": item.romanization,
                "tags": item.tags,
            }
            for item in d.components
        ],
        "pronunciation": d.romanization,
        "translation": d.translation,
        "tags": d.tags,
        "imageData": d.popup_image_data if d.popup_image_data else None,
    }


@bp.route("/<text>/<int:langid>/sentences", methods=["GET"])
def get_sentences(langid, text):
    "Get sentences for terms."

    _language_or_404(langid)
    text = text.replace("LUTESLASH", "/")
    repo = Repository(db.session)
    refs_repo = ReferencesRepository(db.session)
    # Use find_or_new(): if the user clicks on a parent tag
    # in the term form, and the parent does not exist yet, then
    # we're creating a new term.
    t = repo.find_or_new(langid, text)
    refs = refs_repo.find_references(t)

    # Transform data for output, to
    # { "term": [refs], "children": [refs], "parent1": [refs], "parent2" ... }
    refdata = [(f'"{text}"', refs["term"]), (f'"{text}" child terms', refs["children"])]
    for p in refs["parents"]:
        refdata.append((f"\"{p['term']}\"", p["refs"]))

    refcount = sum(len(ref[1]) for ref in refdata)
    inflections = [
        {
            "inflection": k,
            "references": [
                {
                    "id": dtos.index(dto),
                    "sentence": dto.sentence,
                    "bookId": dto.book_id,
                    "bookTitle": dto.title,
                    "pageNumber": dto.page_number,
                    "sentenceId": dto.sentence_id,
                }
                for dto in dtos
            ],
        }
        for k, dtos in refdata
    ]

    return {"text": text, "inflections": inflections if refcount > 0 else []}


@bp.route("/<text>/<int:langid>/suggestions", methods=["GET"])
def get_term_suggestions(text, langid):
    "term suggestions for parent data"

    text = text.replace("LUTESLASH", "/")
    if text.strip() == "" or langid == 0:
        return []

    _language_or_404(langid)
    repo = Repository(db.session)
    matches = repo.find_matches(langid, text)

    result = [
        {
            "id": t.id,
            "text": t.text,
            "translation": t.translation or "",
            "status": t.status,
        }
        for t in matches
    ]

    return result


@bp.route("/tags/suggestions", methods=["GET"])
def get_tag_suggestions():
    "tag suggestions"

    repo = Repository(db.session)
    return repo.get_term_tags()


def _language_or_404(langid):
    "Abort with 404 if the language doesn't exist."
    if db.session.get(Language, langid) is None:
        abort(404, description=f"No language with id {langid}.")


def _term_to_dict(term):
    if term.status == 0:
        term.status = 1

    return {
        "id": term.id,
        "text": term.text or "",
        "textLowercase": term.text_lc or "",
        "originalText": term.original_text or "",
        "status": term.status,
        "translation": term.translation or "",
        "pronunciation": term.romanization or "",
        # Term notes are not implemented in the backend yet.
        "notes": "",
        "shouldSyncStatus": term.sync_status,
        "tags": term.term_tags,
        "parents": term.parents,
        "imageSource": term.current_image or "",
        "languageId": term.language_id,
    }

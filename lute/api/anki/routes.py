"""
Anki export endpoints.

The browser talks to AnkiConnect: it sends the decks and note types of the
user's Anki here, and posts the actions it gets back to AnkiConnect.
"""

import json

from flask_smorest import abort
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from lute.db import db
from lute.models.srsexport import SrsExportSpec
from lute.models.term import Term
from lute.ankiexport.criteria import validate_criteria
from lute.ankiexport.exceptions import AnkiExportConfigurationError
from lute.ankiexport.field_mapping import validate_mapping
from lute.ankiexport.service import Service
from lute.api.blueprint import api_blueprint
from lute.api.anki.schemas import (
    AnkiCardOut,
    AnkiCardsIn,
    AnkiCollectionIn,
    AnkiSpecCreateIn,
    AnkiSpecErrorsOut,
    AnkiSpecOut,
    AnkiSpecUpdateIn,
)

bp = api_blueprint(
    "Anki",
    __name__,
    url_prefix="/anki",
    description="Export terms to Anki notes with AnkiConnect.",
)

# Spec fields and their SrsExportSpec attributes.
_ATTRIBUTES = {
    "name": "export_name",
    "deck_name": "deck_name",
    "note_type": "note_type",
    "criteria": "criteria",
    "active": "active",
}

# Length of SrsExportSpec.field_mapping, which holds the mapping as json.
_MAX_MAPPING_JSON = 1000


def _field_mapping(spec):
    "The spec's field mapping, {} if it isn't a json object."
    try:
        mapping = json.loads(spec.field_mapping or "{}")
    except json.JSONDecodeError:
        return {}
    return mapping if isinstance(mapping, dict) else {}


def _spec_out(spec):
    return {
        "id": spec.id,
        "name": spec.export_name,
        "deck_name": spec.deck_name,
        "note_type": spec.note_type,
        "field_mapping": _field_mapping(spec),
        "criteria": spec.criteria or "",
        "active": bool(spec.active),
    }


def _specs():
    return db.session.scalars(select(SrsExportSpec).order_by(SrsExportSpec.id)).all()


def _spec_or_404(spec_id):
    spec = db.session.get(SrsExportSpec, spec_id)
    if spec is None:
        abort(404, message=f"No Anki export with id {spec_id}.")
    return spec


def _abort_if_invalid(args):
    "Check the criteria and the field mapping, as Lute evaluates them."
    errors = {}
    if "criteria" in args:
        try:
            validate_criteria(args["criteria"])
        except AnkiExportConfigurationError as e:
            errors["criteria"] = [str(e)]
    if "field_mapping" in args:
        mapping = args["field_mapping"]
        if any(not k.strip() or len(k) > 200 for k in mapping):
            errors["fieldMapping"] = ["Field names are 1 to 200 characters."]
        elif len(json.dumps(mapping)) > _MAX_MAPPING_JSON:
            errors["fieldMapping"] = ["The field mapping is too long."]
        else:
            try:
                validate_mapping(mapping)
            except AnkiExportConfigurationError as e:
                errors["fieldMapping"] = [str(e)]
    if errors:
        abort(422, errors={"json": errors})


def _abort_if_name_taken(name, other_than=None):
    query = select(SrsExportSpec.id).where(SrsExportSpec.export_name == name)
    if other_than is not None:
        query = query.where(SrsExportSpec.id != other_than)
    if db.session.scalar(select(query.exists())):
        abort(409, message=f"An Anki export named {name} already exists.")


def _apply(spec, args):
    for field, attribute in _ATTRIBUTES.items():
        if field in args:
            value = args[field]
            setattr(spec, attribute, value.strip() if field != "active" else value)
    if "field_mapping" in args:
        mapping = {k.strip(): v for k, v in args["field_mapping"].items()}
        spec.field_mapping = json.dumps(mapping)


def _save(spec):
    try:
        db.session.add(spec)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        abort(409, message=f"An Anki export named {spec.export_name} already exists.")
    return _spec_out(spec)


## Specs


@bp.route("/specs", methods=["GET"])
@bp.response(200, AnkiSpecOut(many=True))
def list_specs():
    "Export specs: each makes a note for the terms matching its criteria."
    return [_spec_out(s) for s in _specs()]


@bp.route("/specs", methods=["POST"])
@bp.arguments(AnkiSpecCreateIn)
@bp.response(201, AnkiSpecOut)
@bp.alt_response(409, response="CONFLICT")
def create_spec(args):
    "Add an export spec."
    _abort_if_invalid(args)
    _abort_if_name_taken(args["name"].strip())
    spec = SrsExportSpec()
    _apply(spec, args)
    return _save(spec)


@bp.route("/specs/<id:specId>", methods=["GET"])
@bp.response(200, AnkiSpecOut)
@bp.alt_response(404, response="NOT_FOUND")
def get_spec(spec_id):
    "An export spec."
    return _spec_out(_spec_or_404(spec_id))


@bp.route("/specs/<id:specId>", methods=["PATCH"])
@bp.arguments(AnkiSpecUpdateIn, required=False)
@bp.response(200, AnkiSpecOut)
@bp.alt_response(404, response="NOT_FOUND")
@bp.alt_response(409, response="CONFLICT")
def update_spec(args, spec_id):
    "Change an export spec."
    spec = _spec_or_404(spec_id)
    _abort_if_invalid(args)
    if "name" in args:
        _abort_if_name_taken(args["name"].strip(), other_than=spec.id)
    _apply(spec, args)
    return _save(spec)


@bp.route("/specs/<id:specId>", methods=["DELETE"])
@bp.response(204)
@bp.alt_response(404, response="NOT_FOUND")
def delete_spec(spec_id):
    "Delete an export spec."
    db.session.delete(_spec_or_404(spec_id))
    db.session.commit()


@bp.route("/specs/validate", methods=["POST"])
@bp.arguments(AnkiCollectionIn)
@bp.response(200, AnkiSpecErrorsOut(many=True))
def validate_specs(args):
    "Check the active specs against the decks and note types of the user's Anki."
    service = Service(args["deck_names"], args["note_types"], [])
    ret = []
    for spec in _specs():
        errors = service.validate_spec(spec)
        if errors:
            ret.append({"spec_id": spec.id, "errors": errors})
    return ret


## Notes


@bp.route("/cards", methods=["POST"])
@bp.arguments(AnkiCardsIn)
@bp.response(200, AnkiCardOut(many=True))
@bp.alt_response(404, response="NOT_FOUND")
@bp.alt_response(409, response="CONFLICT")
def build_cards(args):
    """
    AnkiConnect actions that add notes for the terms, one per term and active
    spec whose criteria the term matches.

    A 409 if a spec doesn't work with the user's Anki (see /anki/specs/validate).
    """
    term_ids = list(dict.fromkeys(args["term_ids"]))
    found = set(db.session.scalars(select(Term.id).where(Term.id.in_(term_ids))))
    missing = [i for i in term_ids if i not in found]
    if missing:
        abort(404, message=f"No terms with ids {missing}.")

    sentences = {s["term_id"]: s["sentence"] for s in args["sentences"]}
    service = Service(args["deck_names"], args["note_types"], _specs())
    try:
        by_term = service.get_ankiconnect_post_data(
            term_ids, sentences, args["base_url"].rstrip("/"), db.session
        )
    except AnkiExportConfigurationError as e:
        abort(409, message=str(e))
    return [
        {"term_id": term_id, "export_name": name, "action": action}
        for term_id, actions in by_term.items()
        for name, action in actions.items()
    ]

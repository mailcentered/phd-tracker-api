from flask import Blueprint, jsonify, request
from flask_login import current_user, login_required

from app.models.models import SOURCE_SCOPE_GLOBAL, SOURCE_SCOPE_USER, Source, db
from app.routes.auth import superuser_required

sources_bp = Blueprint("sources", __name__, url_prefix="/api/sources")


def _source_dict(s):
    return {
        "id": s.id,
        "name": s.name,
        "base_url": s.base_url,
        "adapter": s.adapter,
        "enabled": s.enabled,
        "note": s.note or "",
        "scope": s.scope,
        "user_id": s.user_id,
        "commercial_safe": s.commercial_safe,
    }


# ---------------------------------------------------------------------------
# List sources visible to the current user:
#   all global sources + their own user-scoped sources
# ---------------------------------------------------------------------------


@sources_bp.route("", methods=["GET"])
@login_required
def list_sources():
    global_sources = Source.query.filter_by(scope=SOURCE_SCOPE_GLOBAL).all()
    user_sources = Source.query.filter_by(
        scope=SOURCE_SCOPE_USER, user_id=current_user.id
    ).all()
    return jsonify([_source_dict(s) for s in global_sources + user_sources]), 200


# ---------------------------------------------------------------------------
# Create a source
#   - superuser can create global sources
#   - any user can create user-scoped sources
# ---------------------------------------------------------------------------


@sources_bp.route("", methods=["POST"])
@login_required
def create_source():
    data = request.get_json(silent=True) or {}
    scope = data.get("scope", SOURCE_SCOPE_USER)

    if scope == SOURCE_SCOPE_GLOBAL and not current_user.is_superuser:
        return jsonify({"error": "Only superuser can create global sources"}), 403

    source = Source(
        name=data.get("name", "").strip(),
        base_url=data.get("base_url", "").strip(),
        adapter=data.get("adapter", "requests+bs4"),
        enabled=data.get("enabled", True),
        note=data.get("note", ""),
        scope=scope,
        user_id=None if scope == SOURCE_SCOPE_GLOBAL else current_user.id,
        commercial_safe=data.get("commercial_safe", True),
    )

    if not source.name or not source.base_url:
        return jsonify({"error": "Name and base_url are required"}), 400

    db.session.add(source)
    db.session.commit()
    return jsonify(_source_dict(source)), 201


# ---------------------------------------------------------------------------
# Update a source
#   - superuser can edit global sources
#   - users can edit only their own user-scoped sources
# ---------------------------------------------------------------------------


@sources_bp.route("/<int:source_id>", methods=["PATCH"])
@login_required
def update_source(source_id):
    source = db.session.get(Source, source_id)
    if not source:
        return jsonify({"error": "Source not found"}), 404

    if source.scope == SOURCE_SCOPE_GLOBAL and not current_user.is_superuser:
        return jsonify({"error": "Only superuser can edit global sources"}), 403
    if source.scope == SOURCE_SCOPE_USER and source.user_id != current_user.id:
        return jsonify({"error": "You can only edit your own sources"}), 403

    data = request.get_json(silent=True) or {}
    for field in ("name", "base_url", "adapter", "enabled", "note", "commercial_safe"):
        if field in data:
            setattr(source, field, data[field])

    db.session.commit()
    return jsonify(_source_dict(source)), 200


# ---------------------------------------------------------------------------
# Delete a source
#   - superuser can delete global sources
#   - users can delete only their own user-scoped sources
# ---------------------------------------------------------------------------


@sources_bp.route("/<int:source_id>", methods=["DELETE"])
@login_required
def delete_source(source_id):
    source = db.session.get(Source, source_id)
    if not source:
        return jsonify({"error": "Source not found"}), 404

    if source.scope == SOURCE_SCOPE_GLOBAL and not current_user.is_superuser:
        return jsonify({"error": "Only superuser can delete global sources"}), 403
    if source.scope == SOURCE_SCOPE_USER and source.user_id != current_user.id:
        return jsonify({"error": "You can only delete your own sources"}), 403

    db.session.delete(source)
    db.session.commit()
    return jsonify({"ok": True}), 200

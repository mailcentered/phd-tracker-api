from datetime import date

from flask import Blueprint, jsonify, request
from flask_login import current_user, login_required

from app.models.models import (
    VALID_STATUSES, Position, PositionState, Source,
    SOURCE_SCOPE_GLOBAL, SOURCE_SCOPE_USER, db,
)

positions_bp = Blueprint("positions", __name__, url_prefix="/api/positions")


def _days_left(deadline):
    if not deadline:
        return 999
    delta = (deadline - date.today()).days
    return max(0, delta)


def _position_dict(pos, state=None):
    dl = _days_left(pos.deadline)
    email = pos.prof_email
    if state and state.prof_email_override:
        email = state.prof_email_override

    return {
        "uid": pos.uid,
        "topic": pos.topic,
        "url": pos.url,
        "source": pos.source_name,
        "deadline": pos.deadline.isoformat() if pos.deadline else None,
        "uni": pos.university,
        "country": pos.country,
        "chance": pos.chance,
        "requires": pos.requires,
        "remarks": pos.remarks,
        "profEmail": email,
        "daysLeft": dl,
        "calendarEntry": "Yes" if pos.chance >= 70 else "No",
        # per-user state (defaults if no state record exists yet)
        "status": state.status if state else "none",
        "hasIssue": state.has_issue if state else False,
        "isArchived": state.is_archived if state else False,
        "isDeleted": state.is_deleted if state else False,
        "notes": state.notes if state else "",
        "docsDone": state.docs_done if state else {},
        "calendarEventId": state.calendar_event_id if state else "",
    }


# ---------------------------------------------------------------------------
# List positions visible to user:
#   positions from global sources + positions from user's own sources
#   each merged with the user's state for that position
# ---------------------------------------------------------------------------


@positions_bp.route("", methods=["GET"])
@login_required
def list_positions():
    # sources visible to this user
    global_src_ids = [s.id for s in Source.query.filter_by(
        scope=SOURCE_SCOPE_GLOBAL).all()]
    user_src_ids = [s.id for s in Source.query.filter_by(
        scope=SOURCE_SCOPE_USER, user_id=current_user.id).all()]
    all_src_ids = global_src_ids + user_src_ids

    positions = Position.query.filter(
        Position.source_id.in_(all_src_ids)
    ).order_by(Position.deadline.asc()).all()

    # bulk-load user state
    uids = [p.uid for p in positions]
    states = {
        s.position_uid: s
        for s in PositionState.query.filter(
            PositionState.user_id == current_user.id,
            PositionState.position_uid.in_(uids),
        ).all()
    }

    result = []
    for i, pos in enumerate(positions):
        d = _position_dict(pos, states.get(pos.uid))
        d["ser"] = i + 1
        result.append(d)

    return jsonify(result), 200


# ---------------------------------------------------------------------------
# Summary counts for the current user
# ---------------------------------------------------------------------------


@positions_bp.route("/summary", methods=["GET"])
@login_required
def summary():
    global_src_ids = [s.id for s in Source.query.filter_by(
        scope=SOURCE_SCOPE_GLOBAL).all()]
    user_src_ids = [s.id for s in Source.query.filter_by(
        scope=SOURCE_SCOPE_USER, user_id=current_user.id).all()]
    all_src_ids = global_src_ids + user_src_ids

    positions = Position.query.filter(
        Position.source_id.in_(all_src_ids)
    ).all()

    uids = [p.uid for p in positions]
    states = {
        s.position_uid: s
        for s in PositionState.query.filter(
            PositionState.user_id == current_user.id,
            PositionState.position_uid.in_(uids),
        ).all()
    }

    total = applied = rejected = offer = issues = archived_count = deleted_count = 0
    for pos in positions:
        st = states.get(pos.uid)
        is_arch = st.is_archived if st else False
        is_del = st.is_deleted if st else False

        if is_del:
            deleted_count += 1
            continue
        if is_arch:
            archived_count += 1
            continue

        total += 1
        status = st.status if st else "none"
        if status == "applied":
            applied += 1
        elif status == "rejected":
            rejected += 1
        elif status == "offer":
            offer += 1
        if st and st.has_issue:
            issues += 1

    not_applied = total - (applied + rejected + offer)
    decided = rejected + offer
    success_rate = round((offer / decided) * 100) if decided > 0 else 0

    return jsonify({
        "total": total,
        "notApplied": not_applied,
        "applied": applied,
        "rejected": rejected,
        "offer": offer,
        "issues": issues,
        "decided": decided,
        "successRate": success_rate,
        "archivedCount": archived_count,
        "deletedCount": deleted_count,
    }), 200


# ---------------------------------------------------------------------------
# Update per-user state for a position
# ---------------------------------------------------------------------------


@positions_bp.route("/<string:uid>/state", methods=["PATCH"])
@login_required
def update_state(uid):
    pos = Position.query.filter_by(uid=uid).first()
    if not pos:
        return jsonify({"error": "Position not found"}), 404

    state = PositionState.query.filter_by(
        user_id=current_user.id, position_uid=uid
    ).first()
    if not state:
        state = PositionState(user_id=current_user.id, position_uid=uid)
        db.session.add(state)

    data = request.get_json(silent=True) or {}

    if "status" in data and data["status"] in VALID_STATUSES:
        state.status = data["status"]
    if "hasIssue" in data:
        state.has_issue = bool(data["hasIssue"])
    if "isArchived" in data:
        state.is_archived = bool(data["isArchived"])
    if "isDeleted" in data:
        state.is_deleted = bool(data["isDeleted"])
    if "notes" in data:
        state.notes = str(data["notes"])
    if "profEmail" in data:
        state.prof_email_override = str(data["profEmail"])
    if "docsDone" in data and isinstance(data["docsDone"], dict):
        state.docs_done = data["docsDone"]
    if "calendarEventId" in data:
        state.calendar_event_id = str(data["calendarEventId"])

    db.session.commit()
    return jsonify(_position_dict(pos, state)), 200


# ---------------------------------------------------------------------------
# Bulk state update (archive/delete/restore multiple positions)
# ---------------------------------------------------------------------------


@positions_bp.route("/bulk-state", methods=["PATCH"])
@login_required
def bulk_state():
    data = request.get_json(silent=True) or {}
    uids = data.get("uids", [])
    action = data.get("action")  # archive | delete | restore

    if not uids or action not in ("archive", "delete", "restore"):
        return jsonify({"error": "Provide uids and action (archive|delete|restore)"}), 400

    for uid in uids:
        state = PositionState.query.filter_by(
            user_id=current_user.id, position_uid=uid
        ).first()
        if not state:
            state = PositionState(user_id=current_user.id, position_uid=uid)
            db.session.add(state)

        if action == "archive":
            state.is_archived = True
        elif action == "delete":
            state.is_deleted = True
        elif action == "restore":
            state.is_archived = False
            state.is_deleted = False

    db.session.commit()
    return jsonify({"ok": True, "affected": len(uids)}), 200

from flask import Blueprint, request, jsonify, render_template
from flask_login import login_required, current_user
from app import db
from app.models import QueryBookmark, QueryHistory

bookmarks_bp = Blueprint('bookmarks', __name__)


def _owned_query(query_id):
    """A history row the current user owns, or None.

    Bookmarks used to be keyed on any query_id the caller sent, so one user
    could bookmark (and read back) another user's query.
    """
    if query_id in (None, ''):
        return None
    try:
        query_id = int(query_id)
    except (TypeError, ValueError):
        return None
    return QueryHistory.query.filter_by(id=query_id,
                                        user_id=current_user.id).first()


@bookmarks_bp.route('/bookmarks')
@login_required
def bookmarks_page():
    return render_template('bookmarks/index.html')


# ── List ──────────────────────────────────────
@bookmarks_bp.route('/api/bookmarks', methods=['GET'])
@login_required
def list_bookmarks():
    items = QueryBookmark.query.filter_by(user_id=current_user.id)\
        .order_by(QueryBookmark.created_at.desc()).all()
    result = []
    for b in items:
        q = db.session.get(QueryHistory, b.query_id)
        result.append({
            'id': b.id, 'note': b.note,
            'query_id': b.query_id,
            'created_at': b.created_at.isoformat(),
            'query': {
                'id': q.id,
                'natural_language': q.natural_language,
                'optimized_sql': q.optimized_sql or q.generated_sql,
                'status': q.status,
                'row_count': q.row_count,
                'created_at': q.created_at.isoformat()
            } if q else None
        })
    return jsonify(result)


# ── Which of these query ids are bookmarked ───
@bookmarks_bp.route('/api/bookmarks/ids', methods=['GET'])
@login_required
def bookmarked_ids():
    ids = [b.query_id for b in
           QueryBookmark.query.filter_by(user_id=current_user.id).all()]
    return jsonify(ids)


# ── Toggle (add / remove) ─────────────────────
@bookmarks_bp.route('/api/bookmarks/toggle', methods=['POST'])
@login_required
def toggle_bookmark():
    data = request.get_json(silent=True) or {}
    q = _owned_query(data.get('query_id'))
    if not q:
        return jsonify({'success': False, 'message': 'Query not found'}), 404

    existing = QueryBookmark.query.filter_by(
        user_id=current_user.id, query_id=q.id).first()
    if existing:
        db.session.delete(existing)
        db.session.commit()
        return jsonify({'success': True, 'bookmarked': False})
    bm = QueryBookmark(user_id=current_user.id, query_id=q.id,
                       note=data.get('note'))
    db.session.add(bm)
    db.session.commit()
    return jsonify({'success': True, 'bookmarked': True, 'id': bm.id})


# ── Update note ───────────────────────────────
@bookmarks_bp.route('/api/bookmarks/<int:bm_id>', methods=['PUT'])
@login_required
def update_bookmark(bm_id):
    bm = QueryBookmark.query.filter_by(id=bm_id, user_id=current_user.id).first_or_404()
    bm.note = (request.get_json(silent=True) or {}).get('note', bm.note)
    db.session.commit()
    return jsonify({'success': True})


# ── Delete ────────────────────────────────────
@bookmarks_bp.route('/api/bookmarks/<int:bm_id>', methods=['DELETE'])
@login_required
def delete_bookmark(bm_id):
    bm = QueryBookmark.query.filter_by(id=bm_id, user_id=current_user.id).first_or_404()
    db.session.delete(bm)
    db.session.commit()
    return jsonify({'success': True})

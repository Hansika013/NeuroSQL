from flask import Blueprint, request, jsonify, render_template
from flask_login import login_required, current_user
from app import db
from app.models import SavedQuery, DatabaseConnection
from app.services.audit_service import log_action

saved_queries_bp = Blueprint('saved_queries', __name__)


@saved_queries_bp.route('/saved-queries')
@login_required
def saved_queries_page():
    return render_template('saved_queries/index.html')


# ── List ──────────────────────────────────────
@saved_queries_bp.route('/api/saved-queries', methods=['GET'])
@login_required
def list_saved():
    search = (request.args.get('search') or '').strip()
    q = SavedQuery.query.filter(
        (SavedQuery.user_id == current_user.id) | (SavedQuery.is_public == True)
    )
    if search:
        like = f'%{search}%'
        q = q.filter(SavedQuery.title.ilike(like)
                     | SavedQuery.description.ilike(like)
                     | SavedQuery.sql.ilike(like))
    items = q.order_by(SavedQuery.updated_at.desc()).all()
    return jsonify([{
        'id': s.id, 'title': s.title, 'description': s.description,
        'natural_language': s.natural_language, 'sql': s.sql,
        'is_public': s.is_public, 'connection_id': s.connection_id,
        'is_mine': s.user_id == current_user.id,
        'created_at': s.created_at.isoformat(),
        'updated_at': s.updated_at.isoformat()
    } for s in items])


# ── Create ────────────────────────────────────
@saved_queries_bp.route('/api/saved-queries', methods=['POST'])
@login_required
def create_saved():
    data = request.get_json(silent=True) or {}
    # Missing keys used to raise KeyError and surface as an opaque 500.
    title = (data.get('title') or '').strip()
    sql = (data.get('sql') or '').strip()
    if not title:
        return jsonify({'success': False, 'message': 'Title is required'}), 400
    if not sql:
        return jsonify({'success': False, 'message': 'SQL is required'}), 400

    connection_id = data.get('connection_id') or None
    if connection_id is not None:
        owned = DatabaseConnection.query.filter_by(
            id=connection_id, user_id=current_user.id).first()
        connection_id = owned.id if owned else None

    sq = SavedQuery(
        user_id=current_user.id,
        title=title,
        description=data.get('description'),
        natural_language=data.get('natural_language'),
        sql=sql,
        is_public=bool(data.get('is_public', False)),
        connection_id=connection_id
    )
    db.session.add(sq)
    db.session.commit()
    log_action(current_user.id, 'SAVE_QUERY', f'Saved: {sq.title}')
    return jsonify({'success': True, 'id': sq.id})


# ── Update ────────────────────────────────────
@saved_queries_bp.route('/api/saved-queries/<int:sq_id>', methods=['PUT'])
@login_required
def update_saved(sq_id):
    sq = SavedQuery.query.filter_by(id=sq_id, user_id=current_user.id).first_or_404()
    data = request.get_json(silent=True) or {}
    title = (data.get('title', sq.title) or '').strip()
    sql = (data.get('sql', sq.sql) or '').strip()
    if not title:
        return jsonify({'success': False, 'message': 'Title is required'}), 400
    if not sql:
        return jsonify({'success': False, 'message': 'SQL is required'}), 400
    sq.title            = title
    sq.description      = data.get('description', sq.description)
    sq.natural_language = data.get('natural_language', sq.natural_language)
    sq.sql              = sql
    sq.is_public        = bool(data.get('is_public', sq.is_public))
    db.session.commit()
    return jsonify({'success': True})


# ── Delete ────────────────────────────────────
@saved_queries_bp.route('/api/saved-queries/<int:sq_id>', methods=['DELETE'])
@login_required
def delete_saved(sq_id):
    sq = SavedQuery.query.filter_by(id=sq_id, user_id=current_user.id).first_or_404()
    db.session.delete(sq)
    db.session.commit()
    return jsonify({'success': True})

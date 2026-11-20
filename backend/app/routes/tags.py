from flask import Blueprint, request, jsonify
from flask_login import login_required, current_user
from app import db
from app.models import QueryTag, QueryTagLink, QueryHistory

tags_bp = Blueprint('tags', __name__)

DEFAULT_COLOR = '#6366f1'


def _owned_query(query_id):
    """Tag links used to accept any query id, letting a user tag someone else's."""
    if query_id in (None, ''):
        return None
    try:
        query_id = int(query_id)
    except (TypeError, ValueError):
        return None
    return QueryHistory.query.filter_by(id=query_id,
                                        user_id=current_user.id).first()


# ── List all tags for current user ────────────
@tags_bp.route('/api/tags', methods=['GET'])
@login_required
def list_tags():
    tags = QueryTag.query.filter_by(user_id=current_user.id)\
        .order_by(QueryTag.name).all()
    return jsonify([{
        'id': t.id, 'name': t.name, 'color': t.color,
        'count': len(t.links),
        'created_at': t.created_at.isoformat()
    } for t in tags])


# ── Create tag ────────────────────────────────
@tags_bp.route('/api/tags', methods=['POST'])
@login_required
def create_tag():
    data = request.get_json(silent=True) or {}
    name = (data.get('name') or '').strip()
    if not name:
        return jsonify({'success': False, 'message': 'Tag name is required'}), 400
    if len(name) > 60:
        return jsonify({'success': False, 'message': 'Tag name is too long'}), 400

    existing = QueryTag.query.filter_by(user_id=current_user.id, name=name).first()
    if existing:
        return jsonify({'success': False, 'message': 'Tag already exists'}), 400

    tag = QueryTag(user_id=current_user.id, name=name,
                   color=data.get('color') or DEFAULT_COLOR)
    db.session.add(tag)
    db.session.commit()
    return jsonify({'success': True, 'id': tag.id, 'name': tag.name,
                    'color': tag.color})


# ── Update tag ────────────────────────────────
@tags_bp.route('/api/tags/<int:tag_id>', methods=['PUT'])
@login_required
def update_tag(tag_id):
    tag = QueryTag.query.filter_by(id=tag_id, user_id=current_user.id).first_or_404()
    data = request.get_json(silent=True) or {}
    name = (data.get('name') or tag.name).strip()
    if not name:
        return jsonify({'success': False, 'message': 'Tag name is required'}), 400
    clash = QueryTag.query.filter(QueryTag.user_id == current_user.id,
                                  QueryTag.name == name,
                                  QueryTag.id != tag.id).first()
    if clash:
        return jsonify({'success': False, 'message': 'Another tag already has that name'}), 400
    tag.name = name
    tag.color = data.get('color', tag.color)
    db.session.commit()
    return jsonify({'success': True})


# ── Delete tag ────────────────────────────────
@tags_bp.route('/api/tags/<int:tag_id>', methods=['DELETE'])
@login_required
def delete_tag(tag_id):
    tag = QueryTag.query.filter_by(id=tag_id, user_id=current_user.id).first_or_404()
    db.session.delete(tag)   # links cascade
    db.session.commit()
    return jsonify({'success': True})


# ── Attach / detach tag from a query ─────────
@tags_bp.route('/api/tags/link', methods=['POST'])
@login_required
def toggle_tag_link():
    data = request.get_json(silent=True) or {}
    q = _owned_query(data.get('query_id'))
    if not q:
        return jsonify({'success': False, 'message': 'Query not found'}), 404
    tag = QueryTag.query.filter_by(id=data.get('tag_id'),
                                   user_id=current_user.id).first()
    if not tag:
        return jsonify({'success': False, 'message': 'Tag not found'}), 404

    existing = QueryTagLink.query.filter_by(query_id=q.id, tag_id=tag.id).first()
    if existing:
        db.session.delete(existing)
        db.session.commit()
        return jsonify({'success': True, 'linked': False})
    db.session.add(QueryTagLink(query_id=q.id, tag_id=tag.id))
    db.session.commit()
    return jsonify({'success': True, 'linked': True})


# ── Get tags for a specific query ─────────────
@tags_bp.route('/api/tags/query/<int:query_id>', methods=['GET'])
@login_required
def get_query_tags(query_id):
    q = _owned_query(query_id)
    if not q:
        return jsonify([])
    links = QueryTagLink.query.filter_by(query_id=q.id).all()
    tags = [db.session.get(QueryTag, l.tag_id) for l in links]
    return jsonify([{'id': t.id, 'name': t.name, 'color': t.color}
                    for t in tags if t and t.user_id == current_user.id])

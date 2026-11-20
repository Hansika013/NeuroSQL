from flask import Blueprint, render_template, jsonify, request
from flask_login import login_required, current_user
from app import db
from app.models import QueryBookmark, QueryHistory, QueryTag, QueryTagLink

history_bp = Blueprint('history', __name__)


def _serialise(q: QueryHistory) -> dict:
    return {
        'id': q.id,
        'connection_id': q.connection_id,
        'natural_language': q.natural_language,
        'generated_sql': q.generated_sql,
        'optimized_sql': q.optimized_sql,
        'explanation': q.explanation,
        'status': q.status,
        'error_message': q.error_message,
        'execution_time': q.execution_time,
        'row_count': q.row_count,
        'created_at': q.created_at.isoformat()
    }


@history_bp.route('/history')
@login_required
def history_page():
    return render_template('history/index.html')


@history_bp.route('/api/history')
@login_required
def get_history():
    page = max(request.args.get('page', 1, type=int) or 1, 1)
    per_page = min(max(request.args.get('per_page', 20, type=int) or 20, 1), 100)
    search = (request.args.get('search') or '').strip()
    status = (request.args.get('status') or '').strip()
    tag_id = request.args.get('tag_id', type=int)

    query = QueryHistory.query.filter_by(user_id=current_user.id)
    if search:
        like = f'%{search}%'
        query = query.filter(QueryHistory.natural_language.ilike(like)
                             | QueryHistory.generated_sql.ilike(like))
    if status in ('success', 'error'):
        query = query.filter(QueryHistory.status == status)
    if tag_id:
        query = query.join(QueryTagLink,
                           QueryTagLink.query_id == QueryHistory.id)\
                     .filter(QueryTagLink.tag_id == tag_id)

    # error_out=False: asking for a page past the end returned a bare 404 that
    # the UI showed as a blank list.
    paginated = query.order_by(QueryHistory.created_at.desc())\
        .paginate(page=page, per_page=per_page, error_out=False)

    ids = [q.id for q in paginated.items]
    bookmarked = set()
    tags_by_query = {}
    if ids:
        bookmarked = {b.query_id for b in QueryBookmark.query.filter(
            QueryBookmark.user_id == current_user.id,
            QueryBookmark.query_id.in_(ids)).all()}
        rows = db.session.query(QueryTagLink.query_id, QueryTag)\
            .join(QueryTag, QueryTag.id == QueryTagLink.tag_id)\
            .filter(QueryTagLink.query_id.in_(ids),
                    QueryTag.user_id == current_user.id).all()
        for query_id, tag in rows:
            tags_by_query.setdefault(query_id, []).append(
                {'id': tag.id, 'name': tag.name, 'color': tag.color})

    items = []
    for q in paginated.items:
        item = _serialise(q)
        item['bookmarked'] = q.id in bookmarked
        item['tags'] = tags_by_query.get(q.id, [])
        items.append(item)

    return jsonify({
        'items': items,
        'total': paginated.total,
        'pages': paginated.pages,
        'current_page': paginated.page
    })


@history_bp.route('/api/history/<int:query_id>')
@login_required
def get_query(query_id):
    q = QueryHistory.query.filter_by(id=query_id,
                                     user_id=current_user.id).first_or_404()
    item = _serialise(q)
    item['bookmarked'] = QueryBookmark.query.filter_by(
        user_id=current_user.id, query_id=q.id).first() is not None
    return jsonify(item)


@history_bp.route('/api/history/<int:query_id>', methods=['DELETE'])
@login_required
def delete_query(query_id):
    q = QueryHistory.query.filter_by(id=query_id,
                                     user_id=current_user.id).first_or_404()
    db.session.delete(q)   # bookmarks and tag links cascade
    db.session.commit()
    return jsonify({'success': True})

from flask import Blueprint, request, jsonify, render_template
from flask_login import login_required, current_user
from app import db
from app.models import SharedConnection, DatabaseConnection, User
from app.services.audit_service import log_action

shared_connections_bp = Blueprint('shared_connections', __name__)


@shared_connections_bp.route('/shared-connections')
@login_required
def shared_page():
    return render_template('shared_connections/index.html')


# ── List connections shared WITH me ───────────
@shared_connections_bp.route('/api/shared-connections', methods=['GET'])
@login_required
def list_shared():
    items = SharedConnection.query.filter_by(shared_with_id=current_user.id).all()
    result = []
    for sc in items:
        conn = db.session.get(DatabaseConnection, sc.connection_id)
        owner = db.session.get(User, sc.owner_id)
        result.append({
            'id': sc.id,
            'permission': sc.permission,
            'created_at': sc.created_at.isoformat(),
            'connection': {
                'id': conn.id, 'name': conn.name,
                'db_type': conn.db_type, 'host': conn.host,
                'port': conn.port, 'database': conn.database
            } if conn else None,
            'owner': {'id': owner.id, 'username': owner.username} if owner else None
        })
    return jsonify(result)


# ── List connections I shared with others ─────
@shared_connections_bp.route('/api/shared-connections/mine', methods=['GET'])
@login_required
def list_mine_shared():
    items = SharedConnection.query.filter_by(owner_id=current_user.id).all()
    result = []
    for sc in items:
        conn = db.session.get(DatabaseConnection, sc.connection_id)
        recipient = db.session.get(User, sc.shared_with_id)
        result.append({
            'id': sc.id, 'permission': sc.permission,
            'created_at': sc.created_at.isoformat(),
            'connection': {'id': conn.id, 'name': conn.name} if conn else None,
            'shared_with': {'id': recipient.id, 'username': recipient.username} if recipient else None
        })
    return jsonify(result)


# ── Share a connection ────────────────────────
@shared_connections_bp.route('/api/shared-connections', methods=['POST'])
@login_required
def share_connection():
    data = request.get_json(silent=True) or {}
    # Missing/blank keys used to raise KeyError and return a 500.
    if not data.get('connection_id'):
        return jsonify({'success': False, 'message': 'Choose a connection to share'}), 400
    username = (data.get('username') or '').strip()
    if not username:
        return jsonify({'success': False, 'message': 'Enter a username to share with'}), 400
    permission = data.get('permission', 'read')
    if permission not in ('read', 'write'):
        return jsonify({'success': False, 'message': 'Permission must be read or write'}), 400

    conn = DatabaseConnection.query.filter_by(
        id=data['connection_id'], user_id=current_user.id).first()
    if not conn:
        return jsonify({'success': False, 'message': 'Connection not found or not yours'}), 404
    recipient = User.query.filter_by(username=username).first()
    if not recipient:
        return jsonify({'success': False, 'message': 'User not found'}), 404
    if recipient.id == current_user.id:
        return jsonify({'success': False, 'message': 'Cannot share with yourself'}), 400
    existing = SharedConnection.query.filter_by(
        connection_id=conn.id, shared_with_id=recipient.id).first()
    if existing:
        return jsonify({'success': False, 'message': 'Already shared with this user'}), 400
    sc = SharedConnection(
        connection_id=conn.id, owner_id=current_user.id,
        shared_with_id=recipient.id, permission=permission
    )
    db.session.add(sc)
    db.session.commit()
    log_action(current_user.id, 'SHARE_CONNECTION',
               f'Shared {conn.name} with {recipient.username}')
    return jsonify({'success': True, 'id': sc.id})


# ── Revoke ────────────────────────────────────
@shared_connections_bp.route('/api/shared-connections/<int:sc_id>', methods=['DELETE'])
@login_required
def revoke_share(sc_id):
    sc = SharedConnection.query.filter_by(
        id=sc_id, owner_id=current_user.id).first_or_404()
    db.session.delete(sc)
    db.session.commit()
    return jsonify({'success': True})

"""Who may use which database connection.

Sharing a connection used to be write-only: the recipient saw it on the Shared
page but every other route filtered by ``user_id``, so they could never select
it, browse its schema or query it. These helpers let owned and shared-with-me
connections be resolved through one path.
"""
from app.models import DatabaseConnection, SharedConnection


def accessible_connection(user_id: int, conn_id):
    """Return the connection if the user owns it or it was shared with them."""
    if conn_id in (None, ''):
        return None
    try:
        conn_id = int(conn_id)
    except (TypeError, ValueError):
        return None

    conn = DatabaseConnection.query.filter_by(id=conn_id, user_id=user_id).first()
    if conn:
        return conn

    share = SharedConnection.query.filter_by(
        connection_id=conn_id, shared_with_id=user_id).first()
    if share:
        return DatabaseConnection.query.get(conn_id)
    return None


def permission_for(user_id: int, conn: DatabaseConnection) -> str:
    """'owner' | 'write' | 'read' | None."""
    if conn is None:
        return None
    if conn.user_id == user_id:
        return 'owner'
    share = SharedConnection.query.filter_by(
        connection_id=conn.id, shared_with_id=user_id).first()
    return share.permission if share else None


def can_write(user_id: int, conn: DatabaseConnection) -> bool:
    return permission_for(user_id, conn) in ('owner', 'write')


def default_connection(user_id: int):
    """The user's active connection, falling back to any connection they can use."""
    active = DatabaseConnection.query.filter_by(
        user_id=user_id, is_active=True).first()
    if active:
        return active
    own = DatabaseConnection.query.filter_by(user_id=user_id)\
        .order_by(DatabaseConnection.created_at.desc()).first()
    if own:
        return own
    share = SharedConnection.query.filter_by(shared_with_id=user_id).first()
    if share:
        return DatabaseConnection.query.get(share.connection_id)
    return None

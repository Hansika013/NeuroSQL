from flask import Blueprint, render_template, request, jsonify
from flask_login import login_required, current_user
from app import db
from app.models import DatabaseConnection, SharedConnection
from app.services.db_connector import (SUPPORTED_DB_TYPES, connect_database,
                                       disconnect_database, extract_schema,
                                       preview_table, resolve_engine,
                                       test_connection)
from app.services.schema_rag import build_schema_index, drop_schema_index
from app.services.audit_service import log_action

database_bp = Blueprint('database', __name__)

# Server databases need network coordinates and a user; SQLite only needs a
# name and a file path.
SERVER_REQUIRED_FIELDS = ('name', 'db_type', 'host', 'port', 'database', 'username')
SQLITE_REQUIRED_FIELDS = ('name', 'db_type', 'database')


def _serialise(c: DatabaseConnection) -> dict:
    # Deliberately never includes the password.
    return {
        'id': c.id, 'name': c.name, 'db_type': c.db_type,
        'host': c.host, 'port': c.port, 'database': c.database,
        'username': c.username, 'is_active': c.is_active,
        'via_bridge': bool(getattr(c, 'via_bridge', False)),
        'created_at': c.created_at.isoformat() if c.created_at else None
    }


def _read_connection_payload(data, partial=False):
    """Validate an incoming connection payload.

    Returns (values, error). Previously a missing key raised KeyError and the
    browser got an opaque 500 instead of a message it could show.
    """
    if not isinstance(data, dict):
        return None, 'Expected a JSON object'

    db_type = data.get('db_type')
    if db_type not in (None, '') and db_type not in SUPPORTED_DB_TYPES:
        return None, f'Database type must be one of: {", ".join(SUPPORTED_DB_TYPES)}'

    is_sqlite = (db_type == 'sqlite')
    required = SQLITE_REQUIRED_FIELDS if is_sqlite else SERVER_REQUIRED_FIELDS

    values = {}
    for field in required:
        if field not in data or data[field] in (None, ''):
            if partial:
                continue
            return None, f'"{field}" is required'
        values[field] = data[field]

    # Capture server fields that arrived but weren't in the required set (a
    # partial update, or optional extras) so nothing provided is silently lost.
    for field in ('host', 'port', 'username'):
        if field in data and data[field] not in (None, '') and field not in values:
            values[field] = data[field]

    if 'port' in values:
        try:
            port = int(values['port'])
        except (TypeError, ValueError):
            return None, 'Port must be a number'
        if not 1 <= port <= 65535:
            return None, 'Port must be between 1 and 65535'
        values['port'] = port

    if 'password' in data:
        values['password'] = data['password'] or ''
    elif not partial:
        values['password'] = ''

    if 'via_bridge' in data:
        values['via_bridge'] = bool(data['via_bridge'])
    elif not partial:
        values['via_bridge'] = False

    for field in ('name', 'host', 'database', 'username'):
        if field in values:
            values[field] = str(values[field]).strip()

    # SQLite has no host/port/user; store harmless placeholders so the NOT NULL
    # columns are satisfied without asking the user for coordinates it ignores.
    if is_sqlite and not partial:
        values.setdefault('host', '')
        values.setdefault('port', 0)
        values.setdefault('username', '')
        values.setdefault('password', '')

    return values, None


def _owned(conn_id: int) -> DatabaseConnection:
    return DatabaseConnection.query.filter_by(
        id=conn_id, user_id=current_user.id).first_or_404()


def _index_schema(conn) -> dict:
    """Connect, pull the schema and (re)build the RAG index for a connection."""
    engine = resolve_engine(conn)
    if engine is None:
        return {'error': 'Could not connect to the database'}
    schema = extract_schema(conn.id, engine=engine)
    if 'error' not in schema:
        build_schema_index(conn.id, schema)
    return schema


@database_bp.route('/connections')
@login_required
def connections():
    return render_template('database/connections.html')


@database_bp.route('/schema-explorer')
@login_required
def schema_explorer():
    return render_template('database/schema_explorer.html')


@database_bp.route('/api/connections', methods=['GET'])
@login_required
def list_connections():
    conns = DatabaseConnection.query.filter_by(user_id=current_user.id)\
        .order_by(DatabaseConnection.created_at.desc()).all()
    return jsonify([_serialise(c) for c in conns])


@database_bp.route('/api/connections/test', methods=['POST'])
@login_required
def test_connection_route():
    """Dry-run a set of credentials without saving anything."""
    values, error = _read_connection_payload(request.get_json(silent=True))
    if error:
        return jsonify({'success': False, 'message': error}), 400
    result = test_connection(values['db_type'], values['host'], values['port'],
                             values['database'], values['username'],
                             values['password'],
                             via_bridge=values.get('via_bridge', False),
                             bridge_user_id=current_user.id)
    return jsonify(result), (200 if result['success'] else 400)


@database_bp.route('/api/connections', methods=['POST'])
@login_required
def add_connection():
    values, error = _read_connection_payload(request.get_json(silent=True))
    if error:
        return jsonify({'success': False, 'message': error}), 400

    # Verify the credentials *before* writing a row, so a failed attempt no
    # longer inserts-then-deletes and burns a primary key.
    probe = test_connection(values['db_type'], values['host'], values['port'],
                            values['database'], values['username'],
                            values['password'],
                            via_bridge=values.get('via_bridge', False),
                            bridge_user_id=current_user.id)
    if not probe['success']:
        return jsonify({'success': False, 'message': probe['message']}), 400

    conn = DatabaseConnection(user_id=current_user.id, **values)
    db.session.add(conn)
    db.session.commit()

    _index_schema(conn)
    DatabaseConnection.query.filter_by(user_id=current_user.id)\
        .update({'is_active': False})
    conn.is_active = True
    db.session.commit()

    log_action(current_user.id, 'DB_CONNECT', f'Connected to {conn.name}')
    return jsonify({'success': True, 'connection_id': conn.id,
                    'connection': _serialise(conn),
                    'message': 'Connected successfully'})


@database_bp.route('/api/connections/<int:conn_id>', methods=['GET'])
@login_required
def get_connection(conn_id):
    return jsonify(_serialise(_owned(conn_id)))


@database_bp.route('/api/connections/<int:conn_id>', methods=['PUT'])
@login_required
def update_connection(conn_id):
    conn = _owned(conn_id)
    data = request.get_json(silent=True) or {}
    values, error = _read_connection_payload(data, partial=True)
    if error:
        return jsonify({'success': False, 'message': error}), 400

    merged = {
        'db_type':    values.get('db_type',    conn.db_type),
        'host':       values.get('host',       conn.host),
        'port':       values.get('port',       conn.port),
        'database':   values.get('database',   conn.database),
        'username':   values.get('username',   conn.username),
        # An omitted password means "keep the stored one".
        'password':   values.get('password',   conn.password),
        'via_bridge': values.get('via_bridge', bool(getattr(conn, 'via_bridge', False))),
    }
    probe = test_connection(**merged, bridge_user_id=conn.user_id)
    if not probe['success']:
        return jsonify({'success': False, 'message': probe['message']}), 400

    conn.name = values.get('name', conn.name)
    for field, value in merged.items():
        setattr(conn, field, value)
    db.session.commit()

    # Credentials or target may have moved - drop the cached engine/index.
    disconnect_database(conn.id)
    drop_schema_index(conn.id)
    if conn.is_active:
        _index_schema(conn)

    log_action(current_user.id, 'DB_UPDATE', f'Updated connection {conn.name}')
    return jsonify({'success': True, 'connection': _serialise(conn)})


@database_bp.route('/api/connections/<int:conn_id>/activate', methods=['POST'])
@login_required
def activate_connection(conn_id):
    conn = _owned(conn_id)
    result = connect_database(conn.id, conn.db_type, conn.host, conn.port,
                              conn.database, conn.username, conn.password,
                              via_bridge=bool(getattr(conn, 'via_bridge', False)),
                              bridge_user_id=conn.user_id)
    if not result['success']:
        return jsonify({'success': False, 'message': result['message']}), 400

    _index_schema(conn)
    DatabaseConnection.query.filter_by(user_id=current_user.id)\
        .update({'is_active': False})
    conn.is_active = True
    db.session.commit()
    log_action(current_user.id, 'DB_ACTIVATE', f'Activated {conn.name}')
    return jsonify({'success': True, 'connection': _serialise(conn)})


@database_bp.route('/api/connections/<int:conn_id>/disconnect', methods=['POST'])
@login_required
def deactivate_connection(conn_id):
    conn = _owned(conn_id)
    disconnect_database(conn.id)
    drop_schema_index(conn.id)
    conn.is_active = False
    db.session.commit()
    return jsonify({'success': True})


@database_bp.route('/api/connections/<int:conn_id>', methods=['DELETE'])
@login_required
def delete_connection(conn_id):
    conn = _owned(conn_id)
    name = conn.name
    disconnect_database(conn_id)
    drop_schema_index(conn_id)
    # Shares of this connection go with it (cascade on the relationship);
    # history rows keep their text but lose the link.
    SharedConnection.query.filter_by(connection_id=conn_id).delete()
    db.session.delete(conn)
    db.session.commit()
    log_action(current_user.id, 'DB_DELETE', f'Deleted connection {name}')
    return jsonify({'success': True})


@database_bp.route('/api/schema/<int:conn_id>')
@login_required
def get_schema(conn_id):
    conn = _owned(conn_id)
    engine = resolve_engine(conn)
    if engine is None:
        return jsonify({'error': 'Could not connect to this database. '
                                 'Check the connection settings.'}), 400
    schema = extract_schema(conn_id, engine=engine)
    if 'error' in schema:
        return jsonify(schema), 400
    build_schema_index(conn_id, schema)
    return jsonify(schema)


@database_bp.route('/api/schema/<int:conn_id>/preview/<table_name>')
@login_required
def preview(conn_id, table_name):
    conn = _owned(conn_id)
    engine = resolve_engine(conn)
    if engine is None:
        return jsonify({'error': 'Could not connect to this database.'}), 400
    result = preview_table(conn_id, table_name, engine=engine)
    return jsonify(result), (400 if 'error' in result else 200)

import os
import re
import ssl
import time
from typing import Any, Dict, List, Optional
from urllib.parse import quote_plus

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import SQLAlchemyError

_active_engines: Dict[int, Any] = {}


class BridgeEngine:
    """Lightweight marker representing a DB accessed via a user's Local Bridge."""

    def __init__(self, connection_id: int, user_id: int, db_type: str,
                 host: str, port: int, database: str, username: str, password: str):
        self.connection_id = connection_id
        self.user_id = user_id
        self.db_type = db_type
        self.host = host
        self.port = port
        self.database = database
        self.username = username
        self.password = password

    def to_payload(self) -> Dict[str, Any]:
        return {
            'db_type': self.db_type,
            'host': self.host,
            'port': self.port,
            'database': self.database,
            'username': self.username,
            'password': self.password,
        }

    def dispose(self):
        return None

SUPPORTED_DB_TYPES = ('mysql', 'postgresql', 'sqlite')

# Database types that need network coordinates and credentials. SQLite is a
# local file, so it needs none of them.
SERVER_DB_TYPES = ('mysql', 'postgresql')

# Identifiers we are willing to interpolate into SQL after checking them
# against the live schema.
_IDENTIFIER_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_$]*$')

# Hard ceiling on rows pulled back into the browser for a single query.
MAX_RESULT_ROWS = 5000


def get_connection_url(db_type: str, host: str, port: int, database: str,
                       username: str, password: str) -> str:
    # Credentials are percent-encoded: an '@', ':' or '/' in a password used to
    # corrupt the URL and produce a baffling connection error.
    if db_type == 'sqlite':
        # `database` holds a file path here; SQLite needs no host, port or
        # credentials. A relative path is resolved to an absolute one so the
        # engine points at the same file regardless of the process's cwd.
        path = os.path.abspath(os.path.expanduser(str(database or '').strip()))
        return f"sqlite:///{path}"
    user = quote_plus(str(username or ''))
    pwd = quote_plus(str(password or ''))
    if db_type == 'mysql':
        return f"mysql+pymysql://{user}:{pwd}@{host}:{port}/{database}"
    elif db_type == 'postgresql':
        return f"postgresql+psycopg2://{user}:{pwd}@{host}:{port}/{database}"
    raise ValueError(f"Unsupported database type: {db_type}")


def _connect_args(db_type: str, *, include_pg_options: bool = True,
                  mysql_ssl: Any = None) -> Dict[str, Any]:
    if db_type == 'sqlite':
        # The dev server is threaded; without this a connection opened on one
        # worker thread raises "SQLite objects created in a thread can only be
        # used in that same thread" when the pool hands it to another.
        return {"check_same_thread": False}
    if db_type == 'mysql':
        args: Dict[str, Any] = {"connect_timeout": 10}
        if mysql_ssl is not None:
            args["ssl"] = mysql_ssl
        return args
    # psycopg2 wants a statement timeout so a runaway query cannot pin a worker
    # forever, though pooled hosts (e.g. Neon/PgBouncer) may reject startup options.
    args = {"connect_timeout": 10}
    if include_pg_options:
        args["options"] = "-c statement_timeout=30000"
    return args


def _connect_arg_candidates(db_type: str) -> List[Dict[str, Any]]:
    """Return ordered connect_args to try for a database type."""
    if db_type == 'postgresql':
        return [
            _connect_args(db_type, include_pg_options=True),
            _connect_args(db_type, include_pg_options=False),
        ]
    if db_type == 'mysql':
        return [
            _connect_args(db_type),
            _connect_args(db_type, mysql_ssl=ssl.create_default_context()),
            _connect_args(db_type, mysql_ssl={"check_hostname": False}),
        ]
    return [_connect_args(db_type)]


def _should_retry_connect(db_type: str, exc: Exception, attempt: int) -> bool:
    msg = str(exc).lower()
    if db_type == 'postgresql':
        return 'statement_timeout' in msg or 'unsupported startup parameter' in msg
    if db_type == 'mysql':
        if attempt == 0:
            return ('secure transport' in msg or '3159' in msg
                    or 'ssl' in msg or 'tls' in msg)
        return 'certificate' in msg or 'verify failed' in msg or 'self-signed' in msg
    return False


def _open_verified_engine(db_type: str, host: str, port: int, database: str,
                          username: str, password: str, **engine_kwargs):
    """Create a SQLAlchemy engine and verify connectivity with SELECT 1."""
    url = get_connection_url(db_type, host, port, database, username, password)
    candidates = _connect_arg_candidates(db_type)
    last_exc: Optional[Exception] = None
    for idx, c_args in enumerate(candidates):
        engine = create_engine(url, connect_args=c_args, **engine_kwargs)
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return engine
        except Exception as exc:
            engine.dispose()
            last_exc = exc
            if idx + 1 >= len(candidates) or not _should_retry_connect(db_type, exc, idx):
                raise
    assert last_exc is not None
    raise last_exc


def connect_database(connection_id: int, db_type: str, host: str, port: int,
                     database: str, username: str, password: str,
                     via_bridge: bool = False,
                     bridge_user_id: Optional[int] = None) -> Dict[str, Any]:
    if via_bridge:
        from app.services.bridge_service import dispatch_job
        if not bridge_user_id:
            return {"success": False, "message": "Missing bridge owner."}
        proxy = BridgeEngine(connection_id, bridge_user_id, db_type, host, port,
                             database, username, password)
        result = dispatch_job(bridge_user_id, 'test', proxy.to_payload())
        if not result.get('success'):
            return {"success": False,
                    "message": result.get('message') or result.get('error') or 'Bridge connection failed'}
        disconnect_database(connection_id)
        _active_engines[connection_id] = proxy
        return {"success": True, "message": result.get('message', 'Connected successfully')}

    try:
        engine = _open_verified_engine(
            db_type, host, port, database, username, password,
            pool_pre_ping=True, pool_recycle=1800,
        )
    except Exception as e:
        return {"success": False, "message": _friendly_error(e)}

    # Only replace a working engine once the new one has proven itself.
    disconnect_database(connection_id)
    _active_engines[connection_id] = engine
    return {"success": True, "message": "Connected successfully"}


def test_connection(db_type: str, host: str, port: int, database: str,
                    username: str, password: str,
                    via_bridge: bool = False,
                    bridge_user_id: Optional[int] = None) -> Dict[str, Any]:
    """Validate credentials without registering a persistent engine."""
    if via_bridge:
        from app.services.bridge_service import dispatch_job
        if not bridge_user_id:
            return {"success": False, "message": "Missing bridge owner."}
        result = dispatch_job(bridge_user_id, 'test', {
            'db_type': db_type,
            'host': host,
            'port': port,
            'database': database,
            'username': username,
            'password': password,
        })
        return {
            'success': bool(result.get('success')),
            'message': result.get('message') or result.get('error') or 'Bridge test failed',
        }

    engine = None
    try:
        engine = _open_verified_engine(
            db_type, host, port, database, username, password,
            pool_pre_ping=True,
        )
        return {"success": True, "message": "Connection successful"}
    except Exception as e:
        return {"success": False, "message": _friendly_error(e)}
    finally:
        if engine is not None:
            engine.dispose()


def disconnect_database(connection_id: int):
    engine = _active_engines.pop(connection_id, None)
    if engine is not None:
        try:
            engine.dispose()
        except Exception:
            pass


def get_engine(connection_id: int):
    return _active_engines.get(connection_id)


def resolve_engine(conn) -> Optional[Any]:
    """Return a live engine for a DatabaseConnection row, reconnecting if needed.

    Engines only live in this process's memory, so after a restart (or after an
    idle pool drop) every saved connection looked 'disconnected' and schema
    browsing, previews and queries all failed with "No active connection".
    Rebuilding from the stored credentials makes saved connections survive a
    restart.
    """
    if conn is None:
        return None
    if getattr(conn, 'via_bridge', False):
        from app.models import BridgeAgent
        from app.services.bridge_service import is_agent_online
        agent = BridgeAgent.query.filter_by(user_id=conn.user_id).first()
        if not is_agent_online(agent):
            return None
        proxy = BridgeEngine(conn.id, conn.user_id, conn.db_type, conn.host,
                             conn.port, conn.database, conn.username, conn.password)
        _active_engines[conn.id] = proxy
        return proxy
    engine = _active_engines.get(conn.id)
    if engine is not None:
        return engine
    result = connect_database(conn.id, conn.db_type, conn.host, conn.port,
                              conn.database, conn.username, conn.password)
    if result['success']:
        return _active_engines.get(conn.id)
    return None


def _friendly_error(exc: Exception) -> str:
    """Trim SQLAlchemy's stack-trace-flavoured message down to the real cause."""
    message = str(exc)
    message = re.split(r'\n\(Background on this error', message)[0]
    message = message.strip()
    if message.startswith('(') and ')' in message:
        # "(pymysql.err.OperationalError) (1045, \"Access denied...\")"
        message = message.split(')', 1)[1].strip()
    # Drivers often hand back a repr'd (code, "text") tuple; keep just the text.
    tuple_match = re.match(r"""^\(?\s*\d+\s*,\s*['"](.*?)['"]\s*\)?$""", message, re.S)
    if tuple_match:
        message = tuple_match.group(1)
    return message.strip() or exc.__class__.__name__


def _quote_identifier(engine, name: str) -> str:
    return engine.dialect.identifier_preparer.quote(name)


def extract_schema(connection_id: int, engine=None) -> Dict[str, Any]:
    engine = engine or get_engine(connection_id)
    if not engine:
        return {"error": "No active connection"}
    if isinstance(engine, BridgeEngine):
        from app.services.bridge_service import dispatch_job
        res = dispatch_job(engine.user_id, 'schema', engine.to_payload())
        if isinstance(res, dict) and res.get('success') is False and 'error' not in res:
            return {"error": res.get('message') or 'Failed to read schema via Local Bridge'}
        return res
    try:
        inspector = inspect(engine)
        schema = {}
        names = list(inspector.get_table_names())
        try:
            names += list(inspector.get_view_names())
        except (NotImplementedError, SQLAlchemyError):
            pass
        for table_name in names:
            columns = []
            for col in inspector.get_columns(table_name):
                default = col.get("default")
                columns.append({
                    "name": col["name"],
                    "type": str(col["type"]),
                    "nullable": col.get("nullable", True),
                    "default": "" if default is None else str(default)
                })
            try:
                pk = inspector.get_pk_constraint(table_name)
                fks = inspector.get_foreign_keys(table_name)
                indexes = inspector.get_indexes(table_name)
            except SQLAlchemyError:
                pk, fks, indexes = {}, [], []
            schema[table_name] = {
                "columns": columns,
                "primary_keys": pk.get("constrained_columns", []) or [],
                "foreign_keys": [
                    {
                        "columns": fk["constrained_columns"],
                        "referred_table": fk["referred_table"],
                        "referred_columns": fk["referred_columns"]
                    } for fk in fks
                ],
                "indexes": [
                    {"name": idx["name"], "columns": idx["column_names"],
                     "unique": idx["unique"]}
                    for idx in indexes
                ]
            }
        return schema
    except Exception as e:
        return {"error": _friendly_error(e)}


def preview_table(connection_id: int, table_name: str, limit: int = 10,
                  engine=None) -> Dict[str, Any]:
    engine = engine or get_engine(connection_id)
    if not engine:
        return {"error": "No active connection"}
    if not _IDENTIFIER_RE.match(table_name or ''):
        return {"error": "Invalid table name"}
    if isinstance(engine, BridgeEngine):
        from app.services.bridge_service import dispatch_job
        payload = {**engine.to_payload(),
                   'table_name': table_name,
                   'limit': max(1, min(int(limit), 1000))}
        res = dispatch_job(engine.user_id, 'preview', payload)
        if isinstance(res, dict) and res.get('success') is False and 'error' not in res:
            return {"error": res.get('message') or 'Failed to preview table via Local Bridge'}
        return res
    try:
        inspector = inspect(engine)
        known = set(inspector.get_table_names())
        try:
            known |= set(inspector.get_view_names())
        except (NotImplementedError, SQLAlchemyError):
            pass
        # The table name arrives from the URL, so it is only ever interpolated
        # after matching something the database actually reports.
        if table_name not in known:
            return {"error": f"Unknown table: {table_name}"}
        limit = max(1, min(int(limit), 1000))
        quoted = _quote_identifier(engine, table_name)
        with engine.connect() as conn:
            result = conn.execute(text(f"SELECT * FROM {quoted} LIMIT :limit"),
                                  {"limit": limit})
            columns = list(result.keys())
            rows = [_serialise_row(row) for row in result.fetchall()]
        return {"columns": columns, "rows": rows}
    except Exception as e:
        return {"error": _friendly_error(e)}


def _serialise_row(row) -> List[Any]:
    """Coerce driver types (Decimal, date, bytes, ...) into JSON-safe values."""
    out = []
    for value in row:
        if value is None or isinstance(value, (str, int, float, bool)):
            out.append(value)
        elif isinstance(value, (bytes, bytearray)):
            out.append(value.decode('utf-8', 'replace'))
        else:
            out.append(str(value))
    return out


def execute_query(connection_id: int, sql: str, engine=None,
                  max_rows: int = MAX_RESULT_ROWS) -> Dict[str, Any]:
    engine = engine or get_engine(connection_id)
    if not engine:
        return {"success": False, "error": "No active connection"}
    if isinstance(engine, BridgeEngine):
        from app.services.bridge_service import dispatch_job
        payload = {**engine.to_payload(), 'sql': sql, 'max_rows': max_rows}
        return dispatch_job(engine.user_id, 'execute', payload)
    start = time.time()
    try:
        with engine.connect() as conn:
            result = conn.execute(text(sql))
            if result.returns_rows:
                columns = list(result.keys())
                raw = result.fetchmany(max_rows + 1)
                truncated = len(raw) > max_rows
                rows = [_serialise_row(r) for r in raw[:max_rows]]
                elapsed = round(time.time() - start, 4)
                out = {"success": True, "columns": columns, "rows": rows,
                       "row_count": len(rows), "execution_time": elapsed,
                       "truncated": truncated}
                if truncated:
                    out["message"] = (f"Showing the first {max_rows} rows; "
                                      f"add a LIMIT to narrow the result.")
                return out
            conn.commit()
            elapsed = round(time.time() - start, 4)
            return {"success": True, "columns": [], "rows": [],
                    "row_count": result.rowcount, "execution_time": elapsed,
                    "truncated": False,
                    "message": f"{result.rowcount} row(s) affected"}
    except Exception as e:
        return {"success": False, "error": _friendly_error(e),
                "execution_time": round(time.time() - start, 4)}

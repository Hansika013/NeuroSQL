"""Relay service for connecting cloud-hosted NeuroSQL to local laptop databases.

A lightweight bridge agent (neurosql_bridge.py) runs on the laptop hosting a
local MySQL, PostgreSQL, or SQLite database and long-polls this server over
outbound HTTPS. Jobs are stored in the database so any Gunicorn worker can
enqueue a job and receive its result.
"""
from datetime import datetime, timedelta
import hashlib
import json
import secrets
import time
from typing import Any, Dict, Optional

from app import db
from app.models import BridgeAgent, BridgeJob

ONLINE_WINDOW_SECONDS = 35
JOB_TIMEOUT_SECONDS = 25
POLL_WAIT_SECONDS = 0
JOB_RETENTION_MINUTES = 5


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256((raw_token or '').encode('utf-8')).hexdigest()


def issue_token(user_id: int) -> str:
    """Create or rotate the user's bridge token and return the raw secret once."""
    raw_token = secrets.token_urlsafe(32)
    token_hash = _hash_token(raw_token)

    agent = BridgeAgent.query.filter_by(user_id=user_id).first()
    if agent is None:
        agent = BridgeAgent(user_id=user_id, token_hash=token_hash)
        db.session.add(agent)
    else:
        agent.token_hash = token_hash
        agent.device_name = None
        agent.last_seen_at = None
        BridgeJob.query.filter_by(agent_id=agent.id).delete()
    db.session.commit()
    return raw_token


def authenticate_token(raw_token: str) -> Optional[BridgeAgent]:
    if not raw_token:
        return None
    return BridgeAgent.query.filter_by(token_hash=_hash_token(raw_token)).first()


def is_agent_online(agent: Optional[BridgeAgent]) -> bool:
    if agent is None or agent.last_seen_at is None:
        return False
    return (datetime.utcnow() - agent.last_seen_at).total_seconds() <= ONLINE_WINDOW_SECONDS


def get_status(user_id: int) -> Dict[str, Any]:
    agent = BridgeAgent.query.filter_by(user_id=user_id).first()
    if agent is None:
        return {
            'has_token': False,
            'online': False,
            'device_name': None,
            'last_seen_at': None,
        }
    return {
        'has_token': True,
        'online': is_agent_online(agent),
        'device_name': agent.device_name,
        'last_seen_at': agent.last_seen_at.isoformat() + 'Z' if agent.last_seen_at else None,
    }


def _cleanup_old_jobs(agent_id: int):
    cutoff = datetime.utcnow() - timedelta(minutes=JOB_RETENTION_MINUTES)
    BridgeJob.query.filter(
        BridgeJob.agent_id == agent_id,
        BridgeJob.created_at < cutoff,
    ).delete()


def dispatch_job(user_id: int, action: str, payload: Dict[str, Any],
                 timeout: float = JOB_TIMEOUT_SECONDS) -> Dict[str, Any]:
    """Queue a job for the user's Local Bridge and wait for its result."""
    agent = BridgeAgent.query.filter_by(user_id=user_id).first()
    if agent is None:
        msg = 'No Local Bridge configured. Click "Local Bridge" on the Connections page first.'
        return {'success': False, 'error': msg, 'message': msg}
    if not is_agent_online(agent):
        msg = 'Local Bridge is offline. Start neurosql_bridge.py on the laptop hosting this database.'
        return {'success': False, 'error': msg, 'message': msg}

    _cleanup_old_jobs(agent.id)
    job = BridgeJob(
        agent_id=agent.id,
        action=action,
        payload_json=json.dumps(payload),
        status='pending',
    )
    db.session.add(job)
    db.session.commit()
    job_id = job.id

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(0.2)
        db.session.expire_all()
        current = db.session.get(BridgeJob, job_id)
        if current is None:
            msg = 'Local Bridge job was cancelled.'
            return {'success': False, 'error': msg, 'message': msg}
        if current.status == 'done':
            try:
                return json.loads(current.result_json or '{}')
            except ValueError:
                msg = 'Local Bridge returned an invalid response.'
                return {'success': False, 'error': msg, 'message': msg}
        if current.status == 'error':
            msg = current.result_json or 'Local Bridge execution failed.'
            return {'success': False, 'error': msg, 'message': msg}

    current = db.session.get(BridgeJob, job_id)
    if current is not None:
        current.status = 'error'
        current.payload_json = '{}'
        current.result_json = 'Timed out waiting for Local Bridge response.'
        db.session.commit()
    msg = 'Local Bridge timed out. Check that neurosql_bridge.py is still running.'
    return {'success': False, 'error': msg, 'message': msg}


def poll_next_job(agent: BridgeAgent, device_name: str = '',
                  wait_seconds: float = POLL_WAIT_SECONDS) -> Optional[Dict[str, Any]]:
    """Long-poll for the next pending job belonging to ``agent``."""
    agent_id = agent.id
    agent.last_seen_at = datetime.utcnow()
    if device_name:
        agent.device_name = device_name[:120]
    _cleanup_old_jobs(agent_id)
    db.session.commit()

    deadline = time.monotonic() + wait_seconds
    while True:
        db.session.expire_all()
        job = BridgeJob.query.filter_by(agent_id=agent_id, status='pending')\
            .order_by(BridgeJob.id.asc()).first()
        if job is not None:
            payload = json.loads(job.payload_json or '{}')
            job.status = 'running'
            live_agent = db.session.get(BridgeAgent, agent_id)
            if live_agent is not None:
                live_agent.last_seen_at = datetime.utcnow()
            db.session.commit()
            return {'id': job.id, 'action': job.action, 'payload': payload}

        if time.monotonic() >= deadline:
            live_agent = db.session.get(BridgeAgent, agent_id)
            if live_agent is not None:
                live_agent.last_seen_at = datetime.utcnow()
                db.session.commit()
            return None
        time.sleep(0.25)


def submit_job_result(agent: BridgeAgent, job_id: int, result: Dict[str, Any]) -> bool:
    job = BridgeJob.query.filter_by(id=job_id, agent_id=agent.id).first()
    if job is None:
        return False
    job.status = 'done'
    job.result_json = json.dumps(result)
    # Scrub DB credentials from the queued payload once the bridge finishes.
    job.payload_json = '{}'
    agent.last_seen_at = datetime.utcnow()
    db.session.commit()
    return True


def render_bridge_script(server_url: str, token: str = '') -> str:
    """Return a self-contained neurosql_bridge.py client script."""
    safe_url = server_url.rstrip('/')
    safe_token = token or 'PASTE_YOUR_BRIDGE_TOKEN_HERE'
    return _BRIDGE_SCRIPT_TEMPLATE.replace('__SERVER_URL__', safe_url).replace(
        '__BRIDGE_TOKEN__', safe_token
    )


_BRIDGE_SCRIPT_TEMPLATE = '''#!/usr/bin/env python3
"""NeuroSQL Local Bridge Agent.

Run this script on any laptop that hosts a local MySQL, PostgreSQL, or SQLite
database so your deployed NeuroSQL website can securely query it.

Dependencies:
  - SQLite: built into Python (no extra install needed if SQLAlchemy is installed,
    or install SQLAlchemy for all DB types):
      pip install sqlalchemy pymysql psycopg2-binary
"""
import argparse
import json
import os
import re
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_SERVER_URL = "__SERVER_URL__"
DEFAULT_TOKEN = "__BRIDGE_TOKEN__"

_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
MAX_RESULT_ROWS = 5000


def _import_sqlalchemy():
    try:
        from sqlalchemy import create_engine, inspect, text
        from sqlalchemy.exc import SQLAlchemyError
        return create_engine, inspect, text, SQLAlchemyError
    except ImportError:
        return None, None, None, None


def _friendly_error(exc: Exception) -> str:
    msg = str(exc).split("\\n(Background on this error", 1)[0].strip()
    if msg.startswith("(") and ")" in msg:
        msg = msg.split(")", 1)[1].strip()
    m = re.match(r"""^\\(?\\s*\\d+\\s*,\\s*['"](.*?)['"]\\s*\\)?$""", msg, re.S)
    if m:
        msg = m.group(1)
    return msg.strip() or exc.__class__.__name__


def _serialise_row(row):
    out = []
    for val in row:
        if val is None or isinstance(val, (str, int, float, bool)):
            out.append(val)
        elif isinstance(val, (bytes, bytearray)):
            out.append(val.decode("utf-8", "replace"))
        else:
            out.append(str(val))
    return out


def _build_url(p: dict) -> str:
    db_type = p.get("db_type", "")
    if db_type == "sqlite":
        path = os.path.abspath(os.path.expanduser(str(p.get("database") or "").strip()))
        return f"sqlite:///{path}"
    user = urllib.parse.quote_plus(str(p.get("username") or ""))
    pwd = urllib.parse.quote_plus(str(p.get("password") or ""))
    host = str(p.get("host") or "127.0.0.1").strip()
    port = int(p.get("port") or (3306 if db_type == "mysql" else 5432))
    database = str(p.get("database") or "").strip()
    if db_type == "mysql":
        return f"mysql+pymysql://{user}:{pwd}@{host}:{port}/{database}"
    if db_type == "postgresql":
        return f"postgresql+psycopg2://{user}:{pwd}@{host}:{port}/{database}"
    raise ValueError(f"Unsupported database type: {db_type}")


def _connect_candidates(db_type: str):
    if db_type == "sqlite":
        return [{"check_same_thread": False}]
    if db_type == "mysql":
        return [
            {"connect_timeout": 10},
            {"connect_timeout": 10, "ssl": ssl.create_default_context()},
            {"connect_timeout": 10, "ssl": {"check_hostname": False}},
        ]
    return [
        {"connect_timeout": 10, "options": "-c statement_timeout=30000"},
        {"connect_timeout": 10},
    ]


def _should_retry(db_type: str, exc: Exception, idx: int) -> bool:
    msg = str(exc).lower()
    if db_type == "postgresql":
        return "statement_timeout" in msg or "unsupported startup parameter" in msg
    if db_type == "mysql":
        if idx == 0:
            return "secure transport" in msg or "3159" in msg or "ssl" in msg or "tls" in msg
        return "certificate" in msg or "verify failed" in msg or "self-signed" in msg
    return False


def _open_engine(p: dict):
    create_engine, _, text, _ = _import_sqlalchemy()
    if create_engine is None:
        raise RuntimeError(
            "SQLAlchemy is not installed on this laptop. "
            "Run: pip install sqlalchemy pymysql psycopg2-binary"
        )
    db_type = p.get("db_type", "")
    url = _build_url(p)
    candidates = _connect_candidates(db_type)
    last_exc = None
    for idx, c_args in enumerate(candidates):
        engine = create_engine(url, connect_args=c_args, pool_pre_ping=True)
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return engine
        except Exception as exc:
            engine.dispose()
            last_exc = exc
            if idx + 1 >= len(candidates) or not _should_retry(db_type, exc, idx):
                raise
    raise last_exc


def _handle_test(p: dict) -> dict:
    engine = None
    try:
        engine = _open_engine(p)
        return {"success": True, "message": "Connection successful (via Local Bridge)"}
    except Exception as exc:
        return {"success": False, "message": _friendly_error(exc)}
    finally:
        if engine is not None:
            engine.dispose()


def _handle_schema(p: dict) -> dict:
    _, inspect, _, SQLAlchemyError = _import_sqlalchemy()
    engine = None
    try:
        engine = _open_engine(p)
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
                    "default": "" if default is None else str(default),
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
                        "referred_columns": fk["referred_columns"],
                    }
                    for fk in fks
                ],
                "indexes": [
                    {
                        "name": idx["name"],
                        "columns": idx["column_names"],
                        "unique": idx["unique"],
                    }
                    for idx in indexes
                ],
            }
        return schema
    except Exception as exc:
        return {"error": _friendly_error(exc)}
    finally:
        if engine is not None:
            engine.dispose()


def _handle_preview(p: dict) -> dict:
    _, inspect, text, SQLAlchemyError = _import_sqlalchemy()
    table_name = p.get("table_name") or ""
    if not _IDENTIFIER_RE.match(table_name):
        return {"error": "Invalid table name"}
    engine = None
    try:
        engine = _open_engine(p)
        inspector = inspect(engine)
        known = set(inspector.get_table_names())
        try:
            known |= set(inspector.get_view_names())
        except (NotImplementedError, SQLAlchemyError):
            pass
        if table_name not in known:
            return {"error": f"Unknown table: {table_name}"}
        limit = max(1, min(int(p.get("limit", 10)), 1000))
        quoted = engine.dialect.identifier_preparer.quote(table_name)
        with engine.connect() as conn:
            res = conn.execute(text(f"SELECT * FROM {quoted} LIMIT :limit"), {"limit": limit})
            cols = list(res.keys())
            rows = [_serialise_row(r) for r in res.fetchall()]
        return {"columns": cols, "rows": rows}
    except Exception as exc:
        return {"error": _friendly_error(exc)}
    finally:
        if engine is not None:
            engine.dispose()


def _handle_execute(p: dict) -> dict:
    _, _, text, _ = _import_sqlalchemy()
    sql = p.get("sql") or ""
    max_rows = int(p.get("max_rows") or MAX_RESULT_ROWS)
    start = time.time()
    engine = None
    try:
        engine = _open_engine(p)
        with engine.connect() as conn:
            res = conn.execute(text(sql))
            if res.returns_rows:
                cols = list(res.keys())
                raw = res.fetchmany(max_rows + 1)
                truncated = len(raw) > max_rows
                rows = [_serialise_row(r) for r in raw[:max_rows]]
                elapsed = round(time.time() - start, 4)
                out = {
                    "success": True,
                    "columns": cols,
                    "rows": rows,
                    "row_count": len(rows),
                    "execution_time": elapsed,
                    "truncated": truncated,
                }
                if truncated:
                    out["message"] = (
                        f"Showing the first {max_rows} rows; add a LIMIT to narrow the result."
                    )
                return out
            conn.commit()
            elapsed = round(time.time() - start, 4)
            return {
                "success": True,
                "columns": [],
                "rows": [],
                "row_count": res.rowcount,
                "execution_time": elapsed,
                "truncated": False,
                "message": f"{res.rowcount} row(s) affected",
            }
    except Exception as exc:
        return {
            "success": False,
            "error": _friendly_error(exc),
            "execution_time": round(time.time() - start, 4),
        }
    finally:
        if engine is not None:
            engine.dispose()


_HANDLERS = {
    "test": _handle_test,
    "schema": _handle_schema,
    "preview": _handle_preview,
    "execute": _handle_execute,
}


def _http_json(url: str, token: str, method: str = "GET", body: dict = None, timeout: float = 25.0):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    }
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _check_drivers():
    for pkg, label in (
        ("sqlalchemy", "SQLAlchemy"),
        ("pymysql", "MySQL (pymysql)"),
        ("psycopg2", "PostgreSQL (psycopg2)"),
    ):
        try:
            __import__(pkg)
            print(f"  [OK] {label}")
        except ImportError:
            print(f"  [MISSING] {label} -> pip install {pkg if pkg != 'psycopg2' else 'psycopg2-binary'}")


def main():
    parser = argparse.ArgumentParser(description="NeuroSQL Local Bridge Agent")
    parser.add_argument("--url", default=os.getenv("NEUROSQL_URL", DEFAULT_SERVER_URL))
    parser.add_argument("--token", default=os.getenv("NEUROSQL_TOKEN", DEFAULT_TOKEN))
    args = parser.parse_args()

    server_url = args.url.rstrip("/")
    token = args.token.strip()
    if not token or token == "PASTE_YOUR_BRIDGE_TOKEN_HERE":
        print("Error: Bridge token is missing. Generate one on the Connections page -> Local Bridge.")
        sys.exit(1)

    device = urllib.parse.quote(socket.gethostname())
    print(f"NeuroSQL Local Bridge starting on {socket.gethostname()}")
    print(f"Connecting to: {server_url}")
    _check_drivers()
    print("Waiting for queries from NeuroSQL... (Press Ctrl+C to stop)")

    poll_url = f"{server_url}/api/bridge/poll?device={device}"
    result_url = f"{server_url}/api/bridge/result"
    idle_sleep = 1.0

    while True:
        try:
            data = _http_json(poll_url, token, method="GET", timeout=10.0)
            job = data.get("job")
            if not job:
                time.sleep(idle_sleep)
                continue
            action = job.get("action")
            payload = job.get("payload") or {}
            handler = _HANDLERS.get(action)
            if handler is None:
                res = {"success": False, "error": f"Unknown bridge action: {action}"}
            else:
                db_label = f"{payload.get('db_type', '?')}:{payload.get('database', '?')}"
                print(f"  -> Running {action} on {db_label}")
                res = handler(payload)
            _http_json(result_url, token, method="POST",
                       body={"job_id": job["id"], "result": res}, timeout=15.0)
            time.sleep(0.2)
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                print("Authentication failed (token revoked or invalid). Download a fresh script from NeuroSQL.")
                sys.exit(1)
            print(f"HTTP error {exc.code}; retrying in 3s...")
            time.sleep(3)
        except KeyboardInterrupt:
            print("\\nLocal Bridge stopped.")
            break
        except Exception as exc:
            print(f"Connection issue ({exc}); retrying in 3s...")
            time.sleep(3)


if __name__ == "__main__":
    main()
'''

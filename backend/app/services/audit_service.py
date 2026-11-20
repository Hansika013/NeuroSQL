from app import db
from app.models import AuditLog
from flask import has_request_context, request


def log_action(user_id: int, action: str, details: str = None):
    try:
        ip = request.remote_addr if has_request_context() else None
        log = AuditLog(user_id=user_id, action=action, details=details,
                       ip_address=ip)
        db.session.add(log)
        db.session.commit()
    except Exception:
        # Audit logging must never break the request it is recording, but a
        # failed commit leaves the session dirty and poisons the next one.
        try:
            db.session.rollback()
        except Exception:
            pass

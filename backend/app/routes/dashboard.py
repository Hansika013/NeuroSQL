from datetime import datetime, timedelta

from flask import Blueprint, render_template, jsonify
from flask_login import login_required, current_user
from sqlalchemy import func
from app import db
from app.models import AuditLog, DatabaseConnection, QueryHistory

dashboard_bp = Blueprint('dashboard', __name__)

ACTIVITY_DAYS = 14


@dashboard_bp.route('/dashboard')
@login_required
def dashboard():
    return render_template('dashboard/index.html')


@dashboard_bp.route('/api/dashboard/stats')
@login_required
def stats():
    base = QueryHistory.query.filter_by(user_id=current_user.id)
    total_queries = base.count()
    successful = base.filter_by(status='success').count()
    failed = total_queries - successful
    connections = DatabaseConnection.query.filter_by(user_id=current_user.id).count()

    avg_time = db.session.query(func.avg(QueryHistory.execution_time))\
        .filter(QueryHistory.user_id == current_user.id,
                QueryHistory.status == 'success',
                QueryHistory.execution_time.isnot(None)).scalar()

    recent_queries = base.order_by(QueryHistory.created_at.desc()).limit(5).all()
    recent = [{
        'id': q.id,
        'natural_language': q.natural_language,
        'status': q.status,
        'row_count': q.row_count,
        'created_at': q.created_at.isoformat()
    } for q in recent_queries]

    # The activity chart used to plot "1" per recent query, which was not a
    # trend at all. Count real queries per day instead.
    since = datetime.utcnow().date() - timedelta(days=ACTIVITY_DAYS - 1)
    rows = db.session.query(
        func.date(QueryHistory.created_at), func.count(QueryHistory.id)
    ).filter(QueryHistory.user_id == current_user.id,
             QueryHistory.created_at >= datetime.combine(since, datetime.min.time())
             ).group_by(func.date(QueryHistory.created_at)).all()
    counts = {str(day): count for day, count in rows}
    activity = []
    for offset in range(ACTIVITY_DAYS):
        day = since + timedelta(days=offset)
        activity.append({'date': day.isoformat(), 'count': counts.get(day.isoformat(), 0)})

    return jsonify({
        'total_queries': total_queries,
        'successful_queries': successful,
        'failed_queries': failed,
        'connections': connections,
        'avg_execution_time': round(avg_time, 3) if avg_time else 0,
        'success_rate': round((successful / total_queries * 100) if total_queries else 0, 1),
        'recent_queries': recent,
        'activity': activity
    })


@dashboard_bp.route('/api/dashboard/audit-logs')
@login_required
def audit_logs():
    logs = AuditLog.query.filter_by(user_id=current_user.id)\
        .order_by(AuditLog.created_at.desc()).limit(20).all()
    return jsonify([{
        'action': l.action,
        'details': l.details,
        'ip_address': l.ip_address,
        'created_at': l.created_at.isoformat()
    } for l in logs])

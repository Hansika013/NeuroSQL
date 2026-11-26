from flask import Blueprint, Response, jsonify, request
from flask_login import current_user, login_required

from app.services.audit_service import log_action
from app.services.bridge_service import (
    authenticate_token,
    get_status,
    issue_token,
    poll_next_job,
    render_bridge_script,
    submit_job_result,
)

bridge_bp = Blueprint('bridge', __name__)


def _bearer_agent():
    auth = request.headers.get('Authorization', '')
    if not auth.startswith('Bearer '):
        return None
    return authenticate_token(auth[len('Bearer '):].strip())


@bridge_bp.route('/api/bridge/status', methods=['GET'])
@login_required
def bridge_status():
    return jsonify(get_status(current_user.id))


@bridge_bp.route('/api/bridge/token', methods=['POST'])
@login_required
def create_bridge_token():
    raw_token = issue_token(current_user.id)
    log_action(current_user.id, 'BRIDGE_TOKEN_CREATED', 'Generated a new Local Bridge token')
    return jsonify({
        'success': True,
        'token': raw_token,
        'status': get_status(current_user.id),
    })


@bridge_bp.route('/api/bridge/script', methods=['POST'])
@login_required
def download_bridge_script():
    data = request.get_json(silent=True) or {}
    token = (data.get('token') or '').strip()
    server_url = request.host_url.rstrip('/')
    script = render_bridge_script(server_url, token=token)
    return Response(
        script,
        mimetype='text/x-python',
        headers={'Content-Disposition': 'attachment; filename="neurosql_bridge.py"'},
    )


@bridge_bp.route('/api/bridge/poll', methods=['GET'])
def bridge_poll():
    agent = _bearer_agent()
    if agent is None:
        return jsonify({'success': False, 'message': 'Invalid bridge token'}), 401
    device = (request.args.get('device') or '').strip()
    job = poll_next_job(agent, device_name=device)
    return jsonify({'success': True, 'job': job})


@bridge_bp.route('/api/bridge/result', methods=['POST'])
def bridge_result():
    agent = _bearer_agent()
    if agent is None:
        return jsonify({'success': False, 'message': 'Invalid bridge token'}), 401
    data = request.get_json(silent=True) or {}
    job_id = data.get('job_id')
    result = data.get('result')
    if not isinstance(job_id, int) or not isinstance(result, dict):
        return jsonify({'success': False, 'message': 'Invalid result payload'}), 400
    ok = submit_job_result(agent, job_id, result)
    if not ok:
        return jsonify({'success': False, 'message': 'Job not found'}), 404
    return jsonify({'success': True})

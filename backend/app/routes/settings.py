from flask import Blueprint, request, jsonify, render_template
from flask_login import login_required, current_user
from app import db
from app.models import UserSettings
from app.services.llm_service import MODELS

settings_bp = Blueprint('settings', __name__)

CHART_TYPES = ('bar', 'line', 'pie', 'doughnut')
THEMES = ('dark', 'light')
ROWS_PER_PAGE = (10, 20, 50, 100)


def get_or_create_settings():
    s = UserSettings.query.filter_by(user_id=current_user.id).first()
    if not s:
        s = UserSettings(user_id=current_user.id)
        db.session.add(s)
        db.session.commit()
    return s


def _serialise(s: UserSettings) -> dict:
    return {
        'default_model':       s.default_model,
        'default_chart_type':  s.default_chart_type,
        'rows_per_page':       s.rows_per_page,
        'theme':               s.theme,
        'show_sql_by_default': s.show_sql_by_default,
        'auto_optimize':       s.auto_optimize,
        'updated_at':          s.updated_at.isoformat() if s.updated_at else None
    }


@settings_bp.route('/settings')
@login_required
def settings_page():
    return render_template('settings/index.html')


@settings_bp.route('/api/settings', methods=['GET'])
@login_required
def get_settings():
    return jsonify(_serialise(get_or_create_settings()))


@settings_bp.route('/api/settings', methods=['PUT'])
@login_required
def update_settings():
    s = get_or_create_settings()
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'success': False, 'message': 'Expected a JSON object'}), 400

    # Values were written through unchecked, so a typo could persist a model
    # name or chart type nothing in the app knows how to use.
    if 'default_model' in data:
        if data['default_model'] not in MODELS:
            return jsonify({'success': False,
                            'message': 'Unknown model'}), 400
        s.default_model = data['default_model']

    if 'default_chart_type' in data:
        if data['default_chart_type'] not in CHART_TYPES:
            return jsonify({'success': False,
                            'message': 'Unknown chart type'}), 400
        s.default_chart_type = data['default_chart_type']

    if 'rows_per_page' in data:
        try:
            rows = int(data['rows_per_page'])
        except (TypeError, ValueError):
            return jsonify({'success': False,
                            'message': 'rows_per_page must be a number'}), 400
        if rows not in ROWS_PER_PAGE:
            return jsonify({'success': False,
                            'message': f'rows_per_page must be one of '
                                       f'{", ".join(map(str, ROWS_PER_PAGE))}'}), 400
        s.rows_per_page = rows

    if 'theme' in data:
        if data['theme'] not in THEMES:
            return jsonify({'success': False, 'message': 'Unknown theme'}), 400
        s.theme = data['theme']

    if 'show_sql_by_default' in data:
        s.show_sql_by_default = bool(data['show_sql_by_default'])
    if 'auto_optimize' in data:
        s.auto_optimize = bool(data['auto_optimize'])

    db.session.commit()
    return jsonify({'success': True, 'settings': _serialise(s)})

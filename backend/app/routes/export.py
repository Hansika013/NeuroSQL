import io
import re

from flask import Blueprint, request, jsonify, send_file
from flask_login import login_required
from app.services.export_service import (export_csv, export_excel, export_json,
                                         export_pdf)

export_bp = Blueprint('export', __name__)

EXPORTERS = {
    'csv':   (export_csv,   'text/csv', 'csv'),
    'json':  (export_json,  'application/json', 'json'),
    'excel': (export_excel,
              'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
              'xlsx'),
    'pdf':   (export_pdf,   'application/pdf', 'pdf'),
}

MAX_EXPORT_ROWS = 50000


def _safe_filename(title: str, extension: str) -> str:
    stem = re.sub(r'[^A-Za-z0-9._-]+', '_', (title or 'results')).strip('_')
    return f'{stem or "results"}.{extension}'


@export_bp.route('/api/export', methods=['POST'])
@login_required
def export_data():
    data = request.get_json(silent=True) or {}
    fmt = str(data.get('format', 'csv')).lower()
    columns = data.get('columns') or []
    rows = data.get('rows') or []
    title = data.get('title') or 'Query Results'

    if fmt not in EXPORTERS:
        return jsonify({'success': False,
                        'message': f'Unsupported format: {fmt}'}), 400
    if not isinstance(columns, list) or not isinstance(rows, list):
        return jsonify({'success': False,
                        'message': 'columns and rows must be lists'}), 400
    if not columns:
        return jsonify({'success': False, 'message': 'Nothing to export'}), 400
    if len(rows) > MAX_EXPORT_ROWS:
        return jsonify({'success': False,
                        'message': f'Too many rows to export '
                                   f'(limit {MAX_EXPORT_ROWS})'}), 400

    exporter, mimetype, extension = EXPORTERS[fmt]
    try:
        content = exporter(columns, rows, title) if fmt == 'pdf' \
            else exporter(columns, rows)
    except Exception as e:
        # A render failure used to surface as an opaque 500 with no message.
        return jsonify({'success': False,
                        'message': f'Export failed: {e}'}), 500

    return send_file(io.BytesIO(content), mimetype=mimetype,
                     as_attachment=True,
                     download_name=_safe_filename(title, extension))

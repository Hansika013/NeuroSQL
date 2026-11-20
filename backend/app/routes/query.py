from flask import Blueprint, render_template, request, jsonify
from flask_login import login_required, current_user
from app import db
from app.models import QueryHistory, UserSettings
from app.services import sql_safety
from app.services.access_service import accessible_connection, can_write, default_connection
from app.services.db_connector import execute_query, extract_schema, resolve_engine
from app.services.schema_rag import (build_schema_index, has_schema_index,
                                     retrieve_relevant_schema)
from app.services.llm_service import (MODELS, explain_sql, generate_sql,
                                      is_configured, optimize_sql,
                                      validate_and_correct_sql)
from app.services.audit_service import log_action
from app.services.demo_engine import demo_examples, generate_demo_sql

query_bp = Blueprint('query', __name__)


@query_bp.route('/query')
@login_required
def query_page():
    return render_template('query/index.html')


@query_bp.route('/api/models')
@login_required
def list_models():
    return jsonify(MODELS)


@query_bp.route('/api/ai-status')
@login_required
def ai_status():
    """Whether a Gemini key is configured (Demo mode itself is a per-user toggle)."""
    return jsonify({'configured': is_configured()})


@query_bp.route('/api/demo-examples')
@login_required
def demo_examples_route():
    conn = accessible_connection(current_user.id, request.args.get('connection_id', type=int)) \
        or default_connection(current_user.id)
    engine = resolve_engine(conn) if conn else None
    if engine is None:
        return jsonify([])
    schema = extract_schema(conn.id, engine=engine)
    return jsonify([] if 'error' in schema else demo_examples(schema, conn.db_type))


def _run_demo(data, natural_language):
    """Demo mode: rule-based SQL (no AI), executed for real and saved to history.

    Read-only by design - the demo engine only ever produces SELECT queries.
    """
    conn = accessible_connection(current_user.id, data.get('connection_id')) \
        or default_connection(current_user.id)
    if not conn:
        return jsonify({'success': False, 'demo_mode': True,
                        'message': 'No database connection. Add one on the '
                                   'Connections page first.'}), 400
    engine = resolve_engine(conn)
    if engine is None:
        return jsonify({'success': False, 'demo_mode': True,
                        'message': f'Could not connect to "{conn.name}". '
                                   f'Check the connection settings.'}), 400

    schema = extract_schema(conn.id, engine=engine)
    if 'error' in schema:
        return jsonify({'success': False, 'demo_mode': True,
                        'message': schema['error']}), 400

    gen = generate_demo_sql(natural_language, schema, conn.db_type)
    if not gen['success']:
        return jsonify({'success': False, 'demo_mode': True,
                        'examples': gen.get('examples', []),
                        'message': gen['error']}), 422

    sql = gen['sql']
    if sql_safety.forbidden_reason(sql) or sql_safety.classify(sql) != 'read':
        return jsonify({'success': False, 'demo_mode': True,
                        'message': 'Demo mode only runs read-only queries.'}), 400

    exec_result = execute_query(conn.id, sql, engine=engine)
    explanation = gen['explanation'] if exec_result.get('success') else \
        {'summary': '', 'steps': [], 'tables_used': []}
    history_entry = _record(conn.id, natural_language, sql, sql,
                            explanation.get('summary', ''), exec_result)
    log_action(current_user.id, 'QUERY_EXECUTED', f'Q (demo): {natural_language[:100]}')

    return jsonify({
        'success': exec_result.get('success', False),
        'demo_mode': True,
        'query_id': history_entry.id,
        'connection_id': conn.id,
        'natural_language': natural_language,
        'generated_sql': sql,
        'optimized_sql': sql,
        'statement_kind': 'read',
        'optimization_changes': [],
        'validation_issues': [],
        'correction_note': None,
        'explanation': explanation,
        'columns': exec_result.get('columns', []),
        'rows': exec_result.get('rows', []),
        'row_count': exec_result.get('row_count', 0),
        'truncated': exec_result.get('truncated', False),
        'execution_time': exec_result.get('execution_time', 0),
        'model_used': gen['model_used'],
        'error': exec_result.get('error'),
        'message': exec_result.get('error') or exec_result.get('message')
    })


def _user_settings():
    return UserSettings.query.filter_by(user_id=current_user.id).first()


def _record(conn_id, natural_language, sql, optimized_sql, explanation,
            exec_result):
    entry = QueryHistory(
        user_id=current_user.id,
        connection_id=conn_id,
        natural_language=natural_language,
        generated_sql=sql,
        optimized_sql=optimized_sql,
        explanation=explanation,
        status='success' if exec_result.get('success') else 'error',
        error_message=exec_result.get('error'),
        execution_time=exec_result.get('execution_time'),
        row_count=exec_result.get('row_count')
    )
    db.session.add(entry)
    db.session.commit()
    return entry


@query_bp.route('/api/query', methods=['POST'])
@login_required
def run_query():
    data = request.get_json(silent=True) or {}
    natural_language = (data.get('question') or '').strip()
    conversation_history = data.get('history') or []

    if not natural_language:
        return jsonify({'success': False, 'message': 'Question is required'}), 400
    if data.get('demo'):
        # The user switched Demo mode on: answer with the offline engine.
        demo_resp = _run_demo(data, natural_language)
        # If demo matched, or error is not an unsupported-question 422, or AI is not configured, return it
        if demo_resp.status_code != 422 or not is_configured():
            return demo_resp
        # Otherwise, fall through seamlessly to Gemini AI so the question is answered!
    if not is_configured():
        return jsonify({
            'success': False,
            'message': 'GEMINI_API_KEY is not set. Add it to backend/.env and '
                       'restart the server, or turn on Demo mode to try the '
                       'app without an AI key.'
        }), 503

    conn = accessible_connection(current_user.id, data.get('connection_id')) \
        or default_connection(current_user.id)
    if not conn:
        return jsonify({'success': False,
                        'message': 'No database connection. Add one on the '
                                   'Connections page first.'}), 400

    engine = resolve_engine(conn)
    if engine is None:
        return jsonify({'success': False,
                        'message': f'Could not connect to "{conn.name}". '
                                   f'Check the connection settings.'}), 400

    settings = _user_settings()
    model_name = data.get('model') or (settings.default_model if settings else None)
    auto_optimize = settings.auto_optimize if settings else True

    # The RAG index lives in memory; rebuild it if this process has not seen
    # this connection yet (e.g. straight after a restart).
    if not has_schema_index(conn.id):
        schema = extract_schema(conn.id, engine=engine)
        if 'error' not in schema:
            build_schema_index(conn.id, schema)
    schema_context = retrieve_relevant_schema(conn.id, natural_language)

    gen_result = generate_sql(natural_language, schema_context, conn.db_type,
                              conversation_history, model_name)
    if not gen_result['success']:
        return jsonify({'success': False,
                        'message': gen_result.get('error', 'SQL generation failed')}), 502

    sql = gen_result['sql']
    model_used = gen_result['model_used']

    val_result = validate_and_correct_sql(sql, schema_context, conn.db_type)
    validation_issues = []
    if val_result.get('success'):
        sql = val_result.get('corrected_sql') or sql
        validation_issues = val_result.get('issues', [])
        if not val_result.get('is_safe', True):
            # Previously computed and then thrown away, so the safety verdict
            # never actually stopped anything.
            validation_issues = validation_issues or ['Flagged as unsafe by validation.']

    blocked = sql_safety.forbidden_reason(sql)
    if blocked:
        return jsonify({'success': False, 'sql': sql, 'blocked': True,
                        'validation_issues': validation_issues,
                        'message': f'Refused to run this query: {blocked}.'}), 400

    statement_kind = sql_safety.classify(sql)
    if sql_safety.needs_confirmation(sql):
        if not can_write(current_user.id, conn):
            return jsonify({'success': False, 'sql': sql,
                            'message': 'This query modifies data and you only '
                                       'have read access to this connection.'}), 403
        if not data.get('confirmed', False):
            return jsonify({
                'success': False,
                'needs_confirmation': True,
                'sql': sql,
                'statement_kind': statement_kind,
                'risks': sql_safety.risk_notes(sql),
                'validation_issues': validation_issues,
                'message': 'This query modifies data. Please confirm execution.'
            })

    # Only rewrite read queries - "optimizing" a DELETE risks changing what it
    # touches, and the original is what the user confirmed.
    optimization_changes = []
    optimized_sql = sql
    if auto_optimize and statement_kind == 'read':
        opt_result = optimize_sql(sql, conn.db_type, schema_context)
        if opt_result.get('success'):
            optimized_sql = opt_result.get('optimized_sql') or sql
            optimization_changes = opt_result.get('changes', [])

    exec_result = execute_query(conn.id, optimized_sql, engine=engine)

    # If the optimized rewrite is what broke, fall back to the validated SQL.
    if not exec_result.get('success') and optimized_sql != sql:
        retry = execute_query(conn.id, sql, engine=engine)
        if retry.get('success'):
            optimized_sql = sql
            optimization_changes = []
            exec_result = retry

    # Self-correction: hand the database's own error back to the model once.
    correction_note = None
    if not exec_result.get('success'):
        fix = validate_and_correct_sql(optimized_sql, schema_context, conn.db_type,
                                       error_message=exec_result.get('error'))
        corrected = fix.get('corrected_sql')
        if fix.get('success') and corrected and corrected != optimized_sql \
                and not sql_safety.forbidden_reason(corrected) \
                and sql_safety.classify(corrected) == statement_kind:
            retry = execute_query(conn.id, corrected, engine=engine)
            if retry.get('success'):
                correction_note = (f'The first attempt failed '
                                   f'({exec_result.get("error")}); the query was '
                                   f'corrected automatically and re-run.')
                optimized_sql = corrected
                exec_result = retry
                validation_issues = validation_issues + fix.get('issues', [])

    explanation = {'summary': '', 'steps': [], 'tables_used': []}
    if exec_result.get('success'):
        explanation = explain_sql(optimized_sql, natural_language)

    history_entry = _record(conn.id, natural_language, sql, optimized_sql,
                            explanation.get('summary', ''), exec_result)

    log_action(current_user.id, 'QUERY_EXECUTED', f'Q: {natural_language[:100]}')

    return jsonify({
        'success': exec_result.get('success', False),
        'query_id': history_entry.id,
        'connection_id': conn.id,
        'natural_language': natural_language,
        'generated_sql': sql,
        'optimized_sql': optimized_sql,
        'statement_kind': statement_kind,
        'optimization_changes': optimization_changes,
        'validation_issues': validation_issues,
        'correction_note': correction_note,
        'explanation': explanation,
        'columns': exec_result.get('columns', []),
        'rows': exec_result.get('rows', []),
        'row_count': exec_result.get('row_count', 0),
        'truncated': exec_result.get('truncated', False),
        'execution_time': exec_result.get('execution_time', 0),
        'model_used': model_used,
        'error': exec_result.get('error'),
        'message': exec_result.get('error') or exec_result.get('message')
    })

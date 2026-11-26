import os

from flask import Flask, jsonify, request
from flask_bcrypt import Bcrypt
from flask_cors import CORS
from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy
from dotenv import load_dotenv
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

BASE_DIR = os.path.abspath(os.path.dirname(os.path.dirname(__file__)))
FRONTEND_DIR = os.path.normpath(os.path.join(BASE_DIR, '..', 'frontend'))

# Ensure .env is loaded regardless of current working directory
load_dotenv(os.path.join(BASE_DIR, '.env'))
load_dotenv(os.path.join(os.path.dirname(BASE_DIR), '.env'))
load_dotenv()

db = SQLAlchemy()
login_manager = LoginManager()
bcrypt = Bcrypt()


def _database_uri() -> str:
    """Resolve SQLALCHEMY_DATABASE_URI and normalize legacy postgres:// URLs."""
    uri = (os.getenv('DATABASE_URL') or '').strip()
    if not uri:
        return 'sqlite:///neurosql.db'
    # SQLAlchemy 2.0 requires 'postgresql://' rather than 'postgres://'.
    if uri.startswith('postgres://'):
        return 'postgresql://' + uri[len('postgres://'):]
    return uri


def create_app():
    app = Flask(
        __name__,
        template_folder=os.path.join(FRONTEND_DIR, 'templates'),
        static_folder=os.path.join(FRONTEND_DIR, 'static'),
        instance_path=os.path.join(BASE_DIR, 'instance'),
    )
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db_uri = _database_uri()
    app.config['SECRET_KEY'] = os.getenv('SECRET_KEY', 'dev-secret-key')
    app.config['SQLALCHEMY_DATABASE_URI'] = db_uri
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    if not db_uri.startswith('sqlite'):
        app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
            'pool_pre_ping': True,
            'pool_recycle': 300,
        }
    app.config['JSON_SORT_KEYS'] = False
    app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024

    os.makedirs(app.instance_path, exist_ok=True)

    # Cookies are the auth mechanism here, so cross-origin requests must not be
    # able to ride along with them.
    CORS(app, supports_credentials=False)
    db.init_app(app)
    bcrypt.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = 'auth.login'

    @login_manager.unauthorized_handler
    def unauthorized():
        # XHR callers used to get a login *page* with a 200, so `await
        # res.json()` blew up with a JSON parse error instead of showing
        # "session expired".
        if _wants_json():
            return jsonify({'success': False,
                            'message': 'Your session has expired. Please sign in again.',
                            'login_required': True}), 401
        from flask import redirect, url_for
        return redirect(url_for('auth.login'))

    from app.routes.auth               import auth_bp
    from app.routes.bridge             import bridge_bp
    from app.routes.dashboard          import dashboard_bp
    from app.routes.database           import database_bp
    from app.routes.query              import query_bp
    from app.routes.history            import history_bp
    from app.routes.export             import export_bp
    from app.routes.saved_queries      import saved_queries_bp
    from app.routes.bookmarks          import bookmarks_bp
    from app.routes.settings           import settings_bp
    from app.routes.shared_connections import shared_connections_bp
    from app.routes.tags               import tags_bp

    for blueprint in (auth_bp, bridge_bp, dashboard_bp, database_bp, query_bp,
                      history_bp, export_bp, saved_queries_bp, bookmarks_bp,
                      settings_bp, shared_connections_bp, tags_bp):
        app.register_blueprint(blueprint)

    _register_error_handlers(app)

    with app.app_context():
        # NB: `import app.models` would rebind the local name `app` to the
        # package and this function would return the module instead of the
        # Flask instance.
        from app import models  # noqa: F401  (ensure every table is registered)
        db.create_all()
        _ensure_schema_columns()

        # Ship a self-contained SQLite sample so a fresh install has something
        # to query without a MySQL/PostgreSQL server on hand.
        from app.services.sample_data import ensure_sample_database
        try:
            ensure_sample_database()
        except Exception:
            app.logger.exception('Could not build the sample database')

    return app


def _ensure_schema_columns():
    """Add new columns to pre-existing tables created before this release."""
    from sqlalchemy import inspect, text
    inspector = inspect(db.engine)
    if 'database_connection' in inspector.get_table_names():
        cols = {c['name'] for c in inspector.get_columns('database_connection')}
        if 'via_bridge' not in cols:
            with db.engine.begin() as conn:
                conn.execute(text(
                    'ALTER TABLE database_connection '
                    'ADD COLUMN via_bridge BOOLEAN NOT NULL DEFAULT FALSE'
                ))


def _wants_json() -> bool:
    return (request.path.startswith('/api/')
            or request.is_json
            or request.accept_mimetypes.best == 'application/json')


def _register_error_handlers(app: Flask):
    @app.errorhandler(HTTPException)
    def handle_http_exception(e: HTTPException):
        if _wants_json():
            return jsonify({'success': False,
                            'message': e.description,
                            'error': e.name}), e.code
        return e

    @app.errorhandler(Exception)
    def handle_unexpected(e: Exception):
        # Roll back so a failed request cannot poison the next one's session.
        db.session.rollback()
        app.logger.exception('Unhandled error on %s', request.path)
        if _wants_json():
            return jsonify({'success': False,
                            'message': 'Something went wrong on the server.',
                            'error': e.__class__.__name__}), 500
        raise e

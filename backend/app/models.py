from app import db, login_manager
from app.services.crypto_service import decrypt_secret, encrypt_secret
from flask_login import UserMixin
from datetime import datetime

@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


# ─────────────────────────────────────────────
# 1. User
# ─────────────────────────────────────────────
class User(db.Model, UserMixin):
    id            = db.Column(db.Integer, primary_key=True)
    username      = db.Column(db.String(80),  unique=True, nullable=False)
    email         = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    created_at    = db.Column(db.DateTime, default=datetime.utcnow)

    connections   = db.relationship('DatabaseConnection', backref='user', lazy=True)
    queries       = db.relationship('QueryHistory',       backref='user', lazy=True)
    saved_queries = db.relationship('SavedQuery',         backref='user', lazy=True)
    settings      = db.relationship('UserSettings',       backref='user', uselist=False, lazy=True)
    tags          = db.relationship('QueryTag',           backref='user', lazy=True)


# ─────────────────────────────────────────────
# 2. DatabaseConnection
# ─────────────────────────────────────────────
class DatabaseConnection(db.Model):
    id         = db.Column(db.Integer, primary_key=True)
    user_id    = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    name       = db.Column(db.String(100), nullable=False)
    db_type    = db.Column(db.String(20),  nullable=False)   # mysql | postgresql
    host       = db.Column(db.String(255), nullable=False)
    port       = db.Column(db.Integer,     nullable=False)
    database   = db.Column(db.String(100), nullable=False)
    username   = db.Column(db.String(100), nullable=False)
    _password  = db.Column('password', db.String(512), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_active  = db.Column(db.Boolean,  default=False)
    via_bridge = db.Column(db.Boolean,  default=False, nullable=False)

    @property
    def password(self):
        """Plaintext password, decrypted on read. Never serialise this."""
        return decrypt_secret(self._password)

    @password.setter
    def password(self, value):
        self._password = encrypt_secret(value)

    shared_with = db.relationship('SharedConnection', backref='connection', lazy=True,
                                  cascade='all, delete-orphan')


# ─────────────────────────────────────────────
# 3. QueryHistory
# ─────────────────────────────────────────────
class QueryHistory(db.Model):
    id               = db.Column(db.Integer, primary_key=True)
    user_id          = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    connection_id    = db.Column(db.Integer, db.ForeignKey('database_connection.id'), nullable=True)
    natural_language = db.Column(db.Text, nullable=False)
    generated_sql    = db.Column(db.Text, nullable=True)
    optimized_sql    = db.Column(db.Text, nullable=True)
    explanation      = db.Column(db.Text, nullable=True)
    status           = db.Column(db.String(20), default='pending')  # success | error | pending
    error_message    = db.Column(db.Text,  nullable=True)
    execution_time   = db.Column(db.Float, nullable=True)
    row_count        = db.Column(db.Integer, nullable=True)
    created_at       = db.Column(db.DateTime, default=datetime.utcnow)

    # NOTE: backref must not be named 'query' - that shadows Model.query.
    bookmarks = db.relationship('QueryBookmark', backref='history', lazy=True,
                                cascade='all, delete-orphan')
    tag_links = db.relationship('QueryTagLink',  backref='history', lazy=True,
                                cascade='all, delete-orphan')


# ─────────────────────────────────────────────
# 4. AuditLog
# ─────────────────────────────────────────────
class AuditLog(db.Model):
    id         = db.Column(db.Integer, primary_key=True)
    user_id    = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    action     = db.Column(db.String(100), nullable=False)
    details    = db.Column(db.Text, nullable=True)
    ip_address = db.Column(db.String(50), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


# ─────────────────────────────────────────────
# 5. SavedQuery  — save favourite / reusable queries
# ─────────────────────────────────────────────
class SavedQuery(db.Model):
    id               = db.Column(db.Integer, primary_key=True)
    user_id          = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    connection_id    = db.Column(db.Integer, db.ForeignKey('database_connection.id'), nullable=True)
    title            = db.Column(db.String(200), nullable=False)
    description      = db.Column(db.Text, nullable=True)
    natural_language = db.Column(db.Text, nullable=True)
    sql              = db.Column(db.Text, nullable=False)
    is_public        = db.Column(db.Boolean, default=False)   # visible to all users
    created_at       = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at       = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


# ─────────────────────────────────────────────
# 6. QueryBookmark  — bookmark a specific history entry
# ─────────────────────────────────────────────
class QueryBookmark(db.Model):
    id         = db.Column(db.Integer, primary_key=True)
    user_id    = db.Column(db.Integer, db.ForeignKey('user.id'),      nullable=False)
    query_id   = db.Column(db.Integer, db.ForeignKey('query_history.id'), nullable=False)
    note       = db.Column(db.String(300), nullable=True)   # optional personal note
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (db.UniqueConstraint('user_id', 'query_id', name='uq_bookmark'),)


# ─────────────────────────────────────────────
# 7. UserSettings  — per-user preferences
# ─────────────────────────────────────────────
class UserSettings(db.Model):
    id                  = db.Column(db.Integer, primary_key=True)
    user_id             = db.Column(db.Integer, db.ForeignKey('user.id'), unique=True, nullable=False)
    default_model       = db.Column(db.String(60),  default='gemini-2.5-flash')
    default_chart_type  = db.Column(db.String(20),  default='bar')
    rows_per_page       = db.Column(db.Integer,     default=20)
    theme               = db.Column(db.String(10),  default='dark')   # dark | light
    show_sql_by_default = db.Column(db.Boolean,     default=True)
    auto_optimize       = db.Column(db.Boolean,     default=True)
    updated_at          = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


# ─────────────────────────────────────────────
# 8. SharedConnection  — share a DB connection with another user
# ─────────────────────────────────────────────
class SharedConnection(db.Model):
    id            = db.Column(db.Integer, primary_key=True)
    connection_id = db.Column(db.Integer, db.ForeignKey('database_connection.id'), nullable=False)
    owner_id      = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    shared_with_id= db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    permission    = db.Column(db.String(10), default='read')   # read | write
    created_at    = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (db.UniqueConstraint('connection_id', 'shared_with_id', name='uq_shared'),)


# ─────────────────────────────────────────────
# 9. QueryTag  — label/category created by a user
# ─────────────────────────────────────────────
class QueryTag(db.Model):
    id         = db.Column(db.Integer, primary_key=True)
    user_id    = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    name       = db.Column(db.String(60),  nullable=False)
    color      = db.Column(db.String(7),   default='#6366f1')   # hex colour
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    links = db.relationship('QueryTagLink', backref='tag', lazy=True,
                            cascade='all, delete-orphan')
    __table_args__ = (db.UniqueConstraint('user_id', 'name', name='uq_tag_name'),)


# ─────────────────────────────────────────────
# 10. QueryTagLink  — many-to-many: QueryHistory <-> QueryTag
# ─────────────────────────────────────────────
class QueryTagLink(db.Model):
    id         = db.Column(db.Integer, primary_key=True)
    query_id   = db.Column(db.Integer, db.ForeignKey('query_history.id'), nullable=False)
    tag_id     = db.Column(db.Integer, db.ForeignKey('query_tag.id'),     nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (db.UniqueConstraint('query_id', 'tag_id', name='uq_tag_link'),)


# ─────────────────────────────────────────────
# 11. BridgeAgent  — per-user local DB relay agent
# ─────────────────────────────────────────────
class BridgeAgent(db.Model):
    id           = db.Column(db.Integer, primary_key=True)
    user_id      = db.Column(db.Integer, db.ForeignKey('user.id'), unique=True, nullable=False)
    token_hash   = db.Column(db.String(64), unique=True, nullable=False)
    device_name  = db.Column(db.String(120), nullable=True)
    last_seen_at = db.Column(db.DateTime, nullable=True)
    created_at   = db.Column(db.DateTime, default=datetime.utcnow)

    jobs = db.relationship('BridgeJob', backref='agent', lazy=True,
                           cascade='all, delete-orphan')


# ─────────────────────────────────────────────
# 12. BridgeJob  — queued DB operation for a BridgeAgent
# ─────────────────────────────────────────────
class BridgeJob(db.Model):
    id           = db.Column(db.Integer, primary_key=True)
    agent_id     = db.Column(db.Integer, db.ForeignKey('bridge_agent.id'), nullable=False)
    action       = db.Column(db.String(20), nullable=False)   # test | schema | preview | execute
    payload_json = db.Column(db.Text, nullable=False)
    status       = db.Column(db.String(20), default='pending', nullable=False)  # pending | running | done | error
    result_json  = db.Column(db.Text, nullable=True)
    created_at   = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at   = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

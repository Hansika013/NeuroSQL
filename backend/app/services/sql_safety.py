"""Lightweight SQL classification used to decide what needs confirmation.

The previous check was ``any(kw in sql.upper() for kw in KEYWORDS)``, which is a
substring test: ``SELECT created_at FROM orders`` contains "CREATE", so ordinary
read-only queries kept tripping the "this query modifies data" confirmation.
This module looks at the leading keyword of each statement instead.
"""
import re

READ_ONLY = {'SELECT', 'WITH', 'SHOW', 'DESCRIBE', 'DESC', 'EXPLAIN', 'ANALYZE'}

WRITE = {'INSERT', 'UPDATE', 'DELETE', 'REPLACE', 'MERGE', 'UPSERT'}

SCHEMA = {'CREATE', 'ALTER', 'DROP', 'TRUNCATE', 'RENAME', 'GRANT', 'REVOKE'}

# Things we refuse outright, confirmed or not.
FORBIDDEN = (
    (r'\bDROP\s+DATABASE\b', 'DROP DATABASE is not allowed'),
    (r'\bDROP\s+SCHEMA\b', 'DROP SCHEMA is not allowed'),
    (r'\bGRANT\s+ALL\b', 'GRANT ALL is not allowed'),
)

_LINE_COMMENT = re.compile(r'--[^\n]*')
_HASH_COMMENT = re.compile(r'#[^\n]*')
_BLOCK_COMMENT = re.compile(r'/\*.*?\*/', re.S)
_STRING = re.compile(r"'(?:''|\\.|[^'])*'|\"(?:\"\"|\\.|[^\"])*\"", re.S)


def strip_noise(sql: str) -> str:
    """Remove comments and string literals so keywords inside them don't count."""
    sql = _BLOCK_COMMENT.sub(' ', sql or '')
    sql = _LINE_COMMENT.sub(' ', sql)
    sql = _HASH_COMMENT.sub(' ', sql)
    sql = _STRING.sub("''", sql)
    return sql


def split_statements(sql: str) -> list:
    return [s.strip() for s in strip_noise(sql).split(';') if s.strip()]


def leading_keywords(sql: str) -> list:
    """The first keyword of each statement, upper-cased."""
    keywords = []
    for statement in split_statements(sql):
        match = re.match(r'\(*\s*([A-Za-z_]+)', statement)
        if match:
            keywords.append(match.group(1).upper())
    return keywords


def classify(sql: str) -> str:
    """'read' | 'write' | 'schema' | 'unknown'."""
    keywords = leading_keywords(sql)
    if not keywords:
        return 'unknown'
    if any(k in SCHEMA for k in keywords):
        return 'schema'
    if any(k in WRITE for k in keywords):
        return 'write'
    if all(k in READ_ONLY for k in keywords):
        return 'read'
    return 'unknown'


def is_read_only(sql: str) -> bool:
    return classify(sql) == 'read'


def needs_confirmation(sql: str) -> bool:
    return classify(sql) in ('write', 'schema', 'unknown')


def forbidden_reason(sql: str):
    """Return a reason string if the statement must never run, else None."""
    cleaned = strip_noise(sql).upper()
    for pattern, reason in FORBIDDEN:
        if re.search(pattern, cleaned):
            return reason
    return None


def risk_notes(sql: str) -> list:
    """Warnings worth showing on the confirmation dialog (not hard blocks)."""
    notes = []
    for statement in split_statements(sql):
        head = re.match(r'\s*([A-Za-z_]+)', statement)
        if not head:
            continue
        verb = head.group(1).upper()
        if verb in ('DELETE', 'UPDATE') and not re.search(r'\bWHERE\b', statement, re.I):
            notes.append(f'{verb} has no WHERE clause - it affects every row in the table.')
        if verb == 'TRUNCATE':
            notes.append('TRUNCATE removes every row and cannot be rolled back.')
        if verb == 'DROP':
            notes.append('DROP permanently removes the object and its data.')
    return notes

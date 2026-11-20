"""Offline demo engine: turns common questions into SQL without any AI.

Used automatically when GEMINI_API_KEY is not set, so the app can be tried
end-to-end with no API key. It is deliberately simple and read-only:

1. A small library of answers for the bundled Sample Store (only used when the
   connected database actually has those tables and columns).
2. Generic patterns that work on any database, matched against its real
   schema: "show 10 rows from X", "how many X", "X by Y", "top 5 X by Y",
   "average / total / max / min Y (in X)".

Anything it cannot map to SQL returns a helpful message with example
questions for the connected schema instead of guessing.
"""
import re
from typing import Any, Dict, List, Optional

DEMO_MODEL_NAME = 'demo (offline)'

NUMERIC_TYPES = ('INT', 'REAL', 'NUMERIC', 'DECIMAL', 'FLOAT', 'DOUBLE', 'MONEY', 'NUMBER')

WORD_NUMBERS = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6,
                'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10, 'twenty': 20}


# ─────────────────────────────────────────────
# Sample Store library
# ─────────────────────────────────────────────
# Each entry: all keyword groups must match (any word within a group).
# `needs` lists table.column pairs that must exist in the connected schema.
SAMPLE_LIBRARY = [
    {
        'groups': [('never',), ('customer',)],
        'needs': ['customers.id', 'customers.name', 'orders.customer_id'],
        'sql': 'SELECT c.name, c.email\nFROM customers c\nLEFT JOIN orders o ON o.customer_id = c.id\nWHERE o.id IS NULL',
        'summary': 'Lists customers who have no orders at all.',
        'steps': ['Left-join customers to their orders', 'Keep only customers with no matching order'],
    },
    {
        'groups': [('never',), ('product',)],
        'needs': ['products.id', 'products.name', 'order_items.product_id'],
        'sql': 'SELECT p.name, p.price\nFROM products p\nLEFT JOIN order_items oi ON oi.product_id = p.id\nWHERE oi.id IS NULL',
        'summary': 'Lists products that have never appeared in an order.',
        'steps': ['Left-join products to order lines', 'Keep only products with no order line'],
    },
    {
        'groups': [('category',), ('revenue', 'sales', 'sold', 'earn', 'income')],
        'needs': ['products.category', 'order_items.quantity', 'order_items.unit_price'],
        'sql': 'SELECT p.category,\n       ROUND(SUM(oi.quantity * oi.unit_price), 2) AS revenue\nFROM order_items oi\nJOIN products p ON p.id = oi.product_id\nGROUP BY p.category\nORDER BY revenue DESC',
        'summary': 'Adds up quantity × unit price for every order line and totals it per product category.',
        'steps': ['Join order lines to products to get each line\'s category',
                  'Multiply quantity by unit price', 'Sum per category, highest first'],
    },
    {
        'groups': [('country',), ('average', 'avg', 'mean')],
        'needs': ['customers.country', 'orders.total'],
        'sql': 'SELECT c.country, ROUND(AVG(o.total), 2) AS avg_order\nFROM orders o\nJOIN customers c ON c.id = o.customer_id\nGROUP BY c.country\nORDER BY avg_order DESC',
        'summary': 'Calculates the average order value for customers in each country.',
        'steps': ['Join orders to customers to get the country', 'Average the order totals per country', 'Sort from highest to lowest'],
    },
    {
        'groups': [('country',), ('revenue', 'sales', 'total', 'spend', 'spent')],
        'needs': ['customers.country', 'orders.total'],
        'sql': 'SELECT c.country, ROUND(SUM(o.total), 2) AS revenue\nFROM orders o\nJOIN customers c ON c.id = o.customer_id\nGROUP BY c.country\nORDER BY revenue DESC',
        'summary': 'Totals order revenue for each customer country.',
        'steps': ['Join orders to customers to get the country', 'Sum order totals per country', 'Sort from highest to lowest'],
    },
    {
        'groups': [('customer', 'customers', 'client', 'buyer'), ('top', 'best', 'most', 'biggest', 'highest', 'spend', 'spent', 'value', 'revenue')],
        'needs': ['customers.name', 'orders.total', 'orders.customer_id'],
        'sql': 'SELECT c.name, ROUND(SUM(o.total), 2) AS revenue\nFROM customers c\nJOIN orders o ON o.customer_id = c.id\nGROUP BY c.id\nORDER BY revenue DESC\nLIMIT {n}',
        'default_n': 5,
        'summary': 'Ranks customers by the total value of all their orders.',
        'steps': ['Join customers to their orders', 'Sum each customer\'s order totals', 'Keep the highest {n}'],
    },
    {
        'groups': [('best-selling', 'best selling', 'bestselling', 'most sold', 'popular', 'top selling', 'units')],
        'needs': ['products.name', 'order_items.quantity'],
        'sql': 'SELECT p.name, SUM(oi.quantity) AS units_sold\nFROM order_items oi\nJOIN products p ON p.id = oi.product_id\nGROUP BY p.id\nORDER BY units_sold DESC\nLIMIT {n}',
        'default_n': 5,
        'summary': 'Ranks products by how many units have been ordered.',
        'steps': ['Join order lines to products', 'Sum quantities per product', 'Keep the top {n}'],
    },
    {
        'groups': [('stock', 'inventory', 'running low', 'low on')],
        'needs': ['products.name', 'products.stock'],
        'sql': 'SELECT name, stock\nFROM products\nORDER BY stock ASC\nLIMIT {n}',
        'default_n': 5,
        'summary': 'Shows the products with the least stock left.',
        'steps': ['Sort products by stock, lowest first', 'Keep the first {n}'],
    },
    {
        'groups': [('expensive', 'priciest', 'highest price')],
        'needs': ['products.name', 'products.price', 'products.category'],
        'sql': 'SELECT category, name, MAX(price) AS price\nFROM products\nGROUP BY category\nORDER BY price DESC',
        'summary': 'Finds the most expensive product in each category.',
        'steps': ['Group products by category', 'Pick the highest price in each group'],
    },
    {
        'groups': [('items per order', 'items in each order', 'basket', 'items per basket')],
        'needs': ['order_items.order_id', 'order_items.quantity'],
        'sql': 'SELECT ROUND(AVG(n), 2) AS avg_items_per_order\nFROM (SELECT order_id, SUM(quantity) AS n\n      FROM order_items GROUP BY order_id)',
        'summary': 'Calculates how many items an order contains on average.',
        'steps': ['Sum item quantities per order', 'Average those sums across all orders'],
    },
    {
        'groups': [('month', 'monthly', 'per month', 'each month')],
        'needs': ['orders.order_date'],
        'sql': "SELECT strftime('%Y-%m', order_date) AS month, COUNT(*) AS orders,\n       ROUND(SUM(total), 2) AS revenue\nFROM orders\nGROUP BY month\nORDER BY month",
        'sqlite_only': True,
        'summary': 'Counts orders and totals revenue for each calendar month.',
        'steps': ['Turn each order date into a year-month', 'Count orders and sum totals per month', 'Sort by month'],
    },
    {
        'groups': [('total revenue', 'total sales', 'overall revenue', 'how much revenue', 'how much money')],
        'needs': ['orders.total'],
        'sql': 'SELECT ROUND(SUM(total), 2) AS total_revenue, COUNT(*) AS orders\nFROM orders',
        'summary': 'Adds up the value of every order.',
        'steps': ['Sum the total of all orders', 'Count how many orders there are'],
    },
]


# ─────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────
def _norm(text: str) -> str:
    return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9_%\- ]', ' ', text.lower())).strip()


def _variants(name: str) -> List[str]:
    """Ways a table/column name may appear in a question."""
    base = name.lower()
    spaced = base.replace('_', ' ')
    out = {base, spaced}
    for w in (base, spaced):
        if w.endswith('ies'):
            out.add(w[:-3] + 'y')
        elif w.endswith('s'):
            out.add(w[:-1])
        else:
            out.add(w + 's')
            if w.endswith('y'):
                out.add(w[:-1] + 'ies')
    return sorted(out, key=len, reverse=True)


def _mentions(q: str, name: str) -> Optional[int]:
    """Position of the first mention of `name` in the question, or None."""
    for v in _variants(name):
        m = re.search(r'(?<![a-z0-9_])' + re.escape(v) + r'(?![a-z0-9_])', q)
        if m:
            return m.start()
    return None


def _number(q: str, default: int) -> int:
    m = re.search(r'\b(?:top|first|last|show|list|limit|bottom|cheapest|highest|lowest|largest|smallest|biggest|fewest)\s+(\d{1,4}|' + '|'.join(WORD_NUMBERS) + r')\b', q) \
        or re.search(r'\b(\d{1,4})\s+(?:rows|records|entries|items|results)\b', q)
    if not m:
        return default
    tok = m.group(1)
    n = int(tok) if tok.isdigit() else WORD_NUMBERS.get(tok, default)
    return max(1, min(n, 1000))


def _is_numeric(col: Dict[str, Any]) -> bool:
    return any(t in str(col.get('type', '')).upper() for t in NUMERIC_TYPES)


def _has(schema: Dict[str, Any], ref: str) -> bool:
    table, col = ref.split('.')
    info = schema.get(table)
    return bool(info) and any(c['name'] == col for c in info.get('columns', []))


def _quote(name: str, db_type: str) -> str:
    if re.match(r'^[A-Za-z_][A-Za-z0-9_]*$', name):
        return name
    return f'`{name}`' if db_type == 'mysql' else f'"{name}"'


def _find_table(q: str, schema: Dict[str, Any]) -> Optional[str]:
    hits = [(pos, -len(t), t) for t in schema if (pos := _mentions(q, t)) is not None]
    return min(hits)[2] if hits else None


def _find_column(q: str, table_info: Dict[str, Any], after: int = 0,
                 numeric: Optional[bool] = None, exclude=()) -> Optional[str]:
    hits = []
    for c in table_info.get('columns', []):
        if c['name'] in exclude:
            continue
        if numeric is not None and _is_numeric(c) != numeric:
            continue
        pos = _mentions(q[after:], c['name'])
        if pos is not None:
            hits.append((pos, -len(c['name']), c['name']))
    return min(hits)[2] if hits else None


def _result(sql, summary, steps, tables):
    return {'success': True, 'sql': sql, 'model_used': DEMO_MODEL_NAME,
            'explanation': {'summary': summary, 'steps': steps, 'tables_used': tables}}


# ─────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────
def generate_demo_sql(question: str, schema: Dict[str, Any], db_type: str) -> Dict[str, Any]:
    q = _norm(question)
    if not schema:
        return {'success': False, 'error': 'Could not read the database schema.'}

    # Never answer a request to change data with a SELECT - say so instead.
    if re.match(r'^(please\s+)?(delete|remove|drop|truncate|update|insert|add|create|alter|rename|change|set|modify|grant|revoke)\b', q):
        return {'success': False,
                'error': ('Demo mode is read-only, so it cannot change data or tables. '
                          'Add a GEMINI_API_KEY to backend/.env to run changes (each one asks for your confirmation first).'),
                'examples': demo_examples(schema, db_type)}

    # 1. Sample Store library (only if this database really has those columns).
    for entry in SAMPLE_LIBRARY:
        if entry.get('sqlite_only') and db_type != 'sqlite':
            continue
        if not all(_has(schema, ref) for ref in entry['needs']):
            continue
        if all(any(k in q for k in group) for group in entry['groups']):
            n = _number(q, entry.get('default_n', 10))
            tables = sorted({ref.split('.')[0] for ref in entry['needs']})
            return _result(entry['sql'].format(n=n), entry['summary'],
                           [s.format(n=n) for s in entry['steps']], tables)

    # 2. Generic patterns on the real schema.
    table = _find_table(q, schema)
    if not table:
        return _unsupported(schema)
    info = schema[table]
    t = _quote(table, db_type)
    tpos = _mentions(q, table) or 0

    agg = re.search(r'\b(average|avg|mean|total|sum|maximum|max|highest|minimum|min|lowest)\b', q)
    if agg and not re.search(r'\b(top|by|per|each)\b', q):
        col = _find_column(q, info, numeric=True)
        if col:
            fn = {'average': 'AVG', 'avg': 'AVG', 'mean': 'AVG', 'total': 'SUM', 'sum': 'SUM',
                  'maximum': 'MAX', 'max': 'MAX', 'highest': 'MAX',
                  'minimum': 'MIN', 'min': 'MIN', 'lowest': 'MIN'}[agg.group(1)]
            alias = f'{fn.lower()}_{col}'
            expr = f'ROUND(AVG({_quote(col, db_type)}), 2)' if fn == 'AVG' else f'{fn}({_quote(col, db_type)})'
            return _result(f'SELECT {expr} AS {alias}\nFROM {t}',
                           f'Calculates the {agg.group(1)} {col.replace("_", " ")} across all {table}.',
                           [f'Read every row of {table}', f'Apply {fn} to {col}'], [table])

    if re.search(r'\b(how many|count|number of)\b', q) and not re.search(r'\b(by|per|each)\b', q):
        return _result(f'SELECT COUNT(*) AS {table}_count\nFROM {t}',
                       f'Counts the rows in {table}.', [f'Count every row in {table}'], [table])

    top = re.search(r'\b(top|highest|largest|biggest|most|bottom|lowest|smallest|least|cheapest|fewest)\b', q)
    by = re.search(r'\b(?:by|per|for each|each|grouped by|group by)\b', q)
    if top and by:
        col = _find_column(q, info, after=by.end(), numeric=True) or _find_column(q, info, numeric=True)
        if col:
            n = _number(q, 5)
            order = 'ASC' if top.group(1) in ('bottom', 'lowest', 'smallest', 'least', 'cheapest', 'fewest') else 'DESC'
            return _result(f'SELECT *\nFROM {t}\nORDER BY {_quote(col, db_type)} {order}\nLIMIT {n}',
                           f'Shows the {n} {table} with the {"lowest" if order == "ASC" else "highest"} {col.replace("_", " ")}.',
                           [f'Sort {table} by {col} {"ascending" if order == "ASC" else "descending"}', f'Keep the first {n}'],
                           [table])

    if by:
        col = _find_column(q, info, after=by.end(), exclude=[p for p in info.get('primary_keys', [])])
        if col:
            c = _quote(col, db_type)
            return _result(f'SELECT {c}, COUNT(*) AS {table}_count\nFROM {t}\nGROUP BY {c}\nORDER BY {table}_count DESC',
                           f'Counts {table} for each {col.replace("_", " ")}.',
                           [f'Group {table} by {col}', 'Count the rows in each group', 'Sort by the count, highest first'],
                           [table])

    n = _number(q, 10)
    return _result(f'SELECT *\nFROM {t}\nLIMIT {n}', f'Shows the first {n} rows of {table}.',
                   [f'Read {table}', f'Return the first {n} rows'], [table])


def demo_examples(schema: Dict[str, Any], db_type: str = 'sqlite', limit: int = 6) -> List[str]:
    """Example questions the demo engine can answer for this schema."""
    out = []
    if all(_has(schema, r) for r in ('customers.name', 'orders.total', 'orders.customer_id')):
        out += ['Top 5 customers by total order value', 'Revenue by product category',
                'Average order value by country', 'Products running low on stock']
    for table, info in list(schema.items())[:3]:
        cols = info.get('columns', [])
        num = next((c['name'] for c in cols if _is_numeric(c) and c['name'] not in info.get('primary_keys', [])), None)
        txt = next((c['name'] for c in cols if not _is_numeric(c)), None)
        out.append(f'Show 10 rows from {table}')
        out.append(f'How many {table} are there?')
        if txt:
            out.append(f'{table} by {txt}'.capitalize())
        if num:
            out.append(f'Top 5 {table} by {num}')
    seen, uniq = set(), []
    for e in out:
        if e.lower() not in seen:
            seen.add(e.lower()); uniq.append(e)
    return uniq[:limit]


def _unsupported(schema):
    ex = demo_examples(schema)
    return {'success': False,
            'error': ('Demo mode could not match that question to a table in this database. '
                      'Demo mode understands simple questions without AI. Try: '
                      + '; '.join(f'"{e}"' for e in ex[:4])
                      + '. Add a GEMINI_API_KEY to backend/.env for full natural-language querying.'),
            'examples': ex}

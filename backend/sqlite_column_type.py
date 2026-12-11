"""Convert a plain SQLite text column without replacing its parent table."""

import re
import sqlite3
from uuid import uuid4

from .keywords import TABLE_NAME, resolve_table, result_plan
from .request_validation import RequestClarification
from .sql_tools import quote_identifier, tokens


_ALTER = re.compile(rf"ALTER\s+TABLE\s+({TABLE_NAME})\s+ALTER\s+COLUMN\s+({TABLE_NAME})\s+TYPE\s+INT(?:EGER)?", re.I)
_CHANGE = re.compile(
    rf"(?:change|convert)\s+(?:the\s+)?({TABLE_NAME})(?:\s+(?:column|attribute|field))?"
    rf"(?:\s+(?:in|on|of)\s+({TABLE_NAME}))?\s+(?:to|as)\s+(?:an?\s+)?INT(?:EGER)?(?:\s+instead)?", re.I,
)
_RECREATE = re.compile(
    rf"recreate\s+(?:the\s+)?({TABLE_NAME})\s+table\s+with\s+({TABLE_NAME})\s+as\s+(?:an?\s+)?INT(?:EGER)?", re.I,
)


def _identifier(value):
    if value[0] in '"`[':
        quote = value[0]
        return value[1:-1].replace(quote * 2, quote)
    return value


def parse(sql):
    match = _ALTER.fullmatch(sql.strip().removesuffix(';').rstrip())
    return tuple(map(_identifier, match.groups())) if match else None


def request_plan(question, tables, selected_table, context_tables):
    text = question.strip().rstrip('?.!')
    recreate = _RECREATE.fullmatch(text)
    change = _CHANGE.fullmatch(text)
    if recreate:
        table, column = recreate.groups()
    elif change:
        column, table = change.groups()
    else:
        return None
    if table:
        table = resolve_table(table, tables)
    else:
        candidates = context_tables or tables
        if selected_table and context_tables and selected_table not in context_tables:
            raise RequestClarification('The selected table changed. Name the table whose column you want to convert.')
        table = selected_table or (candidates[0] if len(candidates) == 1 else None)
        if table is None:
            raise RequestClarification('Name the table whose column you want to convert to INTEGER.')
    column = _identifier(column)
    return result_plan(f'ALTER TABLE {quote_identifier(table)} ALTER COLUMN {quote_identifier(column)} TYPE INTEGER',
                       f'Convert {table}.{column} from TEXT to INTEGER in one transaction.', 'text')


def _plain_text_column(definition, column):
    """Allow exactly TEXT or TEXT DEFAULT NULL, without losing column clauses."""
    depth, entry = 0, []
    for kind, value, *_ in tokens(definition):
        if kind == 'symbol' and value == '(':
            depth += 1
        elif kind == 'symbol' and value == ')':
            depth -= 1
        if depth == 0 or (depth == 1 and kind == 'symbol' and value == ','):
            if entry and _identifier(entry[0]).lower() == column.lower():
                return [word.upper() for word in entry[1:]] in (['TEXT'], ['TEXT', 'DEFAULT', 'NULL'])
            entry = []
        elif depth == 1 and not (kind == 'symbol' and value == '('):
            entry.append(value)
        elif entry:
            entry.append(value)
    return False


def details(connection, conversion):
    table, column = conversion
    record = connection.execute("""SELECT name FROM pragma_table_list
        WHERE schema='main' AND type='table' AND name=? COLLATE NOCASE AND substr(name,1,7)<>'sqlite_'""",
                                (table,)).fetchone()
    if record is None:
        raise ValueError('The selected SQLite table is unavailable.')
    return {'kind': 'DDL', 'operation': 'ALTER', 'has_aggregation': False,
            'targets': [{'table_name': record['name'], 'access_type': 'define'}]}


def execute(connection, sql, conversion):
    if not connection.in_transaction:
        raise RuntimeError('SQLite column conversion requires a write transaction.')
    table, column = map(quote_identifier, conversion)
    definition = connection.execute("SELECT sql FROM sqlite_schema WHERE type='table' AND name=? COLLATE NOCASE",
                                    (conversion[0],)).fetchone()[0]
    columns = list(connection.execute(f'PRAGMA table_xinfo({table})'))
    existing = next((entry for entry in columns if entry['name'].lower() == conversion[1].lower()), None)
    if existing is None:
        raise ValueError('The selected column is unavailable.')
    if existing['type'].upper() == 'INTEGER':
        raise ValueError('This column is already declared as INTEGER.')
    if existing != columns[-1] or existing['pk'] or existing['hidden'] or not _plain_text_column(definition, conversion[1]):
        raise ValueError('Data Genie can convert only the last plain TEXT column to INTEGER. This column needs a custom migration.')
    if connection.execute("SELECT 1 FROM sqlite_schema WHERE type='trigger' AND tbl_name=? COLLATE NOCASE",
                          (conversion[0],)).fetchone():
        raise ValueError('This table has triggers. Use a reviewed migration to change the column type.')
    if connection.execute(f"""SELECT 1 FROM {table} WHERE {column} IS NOT NULL AND
        (typeof({column}) <> 'text' OR CAST(CAST({column} AS INTEGER) AS TEXT) <> {column} COLLATE BINARY)
        LIMIT 1""").fetchone():
        raise ValueError('Every value other than NULL must be in plain 64-bit integer format. Values such as 001, 1.5, blanks, and numbers out of range need review first.')
    scratch = quote_identifier('_genie_integer_' + uuid4().hex)
    default = ' DEFAULT NULL' if existing['dflt_value'] is not None else ''
    connection.execute(f'ALTER TABLE {table} ADD COLUMN {scratch} INTEGER{default}')
    changes = connection.execute(f'UPDATE {table} SET {scratch}=CAST({column} AS INTEGER) WHERE {column} IS NOT NULL').rowcount
    try:
        connection.execute(f'ALTER TABLE {table} DROP COLUMN {column}')
        connection.execute(f'ALTER TABLE {table} RENAME COLUMN {scratch} TO {column}')
        if connection.execute('PRAGMA foreign_key_check').fetchone():
            raise ValueError('Foreign-key validation failed. Review the database relationships before changing this column.')
    except sqlite3.OperationalError as exc:
        # SQLite refuses DROP COLUMN when another schema object needs the old column.
        if str(exc) == 'interrupted':
            raise
        raise ValueError('Other database objects may depend on this column. Use a reviewed migration to change its type.') from exc
    return {'rows': [], 'changes': changes, 'executed_sql': sql, 'sql': sql, 'truncated': False}

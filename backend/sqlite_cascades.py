"""Count actual SQLite cascades without storing any of the affected rows."""

from contextlib import contextmanager
from uuid import uuid4

from .sql_tools import quote_identifier


def targets(connection, details):
    deletes = details.get('delete_tables', [])
    parents = {item['table_name'].lower() for item in details['targets'] if item['access_type'] != 'read'}
    return [name for name in deletes if any(
        parent.lower() in parents for (parent,) in connection.execute(
            '''SELECT "table" FROM pragma_foreign_key_list(?) WHERE on_delete='CASCADE' ''', (name,)))]


@contextmanager
def track(connection, tables):
    counts = dict.fromkeys(tables, 0)
    if not tables:
        yield counts
        return

    name = '_genie_cascade_' + uuid4().hex
    triggers = []

    def record(index):
        counts[tables[index]] += 1

    connection.create_function(name, 1, record)
    try:
        for index, table in enumerate(tables):
            trigger = quote_identifier(f'{name}_{index}')
            connection.execute(f'CREATE TEMP TRIGGER {trigger} AFTER DELETE ON main.{quote_identifier(table)} '
                               f'BEGIN SELECT {name}({index}); END')
            triggers.append(trigger)
        yield counts
    finally:
        for trigger in triggers:
            connection.execute(f'DROP TRIGGER IF EXISTS temp.{trigger}')


def affected(connection, details, counts):
    if not counts:
        return []
    counts = counts.copy()
    if details['operation'] == 'DELETE':
        # SQLite reports the direct DELETE separately from its FK actions.
        direct = details['delete_tables'][0]
        if direct in counts:
            counts[direct] -= connection.execute('SELECT changes()').fetchone()[0]
    return [{'table': table, 'rows': rows} for table, rows in sorted(counts.items()) if rows > 0]

"""Application services shared by the CLI and HTTP interface.

Repository records describe sessions and outcomes. User table rows stay in their
own SQLite files. A session's database path never changes.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from collections import OrderedDict
from copy import deepcopy
from functools import wraps
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import uuid

from . import keywords
from . import preview_guard
from . import sqlite_cascades
from . import sqlite_column_type
from . import sqlite_undo
from . import postgres_execution
from . import gemini_provider
from .request_validation import RequestClarification, validate_request, awaiting_answer
from .request_context import contextual_read, recovery_choices
from .conversation import followup_plan, query_scope, conversation_context, describe_read, pending_task
from . import settings
from .connections import PostgresConnector, connection_config, CredentialVault, ConnectionFailure
from .database_files import create_database_file, database_filename
from .repository import Repository, RepositoryError
from .workspaces import WorkspaceStore, AUTHORIZATION_LOCK
from .access_control import session_access, authorize_sql, sqlite_permissions
from .sql_tools import execute, quote_identifier, row_dict, statement_details, validate_sql


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = settings.data_directory() / "genie_demo.sqlite3"
REPOSITORY_PATH = settings.data_directory() / "data_genie_repository.sqlite3"
UPLOAD_DIRECTORY = settings.data_directory() / "uploads"
DATABASE_DIRECTORY = settings.data_directory() / "databases"
SHOP_DB_PATH = settings.data_directory() / "shop_sample.sqlite3"
MAX_DATABASE_BYTES = 25 * 1024 * 1024
SQLITE_QUERY_TIMEOUT = 5
# Fallbacks support low-level helpers in tests and scripts without a session.
ACTIVE_DB_PATH = DEFAULT_DB_PATH
ACTIVE_DB_NAME = "sales_db.sqlite3"
KeywordError = keywords.KeywordError

_session = ContextVar("data_genie_session", default=None)
_database_override = ContextVar("data_genie_database_override", default=None)
_connector = ContextVar("data_genie_connector", default=None)
_state_lock = threading.RLock()
_repositories = {}
_database_locks = {}
_metadata_cache_lock = threading.RLock()
_sqlite_details_cache = OrderedDict()
_sqlite_sync_cache = OrderedDict()
SQLITE_METADATA_CACHE_ENTRIES = 128


def _sqlite_file_signature(path):
    """Observe both rollback-journal and WAL commits, including file replacement."""
    values = []
    for candidate in (Path(path), Path(str(path) + '-wal'), Path(str(path) + '-journal')):
        try:
            stat = candidate.stat()
            values.append((stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
        except FileNotFoundError:
            values.append(None)
    return tuple(values)


def _metadata_cached(cache, key):
    with _metadata_cache_lock:
        if key not in cache:
            return None
        cache.move_to_end(key)
        return deepcopy(cache[key])


def _cache_metadata(cache, key, value):
    with _metadata_cache_lock:
        cache[key] = deepcopy(value)
        cache.move_to_end(key)
        while len(cache) > SQLITE_METADATA_CACHE_ENTRIES:
            cache.popitem(last=False)


class Conn(sqlite3.Connection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._deadline = time.monotonic() + SQLITE_QUERY_TIMEOUT
        self.set_progress_handler(lambda: int(time.monotonic() > self._deadline), 10000)

    def execute(self, *args, **kwargs):
        self._deadline = time.monotonic() + SQLITE_QUERY_TIMEOUT
        return super().execute(*args, **kwargs)

    def __exit__(self, *exc):
        try:
            result = super().__exit__(*exc)
        finally:
            self.close()
        if isinstance(exc[1], sqlite3.OperationalError) and str(exc[1]) == "interrupted":
            raise ValueError("The SQLite query timed out. Try a smaller request.") from None
        return result


def get_repository():
    path = Path(REPOSITORY_PATH).expanduser().resolve()
    with _state_lock:
        if path not in _repositories:
            _repositories[path] = Repository(path)
        return _repositories[path]


def _path():
    current = _session.get()
    return Path(_database_override.get() or (current["path"] if current else ACTIVE_DB_PATH)).resolve()


def _lock(path):
    with _state_lock:
        return _database_locks.setdefault(str(Path(path).resolve()), threading.RLock())


def db(readonly=False):
    if _connector.get() is not None:
        raise ValueError("This operation requires a local SQLite file.")
    path = _path()
    if readonly:
        connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, factory=Conn, timeout=10)
    else:
        connection = sqlite3.connect(path, factory=Conn, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    if readonly:
        _protect_readonly(connection)
    return connection


def _protect_readonly(connection):
    connection.execute("PRAGMA query_only=ON")
    # Protect attached/temp databases as well as the main mode=ro file.
    def authorize(action, first, second, database, source):
        if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH):
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_PRAGMA and (first or '').lower() == 'query_only' and second is not None:
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_FUNCTION and (second or '').lower() in {'load_extension', 'readfile', 'writefile'}:
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    connection.set_authorizer(authorize)


@contextmanager
def session_scope(session_id, active_only=True):
    session = get_repository().get_session(session_id)
    session_access(get_repository(), session)
    if active_only and session.get("ended_at") is not None:
        raise RepositoryError("This session has ended. Start a new session.")
    adapter = None
    if session.get("connection_id"):
        adapter = PostgresConnector(_saved_postgres_config(session))
    token = _session.set(session)
    adapter_token = _connector.set(adapter)
    try:
        yield session
    finally:
        _connector.reset(adapter_token)
        _session.reset(token)


def _saved_postgres_config(session):
    repository = get_repository()
    try:
        encrypted = WorkspaceStore(repository).shared_connection_config(session["account_id"], session["session_id"])
    except RepositoryError:
        raise ConnectionFailure("The saved PostgreSQL connection details are missing. Enter them again to reconnect. Your history is still saved.",
                                "connection_missing", "reconnect", 409) from None
    return CredentialVault(repository.path).decrypt(encrypted)


@contextmanager
def _shadow_scope(path):
    token = _database_override.set(path)
    try:
        yield
    finally:
        _database_override.reset(token)


def ensure_demo_database():
    if DEFAULT_DB_PATH.exists():
        return
    DEFAULT_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DEFAULT_DB_PATH, factory=Conn) as connection:
        connection.executescript("""
            PRAGMA foreign_keys=ON;
            CREATE TABLE products(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, category TEXT NOT NULL);
            CREATE TABLE sales(id INTEGER PRIMARY KEY, product_id INTEGER NOT NULL REFERENCES products(id),
                sale_date TEXT NOT NULL, units INTEGER NOT NULL CHECK(units>=0), revenue REAL NOT NULL);
            INSERT INTO products(name,category) VALUES('Notebook','Office'),('Lamp','Home'),('Pen','Office');
            INSERT INTO sales(product_id,sale_date,units,revenue) VALUES
                (1,'2026-01-10',5,25),(2,'2026-01-22',2,60),(3,'2026-02-03',9,18),
                (1,'2026-02-14',4,20),(2,'2026-03-01',3,90);
        """)


def ensure_shop_database(path=None):
    """A separate, explicitly selected sample matching the homepage examples."""
    with _state_lock:
        sample_path = Path(path) if path is not None else SHOP_DB_PATH
        if sample_path.exists():
            return sample_path
        sample_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(sample_path, factory=Conn) as connection:
            connection.executescript("""
                PRAGMA foreign_keys=ON;
                CREATE TABLE customers(customer_id INTEGER PRIMARY KEY,name TEXT NOT NULL,email TEXT UNIQUE,state TEXT);
                CREATE TABLE products(product_id INTEGER PRIMARY KEY,name TEXT NOT NULL,category TEXT,price REAL NOT NULL);
                CREATE TABLE sales(sale_id INTEGER PRIMARY KEY,customer_id INTEGER REFERENCES customers(customer_id),
                    product_id INTEGER REFERENCES products(product_id),sale_date TEXT,amount REAL NOT NULL);
                INSERT INTO customers VALUES
                    (1,'Ana Brooks','ana.brooks@example.com','Illinois'),
                    (2,'Jon Reyes','jon.reyes@example.com','Missouri'),
                    (5,'Priya Nair','priya.nair@example.com','Missouri'),
                    (9,'Tom Whitaker','tom.w@example.com','Missouri'),
                    (10,'Avery Chen','avery.chen@example.com','Iowa'),
                    (11,'Sam Patel','sam.patel@example.com','Kansas');
                INSERT INTO products VALUES
                    (1,'Trail pack','Outdoor',61.40),(2,'Mixing bowl','Kitchen',48.75),
                    (3,'Desk organizer','Office',37.20),(4,'Building blocks','Toys',22.90);
                INSERT INTO sales VALUES
                    (1,2,1,'2023-02-12',61.40),(2,5,2,'2023-03-08',48.75),(3,9,3,'2023-10-09',37.20),
                    (4,2,4,'2026-08-12',22.90),(5,5,1,'2026-09-05',61.40),(6,9,2,'2026-09-06',48.75),
                    (7,10,3,'2026-10-10',37.20),(8,11,4,'2026-10-11',22.90);
            """)
    return sample_path


def _authorized_read(function):
    """Linearize database reads/previews with grants, after any caller DB wait.

    Decorated functions do not acquire a Python database lock. Entry points take
    their DB lock first, then this shared authorization lock, in that order.
    """
    @wraps(function)
    def checked(*args, **kwargs):
        with AUTHORIZATION_LOCK:
            session_access(get_repository(), _session.get())
            return function(*args, **kwargs)
    return checked


@_authorized_read
def visible_tables():
    if _connector.get() is not None:
        return [table["name"] for table in _connector.get().schema()]
    path = _path()
    signature = _sqlite_file_signature(path)
    key = (str(path), signature, 'names')
    names = _metadata_cached(_sqlite_details_cache, key)
    if names is None:
        with db(readonly=True) as connection:
            names = [row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        if signature == _sqlite_file_signature(path):
            _cache_metadata(_sqlite_details_cache, key, names)
    return [name for name in names if not (_path() == DEFAULT_DB_PATH.resolve() and name == "preset_answers")]


@_authorized_read
def table_schema(name):
    if _connector.get() is not None:
        table = next((table for table in _connector.get().schema() if table["name"] == name), None)
        if table is None:
            raise ValueError("Unknown table: " + name)
        return table
    path = _path()
    signature = _sqlite_file_signature(path)
    cache_key = (str(path), signature, 'table', name)
    cached = _metadata_cached(_sqlite_details_cache, cache_key)
    if cached is not None:
        return cached
    with db(readonly=True) as connection:
        quoted = quote_identifier(name)
        columns = []
        for column in connection.execute(f"PRAGMA table_info({quoted})"):
            constraints = []
            if column["pk"]:
                constraints.append("PRIMARY KEY")
            if column["notnull"]:
                constraints.append("NOT NULL")
            columns.append({"name": column["name"], "type": column["type"], "primary_key": bool(column["pk"]),
                            "not_null": bool(column["notnull"]), "default": column["dflt_value"], "constraints": constraints})
        keys = [dict(row) for row in connection.execute(f"PRAGMA foreign_key_list({quoted})")]
        for key in keys:
            key["single_column"] = sum(other["id"] == key["id"] for other in keys) == 1
        count = connection.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0]
    result = {"name": name, "row_count": count, "columns": columns, "foreign_keys": keys}
    if signature == _sqlite_file_signature(path):
        _cache_metadata(_sqlite_details_cache, cache_key, result)
    return result


@_authorized_read
def query_rows(sql, params=()):
    if _connector.get() is not None:
        if params:
            raise ValueError("Use the connector's parameterized query API.")
        return _connector.get().execute(sql)["rows"]
    with db(readonly=True) as connection:
        return [row_dict(row) for row in connection.execute(sql, params).fetchall()]


def _authorize_sql(sql):
    if _connector.get() is None and sqlite_column_type.parse(sql):
        session_access(get_repository(), _session.get(), 'write')
    return authorize_sql(get_repository(), _session.get(), sql,
                         read_only=bool(_connector.get() and _connector.get().config["read_only"]))


def _sqlite_details(connection, sql):
    conversion = sqlite_column_type.parse(sql)
    return sqlite_column_type.details(connection, conversion) if conversion else statement_details(connection, sql)


def execute_sql(sql, operation, expected_guard=None, execution=None, snapshot_command_id=None):
    with AUTHORIZATION_LOCK:
        access = _authorize_sql(sql)
        if _connector.get() is not None:
            return _connector.get().execute(sql, operation,
                **({"workspace_access": access} if access and access["role"] != "owner" else {}),
                **({"expected_guard": expected_guard} if expected_guard is not None else {}),
                **({"execution": execution} if execution is not None else {}))
        with db(readonly=(operation == "read")) as connection:
            conversion = sqlite_column_type.parse(sql)
            if conversion and expected_guard is None:
                raise ValueError('Prepare and confirm this column conversion before running it.')
            if operation == "write" and expected_guard is not None:
                connection.execute("BEGIN IMMEDIATE")
            details = _sqlite_details(connection, sql)
            cascade_tables = sqlite_cascades.targets(connection, details) if operation == 'write' else []
            if operation == "write" and expected_guard is not None:
                if not conversion and access and access["role"] != "owner":
                    with sqlite_permissions(connection, access, sql):
                        connection.execute("EXPLAIN " + sql).fetchall()
                guard_targets = [{"table_name": name} for name in expected_guard.get("tables", {})]
                actual = preview_guard.sqlite_snapshot(connection, guard_targets)
                preview_guard.verify(expected_guard, actual, details["targets"])
                if cascade_tables and 'cascade_deletes' not in expected_guard:
                    raise preview_guard.StalePreview('Prepare this change again to review its possible cascading deletes.')
            elif cascade_tables:
                raise ValueError('Prepare and confirm this change before running it.')
            snapshot = None
            if (snapshot_command_id is not None and details["operation"] == "UPDATE" and
                    sqlite_undo.permitted(access, _path(), (DATABASE_DIRECTORY, UPLOAD_DIRECTORY))):
                snapshot = sqlite_undo.capture(connection, sql)
            with sqlite_cascades.track(connection, cascade_tables) as counts:
                with sqlite_permissions(connection, access, sql):
                    if operation == "read":
                        _protect_readonly(connection)
                    result = (sqlite_column_type.execute(connection, sql, conversion) if conversion else
                              execute(connection, sql, operation, commit=expected_guard is None))
            if operation == "write" and expected_guard is not None:
                if sqlite_cascades.affected(connection, details, counts) != expected_guard.get('cascade_deletes', []):
                    raise preview_guard.StalePreview('The cascading deletes changed since the preview. Prepare the request again.')
                result["_guard_after"] = preview_guard.sqlite_snapshot(connection, guard_targets)
                if snapshot and result["changes"] == 1:
                    sqlite_undo.save(get_repository(), snapshot_command_id, access["workspace_id"], snapshot,
                                     result["_guard_after"])
            return result


def keyword_plan(question):
    return keywords.plan(question, visible_tables(), table_schema)


@_authorized_read
def database_info():
    current = _session.get()
    access = session_access(get_repository(), current)
    tables = visible_tables()
    path = _path()
    access_fields = {"access": access} if access else {}
    history_fields = {"history_revision": get_repository().history_revision(current["session_id"]) + ':' + str(current.get('conversation_after', 0))} if current else {}
    if _connector.get() is not None:
        adapter = _connector.get()
        if access and adapter.config["read_only"]:
            access = {**access, "permissions": {**access["permissions"], "write": False, "delete": False, "structure": False}}
            access_fields = {"access": access}
        return {**current, **access_fields, **history_fields, "database": current["database"], "tables": tables, "table_count": len(tables),
                "source": "postgresql", "dialect": "postgresql", "schema_name": adapter.config["schema_name"],
                "read_only": adapter.config["read_only"] or bool(access and not any(access["permissions"][key] for key in ("write", "delete", "structure"))), "table_details": adapter.schema(),
                "ai": settings.public_ai_settings(), "conversation_context": conversation_context(get_repository().conversation(current["session_id"])),
                "pending_intent": get_repository().pending_intent(current["session_id"])}
    if path in {DEFAULT_DB_PATH.resolve(), SHOP_DB_PATH.resolve()} or (path.parent == DATABASE_DIRECTORY.resolve() and path.name.startswith("sample-")):
        source = "demo"
    elif path.is_relative_to(UPLOAD_DIRECTORY.resolve()):
        source = "uploaded"
    elif path.is_relative_to(DATABASE_DIRECTORY.resolve()):
        source = "created"
    else:
        source = "attached"
    return {**(current or {}), **access_fields, **history_fields, "read_only": bool(access and not any(access["permissions"][key] for key in ("write", "delete", "structure"))), "database": current["database"] if current else ACTIVE_DB_NAME,
            "tables": tables, "table_count": len(tables), "source": source,
            "table_details": [table_schema(name) for name in tables], "ai": settings.public_ai_settings(),
            "conversation_context": conversation_context(get_repository().conversation(current["session_id"])) if current else None,
            "pending_intent": get_repository().pending_intent(current["session_id"]) if current else ""}


@_authorized_read
def database_structure():
    """Return a readable whole-database structure without asking an AI to invent PRAGMA SQL."""
    rows = []
    for table in visible_tables():
        detail = table_schema(table)
        references = {key.get("from"): f"{key.get('table')}.{key.get('to')}" for key in detail["foreign_keys"]}
        for column in detail["columns"]:
            rows.append({
                "table": table,
                "column": column["name"],
                "type": column["type"] or "",
                "primary_key": bool(column["primary_key"]),
                "required": bool(column["not_null"]),
                "references": references.get(column["name"]) or "",
            })
    return rows


@_authorized_read
def _metadata_response(session_id, text, selected_table=None):
    """Answer schema questions from the connected database's introspection.

    These results have no SQL command: PostgreSQL catalog queries and SQLite
    PRAGMAs remain an implementation detail of their respective connectors.
    """
    base = {"matched": True, "metadata": True, "session_id": session_id,
            "visualization": "table", "operation": "read", "requires_confirmation": False}
    if keywords.wants_table_inventory(text):
        tables = visible_tables()
        count = len(tables)
        title = f"{count} {'table' if count == 1 else 'tables'} in this database"
        answer = f"You have {count} {'table' if count == 1 else 'tables'}" + (": " + ", ".join(tables) + "." if tables else ". Create a table to get started.")
        return {**base, "inventory": True, "table_count": count,
                "rows": [{"table_name": name} for name in tables], "answer": answer, "result_heading": title}
    count_scope = keywords.column_count_request(text)
    if count_scope:
        tables = visible_tables()
        table = count_scope.get("table")
        if count_scope.get("needs_table"):
            table = selected_table or (tables[0] if len(tables) == 1 else None)
            if table is None:
                raise RequestClarification(
                    "Which table should I count columns in?",
                    choices=[{"label": "All tables", "request": "Show column count for all tables"}] + [
                        {"label": name, "request": f"Show column count for {quote_identifier(name)}"} for name in tables[:6]
                    ],
                )
        if table:
            try:
                table = keywords.resolve_table(str(table), tables)
            except KeywordError:
                raise RequestClarification(
                    "Which table should I count columns in? Choose a table in this database.",
                    choices=[{"label": name, "request": f"Show column count for {quote_identifier(name)}"} for name in tables[:6]],
                ) from None
            tables = [table]
        rows = [{"table_name": name, "column_count": len(table_schema(name)["columns"])} for name in tables]
        total = sum(row["column_count"] for row in rows)
        answer = (f"{table} has {total} {'column' if total == 1 else 'columns'}." if table else
                  f"{total} {'column' if total == 1 else 'columns'} across {len(tables)} {'table' if len(tables) == 1 else 'tables'} in this database.")
        return {**base, "column_counts": True, "table_count": len(tables), "total_column_count": total,
                "rows": rows, "answer": answer, "result_heading": answer.rstrip(".")}
    if keywords.wants_database_structure(text):
        rows = database_structure()
        return {**base, "rows": rows, "answer": "Database structure.",
                "message": f"{len(rows)} column(s) across {len(visible_tables())} table(s)."}
    metadata = keywords.metadata_plan(text, visible_tables())
    if metadata and metadata.get("table"):
        table = metadata["table"]
        rows = [{"name": column["name"], "type": column["type"], "primary_key": int(column["primary_key"])}
                for column in table_schema(table)["columns"]]
        return {**base, "rows": rows, "answer": "Columns in " + table + "."}
    return None


@_authorized_read
def _sync(session):
    if _connector.get() is not None:
        schema = _connector.get().schema(refresh=True)
        saved = get_repository().sync_schema(session["database_id"], session["path"], schema=schema)
        by_name = {table["name"]: table for table in schema}
        for table in saved:
            table["row_count"] = by_name[table["name"]]["row_count"]
            table["row_count_estimated"] = True
        return saved
    excluded = ("preset_answers",) if Path(session["path"]).resolve() == DEFAULT_DB_PATH.resolve() else ()
    path = Path(session['path']).resolve()
    signature = _sqlite_file_signature(path)
    repository = get_repository()
    key = (str(repository.path), session['database_id'], str(path), signature, excluded)
    cached = _metadata_cached(_sqlite_sync_cache, key)
    if cached is not None:
        return cached
    # Populate only after a real sync; the repository must establish table IDs
    # and column lifecycle records before a later poll can reuse them.
    result = repository.sync_schema(session["database_id"], session["path"], exclude_tables=excluded)
    if signature == _sqlite_file_signature(path):
        _cache_metadata(_sqlite_sync_cache, key, result)
    return result


def _validate_database(path):
    path = Path(path).expanduser().resolve()
    if path == Path(REPOSITORY_PATH).expanduser().resolve():
        raise ValueError("Choose a data database, separate from the Data Genie repository.")
    if not path.is_file():
        raise ValueError("That database does not exist. Attach an existing SQLite file or create a new database first.")
    with path.open("rb") as stream:
        if stream.read(16) != b"SQLite format 3\x00":
            raise ValueError("Choose a valid SQLite database file.")
    try:
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, factory=Conn) as connection:
            check = connection.execute("PRAGMA quick_check").fetchone()
            if check is None or check[0] != "ok":
                raise ValueError("The selected database failed its integrity check.")
    except sqlite3.Error as exc:
        raise ValueError("This file is not a readable SQLite database.") from exc
    return path


def start_session(first_name, last_name, email, path=None, name=None, use_demo=False, account_id=None):
    if use_demo or path is None:
        ensure_demo_database()
        path = DEFAULT_DB_PATH
    path = _validate_database(path)
    with _lock(path):
        session = get_repository().start_session(first_name, last_name, email, str(path), name or path.name, account_id=account_id)
        _sync(session)
        with session_scope(session["session_id"]):
            return database_info()


def test_postgres_connection(payload):
    config = connection_config(payload)
    tables = PostgresConnector(config).schema()
    return {"connected": True, "provider": "postgresql", "database": config["dbname"],
            "schema_name": config["schema_name"], "read_only": config["read_only"],
            "table_count": len(tables), "tables": [table["name"] for table in tables]}


def start_postgres_session(account_id, payload):
    config = connection_config(payload)
    PostgresConnector(config).schema()  # Verify access before storing a connection.
    repository = get_repository()
    encrypted = CredentialVault(repository.path).encrypt(config)
    session = repository.create_external_session(account_id, config["name"], encrypted)
    try:
        with session_scope(session["session_id"]):
            _sync(session)
            return database_info()
    except Exception:
        repository.end_session(session["session_id"])
        raise


def resume_session(session_id):
    previous = get_repository().get_session(session_id)
    if not previous["ended_at"]:
        with session_scope(session_id):
            return database_info()
    if previous.get("account_id") is not None:
        store = WorkspaceStore(get_repository())
        access = store.access(previous["account_id"], previous["database_id"])
        result = store.open_database(previous["account_id"], access["workspace_id"], previous["database_id"])
        try:
            with session_scope(result["session_id"]):
                _sync(result)
                return database_info()
        except Exception:
            get_repository().end_session(result["session_id"])
            raise
    return start_session(previous["first_name"], previous["last_name"], previous["email"], path=previous["path"], name=previous["database"], account_id=previous["account_id"])


def create_database_session(first_name, last_name, email, path=None, name=None, starter=True, account_id=None):
    """Create a new data file and start its session; failure never overwrites data."""
    display_name = database_filename(name or (Path(path).name if path else "my_database.sqlite3"))
    destination = Path(path).expanduser().resolve() if path is not None else DATABASE_DIRECTORY / (uuid.uuid4().hex + ".sqlite3")
    if destination.resolve() == Path(REPOSITORY_PATH).expanduser().resolve():
        raise ValueError("The repository cannot be used as a data database.")
    created = create_database_file(destination, starter=starter)
    try:
        result = start_session(first_name, last_name, email, path=created, name=display_name, account_id=account_id)
        result["source"] = "created"
        return result
    except Exception:
        created.unlink(missing_ok=True)
        raise


def create_for_session(session_id, name, starter=True):
    current = get_repository().get_session(session_id, active_only=True)
    result = create_database_session(current["first_name"], current["last_name"], current["email"], name=name, starter=starter, account_id=current.get("account_id"))
    end_session(session_id)
    return result


def end_session(session_id):
    session = get_repository().get_session(session_id)
    with _lock(session["path"]):
        return get_repository().end_session(session_id)


def list_user_sessions(email):
    if not email:
        raise ValueError("An email is required to list sessions.")
    return get_repository().list_sessions(email=email)


def schema_for_session(session_id):
    with session_scope(session_id) as session, _lock(_path()):
        tables = _sync(session)
        return {"session_id": session_id, "database": session["database"], "tables": tables}


def history_for_session(session_id, search="", operation=None, history_session_id=None, refresh_pending=True,
                        limit=None, offset=0, request_id=None, pending_only=False):
    repository = get_repository()
    current = repository.get_session(session_id)
    target_id = history_session_id or session_id
    target = repository.get_session(target_id)
    session_access(repository, target)
    if current["user_id"] != target["user_id"]:
        raise ValueError("That history belongs to a different user.")
    if current.get("account_id") != target.get("account_id"):
        raise ValueError("That history belongs to a different account.")
    with AUTHORIZATION_LOCK:
        access = session_access(repository, target)
        requests = repository.history(target_id, search=search, operation=operation, limit=limit, offset=offset,
                                      request_id=request_id, pending_only=pending_only)
    if target_id == session_id and not target["ended_at"] and not target.get("connection_id"):
        can_undo = set()
        if sqlite_undo.permitted(access, target["path"], (DATABASE_DIRECTORY, UPLOAD_DIRECTORY)):
            can_undo = sqlite_undo.available(repository, access["workspace_id"])
        for request in requests:
            for command in request["commands"]:
                if command.get("undo_of") and command["status"] == "pending":
                    command["preview"] = {"table": command["targets"][0]["table_name"], "affected_rows": 1}
                if command["command_id"] in can_undo and command["status"] == "executed":
                    command["can_undo"] = True
    if target.get("connection_id") and target_id == session_id and current["ended_at"] is None:
        for request in requests:
            for command in request["commands"]:
                if command["requires_confirmation"] and command["status"] in {"pending", "running"}:
                    command["can_reconcile"] = True
    # A restored confirmation must show a fresh preview, including after reload.
    pending_commands = [command for request in requests for command in request["commands"]
                        if command["status"] == "pending" and command["requires_confirmation"] and not command.get("undo_of")]
    if refresh_pending and pending_commands and target_id == session_id and current["ended_at"] is None:
        try:
            with session_scope(session_id), _lock(current["path"]):
                for request in requests:
                    pending = [command for command in request["commands"] if command["status"] == "pending"
                               and command["requires_confirmation"] and not command.get("undo_of")]
                    if not pending:
                        continue
                    try:
                        plans = _prepare_plans([{"sql": command["sql"]} for command in pending])
                        for command, plan in zip(pending, plans):
                            command["preview"] = plan.get("preview")
                            if command["kind"] != "SELECT":
                                expected = preview_guard.load(repository, command["command_id"])
                                preview_guard.verify(expected, plan.get("preview_guard", {}), plan["targets"])
                    except (ValueError, sqlite3.Error) as exc:
                        for command in pending:
                            command["preview_error"] = "The database changed. Decline this request and prepare it again. " + str(exc)
        except (ValueError, sqlite3.Error) as exc:
            for command in pending_commands:
                command["preview_error"] = "The preview could not be refreshed. Reconnect before confirming. " + str(exc)
    return requests


def _display(command, visualization=None):
    sql = command["sql"]
    visualization = visualization or command.get("visualization") or ("line" if " AS period" in sql else "bar" if " AS label" in sql else "table")
    return {"matched": True, "session_id": command["session_id"], "request_id": command["request_id"],
            "command_id": command["command_id"], "confirmation_token": command["confirmation_token"],
            "requires_confirmation": command["requires_confirmation"] and command["status"] == "pending",
            "operation": "read" if command["kind"] == "SELECT" else "write", "sql_operation": command["operation"],
            "kind": command["kind"], "status": command["status"], "sql": sql, "visualization": visualization,
            "answer": command.get("summary") or f"{command['operation'].title()} command.", "rows": [], "changes": 0, "targets": command.get("targets", [])}


def _run_command(session_id, command_id, token=None, summary=None, visualization=None, chart=None, *, acknowledge_cascade=False):
    with AUTHORIZATION_LOCK:
        command = get_repository().get_command(command_id, session_id)
        _authorize_sql(command["sql"])
        return _run_authorized_command(session_id, command_id, token, summary, visualization, chart,
                                       acknowledge_cascade=acknowledge_cascade)


def _reconcile_postgres(repository, command, token, connector, execution):
    if command["status"] == "executed" and command["result"]:
        return command["result"]["payload"]
    if command["status"] not in {"pending", "running"}:
        raise RepositoryError("This command has already been handled.")
    try:
        reserved, changes = execution.outcome()
        if reserved and changes is None:
            changes = connector.execution_receipt(execution)
            if changes is not None:
                execution.record(changes)
    except Exception:
        raise postgres_execution.unresolved() from None
    if not reserved:
        raise ConnectionFailure("No recoverable execution record was found for this preview.",
                                "postgres_recovery_missing", "check_history", 409)
    if changes is None:
        raise postgres_execution.unresolved()
    if changes == -1:
        message = "PostgreSQL did not commit this change. Prepare a new preview before trying again."
        repository.fail_command(command["command_id"], message, recovery=True)
        raise ValueError(message)
    try:
        if command["status"] == "pending":
            command = repository.claim_command(command["session_id"], command["command_id"], token)
        preview_guard.invalidate_following(repository, command["request_id"], command["command_id"])
        response = _display(command)
        response.update(status="executed", requires_confirmation=False, schema_changed=command["kind"] == "DDL",
                        result_type="message", changes=changes, recovered=True,
                        message=f"PostgreSQL committed this change. {changes} row(s) affected.")
        repository.finish_command(command["command_id"], response, "message")
    except Exception:
        # Another session check may have recorded the same receipt first.
        current = repository.get_command(command["command_id"], command["session_id"])
        if current["status"] == "executed" and current["result"]:
            return current["result"]["payload"]
        raise postgres_execution.unresolved() from None
    return response


def _run_authorized_command(session_id, command_id, token=None, summary=None, visualization=None, chart=None,
                            reconcile_only=False, acknowledge_cascade=False):
    repository = get_repository()
    command = repository.get_command(command_id, session_id)
    if command.get("undo_of") and not reconcile_only:
        return _confirm_sqlite_undo(repository, command, token)
    connector = _connector.get() if command["requires_confirmation"] else None
    execution = None
    if connector:
        repository._verify_token(command, token)
        execution = postgres_execution.Execution(repository, _session.get(), command, connector.config)
        if reconcile_only or command["status"] in {"running", "executed"}:
            return _reconcile_postgres(repository, command, token, connector, execution)
    elif reconcile_only:
        raise RepositoryError("This command does not have a PostgreSQL execution status to check.")
    chart = chart if chart is not None else command.get("chart")
    earlier = [item for item in repository.get_request(command["request_id"])["commands"] if item["command_id"] < command_id]
    if any(item["status"] != "executed" for item in earlier):
        raise ValueError("Run the earlier commands in this request first. A declined or failed step prevents later execution.")
    expected = (preview_guard.load(repository, command_id) or {}) if command['kind'] != 'SELECT' else None
    if expected and expected.get('cascade_deletes') and acknowledge_cascade is not True:
        repository._verify_token(command, token)
        raise ValueError('Review and approve the cascading deletes before running this command.')
    if execution is not None:
        if command["status"] != "pending":
            raise RepositoryError("This command has already been handled.")
        try:
            reserved = execution.reserve()
        except Exception:
            raise ConnectionFailure("Could not save the PostgreSQL execution intent. No change was dispatched by this request.",
                                    "postgres_intent_unavailable", "check_history") from None
        if not reserved:
            return _reconcile_postgres(repository, command, token, connector, execution)
    command = repository.claim_command(session_id, command_id, token)
    response = _display(command, visualization)
    if summary:
        response["answer"] = summary
    try:
        options = {"execution": execution} if execution is not None else {}
        if execution is None and expected is not None and sqlite_undo.can_capture():
            options["snapshot_command_id"] = command_id
        result = execute_sql(command["sql"], response["operation"], expected_guard=expected, **options)
        if execution is not None:
            execution.record(result["changes"])
        after = result.pop("_guard_after", None)
        preview_guard.advance(repository, command["request_id"], command_id, after)
        response.update(result)
        if response["operation"] == "read" and isinstance(chart, dict):
            # Chart hints only select real result fields; the model supplies no code
            # or values. Keep invalid hints in the table without losing the answer.
            if chart.get("type") in {"bar", "line"} and all(
                    isinstance(chart.get(key), str) and chart[key].strip() and len(chart[key]) <= 200
                    for key in ("x", "y", "title")) and all(
                    chart["x"] in row and chart["y"] in row for row in result["rows"]):
                response["chart"] = {key: chart[key] for key in ("type", "x", "y", "title")}
                response["visualization"] = chart["type"]
                response["result_heading"] = chart["title"]
            else:
                response["visualization"] = "table"
        if response["operation"] == "read":
            question = repository.get_request(command["request_id"])["text"]
            context = describe_read(command["sql"], [target["table_name"] for target in command.get("targets", []) if target["access_type"] == "read"], question)
            response["query_context"] = context
            response["has_more"] = bool(result["truncated"])
            if len(result["rows"]) == 50 and query_scope(command["sql"], question) != command["sql"]:
                response["has_more"] = bool(_read_page(command["sql"], question, 50, 1)["rows"])
            if len(context["tables"]) == 1:
                response["recovery"] = [{"label": "Show all " + context["tables"][0], "request": "show " + quote_identifier(context["tables"][0])}]
        response.update(status="executed", requires_confirmation=False, schema_changed=command["kind"] == "DDL")
        response["message"] = f"{result['changes']} row(s) affected." if response["operation"] == "write" else f"{len(result['rows'])} row(s) returned."
        if command["kind"] == "DDL":
            try:
                _sync(_session.get())
            except (ValueError, sqlite3.Error, OSError):
                response["schema_warning"] = "The change was applied, but the structure could not be refreshed. Refresh Structure after reconnecting."
        result_type = "summary" if command.get("has_aggregation") else "table" if response["operation"] == "read" or result["rows"] else "message"
        response["result_type"] = result_type
        if command["kind"] == "DDL":
            table = next((target["table_name"] for target in command.get("targets", []) if target["access_type"] == "define"), "table")
            verb = {"CREATE": "Created", "ALTER": "Changed", "DROP": "Dropped"}.get(command["operation"], "Changed")
            response["message"] = f"{verb} table {table}."
        repository.finish_command(command_id, response, result_type)
        return response
    except preview_guard.StalePreview as exc:
        if execution is not None:
            execution.record(-1)
        repository.fail_command(command_id, str(exc), stale_reason=exc.reason)
        raise
    except Exception as exc:
        if execution is not None:
            if execution.commit_started:
                raise postgres_execution.unresolved() from None
            execution.record(-1)
        repository.fail_command(command_id, str(exc))
        raise


@_authorized_read
def _prepare_plans(source_plans):
    """Validate untrusted SQL against a throwaway snapshot, without real writes."""
    if not source_plans:
        raise ValueError("No SQL commands were prepared.")
    source_plans = list(source_plans)
    for plan in source_plans:
        _authorize_sql(plan["sql"])
    if _connector.get() is not None:
        for plan in source_plans:
            _connector.get().check_workspace_effects(plan["sql"], session_access(get_repository(), _session.get()))
        return _connector.get().prepare_batch(source_plans)
    prepared = []
    with tempfile.TemporaryDirectory(prefix="data-genie-plan-") as directory:
        shadow = Path(directory) / "plan.sqlite3"
        with db(readonly=True) as source, sqlite3.connect(shadow, factory=Conn) as destination:
            source.backup(destination)
        with _shadow_scope(shadow):
            for plan in source_plans:
                sql, operation = validate_sql(plan["sql"])
                _authorize_sql(sql)
                with db() as connection:
                    details = _sqlite_details(connection, sql)
                    if operation == "read" and not details["targets"]:
                        message = (
                            "This database has no tables yet. Create a table or connect a database before asking about its data."
                            if not visible_tables() else
                            "Name a table and what you want to see. The generated query did not read your database."
                        )
                        raise RequestClarification(message)
                    # This checks SQLite CHECK/UNIQUE/NOT NULL/FK constraints before confirmation.
                    if operation == "write":
                        plan = {**plan, **_prepare_sqlite_write(connection, sql, details)}
                prepared.append({**plan, **details, "sql": sql, "access": operation})
    return prepared


@_authorized_read
def _prepare(text, raw_sql):
    """Prepare keyword or SQL-workspace requests through the common safe path."""
    fragments = [text] if raw_sql else keywords.split_requests(text)
    if _connector.get() is not None:
        return _prepare_plans(({"sql": fragment, "summary": "Prepared from your request.", "visualization": "table"} if raw_sql else keyword_plan(fragment) for fragment in fragments))
    prepared = []
    with tempfile.TemporaryDirectory(prefix="data-genie-plan-") as directory:
        shadow = Path(directory) / "plan.sqlite3"
        with db(readonly=True) as source, sqlite3.connect(shadow, factory=Conn) as destination:
            source.backup(destination)
        with _shadow_scope(shadow):
            for fragment in fragments:
                plan = {"sql": fragment, "summary": "Prepared from your request.", "visualization": "table"} if raw_sql else keyword_plan(fragment)
                sql, operation = validate_sql(plan["sql"])
                _authorize_sql(sql)
                with db() as connection:
                    details = _sqlite_details(connection, sql)
                    if operation == "write":
                        plan = {**plan, **_prepare_sqlite_write(connection, sql, details)}
                prepared.append({**plan, **details, "sql": sql, "access": operation})
    return prepared


def _prepare_sqlite_write(connection, sql, details):
    guard = preview_guard.sqlite_snapshot(connection, details['targets'])
    targets = details.get("targets", [])
    target = next((item["table_name"] for item in targets if item["access_type"] in {"write", "define"}), None)
    count = None
    if details["operation"] == "DROP" and target:
        count = connection.execute("SELECT COUNT(*) FROM " + quote_identifier(target)).fetchone()[0]
    access = _authorize_sql(sql)
    conversion = sqlite_column_type.parse(sql)
    cascade_tables = sqlite_cascades.targets(connection, details)
    with sqlite_cascades.track(connection, cascade_tables) as counts:
        with sqlite_permissions(connection, access, sql):
            if conversion:
                connection.execute('BEGIN IMMEDIATE')
                result = sqlite_column_type.execute(connection, sql, conversion)
                connection.commit()
            else:
                result = execute(connection, sql, "write")
    cascade = sqlite_cascades.affected(connection, details, counts)
    guard['cascade_deletes'] = cascade
    if details['operation'] == 'DELETE':
        count = connection.execute('SELECT changes()').fetchone()[0]
    preview = {'table': target, 'affected_rows': count if count is not None else result['changes']}
    if cascade:
        preview['cascade_deletes'] = cascade
    return {'preview_guard': guard, 'preview': preview}


def submit_request(session_id, text, raw_sql=False, interpreter="keywords", selected_table=None, attachments=None):
    text = str(text or "").strip()
    if not text:
        raise ValueError("A request is required.")
    interpreter = "keywords" if raw_sql else str(interpreter or "keywords").lower()
    if interpreter not in {"keywords", "gemini"}:
        raise ValueError("Choose a supported request mode.")
    with session_scope(session_id) as session, _lock(_path()):
        session_access(get_repository(), session)
        from .context_files import validate_files
        files = validate_files(attachments)
        if files and (raw_sql or interpreter != 'gemini'):
            raise ValueError('Attachments require Data Genie AI mode.')
        # Structural inspection is function 2; it does not create history records.
        metadata_error = None
        if not raw_sql and not files:
            try:
                metadata = _metadata_response(session_id, text, selected_table)
                if metadata:
                    return metadata
            except (KeywordError, RequestClarification) as exc:
                metadata_error = exc
        repository = get_repository()
        conversation = repository.conversation(session_id) if not raw_sql else []
        request_id = repository.create_request(session_id, text)
        try:
            if metadata_error:
                raise metadata_error
            context_plan = None
            if not raw_sql:
                validate_request(text, has_context=bool(conversation), allow_short_reply=awaiting_answer(conversation))
                tables = visible_tables()
                selected_table = keywords.resolve_table(str(selected_table), tables) if selected_table else None
                context_plan = contextual_read(text, tables, table_schema, selected_table) if not files else None
                if not context_plan and not files and _connector.get() is None:
                    previous = conversation_context(conversation) or {}
                    context_plan = sqlite_column_type.request_plan(text, tables, selected_table, previous.get('tables', []))
                if not context_plan and interpreter == "keywords":
                    context_plan = followup_plan(text, conversation, selected_table, _query_columns)
            if context_plan:
                plans = _prepare_plans([context_plan])
            elif interpreter == "gemini":
                config = settings.gemini_settings()
                plans = _prepare_plans(gemini_provider.generate_plans(
                    text, [table_schema(name) for name in tables], config["api_key"], config["model"],
                    selected_table=selected_table, conversation=conversation,
                    **({'attachments': files} if files else {}),
                    **({"dialect": "postgresql", "schema_name": _connector.get().config["schema_name"], "read_only": _connector.get().config["read_only"]} if _connector.get() else {})
                ))
            else:
                plans = _prepare(text, raw_sql)
        except PermissionError as exc:
            repository.reject_request(request_id, str(exc))
            raise
        except (ValueError, sqlite3.Error, gemini_provider.GeminiError) as exc:
            clarify = isinstance(exc, (RequestClarification, keywords.KeywordError))
            message = str(exc)
            unknown_table = "Unknown table:" in message or "Name an available table" in message
            choices = getattr(exc, "choices", [])
            suggestions = getattr(exc, "suggestions", [])
            if not choices and (suggestions or isinstance(exc, keywords.KeywordError)):
                choices = recovery_choices(visible_tables(), None if unknown_table else selected_table, suggestions)
            if isinstance(exc, keywords.KeywordError) and "Use show, count" in message:
                message = "What would you like to find or change? Choose a starting point below."
            elif unknown_table:
                message = "Which table would you like to explore? Choose one of the available tables below."
            if isinstance(exc, gemini_provider.GeminiError) and exc.retryable:
                choices = [{"label":"Try again", "request":text}]
            previous_intent = conversation[-1].get("intent", "") if conversation and not conversation[-1].get("commands") else ""
            intent = getattr(exc, "intent", None)
            intent = previous_intent if intent is None else intent
            original = pending_task(conversation)
            if getattr(exc, "continues_task", None) is False or not original:
                original = text
            metadata = {"needs_clarification":clarify, "choices":choices, "suggestions":suggestions, "intent":intent, "task":original[:1500]}
            repository.reject_request(request_id, message, metadata)
            return {"matched": False, "session_id": session_id, "request_id": request_id, "interpreter": interpreter,
                    **metadata, "message": message}
        # Authorize the entire batch before recording or running any of its commands.
        for plan in plans:
            _authorize_sql(plan["sql"])
        commands = []
        deferred = False
        for plan in plans:
            deferred = deferred or plan["access"] == "write"
            command = repository.add_command(request_id, plan["sql"], plan["kind"], deferred,
                                             targets=plan["targets"], operation=plan["operation"], has_aggregation=plan["has_aggregation"], summary=plan["summary"],
                                             presentation={key: plan[key] for key in ("visualization", "chart") if key in plan})
            commands.append(command)
            if plan["access"] == "write":
                preview_guard.save(repository, command["command_id"], plan["preview_guard"])
        responses = []
        for command, plan in zip(commands, plans):
            if command["requires_confirmation"]:
                response = _display(command, plan["visualization"])
                response["answer"] = plan["summary"]
                response["preview"] = plan.get("preview")
            else:
                try:
                    response = _run_command(session_id, command["command_id"], summary=plan["summary"], visualization=plan["visualization"], chart=plan.get("chart"))
                except (ValueError, sqlite3.Error) as exc:
                    response = {**_display(repository.get_command(command["command_id"])), "error": str(exc), "matched": False}
            responses.append(response)
        return {**responses[0], "commands": responses, "interpreter": interpreter}


@_authorized_read
def _query_columns(sql):
    if _connector.get() is not None:
        return _connector.get().columns(sql)
    sql, access = validate_sql(sql)
    if access != "read":
        raise ValueError("A conversation follow-up must refer to a read query.")
    with db(readonly=True) as connection:
        statement_details(connection, sql)
        return [column[0] for column in connection.execute(f"SELECT * FROM ({sql}) LIMIT 0").description]


@_authorized_read
def _read_page(sql, question, offset, limit=50):
    if _connector.get() is not None:
        result = _connector.get().execute(query_scope(sql, question), limit=limit, offset=offset)
        return {"rows": result["rows"], "has_more": result["truncated"]}
    sql, access = validate_sql(query_scope(sql, question))
    if access != "read":
        raise ValueError("Only read results can be browsed.")
    with db(readonly=True) as connection:
        statement_details(connection, sql)
        # Keep unusually expensive queries bounded while browsing.
        import time
        deadline = time.monotonic() + 5
        connection.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
        rows = connection.execute(f"SELECT * FROM ({sql}) AS result_page LIMIT ? OFFSET ?", (limit + 1, offset)).fetchall()
    return {"rows": [row_dict(row) for row in rows[:limit]], "has_more": len(rows) > limit}


def result_page(session_id, command_id, offset=0):
    if isinstance(offset, bool) or not isinstance(offset, int) or not 0 <= offset <= 1000000:
        raise ValueError("Choose a valid row position.")
    with session_scope(session_id), _lock(_path()):
        repository = get_repository()
        command = repository.get_command(command_id, session_id)
        if command["kind"] != "SELECT" or command["status"] != "executed":
            raise ValueError("Only completed read results can be browsed.")
        request = repository.get_request(command["request_id"])
        return {**_read_page(command["sql"], request["text"], offset), "offset": offset,
                "message": "Additional rows read from the current database. Saved history stays unchanged."}


def reset_conversation(session_id):
    with session_scope(session_id), _lock(_path()):
        boundary = get_repository().reset_conversation(session_id)
        return {"session_id": session_id, "conversation_after": boundary}


def confirm_command(session_id, command_id, confirmation_token, *, acknowledge_cascade=False):
    with session_scope(session_id), _lock(_path()):
        # Recheck after the lock, so an ended session cannot execute a pending write.
        get_repository().get_session(session_id, active_only=True)
        try:
            return _run_command(session_id, int(command_id), confirmation_token,
                                acknowledge_cascade=acknowledge_cascade)
        except ConnectionFailure as error:
            if error.code == "postgres_recovery_required":
                from .observability import recovery_failure
                repository = get_repository()
                recovery_failure(repository, repository.get_command(int(command_id), session_id))
            raise


def _undo_access(repository, session):
    access = session_access(repository, session, "write")
    if session.get("connection_id") or not sqlite_undo.permitted(access, _path(), (DATABASE_DIRECTORY, UPLOAD_DIRECTORY)):
        raise PermissionError("SQLite undo is available to workspace owners on enabled managed databases.")
    return access


def prepare_undo(session_id, command_id):
    with session_scope(session_id), _lock(_path()), AUTHORIZATION_LOCK:
        repository = get_repository()
        access = _undo_access(repository, _session.get())
        with db(readonly=True) as database:
            database.execute("BEGIN")
            command = sqlite_undo.prepare(repository, database, session_id, access["workspace_id"], int(command_id))
        return {**_display(command), "undo_of": command["undo_of"],
                "preview": {"table": command["targets"][0]["table_name"], "affected_rows": 1}}


def _confirm_sqlite_undo(repository, command, token):
    access = _undo_access(repository, _session.get())
    repository._verify_token(command, token)
    if command["status"] == "executed" and command["result"]:
        return command["result"]["payload"]
    command_id = command["command_id"]
    if command["status"] == "running":
        raise ConnectionFailure("The undo outcome could not be confirmed. Check the database before making further changes.",
                                "sqlite_undo_unresolved", "check_history", 409)
    command = repository.claim_command(command["session_id"], command_id, token)
    mutation_done = False
    try:
        with db() as database:
            sqlite_undo.apply(repository, database, command, access["workspace_id"])
            mutation_done = True
    except preview_guard.StalePreview as error:
        repository.fail_command(command_id, str(error), stale_reason=error.reason)
        raise
    except (ValueError, sqlite3.Error) as error:
        if mutation_done:
            raise ConnectionFailure("The undo may have committed. Check the database before making further changes.",
                                    "sqlite_undo_unresolved", "check_history", 409) from None
        repository.fail_command(command_id, "The undo could not be applied.")
        raise error
    response = {**_display(command), "status": "executed", "requires_confirmation": False,
                "undo_of": command["undo_of"], "changes": 1, "message": "Restored the previous value.",
                "result_type": "message"}
    try:
        repository.finish_command(command_id, response, "message")
    except Exception:
        raise ConnectionFailure("The undo may have committed. Check the database before making further changes.",
                                "sqlite_undo_unresolved", "check_history", 409) from None
    return response


def reconcile_command(session_id, command_id, confirmation_token):
    with session_scope(session_id), _lock(_path()), AUTHORIZATION_LOCK:
        get_repository().get_session(session_id, active_only=True)
        command = get_repository().get_command(int(command_id), session_id)
        _authorize_sql(command["sql"])
        try:
            return _run_authorized_command(session_id, int(command_id), confirmation_token, reconcile_only=True)
        except ConnectionFailure as error:
            if error.code == "postgres_recovery_required":
                from .observability import recovery_failure
                recovery_failure(get_repository(), command)
            raise


def decline_command(session_id, command_id, confirmation_token):
    with session_scope(session_id), _lock(_path()), AUTHORIZATION_LOCK:
        repository = get_repository()
        connector = _connector.get()
        if connector:
            command = repository.get_command(int(command_id), session_id)
            if command["status"] == "pending" and command["requires_confirmation"]:
                repository._verify_token(command, confirmation_token)
                execution = postgres_execution.Execution(repository, _session.get(), command, connector.config)
                reserved, _ = execution.outcome()
                if reserved:
                    raise postgres_execution.unresolved()
        command = repository.decline_command(session_id, int(command_id), confirmation_token)
        declined = [command["command_id"]]
        for following in repository.get_request(command["request_id"])["commands"]:
            if following["command_id"] > command["command_id"] and following["status"] == "pending":
                repository.decline_command(session_id, following["command_id"], following["confirmation_token"])
                declined.append(following["command_id"])
        return {**_display(command), "declined_command_ids": declined}


def start_uploaded_session(first_name, last_name, email, name, contents, account_id=None):
    if not contents or len(contents) > MAX_DATABASE_BYTES:
        raise ValueError("Choose a SQLite file between 1 byte and 25 MB.")
    UPLOAD_DIRECTORY.mkdir(parents=True, exist_ok=True)
    path = UPLOAD_DIRECTORY / (uuid.uuid4().hex + ".sqlite3")
    try:
        path.write_bytes(contents)
        result = start_session(first_name, last_name, email, path=path, name=Path(name or "connected.sqlite3").name, account_id=account_id)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return result


def connect_upload(session_id, name, contents):
    current = get_repository().get_session(session_id, active_only=True)
    result = start_uploaded_session(current["first_name"], current["last_name"], current["email"], name, contents, account_id=current.get("account_id"))
    end_session(session_id)
    return result


def reset_session(session_id, sample=False):
    current = get_repository().get_session(session_id, active_only=True)
    if current.get("account_id") is not None:
        with AUTHORIZATION_LOCK:
            store = WorkspaceStore(get_repository())
            workspace_id = store.access(current['account_id'], current['database_id'])['workspace_id']
            name = store.available_database_name(current['account_id'], workspace_id, 'shop.sqlite')
            result = start_sample_session(current["first_name"], current["last_name"], current["email"], current["account_id"], name=name)
    else:
        result = start_session(current["first_name"], current["last_name"], current["email"], path=ensure_shop_database(), name="shop.sqlite") if sample else start_session(current["first_name"], current["last_name"], current["email"], use_demo=True)
    end_session(session_id)
    return result


def start_sample_session(first_name, last_name, email, account_id, name="shop.sqlite"):
    """Each authenticated user gets a fresh sample, never a shared writable file."""
    path = DATABASE_DIRECTORY / ("sample-" + uuid.uuid4().hex + ".sqlite3")
    try:
        ensure_shop_database(path)
        return start_session(first_name, last_name, email, path=path, name=name, account_id=account_id)
    except Exception:
        path.unlink(missing_ok=True)
        raise


def export_database(session_id, destination):
    destination = Path(destination).expanduser().resolve()
    with session_scope(session_id), _lock(_path()), AUTHORIZATION_LOCK:
        session_access(get_repository(), _session.get(), "export")
        if destination.exists():
            raise ValueError("Choose a new destination; exporting will not overwrite an existing file.")
        try:
            with db(readonly=True) as source, sqlite3.connect(destination, factory=Conn) as output:
                source.backup(output)
        except Exception:
            destination.unlink(missing_ok=True)
            raise
    return destination

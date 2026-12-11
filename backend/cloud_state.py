"""Durable, bounded SQLite snapshots for the free Azure development deployment.

SQLite executes on local scratch disk, never an App Service network mount.
An Azure SQL transaction locks the application state while a request runs and
commits its snapshot before an HTTP response is released. This deliberately
serializes requests: it is a small-project adapter, not a scale-out database.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from io import BytesIO
from pathlib import PurePosixPath
from pathlib import Path
import hashlib
import logging
import os
import shutil
import tempfile
import time
import zipfile

from . import settings


class StateUnavailable(RuntimeError):
    def __init__(self, message, *, retry_safe=False):
        super().__init__(message)
        self.retry_safe = retry_safe


class StateLimit(StateUnavailable):
    pass


MAX_STATE_BYTES = 64 * 1024 * 1024
MAX_STATE_FILES = 256
OPTIONAL_STATE_RESERVE = 4 * 1024 * 1024
_optional_state = ContextVar("cloud_optional_state", default=False)
SCRATCH_MARKER = ".cloud-scratch"
CLEAN_MARKER = ".cloud-clean"
LOCAL_FILES = {SCRATCH_MARKER, CLEAN_MARKER}
SCRATCH_LOCK_SECONDS = 10
_version = None
_store_identity = None


def failure_chain(error):
    """Inspect driver causes without parsing potentially sensitive error text."""
    seen = set()
    current = error
    while current is not None and id(current) not in seen and len(seen) < 4:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def sql_error_codes(error):
    codes = set()
    for current in failure_chain(error):
        for name in ("msg_no", "number"):
            code = getattr(current, name, None)
            if type(code) is int and code > 0:
                codes.add(code)
    return codes


def log_failure(stage, work_started, error):
    """Keep SQL diagnostics useful without recording credentials or user data."""
    types = [type(current).__name__ for current in failure_chain(error)]
    codes = sql_error_codes(error)
    logging.getLogger(__name__).error(
        "Cloud state failure stage=%s work_started=%s error_types=%s sql_codes=%s",
        stage, work_started, ",".join(types), ",".join(str(code) for code in sorted(codes)) or "none",
    )


def scratch_root(root):
    """Never clear a checkout or an existing user database directory."""
    if root.is_symlink():
        raise StateUnavailable("Cloud scratch storage cannot be a symbolic link.")
    root = root.resolve()
    roots = {Path("/tmp").resolve(), Path(tempfile.gettempdir()).resolve()}
    if root.name != "data-genie" or root.is_symlink() or not any(parent in root.parents for parent in roots):
        raise StateUnavailable("Use a dedicated temporary data-genie directory for cloud scratch storage.")
    if settings.ROOT == root or settings.ROOT in root.parents or root in settings.ROOT.parents:
        raise StateUnavailable("Cloud scratch storage must be outside the project.")
    marker = root / SCRATCH_MARKER
    if marker.is_symlink():
        raise StateUnavailable("Cloud scratch marker cannot be a symbolic link.")
    if root.exists() and any(root.iterdir()) and not marker.is_file():
        raise StateUnavailable("Refusing to overwrite an unmarked data directory.")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    marker.touch(mode=0o600, exist_ok=True)


@contextmanager
def scratch_lock(root):
    # The marker's inode is kept across restores. The OS releases the lock
    # on process exit, even if Python never runs the transaction cleanup.
    import fcntl

    try:
        scratch_root(root)
        descriptor = os.open(root / SCRATCH_MARKER, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as error:
        log_failure("scratch_lock", False, error)
        raise StateUnavailable("Cloud scratch storage is temporarily unavailable.", retry_safe=True) from None
    try:
        deadline = time.monotonic() + SCRATCH_LOCK_SECONDS
        try:
            while True:
                try:
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise StateUnavailable("Cloud storage is busy. No request was run. Try again shortly.",
                                               retry_safe=True) from None
                    time.sleep(min(remaining, 0.05))
        except OSError as error:
            log_failure("scratch_lock", False, error)
            raise StateUnavailable("Cloud scratch storage is temporarily unavailable.", retry_safe=True) from None
        yield
    finally:
        os.close(descriptor)


def state_files(root):
    scratch_root(root)
    paths = list(root.rglob("*"))
    if any(path.is_symlink() for path in paths):
        raise StateLimit("The free workspace file limit has been reached.")
    files = sorted(path for path in paths if path.is_file()
                   and not (path.parent == root and path.name == CLEAN_MARKER))
    if len(files) > MAX_STATE_FILES:
        raise StateLimit("The free workspace file limit has been reached.")
    if sum(path.stat().st_size for path in files) > MAX_STATE_BYTES:
        raise StateLimit("The free workspace storage limit has been reached. Download data before adding more.")
    return files


def snapshot(root):
    """Bound both the expanded and encoded data, including repository history."""
    files = state_files(root)
    output = BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        for path in files:
            archive.write(path, path.relative_to(root).as_posix())
    result = output.getvalue()
    if len(result) > MAX_STATE_BYTES:
        raise StateLimit("The free workspace storage limit has been reached.")
    return result


def restore(root, payload):
    """Validate the entire archive before replacing any scratch files."""
    scratch_root(root)
    entries = []
    if payload:
        if len(payload) > MAX_STATE_BYTES:
            raise StateUnavailable("The stored workspace exceeds its supported size.")
        with zipfile.ZipFile(BytesIO(payload)) as archive:
            members = archive.infolist()
            if len(members) > MAX_STATE_FILES or sum(item.file_size for item in members) > MAX_STATE_BYTES:
                raise StateUnavailable("The stored workspace exceeds its supported size.")
            for item in members:
                path = PurePosixPath(item.filename)
                if (path.is_absolute() or ".." in path.parts or "\\" in item.filename
                        or not path.parts or item.is_dir() or (item.external_attr >> 16) & 0o170000 == 0o120000):
                    raise StateUnavailable("The stored workspace contains an invalid path.")
                contents = archive.read(item)
                if not (len(path.parts) == 1 and path.name in LOCAL_FILES):
                    entries.append((path, contents))
    # Keep the local ownership marker in place so an interrupted restore
    # can be retried safely even if some cached files have been replaced.
    (root / CLEAN_MARKER).unlink(missing_ok=True)
    for child in root.iterdir():
        if child.name in LOCAL_FILES:
            continue
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        else:
            child.unlink()
    for relative, content in entries:
        destination = root.joinpath(*relative.parts)
        destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        destination.write_bytes(content)
        destination.chmod(0o600)
    from . import workbench
    workbench._repositories.clear()


def connect():
    import certifi
    import pytds
    from .cloud_tls import install_hostname_verifier
    host = settings.value("GENIE_SQL_HOST").strip()
    if not host.endswith(".database.windows.net") or "/" in host or ":" in host:
        raise StateUnavailable("Configure the Azure SQL server hostname.")
    install_hostname_verifier()
    return pytds.connect(
        server=host, database=settings.value("GENIE_SQL_DATABASE"),
        user=settings.value("GENIE_SQL_USER"), password=settings.value("GENIE_SQL_PASSWORD"),
        cafile=certifi.where(), validate_host=True, enc_login_only=False,
        # A paused/free-quota database otherwise gets retried for a full minute.
        # Bound connection setup, leaving statement/write acknowledgement timeouts
        # unchanged. The browser can offer an explicit safe connection retry.
        login_timeout=6, disable_connect_retry=True, timeout=180, autocommit=False,
    )


def binary_payload(payload):
    # Plain bytes are inferred as text by python-tds. ZIP snapshots must be
    # explicitly binary, including snapshots larger than 8,000 bytes.
    from pytds import Binary
    return Binary(payload)


def _discard_failed_transaction(connection, root, previous, loaded, work_started):
    if connection is not None:
        try:
            connection.rollback()
        except Exception as error:
            log_failure("rollback", work_started, error)
    if loaded and work_started:
        try:
            restore(root, previous)
        except Exception as error:
            log_failure("restore_after_failure", work_started, error)


@contextmanager
def transaction():
    """Keep the acknowledged state durable, or fail without silently going ephemeral."""
    global _version, _store_identity
    root = settings.data_directory()
    if not settings.value("GENIE_DATA_DIR") or root == settings.ROOT / "db" or root.is_symlink():
        raise StateUnavailable("Cloud scratch storage must be separate from local user data.")
    if not settings.public_url() or not settings.value("GENIE_CONNECTION_KEY"):
        raise StateUnavailable("Cloud HTTPS origin and encryption key must be configured.")
    identity = (str(root), settings.value("GENIE_SQL_HOST"), settings.value("GENIE_SQL_DATABASE"))
    with scratch_lock(root):
        clean = root / CLEAN_MARKER
        connection = None
        previous = None
        changed = False
        loaded = False
        work_started = False
        stage = "connect"
        try:
            connection = connect()
            stage = "prepare"
            cursor = connection.cursor()
            cursor.execute("IF OBJECT_ID(N'dbo.data_genie_state', N'U') IS NULL "
                           "CREATE TABLE dbo.data_genie_state (id int NOT NULL PRIMARY KEY CHECK(id=1), "
                           "revision bigint NOT NULL, payload varbinary(max) NULL)")
            stage = "load"
            cursor.execute("SELECT revision,payload FROM dbo.data_genie_state WITH (UPDLOCK,HOLDLOCK) WHERE id=1")
            row = cursor.fetchone()
            revision, previous = (row[0], bytes(row[1]) if row[1] is not None else None) if row else (0, None)
            loaded = True
            if row is None:
                cursor.execute("INSERT INTO dbo.data_genie_state(id,revision,payload) VALUES(1,0,NULL)")
            stage = "restore"
            reload = not clean.is_file() or _version != revision or _store_identity != identity
            # Invalidate before restore or request work. An interrupted operation
            # must reload the authoritative snapshot even at the same revision.
            clean.unlink(missing_ok=True)
            if reload:
                restore(root, previous)
                _version, _store_identity = revision, identity
            # Compare file contents rather than ZIP timestamps.
            before, expanded_size = fingerprint(root)
            stage = "request"
            work_started = True
            capacity = _optional_state.set(expanded_size < MAX_STATE_BYTES - OPTIONAL_STATE_RESERVE)
            try:
                yield
            finally:
                _optional_state.reset(capacity)
            stage = "snapshot"
            changed = before != fingerprint(root)[0]
            if changed:
                current = snapshot(root)
                stage = "persist"
                cursor.execute("UPDATE dbo.data_genie_state SET revision=revision+1,payload=%s WHERE id=1", (binary_payload(current),))
            stage = "commit"
            connection.commit()
            _version = revision + int(changed)
            try:
                clean.touch(mode=0o600)
            except OSError as error:
                # The commit succeeded. A missing marker forces a reload.
                log_failure("mark_clean", work_started, error)
        except StateUnavailable:
            _version = None
            _discard_failed_transaction(connection, root, previous, loaded, work_started)
            raise
        except Exception as error:
            log_failure(stage, work_started, error)
            _version = None
            _discard_failed_transaction(connection, root, previous, loaded, work_started)
            if work_started:
                message = "Data Genie could not confirm that the result was saved. Check History before retrying a change."
            elif 42119 in sql_error_codes(error):
                message = ("The site's database is paused because its monthly allowance has been used. "
                           "No request was run. The site owner needs to restore storage access.")
            else:
                message = "Cloud storage is temporarily unavailable. No request was run. Try again in a moment."
            raise StateUnavailable(message, retry_safe=not work_started) from None
        finally:
            if connection is not None:
                try:
                    connection.close()
                except Exception as error:
                    # Connection cleanup cannot change an acknowledged commit
                    # or the failure already being reported to the caller.
                    log_failure("close", work_started, error)


def can_record_optional_state():
    return _optional_state.get()


def fingerprint(root):
    digest = hashlib.sha256()
    size = 0
    for path in state_files(root):
        data = path.read_bytes()
        size += len(data)
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(hashlib.sha256(data).digest())
    return digest.digest(), size

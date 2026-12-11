"""HTTP workspace endpoints; all mutations use WorkspaceStore's live owner checks."""

import re
import base64
from pathlib import Path
import tempfile
from urllib.parse import parse_qs, urlparse

from . import workbench
from .reports import ReportStore
from . import report_pdf
from .workspaces import WorkspaceStore, AUTHORIZATION_LOCK


def store():
    return WorkspaceStore(workbench.get_repository())


def owned_workspace(account_id, workspace_id=None):
    service = store()
    workspace = (service.get_workspace(account_id, workspace_id)["workspace"] if workspace_id is not None
                 else service.ensure_personal(account_id))
    if workspace["role"] != "owner":
        raise PermissionError("Only the workspace owner can add or connect databases.")
    return workspace["workspace_id"]


def attach_session(account_id, workspace_id, result):
    store().attach_database(account_id, workspace_id, result["database_id"])
    with workbench.session_scope(result["session_id"]):
        return workbench.database_info()


def create_database(user, payload):
    """Serialize name reservation, file creation and workspace attachment."""
    account_id = user['account_id']
    identity = (user['first_name'], user['last_name'], user['email'])
    mode = payload.get('database_mode')
    if mode is None and payload.get('use_demo') is True:
        mode = 'demo'
    with AUTHORIZATION_LOCK:
        workspace_id = owned_workspace(account_id, payload.get('workspace_id'))
        if mode == 'postgresql':
            name = workbench.connection_config(payload)['name']
        elif mode in {'demo', 'sample'}:
            name = 'shop.sqlite'
        elif mode in {'create', 'upload'}:
            name = workbench.database_filename(payload.get('name' if mode == 'upload' else 'database_name'))
        else:
            raise ValueError('Choose a database: create a new one, attach a SQLite file, or explicitly use the demo.')
        store().assert_database_name(account_id, workspace_id, name)
        if mode == 'postgresql':
            result = workbench.start_postgres_session(account_id, payload)
        elif mode in {'demo', 'sample'}:
            result = workbench.start_sample_session(*identity, account_id=account_id)
        elif mode == 'create':
            result = workbench.create_database_session(*identity, name=name, starter=payload.get('starter', False) is True, account_id=account_id)
        else:
            contents = base64.b64decode(payload.get('contents', ''), validate=True)
            result = workbench.start_uploaded_session(*identity, name, contents, account_id=account_id)
        return attach_session(account_id, workspace_id, result)


def get(handler, path, user):
    account_id = user["account_id"]
    observability = re.fullmatch(r"/api/workspaces/([A-Za-z0-9-]+)/observability", path)
    if observability:
        from .observability import workspace_feed
        handler.json(workspace_feed(workbench.get_repository(), account_id, observability[1]))
        return True
    database_download = re.fullmatch(r'/api/databases/([1-9][0-9]*)/download', path)
    if database_download:
        from .database_lifecycle import export_database
        format = parse_qs(urlparse(handler.path).query).get('format', ['sqlite'])[0]
        with tempfile.TemporaryDirectory(prefix='data-genie-export-') as directory:
            destination = Path(directory) / 'export'
            name = export_database(workbench.get_repository(), account_id, int(database_download[1]), destination, format)
            extension, content_type = {'sqlite': ('.sqlite3', 'application/vnd.sqlite3'), 'csv': ('.zip', 'application/zip'), 'sql': ('.sql', 'application/sql')}[format]
            handler.send_body(destination.read_bytes(), content_type, filename=Path(name).stem + extension)
        return True
    transfer = re.fullmatch(r'/api/ownership-transfers/([A-Za-z0-9_-]+)', path)
    if transfer:
        from .ownership_transfers import OwnershipTransfers
        handler.json(OwnershipTransfers(workbench.get_repository()).review(account_id, transfer[1]))
        return True
    if path == "/api/workspaces":
        handler.json(store().list_workspaces(account_id))
        return True
    reports = re.fullmatch(r"/api/workspaces/([A-Za-z0-9-]+)/reports", path)
    if reports:
        handler.json(ReportStore(workbench.get_repository()).list_reports(account_id, reports[1]))
        return True
    report_live = re.fullmatch(r"/api/workspaces/([A-Za-z0-9-]+)/reports/([A-Za-z0-9-]+)/live", path)
    if report_live:
        from .report_collaboration import ReportCollaboration
        query = parse_qs(urlparse(handler.path).query)
        try:
            after = int(query.get('after', ['0'])[0])
        except (ValueError, TypeError):
            raise ValueError('Choose a valid live report revision.') from None
        handler.json(ReportCollaboration(workbench.get_repository()).live(
            account_id, report_live[1], report_live[2], after, query.get('client_id', [''])[0]))
        return True
    report_download = re.fullmatch(r"/api/workspaces/([A-Za-z0-9-]+)/reports/([A-Za-z0-9-]+)/pdf", path)
    if report_download:
        report = ReportStore(workbench.get_repository()).get_report(account_id, report_download[1], report_download[2])
        try:
            content = report_pdf.render_report(report)
        except report_pdf.PdfExportUnavailable as error:
            handler.json({'error': str(error), 'code': 'pdf_export_unavailable'}, 503)
            return True
        handler.send_body(content, 'application/pdf', filename=report_pdf.filename(report['title']))
        return True
    history = re.fullmatch(r"/api/workspaces/([A-Za-z0-9-]+)/reports/([A-Za-z0-9-]+)/versions(?:/([1-9][0-9]{0,17}))?", path)
    if history:
        handler.json(ReportStore(workbench.get_repository()).report_versions(
            account_id, history[1], history[2], int(history[3]) if history[3] else None))
        return True
    match = re.fullmatch(r"/api/workspaces/([A-Za-z0-9-]+)", path)
    if match:
        handler.json(store().get_workspace(account_id, match[1]))
        return True
    return False


def post(handler, path, user):
    database_delete = re.fullmatch(r'/api/databases/([1-9][0-9]*)/delete', path)
    if database_delete:
        from .database_lifecycle import remove_database
        payload = handler.read_json(4096)
        handler.json(remove_database(workbench.get_repository(), user['account_id'], int(database_delete[1]), payload.get('name')))
        return True
    transfer = re.fullmatch(r'/api/ownership-transfers/([A-Za-z0-9_-]+)/(accept|decline|cancel)', path)
    start = re.fullmatch(r'/api/workspaces/([A-Za-z0-9-]+)/ownership-transfer', path)
    if transfer or start:
        from .ownership_transfers import OwnershipTransfers
        service = OwnershipTransfers(workbench.get_repository())
        payload = handler.read_json(16 * 1024)
        if start:
            result = service.create(user['account_id'], start[1], payload, handler.login_token(), handler.client_address[0])
        else:
            result = service.decide(user['account_id'], transfer[1], transfer[2], payload, handler.login_token(), handler.client_address[0])
        handler.json(result)
        return True
    if not (path == "/api/workspaces" or path.startswith("/api/workspaces/")):
        return False
    payload = handler.read_json(128 * 1024)
    account_id = user["account_id"]
    service = store()
    if path == "/api/workspaces":
        handler.json(service.create_workspace(account_id, payload.get("name")), 201)
        return True
    if path == "/api/workspaces/invitations/accept":
        handler.json(service.accept_invitation(account_id, payload.get("invitation_id"), payload.get("token")))
        return True
    reports = re.fullmatch(r"/api/workspaces/([A-Za-z0-9-]+)/reports(?:/(generate))?", path)
    if reports:
        service = ReportStore(workbench.get_repository())
        result = (service.generate(account_id, reports[1], payload) if reports[2]
                  else service.save_report(account_id, reports[1], payload))
        handler.json(result)
        return True
    report_live = re.fullmatch(r"/api/workspaces/([A-Za-z0-9-]+)/reports/([A-Za-z0-9-]+)/live", path)
    if report_live:
        from .report_collaboration import ReportCollaboration
        result = ReportCollaboration(workbench.get_repository()).edit(account_id, report_live[1], report_live[2], payload)
        handler.json(result, 400 if 'error' in result else 200)
        return True
    history_restore = re.fullmatch(r"/api/workspaces/([A-Za-z0-9-]+)/reports/([A-Za-z0-9-]+)/versions/([1-9][0-9]{0,17})/restore", path)
    if history_restore:
        result = ReportStore(workbench.get_repository()).restore_version(
            account_id, history_restore[1], history_restore[2], int(history_restore[3]), payload)
        handler.json(result, 409 if 'error' in result else 200)
        return True
    lifecycle = re.fullmatch(r"/api/workspaces/([A-Za-z0-9-]+)/reports/([A-Za-z0-9-]+)/(delete|move|restore)", path)
    if lifecycle:
        workspace_id, report_id, action = lifecycle.groups()
        service = ReportStore(workbench.get_repository())
        version = payload.get('version')
        if action == 'move':
            result = service.move_report(account_id, workspace_id, report_id, payload.get('workspace_id'), version)
        elif action == 'restore':
            result = service.restore_report(account_id, workspace_id, report_id, version)
        else:
            result = service.delete_report(account_id, workspace_id, report_id, version)
        handler.json(result, 409 if 'error' in result else 200)
        return True
    match = re.fullmatch(r"/api/workspaces/([A-Za-z0-9-]+)/(invite|members|remove|grants|invitations/revoke|open|attach|delete)", path)
    if not match:
        handler.json({"error": "Not found."}, 404)
        return True
    workspace_id, action = match.groups()
    if action == "invite":
        handler.json(service.invite(account_id, workspace_id, payload.get("email"), payload.get("role", "member")), 201)
    elif action == "delete":
        handler.json(service.delete_workspace(account_id, workspace_id, payload.get("name")))
    elif action == "members":
        handler.json(service.set_member_role(account_id, workspace_id, payload.get("account_id"), payload.get("role")))
    elif action == "remove":
        handler.json(service.remove_member(account_id, workspace_id, payload.get("account_id")))
    elif action == "grants":
        handler.json(service.set_grant(account_id, workspace_id, payload.get("account_id"), payload.get("database_id"), payload.get("permissions")))
    elif action == "invitations/revoke":
        handler.json(service.revoke_invitation(account_id, workspace_id, payload.get("invitation_id")))
    elif action == "attach":
        handler.json(service.attach_database(account_id, workspace_id, payload.get("database_id")))
    elif action == "open":
        with AUTHORIZATION_LOCK:
            current = handler.owned_session(handler.headers["X-Session-ID"], user, check_access=False) if handler.headers.get("X-Session-ID") else None
            session = service.open_database(account_id, workspace_id, payload.get("database_id"))
            try:
                with workbench.session_scope(session["session_id"]):
                    workbench._sync(session)
                    result = workbench.database_info()
            except Exception:
                workbench.get_repository().end_session(session["session_id"])
                raise
        if current and current["session_id"] != session["session_id"]:
            workbench.end_session(current["session_id"])
        handler.json(result)
    return True

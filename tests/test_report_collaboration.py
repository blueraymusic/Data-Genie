"""Concurrent live drafts merge without changing the reviewed report snapshot."""
import random
import unittest

from backend import report_collaboration as collaboration, workbench
from backend.repository import Repository
from tests.test_http import HttpHarness
from tests import test_reports as fixture


class TextOperationTests(unittest.TestCase):
    def test_concurrent_insert_replace_and_delete_operations_converge_with_unicode(self):
        rng = random.Random(932)
        for _ in range(500):
            text = ''.join(rng.choice('abc😀é') for _ in range(rng.randrange(15)))
            operations = []
            for side in range(2):
                start = rng.randrange(len(text) + 1)
                end = rng.randrange(start, len(text) + 1)
                inserted = ''.join(rng.choice('XYZ💡') for _ in range(rng.randrange(5)))
                operation = []
                for part in (start, -(end - start), inserted, len(text) - end):
                    collaboration.append(operation, part)
                operations.append(operation)
            left, right = operations
            after_left, after_right = collaboration.transform(left, right, True)
            self.assertEqual(collaboration.apply(collaboration.apply(text, left), after_right),
                             collaboration.apply(collaboration.apply(text, right), after_left))


class ReportCollaborationHttpTests(HttpHarness, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.clients = {'owner': (self.cookie, self.csrf, self.account)}
        for name in ('member', 'viewer', 'outsider'):
            self.cookie = self.csrf = ''
            status, response = self.request('POST', '/api/auth/register', {
                'first_name': name, 'last_name': 'Fixture', 'email': name + '@example.test', 'password': self.password})
            self.assertEqual(status, 201)
            self.clients[name] = (self.cookie, self.csrf, response['user'])
        self.as_user('owner')
        _, self.workspace = self.request('POST', '/api/workspaces', {'name': 'Live report team'})
        self.workspace_id = self.workspace['workspace_id']
        self.database_id = self.session['database_id']
        self.request('POST', self.route('attach'), {'database_id': self.database_id})
    as_user = fixture.ReportHttpTests.as_user
    route = fixture.ReportHttpTests.route
    invite = fixture.ReportHttpTests.invite
    accept = fixture.ReportHttpTests.accept
    join = fixture.ReportHttpTests.join
    forbidden = fixture.ReportHttpTests.forbidden
    create_report = fixture.ReportHttpTests.create_report

    def live_draft(self):
        self.join('member')
        self.as_user('member')
        report = self.create_report(body='ab😀cd')
        path = self.route('reports') + '/' + report['report_id'] + '/live'
        status, initial = self.request('GET', path + '?after=0&client_id=member-tab')
        self.assertEqual(status, 200, initial)
        return report, path

    def edit(self, path, operation_id, operation, base=0, field='body', client='member-tab'):
        return self.request('POST', path, {'client_id': client, 'operation_id': operation_id,
            'field': field, 'base_revision': base, 'operation': operation})

    def test_version_restore_blocks_editors_and_never_replays_a_prior_restore(self):
        report, live_path = self.live_draft()
        path = self.route('reports') + '/' + report['report_id'] + '/versions'
        self.as_user('owner')
        self.assertEqual(self.request('POST', self.route('reports'), {**report, 'body': 'Reviewed second version.'})[0], 200)
        status, comparison = self.request('GET', path + '/1')
        self.assertEqual(status, 200, comparison)
        self.assertEqual(comparison['version']['body'], 'ab😀cd')
        payload = {'current_version': comparison['current']['version'], 'live_revision': comparison['live_revision']}
        restore = path + '/1/restore'
        self.assertEqual(self.request('POST', restore, payload)[0], 409)
        with workbench.get_repository()._connection(write=True) as connection:
            connection.execute("UPDATE report_live_editors SET last_seen=0 WHERE report_id=?", (report['report_id'],))
        self.assertEqual(self.request('POST', restore, payload), (200, {'restored': True, 'version': 3}))
        self.assertEqual(self.request('POST', restore, payload)[0], 400)
        status, versions = self.request('GET', path)
        self.assertEqual(status, 200, versions)
        self.assertEqual([item['version'] for item in versions['versions']], [3, 2, 1])
        self.assertEqual(versions['versions'][0]['restored_from'], 1)
        self.as_user('member')
        response = self.request('GET', live_path + '?after=1&client_id=member-tab')[1]
        self.assertTrue(response['restored'])
        self.assertEqual(response['document']['body'], 'ab😀cd')
        status, conflict = self.edit(live_path, 'late-edit', [24, ' Local text'], base=1)
        self.assertEqual(status, 400, conflict)
        self.assertIn('Your local writing is kept', conflict['error'])
        self.as_user('outsider')
        self.assertEqual(self.request('GET', path)[0], 403)

    def test_checkpoint_history_skips_saves_with_identical_content(self):
        report = self.create_report(body='Initial text')
        path = self.route('reports') + '/' + report['report_id'] + '/versions'
        self.assertEqual(self.request('POST', self.route('reports'), report)[0], 200)
        edited = {**report, 'version': 2, 'body': 'New text'}
        self.assertEqual(self.request('POST', self.route('reports'), edited)[0], 200)
        status, history = self.request('GET', path)
        self.assertEqual(status, 200, history)
        self.assertEqual([item['version'] for item in history['versions']], [3, 1])

    def test_restoring_an_old_checkpoint_preserves_all_reviewed_versions(self):
        report = self.create_report(body='First checkpoint')
        base = self.route('reports') + '/' + report['report_id']
        for version in range(1, 23):
            status, result = self.request('POST', self.route('reports'), {
                **report, 'version': version, 'body': f'Reviewed version {version + 1}',
            })
            self.assertEqual(status, 200, result)
        status, restored = self.request('POST', base + '/versions/1/restore', {
            'current_version': 23, 'live_revision': None,
        })
        self.assertEqual((status, restored), (200, {'restored': True, 'version': 24}))
        status, history = self.request('GET', base + '/versions')
        self.assertEqual(status, 200, history)
        self.assertEqual([item['version'] for item in history['versions']], list(range(24, 0, -1)))
        self.assertEqual(history['versions'][0]['restored_from'], 1)
        comparison = self.request('GET', base + '/versions/23')[1]
        self.assertEqual(comparison['version']['body'], 'Reviewed version 23')
        self.assertEqual(comparison['current']['body'], 'First checkpoint')

    def test_version_restore_preserves_shared_draft_after_editors_disconnect(self):
        report, live_path = self.live_draft()
        self.as_user('owner')
        reviewed = {**report, 'body': 'Second reviewed version.'}
        self.assertEqual(self.request('POST', self.route('reports'), reviewed)[0], 200)
        self.as_user('member')
        status, edited = self.edit(live_path, 'unsaved-note', [24, ' Working note.'], base=1)
        self.assertEqual(status, 200, edited)
        with workbench.get_repository()._connection(write=True) as connection:
            connection.execute('UPDATE report_live_editors SET last_seen=0 WHERE report_id=?', (report['report_id'],))
        self.as_user('owner')
        path = live_path.removesuffix('/live') + '/versions/1'
        comparison = self.request('GET', path)[1]
        status, blocked = self.request('POST', path + '/restore', {
            'current_version': comparison['current']['version'], 'live_revision': comparison['live_revision'],
        })
        self.assertEqual(status, 409, blocked)
        draft = self.request('GET', live_path + '?after=0&client_id=owner-tab')[1]['document']
        self.assertEqual(draft['body'], 'Second reviewed version. Working note.')

    def test_observability_is_owner_scoped_and_rejection_events_are_deduplicated(self):
        self.as_user('owner')
        status, empty = self.request('GET', self.route('observability'))
        self.assertEqual(status, 200, empty)
        self.assertEqual(empty['events'], [])
        report, live_path = self.live_draft()
        route = self.route('observability')
        self.assertEqual(self.request('GET', route)[0], 403)
        self.as_user('owner')
        self.assertEqual(self.edit(live_path, 'owner-edit', [5, ' private report text'], client='owner-tab')[0], 200)
        self.as_user('member')
        for _ in range(2):
            self.assertEqual(self.request('POST', live_path.removesuffix('/live') + '/delete',
                                          {'version': report['version']})[0], 409)
        self.as_user('owner')
        _, feed = self.request('GET', route)
        self.assertEqual({event['event'] for event in feed['events']}, {'Report created', 'Concurrent report editing'})
        self.assertEqual(len(feed['events']), 2)
        self.assertNotIn('private report text', str(feed))
        self.assertEqual(feed['active']['editors'], 2)
        self.as_user('outsider')
        self.assertEqual(self.request('GET', route)[0], 403)

    def test_concurrent_typing_merges_idempotently_and_remains_a_working_draft(self):
        report, path = self.live_draft()
        self.assertEqual(self.edit(path, 'member-op', [1, 'M', 4])[0], 200)
        self.as_user('owner')
        initial = self.request('GET', path + '?after=0&client_id=owner-tab')[1]
        self.assertEqual(initial['collaborators'][0]['first_name'], 'member')
        status, result = self.edit(path, 'owner-op', [1, 'O', 4], client='owner-tab')
        self.assertEqual(status, 200, result)
        self.assertEqual(result['document']['body'], 'aMOb😀cd')
        self.assertEqual(result['document']['revision'], 2)
        self.assertEqual(self.edit(path, 'owner-op', [1, 'O', 4], client='owner-tab')[1]['document']['body'], 'aMOb😀cd')
        status, result = self.edit(path, 'delete-op', [2, -1, 2], client='owner-tab')
        self.assertEqual(status, 200, result)
        self.assertEqual(result['document']['body'], 'aMObcd')
        snapshot = self.request('GET', self.route('reports'))[1]['reports'][0]
        self.assertEqual(snapshot['body'], report['body'])
        self.assertEqual(snapshot['version'], 1)
        changes = self.request('GET', path + '?after=2&client_id=owner-tab')[1]
        self.assertEqual([row['revision'] for row in changes['operations']], [3])

    def test_saving_requires_the_exact_live_revision_and_publication_ends_author_editing(self):
        report, path = self.live_draft()
        self.edit(path, 'member-op', [1, 'M', 4])
        self.as_user('owner')
        for payload in (report, {**report, 'collaboration_revision': 0}, {**report, 'collaboration_revision': 1}):
            self.assertEqual(self.request('POST', self.route('reports'), payload)[0], 400)
        live = self.request('GET', path + '?after=0&client_id=owner-tab')[1]['document']
        payload = {**report, 'title': live['title'], 'body': live['body'], 'version': live['base_version'],
                   'collaboration_revision': live['revision'], 'published': True}
        self.assertEqual(self.request('POST', self.route('reports'), payload)[0], 200)
        self.assertEqual(self.request('GET', self.route('reports'))[1]['reports'][0]['body'], 'aMb😀cd')
        self.as_user('member')
        self.forbidden('GET', path + '?after=1&client_id=member-tab')
        self.assertEqual(self.edit(path, 'late-op', [6, '!'], 1)[0], 403)

    def test_creator_cannot_delete_an_active_draft_and_can_restore_it_after_editors_leave(self):
        report, path = self.live_draft()
        self.as_user('owner')
        status, edited = self.edit(path, 'owner-unsaved', [5, ' unsaved'], client='owner-tab')
        self.assertEqual(status, 200, edited)
        self.assertEqual(edited['document']['body'], 'ab😀cd unsaved')

        self.as_user('member')
        status, live = self.request('GET', path + '?after=0&client_id=member-tab')
        self.assertEqual(status, 200, live)
        self.assertIn('owner-tab', [editor['client_id'] for editor in live['collaborators']])
        saved = self.request('GET', self.route('reports'))[1]['reports'][0]
        self.assertEqual((saved['version'], saved['body']), (report['version'], report['body']))
        delete_path = self.route('reports') + '/' + report['report_id'] + '/delete'
        status, result = self.request('POST', delete_path, {'version': saved['version']})
        self.assertEqual(status, 409, result)
        self.assertEqual(result['code'], 'report_editors_active')

        self.as_user('owner')
        _, current = self.request('GET', path + '?after=1&client_id=owner-tab')
        self.assertEqual(current['lifecycle_notice'], 'delete')
        self.assertEqual(current['document']['body'], 'ab😀cd unsaved')
        with workbench.get_repository()._connection(write=True) as connection:
            connection.execute("UPDATE report_live_editors SET last_seen=0 WHERE report_id=?", (report['report_id'],))

        self.as_user('member')
        status, result = self.request('POST', delete_path, {'version': saved['version']})
        self.assertEqual(status, 200, result)
        self.assertTrue(result['deleted'])
        self.forbidden('GET', path + '?after=1&client_id=member-tab')
        _, listing = self.request('GET', self.route('reports'))
        self.assertEqual(listing['reports'], [])
        [deleted] = listing['deleted_reports']
        restore_path = self.route('reports') + '/' + report['report_id'] + '/restore'
        self.as_user('owner')
        self.assertEqual(self.request('GET', self.route('reports'))[1]['deleted_reports'], [])
        self.assertEqual(self.request('POST', restore_path, {'version': deleted['version']})[0], 403)
        self.as_user('member')
        self.assertEqual(self.request('POST', restore_path, {'version': deleted['version']})[0], 200)
        recovered = self.request('GET', path + '?after=0&client_id=member-tab')[1]['document']
        self.assertEqual(recovered['body'], 'ab😀cd unsaved')
        self.assertEqual(recovered['base_version'], deleted['version'] + 1)

    def test_migration_preserves_existing_reviewed_and_working_reports(self):
        report, path = self.live_draft()
        status, result = self.edit(path, 'legacy-edit', [5, ' unsaved'])
        self.assertEqual(status, 200, result)
        repository = workbench.get_repository()
        with repository._connection(write=True) as connection:
            for column in ('deleted_at', 'deleted_by'):
                connection.execute(f'ALTER TABLE workspace_reports DROP COLUMN {column}')
            for column in ('lifecycle_notice', 'notice_at'):
                connection.execute(f'ALTER TABLE report_collaboration DROP COLUMN {column}')
            connection.execute('DROP TABLE stale_preview_events')
            connection.execute('DROP TABLE postgres_execution_intents')
        with Repository(repository.path)._connection() as connection:
            saved = connection.execute('SELECT body,deleted_at FROM workspace_reports WHERE report_id=?',
                                       (report['report_id'],)).fetchone()
            live = connection.execute('SELECT body,lifecycle_notice FROM report_collaboration WHERE report_id=?',
                                      (report['report_id'],)).fetchone()
            self.assertEqual(tuple(saved), ('ab😀cd', None))
            self.assertEqual(tuple(live), ('ab😀cd unsaved', None))
            self.assertEqual(connection.execute('SELECT COUNT(*) FROM stale_preview_events').fetchone()[0], 0)
            self.assertEqual(connection.execute('SELECT COUNT(*) FROM postgres_execution_intents').fetchone()[0], 0)
        self.assertEqual(self.request('GET', path + '?after=0&client_id=member-tab')[0], 200)

    def test_viewers_outsiders_and_removed_members_cannot_read_or_modify_live_drafts(self):
        report, path = self.live_draft()
        self.as_user('outsider')
        self.forbidden('GET', path + '?after=0&client_id=outsider')
        self.assertEqual(self.edit(path, 'outsider-op', ['bad', 5])[0], 403)
        self.as_user('owner')
        self.request('POST', self.route('remove'), {'account_id': self.clients['member'][2]['account_id']})
        self.as_user('member')
        self.forbidden('GET', path + '?after=0&client_id=member-tab')
        self.assertEqual(self.edit(path, 'removed-op', ['bad', 5])[0], 403)

    def test_chart_changes_do_not_bypass_live_snapshot_conflicts(self):
        report, live_path = self.live_draft()
        self.assertEqual(self.edit(live_path, 'working-op', [5, ' draft'])[0], 200)
        self.as_user('owner')
        path = self.route('reports')
        chart = fixture.CHART
        status, result = self.request('POST', path, {**report, 'published': True, 'charts': [chart]})
        self.assertEqual(status, 400, result)
        self.assertIn('live draft', result['error'])
        self.assertEqual(self.request('GET', path)[1]['reports'][0]['charts'], [])

        live = self.request('GET', live_path + '?after=0&client_id=owner-tab')[1]['document']
        reviewed = {**report, 'body': live['body'], 'version': live['base_version'],
                    'collaboration_revision': live['revision'], 'charts': [chart]}
        self.assertEqual(self.request('POST', path, reviewed)[0], 200)
        current = self.request('GET', live_path + '?after=0&client_id=stale-tab')[1]['document']
        stale = {**reviewed, 'version': current['base_version'], 'collaboration_revision': current['revision'],
                 'charts': [{**chart, 'title': 'Stale edits'}]}
        status, result = self.request('POST', path, stale)
        self.assertEqual(status, 400, result)
        self.assertIn('charts changed', result['error'])
        saved = self.request('GET', path)[1]['reports'][0]
        self.assertEqual(saved['body'], 'ab😀cd draft')
        self.assertEqual(saved['charts'], [chart])
        self.assertEqual(saved['charts_revision'], 1)

    def test_operation_history_is_bounded_and_old_pending_edits_are_rejected(self):
        report, path = self.live_draft()
        repository = workbench.get_repository()
        with repository._connection(write=True) as connection:
            for revision in range(1, 41):
                collaboration.record(connection, report['report_id'], revision, 'large-' + str(revision), 'body', ['é' * 20000, -20000], 20000)
            connection.execute('UPDATE report_collaboration SET revision=40 WHERE report_id=?', (report['report_id'],))
            rows = connection.execute('SELECT revision,operation_json FROM report_edit_operations WHERE report_id=? ORDER BY revision', (report['report_id'],)).fetchall()
            self.assertLessEqual(sum(len(row['operation_json'].encode('utf-8')) for row in rows), 1048576)
            self.assertGreater(rows[0]['revision'], 1)
        status, result = self.edit(path, 'stale-op', [5])
        self.assertEqual(status, 400, result)
        self.assertIn('copy it before reopening', result['error'])
        self.assertTrue(self.request('GET', path + '?after=0&client_id=member-tab')[1]['reset'])

    def test_move_preserves_live_working_text_and_advances_the_saved_version(self):
        report, path = self.live_draft()
        self.edit(path, 'working-op', [5, ' draft'])
        self.as_user('owner')
        personal = next(row for row in self.request('GET', '/api/workspaces')[1]['workspaces'] if row['personal'])
        move_path = self.route('reports') + '/' + report['report_id'] + '/move'
        payload = {'workspace_id': personal['workspace_id'], 'version': report['version']}
        status, result = self.request('POST', move_path, payload)
        self.assertEqual(status, 409, result)
        self.as_user('member')
        self.assertEqual(self.request('GET', path + '?after=1&client_id=member-tab')[1]['lifecycle_notice'], 'move')
        with workbench.get_repository()._connection(write=True) as connection:
            connection.execute("UPDATE report_live_editors SET last_seen=0 WHERE report_id=?", (report['report_id'],))
        self.as_user('owner')
        status, result = self.request('POST', move_path, payload)
        self.assertEqual(status, 200, result)
        destination = '/api/workspaces/' + personal['workspace_id'] + '/reports'
        live = self.request('GET', destination + '/' + report['report_id'] + '/live?after=0&client_id=owner')[1]['document']
        self.assertEqual(live['body'], 'ab😀cd draft')
        self.assertEqual(live['base_version'], 2)
        status, result = self.request('POST', destination, {**report, 'body': live['body'],
            'version': live['base_version'], 'collaboration_revision': live['revision']})
        self.assertEqual(status, 200, result)

    def test_sharing_the_reviewed_snapshot_does_not_overwrite_live_working_text(self):
        report, path = self.live_draft()
        self.edit(path, 'working-op', [5, ' draft'])
        self.as_user('owner')
        self.assertEqual(self.request('POST', self.route('reports'), {**report, 'published': True})[0], 200)
        saved = self.request('GET', self.route('reports'))[1]['reports'][0]
        self.assertEqual(saved['body'], 'ab😀cd')
        live = self.request('GET', path + '?after=0&client_id=owner')[1]['document']
        self.assertEqual(live['body'], 'ab😀cd draft')
        self.assertEqual(live['base_version'], 2)
        self.assertTrue(live['published'])
        self.assertEqual(self.request('POST', self.route('reports'), {**saved, 'published': False})[0], 200)
        self.assertEqual(self.request('GET', path + '?after=0&client_id=owner')[1]['document']['body'], live['body'])

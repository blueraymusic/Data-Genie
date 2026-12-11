import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { WorkspaceReports } from './components/WorkspaceReports';
import { applyText } from './lib/textOperations';
const workspace = { workspace_id: 'team', role: 'member' };
const response = (data) => Promise.resolve({ ok: true, json: async () => data });
beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.setAttribute('open', '');
    this.querySelector('[autofocus]')?.focus();
  };
  HTMLDialogElement.prototype.close = function () {
    this.removeAttribute('open');
  };
  vi.stubGlobal(
    'fetch',
    vi.fn(() => response({ reports: [] })),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
it('lets a member start from a template and save a private draft', async () => {
  const user = userEvent.setup();
  render(<WorkspaceReports workspace={workspace} />);
  await screen.findByText('No reports yet. Start with a blank page or a template.');
  await user.click(screen.getByRole('button', { name: 'New report' }));
  await user.type(screen.getByLabelText('Report title'), 'Weekly review');
  await user.click(screen.getByRole('button', { name: 'Use a template' }));
  expect(screen.getByLabelText('Report', { exact: true }).value).toContain('Key findings');
  expect(screen.queryByRole('checkbox')).toBeNull();
  fetch.mockImplementation((path, options) =>
    response(options?.method === 'POST' ? { report_id: 'r1' } : { reports: [] }),
  );
  await user.click(screen.getByRole('button', { name: 'Save report' }));
  await screen.findByText('Draft saved. Only you and the owner can see it.');
  expect(
    JSON.parse(fetch.mock.calls.find(([, options]) => options?.method === 'POST')[1].body),
  ).toMatchObject({ title: 'Weekly review', published: false });
});

it('adds a chart from pasted results and preserves it in the shared report', async () => {
  let report = null;
  fetch.mockImplementation((path, options) => {
    if (options?.method === 'POST') {
      report = {
        ...JSON.parse(options.body),
        report_id: 'sales',
        updated_at: 1,
        version: 1,
        charts_revision: 1,
        can_edit: true,
      };
      return response({ report_id: report.report_id });
    }
    return response({ reports: report ? [report] : [] });
  });
  const user = userEvent.setup();
  render(<WorkspaceReports workspace={{ ...workspace, role: 'owner' }} />);
  await user.click(await screen.findByRole('button', { name: 'New report' }));
  await user.type(screen.getByLabelText('Report title'), 'Revenue review');
  await user.type(screen.getByLabelText('Report', { exact: true }), 'Two periods of sales.');
  await user.click(screen.getByRole('button', { name: 'Add chart' }));
  expect(screen.getByRole('button', { name: 'Save report' }).disabled).toBe(true);
  await user.type(screen.getByLabelText('Chart title'), 'Monthly sales');
  await user.selectOptions(screen.getByLabelText('Chart type'), 'line');
  await user.click(screen.getByLabelText('Chart data'));
  await user.paste('Month\tRegion\tSales\nJan\tNorth\t-2.5\nFeb\tNorth\t9');
  await user.click(screen.getByRole('button', { name: 'Add to report' }));
  expect(screen.getByRole('alert').textContent).toContain('data row 1');
  await user.selectOptions(screen.getByLabelText('Value column'), '2');
  await user.click(screen.getByRole('button', { name: 'Add to report' }));
  await user.click(screen.getByRole('button', { name: 'Preview' }));
  expect(screen.getByRole('img', { name: 'Monthly sales' })).toBeTruthy();
  expect(fetch.mock.calls.some(([, options]) => options?.method === 'POST')).toBe(false);
  await user.click(screen.getByRole('checkbox', { name: /Share with all workspace/ }));
  await user.click(screen.getByRole('button', { name: 'Save report' }));
  await screen.findByText('Report shared with this workspace.');
  expect(await screen.findByRole('img', { name: 'Monthly sales' })).toBeTruthy();
  expect(report).toMatchObject({
    published: true,
    charts: [
      {
        type: 'line',
        title: 'Monthly sales',
        x_label: 'Month',
        y_label: 'Sales',
        points: [
          { label: 'Jan', value: -2.5 },
          { label: 'Feb', value: 9 },
        ],
      },
    ],
  });

  await user.click(screen.getByRole('button', { name: 'Edit report' }));
  await user.click(screen.getByRole('button', { name: 'Edit chart: Monthly sales' }));
  expect(screen.getByLabelText('Chart data').value).toContain('"Jan","-2.5"');
  await user.click(screen.getByRole('button', { name: 'Cancel chart edit' }));
  await user.click(screen.getByRole('button', { name: 'Remove chart: Monthly sales' }));
  await user.click(screen.getByRole('button', { name: 'Save report' }));
  await screen.findByText('Report shared with this workspace.');
  const saves = fetch.mock.calls.filter(([, options]) => options?.method === 'POST');
  expect(JSON.parse(saves.at(-1)[1].body)).toMatchObject({ charts: [], charts_revision: 1 });
  await waitFor(() => expect(screen.queryByRole('img', { name: 'Monthly sales' })).toBeNull());
});

it('generates only after the user supplies notes, and waits for saving', async () => {
  const user = userEvent.setup();
  render(<WorkspaceReports workspace={workspace} />);
  await user.click(screen.getByRole('button', { name: 'New report' }));
  await user.click(screen.getByRole('button', { name: 'Draft with Data Genie AI' }));
  expect(screen.getByRole('button', { name: 'Generate draft' }).disabled).toBe(true);
  await user.type(screen.getByLabelText('What should the report cover?'), 'Orders');
  await user.type(screen.getByLabelText('Source notes or query results'), 'Eight orders.');
  fetch.mockResolvedValue(response({ body: 'There were eight orders.' }));
  await user.click(screen.getByRole('button', { name: 'Generate draft' }));
  await waitFor(() =>
    expect(screen.getByLabelText('Report', { exact: true }).value).toBe('There were eight orders.'),
  );
  const posts = fetch.mock.calls.filter(([, options]) => options?.method === 'POST');
  expect(posts).toHaveLength(1);
  expect(posts[0][0]).toBe('/api/workspaces/team/reports/generate');
});
it('gives viewers a reading surface without creating or editing controls', async () => {
  fetch.mockResolvedValue(
    response({
      reports: [
        {
          report_id: 'r1',
          title: 'Approved findings',
          body: '<script>safe plain text</script>',
          published: true,
          can_edit: false,
          updated_at: 1,
          first_name: 'Ada',
        },
      ],
    }),
  );
  const user = userEvent.setup();
  render(<WorkspaceReports workspace={{ ...workspace, role: 'viewer' }} />);
  await user.click(await screen.findByRole('button', { name: /Approved findings/ }));
  expect(screen.getByRole('dialog', { name: 'Approved findings' })).toBeTruthy();
  expect(
    within(screen.getByRole('dialog')).getByText('<script>safe plain text</script>'),
  ).toBeTruthy();
  expect(screen.queryByRole('button', { name: /New report|Edit report/ })).toBeNull();
  expect(screen.queryByRole('button', { name: 'Delete report', exact: true })).toBeNull();
  expect(screen.getByRole('button', { name: 'Download PDF', exact: true })).toBeTruthy();
});

it('opens a full-screen dialog and protects unsaved writing on close and Escape', async () => {
  const user = userEvent.setup();
  const previousOverflow = document.body.style.overflow;
  render(<WorkspaceReports workspace={workspace} />);
  await user.click(screen.getByRole('button', { name: 'New report' }));
  const dialog = screen.getByRole('dialog', { name: 'New report' });
  expect(dialog.classList.contains('report-overlay')).toBe(true);
  expect(document.body.style.overflow).toBe('hidden');
  expect(document.activeElement).toBe(screen.getByLabelText('Report title'));
  const input = screen.getByLabelText('Report', { exact: true });
  await user.type(input, 'Keep this evidence.');
  await user.click(screen.getByRole('button', { name: 'Close report' }));
  expect(screen.getByRole('alert', { name: 'Unsaved report changes' })).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Keep editing' }));
  expect(input.value).toBe('Keep this evidence.');
  expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Close report' }));
  fireEvent(dialog, new Event('cancel', { bubbles: true, cancelable: true }));
  await user.click(screen.getByRole('button', { name: 'Discard changes' }));
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(document.body.style.overflow).toBe(previousOverflow);
  expect(fetch.mock.calls.some(([, options]) => options?.method === 'POST')).toBe(false);
});

it('compares saved versions in the report overlay and restores only after confirmation', async () => {
  const path = '/api/workspaces/team/reports/r1/versions';
  const earlier = { title: 'Weekly review', body: 'Earlier findings', version: 1, charts: [] };
  let report = {
    ...earlier,
    report_id: 'r1',
    body: 'Current findings',
    version: 2,
    updated_at: 1,
    can_edit: true,
  };
  fetch.mockImplementation((url) => {
    if (url === path)
      return response({ current_version: 2, versions: [{ ...earlier, saved_at: 1 }] });
    if (url === path + '/1')
      return response({ current: report, version: earlier, live_revision: 7 });
    if (url === path + '/1/restore') {
      report = { ...report, body: earlier.body, version: 3 };
      return response({ version: 3 });
    }
    return response({ reports: [report] });
  });
  const user = userEvent.setup();
  render(<WorkspaceReports workspace={workspace} />);
  await user.click(await screen.findByRole('button', { name: /Weekly review/ }));
  const reader = within(screen.getByRole('dialog'));
  await user.click(reader.getByRole('button', { name: 'Version history' }));
  await user.selectOptions(await reader.findByLabelText('Saved version'), '1');
  expect(await reader.findByText('Earlier findings')).toBeTruthy();
  expect(reader.getByText('Current findings')).toBeTruthy();
  await user.click(reader.getByRole('button', { name: 'Restore as a new version' }));
  expect(fetch.mock.calls.some(([, options]) => options?.method === 'POST')).toBe(false);
  await user.click(reader.getByRole('button', { name: 'Confirm restore' }));
  const [, options] = fetch.mock.calls.find(([url]) => url === path + '/1/restore');
  expect(JSON.parse(options.body)).toEqual({ current_version: 2, live_revision: 7 });
  await screen.findByText(/restored as version 3/i);
});

it('keeps the editor open during a save and preserves text when the save fails', async () => {
  const user = userEvent.setup();
  let finish;
  fetch.mockImplementation((path, options) =>
    options?.method === 'POST'
      ? new Promise((resolve) => {
          finish = resolve;
        })
      : response({ reports: [] }),
  );
  render(<WorkspaceReports workspace={workspace} />);
  await user.click(screen.getByRole('button', { name: 'New report' }));
  await user.type(screen.getByLabelText('Report title'), 'Weekly review');
  await user.type(screen.getByLabelText('Report', { exact: true }), 'Verified notes.');
  await user.click(screen.getByRole('button', { name: 'Save report' }));
  expect(screen.getByRole('button', { name: 'Close report' }).disabled).toBe(true);
  fireEvent(screen.getByRole('dialog'), new Event('cancel', { bubbles: true, cancelable: true }));
  expect(screen.queryByRole('button', { name: 'Discard changes' })).toBeNull();
  expect(fetch.mock.calls.filter(([, options]) => options?.method === 'POST')).toHaveLength(1);
  finish({ ok: false, status: 503, json: async () => ({ error: 'Save unavailable. Try again.' }) });
  await screen.findByText('Save unavailable. Try again.');
  expect(screen.getByLabelText('Report', { exact: true }).value).toBe('Verified notes.');
  expect(screen.getByRole('button', { name: 'Close report' }).disabled).toBe(false);
});

it('previews the current writing without saving or losing the draft', async () => {
  const user = userEvent.setup();
  render(<WorkspaceReports workspace={workspace} />);
  await user.click(screen.getByRole('button', { name: 'New report' }));
  await user.type(screen.getByLabelText('Report title'), 'A clear finding');
  await user.type(
    screen.getByLabelText('Report', { exact: true }),
    'Evidence stays with the story.',
  );
  await user.click(screen.getByRole('button', { name: 'Preview', exact: true }));
  expect(screen.getByRole('article', { name: 'Report preview' }).textContent).toContain(
    'Evidence stays with the story.',
  );
  expect(screen.getByText('5 words')).toBeTruthy();
  expect(
    screen.getByRole('button', { name: 'Preview', exact: true }).getAttribute('aria-pressed'),
  ).toBe('true');
  await user.click(screen.getByRole('button', { name: 'Write', exact: true }));
  expect(screen.getByLabelText('Report', { exact: true }).value).toBe(
    'Evidence stays with the story.',
  );
  expect(fetch.mock.calls.some(([, options]) => options?.method === 'POST')).toBe(false);
});

it('requires confirmation to delete a saved report and lets its author restore it', async () => {
  const report = {
    report_id: 'own-report',
    title: 'My findings',
    body: 'Evidence.',
    version: 3,
    updated_at: 1,
    can_delete: true,
    can_edit: true,
  };
  fetch.mockImplementation((path, options) =>
    response(options?.method === 'POST' ? { deleted: true } : { reports: [report] }),
  );
  const user = userEvent.setup();
  render(<WorkspaceReports workspace={workspace} />);
  await user.click(await screen.findByRole('button', { name: 'Open report: My findings' }));
  await user.click(screen.getByRole('button', { name: 'Delete report', exact: true }));
  expect(screen.getByRole('alert', { name: 'Delete this report?' })).toBeTruthy();
  expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Keep report' }));
  expect(fetch.mock.calls.some(([, options]) => options?.method === 'POST')).toBe(false);
  let deleted = false;
  fetch.mockImplementation((path, options) => {
    if (options?.method === 'POST') {
      deleted = path.endsWith('/delete');
      return response(deleted ? { deleted: true } : { restored: true });
    }
    return response(
      deleted
        ? { reports: [], deleted_reports: [{ ...report, version: 4 }] }
        : { reports: [report] },
    );
  });
  await user.click(screen.getByRole('button', { name: 'Move to Deleted reports' }));
  await screen.findByText('Report deleted.');
  expect(screen.queryByRole('dialog')).toBeNull();
  const post = fetch.mock.calls.find(([, options]) => options?.method === 'POST');
  expect(post[0]).toBe('/api/workspaces/team/reports/own-report/delete');
  expect(JSON.parse(post[1].body)).toEqual({ version: 3 });
  await user.click(await screen.findByText('Deleted reports'));
  await user.click(screen.getByRole('button', { name: 'Restore' }));
  await screen.findByText('Report restored.');
  expect(
    fetch.mock.calls.some(
      ([path, options]) =>
        path.endsWith('/own-report/restore') && JSON.parse(options.body).version === 4,
    ),
  ).toBe(true);
  expect(await screen.findByRole('button', { name: 'Open report: My findings' })).toBeTruthy();
});

it('downloads a shared report PDF for a viewer without granting editing or deletion', async () => {
  const report = {
    report_id: 'shared',
    title: 'Team findings',
    body: 'Approved evidence.',
    published: true,
    updated_at: 1,
    can_delete: false,
    can_edit: false,
  };
  const pdf = new Blob(['%PDF-1.4'], { type: 'application/pdf' });
  const createURL = vi.fn(() => 'blob:report-test'),
    revokeURL = vi.fn();
  vi.stubGlobal(
    'URL',
    class extends URL {
      static createObjectURL = createURL;
      static revokeObjectURL = revokeURL;
    },
  );
  const files = [];
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function () {
    files.push(this.download);
  });
  fetch.mockImplementation((path) =>
    path.endsWith('/pdf')
      ? Promise.resolve({ ok: true, blob: async () => pdf })
      : response({ reports: [report] }),
  );
  const user = userEvent.setup();
  render(<WorkspaceReports workspace={{ ...workspace, role: 'viewer' }} />);
  await user.click(await screen.findByRole('button', { name: 'Open report: Team findings' }));
  await user.click(screen.getByRole('button', { name: 'Download PDF', exact: true }));
  await screen.findByText('PDF download started.');
  expect(createURL).toHaveBeenCalledWith(pdf);
  expect(files).toEqual(['Team-findings.pdf']);
  expect(screen.queryByRole('button', { name: /Edit report|Delete report/ })).toBeNull();
  expect(fetch.mock.calls.some(([, options]) => options?.method === 'POST')).toBe(false);
});

it('shows a PDF access failure without downloading an error response', async () => {
  const report = {
    report_id: 'shared',
    title: 'Team findings',
    body: 'Approved evidence.',
    published: true,
    updated_at: 1,
  };
  fetch.mockImplementation((path) =>
    path.endsWith('/pdf')
      ? Promise.resolve({
          ok: false,
          status: 403,
          json: async () => ({ error: 'This report is no longer available.' }),
        })
      : response({ reports: [report] }),
  );
  const user = userEvent.setup();
  render(<WorkspaceReports workspace={{ ...workspace, role: 'viewer' }} />);
  await user.click(await screen.findByRole('button', { name: 'Open report: Team findings' }));
  await user.click(screen.getByRole('button', { name: 'Download PDF', exact: true }));
  await screen.findByText('This report is no longer available.');
  expect(screen.getByRole('button', { name: 'Download PDF', exact: true }).disabled).toBe(false);
});

it('keeps a shared report shared when its owner edits the writing', async () => {
  const report = {
    report_id: 'shared',
    title: 'Findings',
    body: 'Evidence.',
    published: true,
    version: 2,
    can_edit: true,
    updated_at: 1,
    charts_revision: 4,
    charts: [
      {
        type: 'bar',
        title: 'Orders',
        x_label: 'Day',
        y_label: 'Count',
        points: [{ label: 'Mon', value: 3 }],
      },
    ],
  };
  fetch.mockImplementation((path, options) =>
    response(options?.method === 'POST' ? { report_id: 'shared' } : { reports: [report] }),
  );
  const user = userEvent.setup();
  render(<WorkspaceReports workspace={{ ...workspace, role: 'owner' }} />);
  await user.click(await screen.findByRole('button', { name: 'Open report: Findings' }));
  await user.click(screen.getByRole('button', { name: 'Edit report' }));
  expect(screen.getByRole('checkbox', { name: /Share with all workspace/ }).checked).toBe(true);
  await user.type(screen.getByLabelText('Report', { exact: true }), ' Checked.');
  await user.click(screen.getByRole('button', { name: 'Save report' }));
  await screen.findByText('Report shared with this workspace.');
  const post = fetch.mock.calls.find(([, options]) => options?.method === 'POST');
  const payload = JSON.parse(post[1].body);
  expect(payload).toMatchObject({
    published: true,
    version: 2,
    body: 'Evidence. Checked.',
  });
  expect(payload).not.toHaveProperty('charts');
});

it('lets an owner move a report to an owned workspace with its saved version', async () => {
  const report = {
    report_id: 'move-me',
    title: 'Move findings',
    body: 'Evidence.',
    published: true,
    version: 4,
    can_move: true,
    updated_at: 1,
  };
  let reports = [report];
  fetch.mockImplementation((path, options) => {
    if (options?.method === 'POST') {
      reports = [];
      return response({ moved: true });
    }
    return response({ reports });
  });
  const user = userEvent.setup();
  render(
    <WorkspaceReports
      workspace={{ ...workspace, role: 'owner' }}
      workspaces={[
        { workspace_id: 'personal', name: 'Personal workspace', role: 'owner' },
        { workspace_id: 'other', name: 'Another team', role: 'member' },
      ]}
    />,
  );
  await user.click(await screen.findByRole('button', { name: 'Open report: Move findings' }));
  await user.click(screen.getByRole('button', { name: 'Move report' }));
  expect(screen.queryByRole('option', { name: 'Another team' })).toBeNull();
  await user.selectOptions(screen.getByLabelText('Destination workspace'), 'personal');
  await user.click(screen.getByRole('button', { name: 'Move as private draft' }));
  await screen.findByText('Report moved to Personal workspace as a private draft.');
  const post = fetch.mock.calls.find(([, options]) => options?.method === 'POST');
  expect(post[0]).toBe('/api/workspaces/team/reports/move-me/move');
  expect(JSON.parse(post[1].body)).toEqual({ workspace_id: 'personal', version: 4 });
  expect(screen.queryByRole('dialog')).toBeNull();
});

it('refreshes externally shared reports on focus without replacing unsaved writing', async () => {
  const report = {
    report_id: 'live',
    title: 'Live findings',
    body: 'Original evidence.',
    published: false,
    version: 1,
    can_edit: true,
    updated_at: 1,
  };
  let reports = [report];
  fetch.mockImplementation(() => response({ reports }));
  const user = userEvent.setup();
  render(<WorkspaceReports workspace={workspace} />);
  await user.click(await screen.findByRole('button', { name: 'Open report: Live findings' }));
  await user.click(screen.getByRole('button', { name: 'Edit report' }));
  await user.type(screen.getByLabelText('Report', { exact: true }), ' My unsaved note.');
  reports = [{ ...report, body: 'Remote change.', version: 2 }];
  window.dispatchEvent(new Event('focus'));
  await screen.findByText(/This report changed in another session. Your writing is kept here/);
  expect(screen.getByLabelText('Report', { exact: true }).value).toBe(
    'Original evidence. My unsaved note.',
  );
  expect(fetch.mock.calls.filter(([, options]) => options?.method === 'POST')).toHaveLength(0);
});

it('opens a live working draft and flushes typing before saving the reviewed report', async () => {
  let report = {
    report_id: 'live-edit',
    title: 'Live report',
    body: 'Saved evidence.',
    published: false,
    version: 1,
    can_edit: true,
    live_editing: true,
    updated_at: 1,
  };
  const document = {
    report_id: report.report_id,
    title: report.title,
    body: report.body,
    base_version: 1,
    revision: 0,
    published: false,
  };
  const operations = [];
  fetch.mockImplementation((path, options) => {
    if (path.includes('/live')) {
      if (options?.method === 'POST') {
        const edit = JSON.parse(options.body);
        document[edit.field] = applyText(document[edit.field], edit.operation);
        document.revision += 1;
        operations.push({ ...edit, revision: document.revision });
      }
      const after = Number(new URL(path, 'https://example.test').searchParams.get('after') || 0);
      return response({
        document: { ...document },
        operations: operations.filter((edit) => edit.revision > after),
        collaborators: [{ first_name: 'Partner', last_name: 'Writer' }],
        lifecycle_notice: 'move',
      });
    }
    if (options?.method === 'POST') {
      const saved = JSON.parse(options.body);
      report = { ...report, ...saved, version: report.version + 1 };
      document.base_version = report.version;
      return response({ report_id: report.report_id });
    }
    return response({ reports: [report] });
  });
  const user = userEvent.setup();
  render(<WorkspaceReports workspace={workspace} />);
  await user.click(await screen.findByRole('button', { name: 'Open report: Live report' }));
  await user.click(screen.getByRole('button', { name: 'Edit report' }));
  await screen.findByText('Live draft · All typing synced');
  expect(screen.getByText('Editing with Partner Writer')).toBeTruthy();
  expect(screen.getByText(/Someone tried to move this report/)).toBeTruthy();
  await user.type(screen.getByLabelText('Report', { exact: true }), ' Live note.');
  await user.click(screen.getByRole('button', { name: 'Save report' }));
  await screen.findByText('Draft saved. Only you and the owner can see it.');
  const posts = fetch.mock.calls.filter(([, options]) => options?.method === 'POST');
  expect(posts.at(-1)[0]).toBe('/api/workspaces/team/reports');
  expect(JSON.parse(posts.at(-1)[1].body)).toMatchObject({
    body: 'Saved evidence. Live note.',
    collaboration_revision: document.revision,
  });
  expect(posts.slice(0, -1).every(([path]) => path.endsWith('/live'))).toBe(true);
  expect(document.body).toBe(report.body);
});

it('keeps pending local text when a reconnect finds a restored version', async () => {
  const report = {
    report_id: 'pending-edit',
    title: 'Field notes',
    body: 'Second version.',
    published: false,
    version: 2,
    can_edit: true,
    live_editing: true,
    updated_at: 1,
  };
  let restored = false;
  fetch.mockImplementation((path, options) => {
    if (!path.includes('/live')) return response({ reports: [report] });
    if (options?.method === 'POST')
      return Promise.resolve({
        ok: false,
        status: 503,
        json: async () => ({ error: 'Connection interrupted.' }),
      });
    return response({
      document: {
        title: report.title,
        body: restored ? 'First version.' : report.body,
        base_version: restored ? 3 : 2,
        revision: restored ? 2 : 1,
        published: false,
      },
      reset: restored,
      restored,
      operations: [],
    });
  });
  const user = userEvent.setup();
  render(<WorkspaceReports workspace={workspace} />);
  await user.click(await screen.findByRole('button', { name: 'Open report: Field notes' }));
  await user.click(screen.getByRole('button', { name: 'Edit report' }));
  await screen.findByText('Live draft · All typing synced');
  const editor = screen.getByLabelText('Report', { exact: true });
  await user.type(editor, ' Unsynced note.');
  restored = true;
  fireEvent(window, new Event('focus'));
  await screen.findByText(/A report version was restored. Your local writing is kept/);
  expect(editor.value).toBe('Second version. Unsynced note.');
  expect(
    fetch.mock.calls.some(
      ([path, options]) => path.endsWith('/reports') && options?.method === 'POST',
    ),
  ).toBe(false);
});

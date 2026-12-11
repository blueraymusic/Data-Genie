import React from 'react';

export function faqAnswerAnchor(question) {
  return (
    'faq-answer-' +
    question
      .toLowerCase()
      .replace(/[’']/g, '')
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/-$/, '')
  );
}

export const faqGroups = [
  {
    id: 'getting-started',
    title: 'Getting started',
    items: [
      {
        question: 'Do I need to refresh to see changes?',
        search:
          'Live automatic updates workspaces databases reports permissions invitations structure sample rows history without refreshing the page.',
        answer: (
          <p>
            Open screens update automatically while this tab is visible, and check again when you
            return. Database changes, access changes, report sharing, and invitations appear without
            reloading. Saved query answers remain dated snapshots; run the query again for a fresh
            answer.
          </p>
        ),
      },
      {
        question: 'Can I see my partner editing a report live?',
        search:
          'Collaborate coedit live reports typing partner simultaneous changes author owner unpublished draft one second sync reviewed published snapshot.',
        answer: (
          <p>
            Yes. Save a new report once, then its author and workspace owner can open the
            unpublished draft together. Their typing syncs in about one second, including
            simultaneous edits. Live working text is separate from the reviewed snapshot: published
            readers see new text after the owner saves. Existing edit permissions still apply.
          </p>
        ),
      },
      {
        question: 'Can Data Genie return a chart?',
        search:
          'AI charts monthly sales trends line bar structured chart specification real database results table exact values.',
        answer: (
          <p>
            Yes. Ask for a monthly sales trend or a comparison by category. Data Genie can return a
            line or bar chart from your actual query results. Switch between Chart and Table to
            inspect exact values. Invalid or unsafe numeric values stay in a table.
          </p>
        ),
      },
      {
        question: 'What can I do with Data Genie?',
        help: [
          'how does this work',
          'how does it work',
          'how it works',
          'how does Data Genie work',
          'what is Data Genie',
          'what does Data Genie do',
          'what is this site',
          'what does this do',
          'how to use this site',
          'how do I use this app',
          'how do I use Data Genie',
        ],
        search:
          'Ask questions about SQLite or PostgreSQL, find and count records, add or update data, and create or change tables. Data Genie translates your request into SQL and shows the result alongside it. Reads run immediately. Changes wait for your confirmation, and your requests stay in History.',
        answer: (
          <>
            <p>
              Ask questions about SQLite or PostgreSQL, find and count records, add or update data,
              and create or change tables. Data Genie translates your request into SQL and shows the
              result alongside it.
            </p>
            <p>
              Reads run immediately. Changes wait for your confirmation, and your requests stay in
              History.
            </p>
          </>
        ),
      },
      {
        question: 'How do I create an account?',
        help: [
          'how to create an account',
          'create a new account',
          'set up an account',
          'how do I sign up',
          'sign up',
          'signup',
          'how do I register',
          'register',
          'how do I sign up with Google',
        ],
        search:
          'Create a Data Genie account using Sign up with Google or your name, email address and password. For both methods, the hosted site emails a six-digit verification code before creating a new account. For Google, the code goes to the address you selected in Google. Check spam if it doesn’t arrive.',
        answer: (
          <>
            <p>
              Open <a href="/signup">Sign up</a>. Choose <strong>Sign up with Google</strong> if it
              appears, or enter your name and email and select <strong>Continue</strong>.
            </p>
            <p>
              For email sign-up, choose and confirm a password, then select{' '}
              <strong>Create account</strong>.
            </p>
            <p>
              On the hosted site, Data Genie emails a six-digit code for both sign-up methods. For
              Google, it goes to the address you selected. Enter the code to finish creating your
              account. Check spam if it doesn’t arrive.
            </p>
          </>
        ),
      },
      {
        question: 'Can I try Data Genie without an account?',
        help: ['try a demo', 'sample data', 'try without signing up', 'practice without account'],
        search:
          'Yes. The homepage demo, workspace tour and interactive examples use sample data without an account. Try follow-ups, SQL explanations, sample approvals and history filters. These examples never connect to or change your database. Sign up or log in to use your own SQLite or PostgreSQL database.',
        answer: (
          <>
            <p>
              Yes. The homepage demo, workspace tour and interactive examples use sample data. Try
              follow-ups, SQL explanations, approvals and history filters without an account.
            </p>
            <p>
              These examples never connect to or change your database. Sign up or log in when you
              want to work with your own SQLite or PostgreSQL database.
            </p>
          </>
        ),
      },
      {
        question: 'How can I contact Data Genie?',
        help: ['contact support', 'report a problem', 'email support'],
        search:
          'Open Contact us to ask a question, report a problem, or share feedback. The form prepares an email draft for you to review and send in your own email app. Copy message is available if you prefer to paste it into webmail. No message is sent automatically. You do not need an account.',
        answer: (
          <>
            <p>
              Open <a href="/contact">Contact us</a> to ask a question, report a problem, or share
              feedback. You do not need an account.
            </p>
            <p>
              The form prepares an email draft for you to review and send. Use{' '}
              <strong>Copy message</strong> if you prefer webmail. No message is sent automatically.
            </p>
          </>
        ),
      },
      {
        question: 'Do I need to know SQL?',
        search:
          'No. In Data Genie AI mode, start with a request such as \u201cshow all customers from Missouri\u201d. The generated SQL appears beside your words so you can see how the request was interpreted. The Structure tab shows the tables and columns available in your database. Naming them in your request helps make your intent clear.',
        answer: (
          <>
            <p>
              No. In Data Genie AI mode, start with a request such as “show all customers from
              Missouri”. The generated SQL appears beside your words so you can see how the request
              was interpreted.
            </p>
            <p>
              The Structure tab shows the tables and columns available in your database. Naming them
              in your request helps make your intent clear.
            </p>
          </>
        ),
      },
      {
        question: 'How do I get my first database?',
        help: [
          'get started',
          'start using Data Genie',
          'create a database',
          'add a database',
          'create sqlite database',
        ],
        search:
          'Choose Sign up to create an account, or Log in if you already have one. Then create a new SQLite database, upload a SQLite file, connect PostgreSQL, or try the sample. A new SQLite database starts empty unless you select the example notes table. Use + New table beside Tables to add your own table, or describe it in the request bar.',
        answer: (
          <>
            <p>
              Choose <strong>Sign up</strong> to create an account, or <strong>Log in</strong> if
              you already have one. Then create a new SQLite database, upload a SQLite file, connect
              PostgreSQL, or try the sample.
            </p>
            <p>
              A new SQLite database starts empty unless you select the example notes table. Use{' '}
              <strong>+ New table</strong> beside Tables to add your own table, or describe the
              table you want in the request bar.
            </p>
          </>
        ),
      },
      {
        question: 'How do I replay the walkthrough?',
        help: ['walkthrough', 'show me around', 'restart the tour', 'replay onboarding'],
        search:
          'First signup tour onboarding guide replay Account preferences Default workspace view Take the walkthrough.',
        answer: (
          <p>
            New accounts see the walkthrough on their first visit to <strong>Databases</strong>. To
            open it again, go to <strong>Account &amp; preferences</strong> and select{' '}
            <strong>Take the walkthrough</strong> below <strong>Default workspace view</strong>.
          </p>
        ),
      },
      {
        question: 'Can I create and share reports?',
        help: [
          'make a report',
          'create report',
          'publish a report',
          'share reports',
          'export report pdf',
          'add charts to a report',
          'include a graph in a report',
        ],
        search:
          'In Teams open Reports and New report. Write from a blank page, use a template, or draft with Data Genie AI from source notes you supply. Use Add chart to include a bar chart or line graph. Paste spreadsheet or query results with column headers, choose a label column and a numeric value column, and check the chart in Preview. Chart values are saved with the report and included in PDF exports. Members can edit their own drafts. Owners review and share reports with workspace members and viewers. Viewers can read shared reports. Anyone allowed to read a saved report can Download PDF. Only the creator can Delete an active report while a Member or Owner. Anyone who can view an archived report can delete it, with confirmation.',
        answer: (
          <>
            <p>
              Open <strong>Teams → Reports → New report</strong>. Write from a blank page, use a
              template, or draft with Data Genie AI from notes you supply. Members can edit their
              own drafts; the owner reviews and shares them. Viewers see only shared reports.
              Reports are saved snapshots, not live dashboards.
            </p>
            <p>
              Choose <strong>Add chart</strong> to make a bar chart or line graph. Paste spreadsheet
              or query results with column headers, choose a label column and a numeric value
              column, and check the chart in <strong>Preview</strong>. Saved reports and PDF
              downloads include the chart and its values.
            </p>
            <p>
              Anyone who can read a saved report can choose <strong>Download PDF</strong>, including
              viewers. Only its creator can delete an active report, while they are a Member or
              Owner. Anyone who can view an archived report can delete it, including reports
              retained from a deleted author. Deletion is permanent and asks for confirmation.
            </p>
          </>
        ),
      },
      {
        question: 'Can I attach a PDF or image to a question?',
        help: ['upload pdf', 'attach a picture', 'add file to question'],
        search:
          'Attach PDF or image in Ask. Up to two PDF PNG JPEG WebP files and 4 MB combined. Sent to the configured AI service with that request only, not saved in History or reused automatically. Generated SQL and summaries can include information from the file. Database permissions and confirmations still apply.',
        answer: (
          <p>
            Choose <strong>Attach PDF or image</strong> in Ask, then type your request. You can
            attach two PDF, PNG, JPEG, or WebP files up to 4 MB combined. Files go to the configured
            AI service with that request and are not saved in History or automatically reused. SQL
            and summaries may include information from them. Permissions and change confirmations
            still apply.
          </p>
        ),
      },
      {
        question: 'How do I revoke someone’s database access?',
        search:
          'Teams People and access choose person and database Revoke access. Ends existing database sessions and invalidates their pending confirmations. Removing a member clears grants so rejoining restores no permissions. Shared report snapshots must be unshared separately.',
        answer: (
          <p>
            In <strong>People &amp; access</strong>, choose the person and database, then{' '}
            <strong>Revoke access</strong>. Existing database sessions end and pending changes
            cannot be confirmed. Removing a member clears their grants; rejoining does not restore
            them. Shared report snapshots must be unshared separately.
          </p>
        ),
      },
      {
        question: 'Can I share a database with my team?',
        help: ['share a database', 'collaborate with teammates', 'team database permissions'],
        search:
          'Choose Create team workspace on Choose your database or Databases, enter a New workspace name and choose Create workspace. No database connection is needed first. The new team opens in Teams; creating it keeps the current database connection and does not move that database. Add a database in Databases, then invite teammates in People & access as Members or Viewers. Members need explicit permission for each database; joining alone does not grant access. Viewers can read only reports shared by the owner and cannot open raw databases. Shared database changes affect the same underlying data, while each person keeps private chats and History.',
        answer: (
          <>
            <p>
              Choose <strong>Create team workspace</strong> on the database screen, enter a{' '}
              <strong>New workspace name</strong>, then choose <strong>Create workspace</strong>.
              You do not need to open a database first. The new team opens in <strong>Teams</strong>
              ; your current database stays connected and is not moved.
            </p>
            <p>
              Add a database in <strong>Databases</strong>, then use{' '}
              <strong>People &amp; access</strong> to invite teammates as <strong>Members</strong>{' '}
              or <strong>Viewers</strong>.
            </p>
            <p>
              Members need permission for each database; joining alone does not grant access.
              Viewers can read only reports shared by the owner and cannot open raw databases.
              Confirmed changes affect the same shared data, while each person keeps private chats
              and History.
            </p>
          </>
        ),
      },
      {
        question: 'What happens if I delete a team workspace?',
        search:
          'Only the owner can delete a team workspace. In Teams choose Delete workspace and type its exact name. The databases return to the owner’s Personal workspace. Memberships, invitations and database grants are removed, and members’ shared sessions end. Database files, external PostgreSQL data and the owner’s private History are preserved. Deleting a workspace does not drop tables or undo changes. The Personal workspace cannot be deleted.',
        answer: (
          <>
            <p>
              Only the owner can delete a team workspace. In <strong>Teams</strong>, choose{' '}
              <strong>Delete workspace</strong> and type its exact name. The databases return to the
              owner’s <strong>Personal workspace</strong>.
            </p>
            <p>
              Sharing ends: memberships, invitations and database grants are removed, and members’
              shared sessions end. Database files, external PostgreSQL data and the owner’s private
              History are preserved. Deletion does not drop tables or undo changes. Your Personal
              workspace cannot be deleted.
            </p>
          </>
        ),
      },
      {
        question: 'How do workspace invitation codes work?',
        search:
          'The workspace owner enters a teammate account email and creates an invitation, then shares the private code or link with that person. Data Genie does not send invitation emails. The recipient signs in or signs up with the invited email, opens Teams, enters the code in their invitation and chooses Join workspace. Invitations expire after seven days. Codes are shown once and replacing an invitation invalidates its old code.',
        answer: (
          <>
            <p>
              The workspace owner creates an invitation using the teammate’s account email, then
              shares its private code or link with that person. Data Genie does not send invitation
              emails.
            </p>
            <p>
              The recipient signs in or creates an account using the invited email, opens{' '}
              <strong>Teams</strong>, enters the code in their invitation and chooses{' '}
              <strong>Join workspace</strong>. A private link can fill in the code for them.
            </p>
            <p>
              Invitations expire after seven days. Codes are shown once. Replacing an invitation
              invalidates its old code, so keep the new code private.
            </p>
          </>
        ),
      },
      {
        question: 'What if two teammates edit the same database?',
        search:
          'Each person has private chats, History and confirmations while using the same shared database. Before applying a confirmed change, Data Genie checks whether the previewed tables or dependencies changed. A stale change is refused; prepare the request again to review current data. The app holds short locks only while checking and applying a change, never while you review it. Large changes can exceed its bounded preview checks and need database transaction tools.',
        answer: (
          <>
            <p>
              You share the same database, with separate chats, History and confirmations. Before
              applying a change, Data Genie checks whether its previewed tables or dependencies
              changed. If they did, the change is refused and you must prepare the request again.
            </p>
            <p>
              Short locks protect the check and update. A lock is not held while you review a
              confirmation. Operations exceeding the app’s preview limits need your database’s
              transaction tools.
            </p>
          </>
        ),
      },
    ],
  },
  {
    id: 'postgresql',
    title: 'PostgreSQL connections',
    items: [
      {
        question: 'Why won’t my saved PostgreSQL connection open?',
        help: [
          'postgres connection failed',
          'postgresql connection error',
          'database won’t connect',
          'saved database offline',
        ],
        search:
          'A saved connection stores settings, not a running PostgreSQL server. Start the database server and choose Try again if it is offline. A missing key or saved connection record offers Enter connection details. Start Data Genie with npm start to use the project .venv and installed connector packages. A failed open keeps your current database and saved History.',
        answer: (
          <>
            <p>
              A saved connection stores settings, not a running PostgreSQL server. If the database
              is offline, start it and choose <strong>Try again</strong>. Missing saved details or
              an encryption key offer <strong>Enter connection details</strong>.
            </p>
            <p>
              Start Data Genie with <code>npm start</code> to use its project environment and
              installed connector packages. A failed open keeps your current database and saved
              History.
            </p>
          </>
        ),
      },
      {
        question: 'How do I switch to another saved database?',
        search:
          'Choose Change in the sidebar or Databases in the main navigation. Your saved databases lists SQLite files and PostgreSQL connections. The current database is marked Current. Open another saved database to switch. Confirm or decline pending changes first. The previous session ends only after the new database opens successfully.',
        answer: (
          <>
            <p>
              Choose <strong>Change</strong> in the sidebar or <strong>Databases</strong> in the
              main navigation. Your saved databases lists SQLite databases and PostgreSQL
              connections, with the current one marked <strong>Current</strong>.
            </p>
            <p>
              Choose <strong>Open</strong> beside another database. Confirm or decline pending
              changes first. The previous session ends only after the new database opens
              successfully.
            </p>
          </>
        ),
      },
      {
        question: 'How do I connect PostgreSQL?',
        help: [
          'connect postgres',
          'add postgres database',
          'connect supabase',
          'connect neon',
          'supabase connection URL',
        ],
        search:
          'Connect a local or hosted PostgreSQL database, including Supabase direct IPv6, the Supabase IPv4 Session pooler, and Neon. In Databases choose PostgreSQL and paste the connection URL. Hosted connections verify the certificate and hostname, including for URLs with sslmode=require. Schema defaults to public. Expand Connection options to change Schema or add an optional Connection name. Test connection checks access without changing data or saving credentials. Connect PostgreSQL saves the connection for your account.',
        answer: (
          <>
            <p>
              Choose <strong>Databases → PostgreSQL</strong> and paste your connection URL. The
              schema defaults to <code>public</code>. Expand <strong>Connection options</strong> to
              change <strong>Schema</strong> or add an optional <strong>Connection name</strong>.
              You can use standard PostgreSQL connections from Supabase and Neon.
            </p>
            <p>
              Hosted Data Genie connects to public IPv4 and IPv6 addresses and verifies the server’s
              certificate and hostname, including for URLs with <code>sslmode=require</code>. For
              Supabase, use the direct URL or the IPv4 <strong>Session pooler</strong> URL from{' '}
              <strong>Connect</strong>. Use the local installation for a database running on your
              laptop.
            </p>
            <p>
              <strong>Test connection</strong> checks access without changing data or saving the
              credentials. <strong>Connect PostgreSQL</strong> saves the connection for your
              account. For a local installation, follow the README link to install the optional
              connector dependencies first. The hosted site includes the connector.
            </p>
          </>
        ),
      },
      {
        question: 'Do changes in Data Genie affect my PostgreSQL database?',
        search:
          'Yes. PostgreSQL is a live connection. After you enable changes, review the generated SQL and confirm it, the change is saved directly in the connected database. Other apps using that database can see it. No download or upload is needed to save edits. Ending a session does not reverse them. The local demo only changes the demo database on your computer.',
        answer: (
          <>
            <p>
              Yes. This is a live connection. If changes are enabled, Data Genie shows the SQL for
              review and waits for your confirmation. Confirmed edits are saved directly in the
              connected PostgreSQL database, where other apps can see them too.
            </p>
            <p>
              No download or upload is needed to save edits. Ending a session does not reverse them.
              If you use the local PostgreSQL demo, edits affect that demo on your computer.
            </p>
          </>
        ),
      },
      {
        question: 'Why is my PostgreSQL connection read-only?',
        search:
          'Connections are read-only by default. To edit, add a connection with Allow changes after I confirm them checked. An existing read-only connection keeps its original setting. You must still confirm each change, and the PostgreSQL user must have permission to perform it. You can add, update or delete records and create, alter or drop tables in the selected schema.',
        answer: (
          <>
            <p>
              Connections start read-only. To edit, add a connection with{' '}
              <strong>Allow changes after I confirm them</strong> checked. An existing read-only
              connection keeps its original setting.
            </p>
            <p>
              You can add, update or delete records and create, alter or drop tables in the selected
              schema. Each change still needs confirmation, and your PostgreSQL user must have
              permission to perform it.
            </p>
          </>
        ),
      },
      {
        question: 'Can I download my PostgreSQL database?',
        search:
          'PostgreSQL confirmed changes are saved on its server. Download from each database card exports all tables as a CSV folder ZIP with schema metadata. Download CSV on query results exports loaded rows. Native PostgreSQL backups require PostgreSQL backup tools. SQLite download and SQLite SQL dump are only for SQLite.',
        answer: (
          <>
            <p>
              PostgreSQL data stays on its server, and confirmed changes are saved there directly.
              On its database card, choose <strong>Download → CSV folder</strong> to export its
              tables with schema metadata.
            </p>
            <p>
              <strong>Download CSV</strong> exports the rows currently loaded in a result. Full
              PostgreSQL backups use PostgreSQL backup tools. <strong>Download SQLite file</strong>{' '}
              is only available for SQLite databases.
            </p>
          </>
        ),
      },
      {
        question: 'Why do some table counts start with ~?',
        search:
          'A tilde ~ marks an estimated PostgreSQL table row count from database statistics. It may lag behind changes. A dash means no estimate is available. Ask count customers for an actual count of that table.',
        answer: (
          <>
            <p>
              A <code>~</code> marks an estimated row count from PostgreSQL statistics, which may
              lag behind changes. A dash means no estimate is available.
            </p>
            <p>Ask “count customers”, using your table’s name, for an actual count.</p>
          </>
        ),
      },
      {
        question: 'Where are my connection details stored?',
        search:
          'Saved PostgreSQL connection settings are encrypted in the application repository where Data Genie runs and belong to your account. A separate encryption key is needed to reopen them. Saved connection URLs and passwords are not included in AI context; values you type in requests are sent. Query results are stored in History where Data Genie runs. Keep both the repository and its key if you back up or move the app.',
        answer: (
          <>
            <p>
              Saved PostgreSQL connection settings are encrypted in the application repository where
              Data Genie runs and belong to your account. A separate encryption key is needed to
              reopen them. Saved connection URLs and passwords are not included in AI context.
              Values you type into a request are included.
            </p>
            <p>
              Query results are saved in History where the app runs. If you back up or move the app,
              keep both the repository and its key to restore saved connections.
            </p>
          </>
        ),
      },
      {
        question: 'Is this an MCP connector?',
        help: ['mcp', 'mcp url', 'connect an agent', 'set up mcp'],
        search:
          'PostgreSQL connects directly using its native database protocol. Agents can use the hosted MCP endpoint https://data-genie.space/mcp with browser OAuth sign-in and workspace consent, the HTTP API with an agent key, or the optional local stdio bridge.',
        answer: (
          <>
            <p>
              PostgreSQL connects directly using its native database protocol. You do not need an
              MCP server to connect a database.
            </p>
            <p>
              For a remote MCP connection, enter <code>https://data-genie.space/mcp</code> in a
              client that supports custom servers with OAuth. Sign in to Data Genie, choose a
              workspace and allowed actions, then approve the connection. You can revoke it in{' '}
              <strong>Account → Agents &amp; API</strong>. The local bridge and HTTP API remain
              available for scripts using agent keys.
            </p>
            <p>
              <a
                href="https://github.com/blueraymusic/Data-Genie/blob/dev/docs/agents.md"
                target="_blank"
                rel="noreferrer"
              >
                Read the agent setup guide
              </a>
              .
            </p>
          </>
        ),
      },
      {
        question: 'How do I create an API key?',
        help: ['api key', 'agent key', 'mcp key', 'create an api key', 'google sign in api key'],
        search:
          'In Account & preferences, open Agents & API and select New agent key. Choose a workspace, permissions, and an expiry. Confirm your Data Genie password if your account has one. Google-only accounts can create a key within five minutes of a fresh Google sign-in. If it has been longer, sign in with Google again and return to Agents & API. Use the key for the HTTP API or optional local MCP bridge. Hosted remote MCP uses browser OAuth.',
        answer: (
          <>
            <p>
              Open <strong>Account &amp; preferences → Agents &amp; API</strong> and select{' '}
              <strong>New agent key</strong>. Choose a workspace, permissions, and an expiry.
            </p>
            <p>
              If your account has a Data Genie password, confirm it. For a Google-only account,
              create the key within five minutes of signing in with Google. If the window has
              passed, sign in with Google again and return to <strong>Agents &amp; API</strong>.
            </p>
            <p>
              Copy the key for the HTTP API or the optional local MCP bridge. Hosted remote MCP uses
              browser OAuth.
            </p>
          </>
        ),
      },
      {
        question: 'What can an agent do with my account?',
        search:
          'Agent key scopes permissions expire revoke read databases query prepare change manual confirmation create blank SQLite database private report draft AI report generate viewer shared reports only no publishing invitations permissions.',
        answer: (
          <>
            <p>
              You choose the actions and one workspace when creating a key. Agents can read
              permitted data, prepare SQL changes, create blank SQLite databases if you are the
              owner, and draft reports. Keys cannot override your current role or database
              permissions.
            </p>
            <p>
              SQL changes wait for your confirmation in the site. Reports stay private drafts until
              an owner shares them. Agents cannot invite people, grant access, publish reports, or
              confirm changes through the API. Viewers can read shared reports only.
            </p>
            <p>
              Keys expire and can be revoked in Account. Changing your password revokes your agent
              keys too. AI drafting sends only the notes explicitly supplied and uses your account’s
              existing allowance.
            </p>
          </>
        ),
      },
    ],
  },
  {
    id: 'your-data',
    title: 'Your data & AI',
    items: [
      {
        question: 'Which database files can I upload?',
        help: [
          'upload sqlite',
          'upload a sqlite file',
          'upload a file',
          'upload a database file',
          'upload csv',
          'import csv',
          'import excel',
          'upload size limit',
        ],
        search:
          'Upload a valid SQLite database with a .db, .sqlite, or .sqlite3 extension, up to 25 MB. Renaming a spreadsheet or another file type does not turn it into a SQLite database.',
        answer: (
          <>
            <p>
              Upload a valid SQLite database with a <code>.db</code>, <code>.sqlite</code>, or{' '}
              <code>.sqlite3</code> extension, up to 25 MB. Renaming a spreadsheet or another file
              type does not turn it into a SQLite database.
            </p>
          </>
        ),
      },
      {
        question: 'Will my original SQLite file change?',
        search:
          'In the browser, Data Genie works on a copy of your uploaded SQLite file. Confirmed changes affect that working copy, while the file you uploaded from your computer stays unchanged. Download your updated SQLite file from Account & preferences. PostgreSQL connections edit the live database after confirmation. The separate command-line tool works directly on the database path you give it.',
        answer: (
          <>
            <p>
              In the browser, Data Genie works on a copy of your uploaded SQLite file. Confirmed
              changes affect that working copy, while the file you uploaded from your computer stays
              unchanged.
            </p>
            <p>
              Download your updated SQLite file from <strong>Account &amp; preferences</strong>.
              PostgreSQL connections edit the live database after confirmation. The separate
              command-line tool works directly on the database path you give it.
            </p>
          </>
        ),
      },
      {
        question: 'What does Data Genie AI receive about my database?',
        help: [
          'what is sent to ai',
          'what does the ai see',
          'does ai see my data',
          'what data is shared with ai',
        ],
        search:
          'Data Genie sends the configured AI service your request, the database structure, and up to eight recent turns from this conversation. Context includes your messages, assistant replies, clarification questions, SQL, execution status, and brief result summaries. Table rows are not sent automatically. Attached files and source notes for AI reports are sent when you submit them. Other conversations, file paths, and profile details are not sent. Values typed into a request are included. New conversation clears the context for future requests.',
        answer: (
          <>
            <p>
              Data Genie sends the configured AI service your request and the database structure:
              table and column names, data types, and relevant key and constraint information. It
              also receives up to eight recent turns from this conversation, including your
              messages, assistant replies, clarification questions, SQL, execution status, and brief
              result summaries.
            </p>
            <p>
              Table rows are not sent automatically. Files attached to Ask and source notes for AI
              reports are sent when you submit them. Other conversations, file paths, and profile
              details are not sent. Values you type into a request are included. Use New
              conversation to clear the context for future requests; your saved History stays
              available.
            </p>
          </>
        ),
      },
      {
        question: 'Can I use Data Genie without AI?',
        help: ['use without ai', 'do i need ai', 'write sql directly', 'run sql manually'],
        search:
          'Yes. Open the SQL tab to enter standard SQLite or PostgreSQL statements. Examples cover previewing rows, counts, filters and creating tables. The parser checks statements before running them, and changes need confirmation. Structure has forms for editing tables and columns. Neither SQL nor Structure uses AI. Set your default workspace view in Account & preferences.',
        answer: (
          <>
            <p>
              Yes. Open the <strong>SQL</strong> tab and enter a statement such as{' '}
              <code>SELECT COUNT(*) FROM customers;</code>. Examples help with common queries and
              use the syntax for your connected database. The parser checks statements first;
              changes still wait for confirmation.
            </p>
            <p>
              <strong>Structure</strong> also has forms for editing tables and columns. Neither
              option uses AI. You can set your default workspace view in{' '}
              <strong>Account &amp; preferences</strong>.
            </p>
          </>
        ),
      },
    ],
  },
  {
    id: 'requests-and-changes',
    title: 'Requests & changes',
    items: [
      {
        question: 'Can I preview rows while browsing Structure?',
        search:
          'Choose Sample rows in Structure. Open previews refresh automatically while visible. Hide sample rows closes preview. Refresh sample rows fetches current data immediately. Copy and CSV follow download permission.',
        answer: (
          <>
            <p>
              Yes. Choose <strong>Sample rows</strong> on a table in <strong>Structure</strong>. Use{' '}
              <strong>Hide sample rows</strong> to close the preview. Opening it again reuses the
              loaded rows; <strong>Refresh sample rows</strong> fetches current data while the
              preview is open.
            </p>
            <p>
              Open previews update automatically. Changing sessions clears the samples. Copy and CSV
              controls follow your database’s download permission here too.
            </p>
          </>
        ),
      },
      {
        question: 'Can I edit tables and columns without typing a request?',
        search:
          'Yes. In Structure create a table, rename or delete a table, or add, rename or delete a column or attribute. Choose its type when adding a column. Review the SQL and confirm the change, or choose Don’t run. Read-only connections do not allow editing. Deleting a column removes its values and deleting a table removes its rows. Existing column types and constraints are shown for inspection; the forms do not convert existing data types.',
        answer: (
          <>
            <p>
              Yes. Open <strong>Structure</strong> to create, rename, or delete a table. Each table
              also has controls to add a column, rename a column, or delete one. Choose a data type
              when adding a column.
            </p>
            <p>
              Review the SQL, then confirm or choose <strong>Don’t run</strong>. Read-only
              connections cannot be edited. Deleting a column removes its values; deleting a table
              removes its rows. These changes have no automatic undo.
            </p>
            <p>
              Existing types and constraints are shown for inspection. The forms do not convert
              existing data types; advanced changes can be entered in SQL where your database
              supports them.
            </p>
          </>
        ),
      },
      {
        question: 'When does a request actually run?',
        help: [
          'do changes run automatically',
          'does it change my data',
          'are changes approved',
          'review changes',
          'confirmation before changes',
        ],
        search:
          'Data Genie validates the SQL first. Read requests run immediately. Changes wait for review and confirmation. SQLite changes are checked against a temporary copy. PostgreSQL previews do not execute writes; confirmed changes run on the live database, where permissions and constraints still apply. Use the confirmation button to proceed or Don’t run to decline. Finish that decision before sending another request.',
        answer: (
          <>
            <p>
              Data Genie validates the SQL first. Read requests run immediately. Changes wait for
              review and confirmation. SQLite changes are checked against a temporary copy.
              PostgreSQL previews do not execute writes; confirmed changes run on the live database,
              where permissions and constraints still apply.
            </p>
            <p>
              Use the confirmation button, labelled with the action such as{' '}
              <strong>Add records</strong>, to proceed, or choose <strong>Don’t run</strong> to
              decline. Finish that decision before sending another request.
            </p>
          </>
        ),
      },
      {
        question: 'What happens before a delete or a dropped table?',
        search:
          'You see the SQL and a preview of the change. SQLite previews show affected-row counts when available. PostgreSQL write previews do not provide an exact affected-row count. To drop a table, type its name before confirming. Declining leaves your database unchanged and the request stays in History.',
        answer: (
          <>
            <p>
              You see the SQL and a preview of the change. SQLite previews show affected-row counts
              when available. PostgreSQL write previews do not provide an exact affected-row count.
              To drop a table, you must also type its name before confirming.
            </p>
            <p>
              Declining leaves your database unchanged. The declined request stays in History
              without an executed result.
            </p>
          </>
        ),
      },
      {
        question: 'Can I undo a confirmed change?',
        search:
          'There is no automatic undo. History records what happened; it does not restore deleted rows or earlier table definitions. Download a SQLite copy before changes you may want to reverse. For PostgreSQL, use a separate database backup outside Data Genie; CSV exports are not full backups.',
        answer: (
          <>
            <p>
              There is currently no automatic undo. History records what happened; it does not
              restore deleted rows or earlier table definitions.
            </p>
            <p>
              For SQLite, download a copy before making changes you may want to reverse. For
              PostgreSQL, keep a separate database backup outside Data Genie; CSV exports are not
              full backups.
            </p>
          </>
        ),
      },
      {
        question: 'Can I ask a follow-up without repeating the table name?',
        search:
          'In Ask you can continue the current conversation. After show all customers from Missouri, ask which ones are in Iowa. Recent requests and the database structure provide context. SQL statements are explicit queries and do not use conversation context. New conversation clears context for future requests and keeps saved History.',
        answer: (
          <>
            <p>
              Yes. In AI mode, try “show all customers from Missouri”, then “which ones are in
              Iowa”. Recent requests and the database structure provide context. Statements in the
              SQL tab are explicit queries and do not use conversation context.
            </p>
            <p>
              Choose <strong>New conversation</strong> to clear context for future requests. Your
              saved History stays available.
            </p>
          </>
        ),
      },
      {
        question: 'What if my request is not understood?',
        search:
          'Check the table and column names in Structure, then make your request more specific. For example, show customers where state is Missouri is clearer than show people from there. Use SQL to write an explicit statement, or Structure to edit tables and columns with forms. These options do not need AI.',
        answer: (
          <>
            <p>
              Check the table and column names in <strong>Structure</strong>, then make your request
              more specific. For example, “show customers where state is Missouri” is clearer than
              “show people from there”.
            </p>
            <p>
              For an explicit query, switch to <strong>SQL</strong> and start from one of its
              examples. To edit tables or columns without a prompt, use <strong>Structure</strong>.
            </p>
          </>
        ),
      },
    ],
  },
  {
    id: 'history-and-sessions',
    title: 'History & sessions',
    items: [
      {
        question: 'How do I navigate a long conversation or history?',
        search:
          'Ask and SQL show recent requests in small batches. Show earlier requests opens older cached requests and Jump to latest returns to current work. All saved requests are available in History, with search, operation filters and pages of older or newer results. Choose Search to apply typed words or SQL. Choosing an operation applies immediately and returns to the first page without submitting your search draft. Clear filters beside Search resets search and operation. Emptying the search field removes its applied search immediately. SQL keeps its editor and Run SQL button at the bottom while results scroll above. Pending changes remain visible for review.',
        answer: (
          <>
            <p>
              Ask and SQL show recent requests in small batches. Choose{' '}
              <strong>Show earlier requests</strong> or <strong>Jump to latest</strong> to move
              around. The SQL editor and Run button stay at the bottom while results scroll above.
            </p>
            <p>
              Open <strong>History</strong> for the full saved record. Type your words or SQL and
              choose <strong>Search</strong>. Choosing an operation applies it immediately and
              returns to the first page; search text you have not submitted stays in the field.
            </p>
            <p>
              <strong>Clear filters</strong> beside Search resets the search and operation. Emptying
              the search field removes its applied search immediately. Use the newer and older page
              controls to move through results. Completed details stay collapsed until opened;
              pending changes remain available for review.
            </p>
          </>
        ),
      },
      {
        question: 'Where is my data stored on the hosted site?',
        search:
          'The hosted Azure installation stores accounts, history, uploaded SQLite working copies and encrypted PostgreSQL connection settings on the server, with durable state in Azure SQL Basic. Your laptop installation is separate. The hosted installation supports 64 MiB of total application state and 256 files. If login reports a connection problem, choose Retry connection and submit the form again.',
        answer: (
          <>
            <p>
              On the hosted site, accounts, History, SQLite working copies and encrypted connection
              settings are stored on the server, with durable state in Azure SQL Basic.
            </p>
            <p>
              A laptop installation has separate accounts and data. Sign up on the hosted site and
              upload only the SQLite files you want to move. PostgreSQL connections continue to work
              directly on the connected database.
            </p>
            <p>
              This small deployment supports 64 MiB of total application state and 256 files across
              all accounts. Keep downloaded copies of important SQLite databases.
            </p>
            <p>
              If login reports a connection problem, choose <strong>Retry connection</strong>, then
              submit the form again. The check keeps your entered details.
            </p>
          </>
        ),
      },
      {
        question: 'What is saved in History?',
        help: ['what does history keep', 'are query results saved', 'find old queries'],
        search:
          'Your request, translated SQL, status, and available result are saved where Data Genie runs. Search requests, filter by SQL operation and revisit SQLite and PostgreSQL sessions without a live database connection. Saved results contain up to 500 rows and are snapshots. Structure-only inspections stay in the conversation but are not stored in History. Run requests again for current data.',
        answer: (
          <>
            <p>
              Your request, translated SQL, status, and available result are saved in a separate
              application database where Data Genie runs. You can search requests, filter by SQL
              operation, and look back through your sessions.
            </p>
            <p>
              Saved results contain up to 500 rows and are snapshots, rather than a live view of
              SQLite or PostgreSQL. Run the request again for current data.
            </p>
            <p>
              History is available without opening a database. Structure-only inspections stay in
              the conversation but are not stored in History.
            </p>
          </>
        ),
      },
      {
        question: 'How do I sort, copy or export results?',
        search:
          'Click a column heading to sort the rows currently loaded in the result. Copy results copies those rows and Download CSV saves them in their displayed order. Show more loads another page when available. CSV is a result export, not a complete database backup.',
        answer: (
          <>
            <p>
              Click a column heading to sort the rows currently loaded in the result.{' '}
              <strong>Copy results</strong> copies those rows, and <strong>Download CSV</strong>{' '}
              saves them in their displayed order.
            </p>
            <p>
              Use <strong>Show more</strong> to load another page when available. A CSV contains
              result rows; it is not a complete database backup.
            </p>
          </>
        ),
      },
      {
        question: 'What happens when I end a session?',
        search:
          'The session’s end time is recorded, and you return to the database chooser. Ending a session keeps your saved database connection and History, does not reverse confirmed changes, and keeps you logged in. Reopen a saved SQLite database or PostgreSQL connection to start a new session. Choose End session & sign out to log out too.',
        answer: (
          <>
            <p>
              The session’s end time is recorded, and you return to the database chooser. Ending a
              session keeps your saved database connection and History. It does not reverse
              confirmed changes, and it keeps you logged in.
            </p>
            <p>
              Reopen a saved SQLite database or PostgreSQL connection to start a new session. Choose{' '}
              <strong>End session &amp; sign out</strong> in the user menu to log out as well.
            </p>
          </>
        ),
      },
      {
        question: 'Can I log in with Google?',
        search:
          'When Google is enabled, choose Sign up with Google to create an account. On the hosted site, confirm the six-digit Data Genie email code sent to the address you selected in Google. Returning Google users choose Continue with Google to sign in directly. If you already have a Data Genie password account with that email, enter that address and your Data Genie password on the log-in page, then select Log in. To reset your password, select Forgot password next to the Password field. Enter the same email address and select Send reset instructions. Google linking is unavailable in Account & preferences. Google-only accounts manage their password with Google. Signing out ends your Data Genie session.',
        answer: (
          <>
            <p>
              When Google is enabled, choose <strong>Sign up with Google</strong> to create an
              account. On the hosted site, enter the six-digit Data Genie code sent to the address
              you selected in Google. Returning users choose <strong>Continue with Google</strong>{' '}
              to sign in directly.
            </p>
            <p>
              If you already have a Data Genie account with the email you selected in Google, enter
              that address in <strong>Email</strong> and your Data Genie password in{' '}
              <strong>Password</strong>, then select <strong>Log in</strong>. Google linking is
              unavailable in <strong>Account &amp; preferences</strong>.
            </p>
            <p>
              To reset your password, select <strong>Forgot password?</strong> next to the{' '}
              <strong>Password</strong> field. Enter the same email address and select{' '}
              <strong>Send reset instructions</strong>.
            </p>
            <p>
              Google-only accounts manage their password with Google. Signing out of Data Genie ends
              your Data Genie login; it does not sign you out of Google everywhere.
            </p>
          </>
        ),
      },
      {
        question: 'Can I transfer ownership without deleting my account?',
        search:
          'Only the owner can transfer a team workspace. Personal workspace ownership cannot transfer. Teams Workspace settings recipient accepts declines cancel seven days separate from account deletion.',
        answer: (
          <>
            <p>
              Yes, for a team workspace you own. Personal workspaces cannot be transferred. In{' '}
              <strong>Teams → Workspace settings → Transfer ownership</strong>, enter an existing
              Data Genie account’s email, type the workspace name, and confirm your password. They
              do not need to join first. Your account stays active and you remain the owner while
              the request is pending.
            </p>
            <p>
              The recipient sees the request in <strong>Teams → Ownership requests</strong>. They
              review the databases and saved connections, then accept or decline. Only acceptance
              moves ownership and the databases; you then become a Member. You can cancel before
              acceptance, and requests expire after seven days. Notifications are in Data Genie, not
              email.
            </p>
          </>
        ),
      },
      {
        question: 'How do signup verification codes work?',
        search:
          'Hosted first-time email and Google signup both require a six-digit Data Genie email code. The code expires in five minutes, allows three incorrect attempts, and can be resent after sixty seconds. Account creation follows verification. Returning users sign in directly. For an existing password account, choose Forgot password to reset the password.',
        answer: (
          <p>
            On the hosted site, both signup methods require a six-digit email code from Data Genie
            before account creation. The code expires in five minutes and allows three incorrect
            attempts. Resend after one minute to get a new code. Use the newest code and check spam
            if the message is missing. Existing users can sign in directly. Use{' '}
            <strong>Forgot password?</strong> to reset an existing Data Genie password.
          </p>
        ),
      },
      {
        question: 'What happens when I delete my account?',
        search:
          'Account preferences Sign-in security Delete account separate ownership transfer. Finish transfers in Teams before deleting. Owned database copies credentials private history invitations agent access and pending transfers removed. Reports archive remaining members can delete visible reports. No remaining members workspace cascades. Password email DELETE Google fresh sign in five minutes.',
        answer: (
          <>
            <p>
              Open <strong>Account &amp; preferences → Delete account</strong> to review the impact.
              Confirm your email, type <strong>DELETE</strong>, and enter your current password.
              Google-only accounts require a new sign-in within five minutes.
            </p>
            <p>
              Deletion removes your remaining owned Data Genie database copies, connections, private
              history, invitations, logins, pending transfer requests, and agent access. To keep a
              workspace and its databases, complete a separate ownership transfer in Teams first; a
              pending request does not transfer ownership.
            </p>
            <p>
              Reports remain available to their existing audience, attributed to{' '}
              <strong>Deleted account</strong>. Teams with remaining members become read-only
              archives; anyone who can view an archived report can delete it. A workspace without
              remaining members is deleted with its reports. Private drafts are not made public.
              External PostgreSQL servers are never dropped by account deletion.
            </p>
          </>
        ),
      },
      {
        question: 'Can I change my name or profile photo?',
        search:
          'Open Account & preferences, General, then Edit profile. Update your name or choose a PNG, JPEG or WebP photo up to 5 MB and Save changes. Photos are cropped and resized on your device before upload and saved with your account. Remove photo returns to initials. Email cannot be changed here because it is used for sign-in and workspace invitations.',
        answer: (
          <>
            <p>
              Open <strong>Account &amp; preferences → General → Edit profile</strong>. Update your
              name or choose a PNG, JPEG, or WebP photo up to 5 MB, then choose{' '}
              <strong>Save changes</strong>.
            </p>
            <p>
              Your photo is cropped to a square and resized on your device before upload. It is
              stored with your account. Choose <strong>Remove photo</strong> and save to use your
              initials again. Email stays unchanged because it is used for sign-in and workspace
              invitations.
            </p>
          </>
        ),
      },
      {
        question: 'What if I forgot my password?',
        help: ['reset password', 'recover password', 'forgot password', 'password reset email'],
        search:
          'Forgot password recovery email generic response account presence private fifteen minute single use reset link three login attempts.',
        answer: (
          <p>
            Choose <a href="/forgot-password">Forgot password?</a> on Log in and enter your email.
            You see the same response for every address. If a password account exists and email
            delivery is configured, it receives a single-use link valid for 15 minutes. Resetting
            signs out other logins and revokes agent connections. Google-only accounts recover
            through Google.
          </p>
        ),
      },
      {
        question: 'How are my account and password stored?',
        search:
          'Accounts names email salted password hashes login records stored separately from queried databases. Three password attempts then temporary fifteen minute lockout. Change password in Account or email recovery. Login expires after thirty minutes idle or twelve hours total.',
        answer: (
          <>
            <p>
              Your name, email, password hash, and login records are stored where Data Genie runs,
              separate from the databases you query. Passwords are salted and hashed; the app does
              not store the original password.
            </p>
            <p>
              Log in to access your own databases and history. You can change your password in{' '}
              <strong>Account &amp; preferences</strong>. Other browser logins are signed out when
              you do.
            </p>
            <p>
              Login expires after 30 minutes of inactivity or 12 hours in total. Three failed
              password attempts temporarily lock password login for 15 minutes. Use email recovery
              if needed. History from before accounts were introduced stays on disk and is not
              automatically assigned by matching an email.
            </p>
          </>
        ),
      },
    ],
  },
];

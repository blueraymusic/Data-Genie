# Frontend

[Main README](../README.md) · [Backend](../backend/README.md) · [Tests](../tests/README.md)

The interface uses React and Vite. Pages live in `src/pages`, shared components in `src/components`, and styles in `src/styles`.

Run these commands from the repository root:

```bash
npm install
npm run build
npm start
```

For live UI updates, keep the Python server running and open another terminal:

```bash
npm run dev
```

Use the address Vite prints. Its API, MCP, and OAuth proxies point to the backend on port 8000. `npm run dev` starts the frontend only. `npm run build` produces `frontend/dist`, which the Python server serves locally and on Azure.

Keep changes in focused components. Preserve keyboard focus, draft text, visible loading feedback, and the reduced-motion experience. SQL changes must keep their confirmation step.

Frontend tests live beside the code and run with `npm test`. See the [user guide](../docs/user-guide.md) for expected behavior and the [agent guide](../docs/agents.md) for the browser consent flow.

## Developer observability

Open **Developer observability** from the upper-right user menu or from the links beside your account on **Databases**. Select a workspace you own to see its recorded events and current activity counts. Azure SQL hosting requires `GENIE_HOSTED_OBSERVABILITY=1`. In Vite development mode, **View demonstration** opens the synthetic sample at `/developer-observability.html`. The sample data is excluded from the deployment bundle.

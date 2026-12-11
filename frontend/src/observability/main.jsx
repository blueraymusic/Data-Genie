import { createRoot } from 'react-dom/client';
import { Brand } from '../components/Brand';
import { ThemeToggle } from '../components/PublicHeader';
import { ThemeProvider } from '../context/ThemeContext';
import { Router } from '../lib/router';
import { ObservabilityDashboard } from './ObservabilityDashboard';
import { sampleEvents } from './sampleEvents';
import '../styles/fonts.css';
import '../styles/design.css';
import '../styles/base.css';
import '../styles/workspace.css';
import '../styles/workspace-shell.css';
import '../styles/page-flow.css';

if (import.meta.env.DEV) {
  createRoot(document.getElementById('root')).render(
    <Router>
      <ThemeProvider>
        <div className="workspace-page">
          <a className="skip-link" href="#observabilityContent">
            Skip to main content
          </a>
          <div id="app">
            <header className="top">
              <Brand />
              <div className="top-actions">
                <a href="/databases" className="btn quiet">
                  Open workspace
                </a>
                <ThemeToggle className="icon-button" />
              </div>
            </header>
            <main className="content personal-content" id="observabilityContent" tabIndex={-1}>
              <ObservabilityDashboard events={sampleEvents} />
            </main>
          </div>
        </div>
      </ThemeProvider>
    </Router>,
  );
}

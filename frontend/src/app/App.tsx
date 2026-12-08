import { useState } from "react";

type Theme = "light" | "dark";
const themeKey = "aegis.theme";

function readTheme(): Theme | null {
  try {
    const stored = localStorage.getItem(themeKey);
    return stored === "light" || stored === "dark" ? stored : null;
  } catch {
    return null;
  }
}

export function App() {
  const [theme, setTheme] = useState(readTheme);

  function changeTheme(value: string) {
    const next = value === "light" || value === "dark" ? value : null;
    setTheme(next);
    try {
      if (next) localStorage.setItem(themeKey, next);
      else localStorage.removeItem(themeKey);
    } catch {
      // The preference still works for the current page when storage is unavailable.
    }
  }

  return (
    <div className="app" data-theme={theme ?? "system"}>
      <a className="skip-link" href="#main">Skip to main content</a>
      <header className="site-header">
        <div className="header-inner">
          <div className="brand">
            <span className="brand-symbol" aria-hidden="true">A</span>
            <span>AEGIS</span>
          </div>
          <div className="appearance">
            <label htmlFor="theme">Theme</label>
            <select id="theme" value={theme ?? "system"} onChange={(event) => changeTheme(event.target.value)}>
              <option value="system">System</option>
              <option value="light">Light</option>
              <option value="dark">Dark</option>
            </select>
          </div>
        </div>
      </header>
      <main className="workspace" id="main" tabIndex={-1}>
        <section className="intro" aria-labelledby="workspace-title">
          <h1 id="workspace-title">Security workspace</h1>
          <p>Manage email authentication and domain security from a self-hosted application.</p>
        </section>
        <section className="status-panel" aria-labelledby="status-title">
          <h2 id="status-title">Application status</h2>
          <p>This frontend preview runs locally. Sign-in, domain management and reporting become available when their services are integrated.</p>
        </section>
      </main>
      <footer className="site-footer">
        <div className="footer-inner">Authentication, Email Governance and Intelligence System</div>
      </footer>
    </div>
  );
}

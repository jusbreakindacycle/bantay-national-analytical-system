"use client";

import { useEffect, useState } from "react";

type Health = {
  status: string;
  environment: string;
  database: string;
};

export default function HomePage() {
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);

  useEffect(() => {
    const apiUrl = process.env.NEXT_PUBLIC_BANTAY_API_URL ?? "http://127.0.0.1:8000";
    const controller = new AbortController();

    fetch(`${apiUrl}/healthz`, {
      signal: controller.signal,
      cache: "no-store",
    })
      .then(async (response) => {
        if (!response.ok) {
          throw new Error(`API returned HTTP ${response.status}`);
        }
        return (await response.json()) as Health;
      })
      .then((result) => setHealth(result))
      .catch((error: unknown) => {
        if (error instanceof Error && error.name !== "AbortError") {
          setHealthError("API is not reachable. Start the local synthetic backend.");
        }
      });

    return () => controller.abort();
  }, []);

  const apiReady = health?.status === "ok" && health.database === "ready";

  return (
    <main className="page-shell">
      <header className="topbar">
        <a className="brand" href="#main" aria-label="BANTAY engineering home">
          <span className="brand-mark" aria-hidden="true">
            B
          </span>
          <span>BANTAY</span>
        </a>
        <span className="environment-label">ENGINEERING ENVIRONMENT</span>
      </header>

      <section className="hero" id="main" aria-labelledby="page-title">
        <p className="eyebrow">EI-02 / INITIAL VERTICAL SLICE</p>
        <h1 id="page-title">Authorization before analysis.</h1>
        <p className="hero-copy">
          The first executable BANTAY slice verifies that every synthetic operation is evaluated by
          deterministic policy and recorded before protected content is returned.
        </p>
        <div className="status-banner" role="status" aria-label="Synthetic-only status">
          <span className="status-dot" aria-hidden="true" />
          <div>
            <strong>SYNTHETIC ONLY · NOT OPERATIONAL</strong>
            <p>No live government, commercial, personal, or restricted source is connected.</p>
          </div>
        </div>
      </section>

      <section className="system-grid" aria-label="Current system components">
        <article className="system-card">
          <span className="card-index">01</span>
          <h2>Deterministic policy</h2>
          <p>
            Checks synthetic identity, role, matter, purpose, legal-basis reference, expiry, action,
            and resource scope.
          </p>
          <span className="card-state">A0 · CONTROL SERVICE</span>
        </article>
        <article className="system-card">
          <span className="card-index">02</span>
          <h2>Auditable decisions</h2>
          <p>
            Persists allow and deny outcomes with a sequential hash-linked event record in the same
            transaction.
          </p>
          <span className="card-state">APPEND-ONLY DATABASE RULES</span>
        </article>
        <article className="system-card">
          <span className="card-index">03</span>
          <h2>Human accountability</h2>
          <p>
            Policy outcomes are not guilt findings, legal determinations, or authority to take
            coercive action.
          </p>
          <span className="card-state">NO AUTONOMOUS ENFORCEMENT</span>
        </article>
      </section>

      <section className="connection-panel" aria-labelledby="connection-title">
        <div>
          <p className="eyebrow">LOCAL SERVICE CHECK</p>
          <h2 id="connection-title">Backend connectivity</h2>
          <p className="connection-copy">
            A successful health check confirms only that the local API can reach its development
            database.
          </p>
        </div>
        <div className="connection-status" data-testid="api-status">
          <span className={`connection-pill ${apiReady ? "ready" : "pending"}`}>
            {apiReady ? "READY" : healthError ? "OFFLINE" : "CHECKING"}
          </span>
          <span className="connection-detail">
            {apiReady ? "Synthetic database connected" : (healthError ?? "Waiting for local API")}
          </span>
        </div>
      </section>

      <footer className="footer">
        <span>BANTAY · Synthetic engineering demonstrator</span>
        <span>EI-02 · No operational source access</span>
      </footer>
    </main>
  );
}

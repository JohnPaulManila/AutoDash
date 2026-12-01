import { useEffect, useState } from "react";
import { api, clearSession, readSession, type Session } from "./api.ts";
import { Shell, type PageName } from "./Shell.tsx";
import { Dashboard } from "./pages/Dashboard.tsx";
import { Login } from "./pages/Login.tsx";
import { Settings } from "./pages/Settings.tsx";

type Phase = "checking" | "login" | "app";

export function App() {
  const [phase, setPhase] = useState<Phase>(() => (readSession() ? "checking" : "login"));
  const [session, setSession] = useState<Session | null>(() => readSession());
  const [page, setPage] = useState<PageName>(() =>
    window.location.pathname.startsWith("/connections") ? "settings" : "overview",
  );

  useEffect(() => {
    if (phase !== "checking") return;
    let cancelled = false;
    api("/api/organizations")
      .then(() => {
        if (!cancelled) setPhase("app");
      })
      .catch(() => {
        clearSession();
        if (!cancelled) {
          setSession(null);
          setPhase("login");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [phase]);

  if (phase === "checking") {
    return (
      <main className="boot">
        <p>Checking your session…</p>
      </main>
    );
  }

  if (phase === "login" || !session) {
    return (
      <Login
        onSuccess={() => {
          setSession(readSession());
          setPhase("app");
        }}
      />
    );
  }

  return (
    <Shell
      page={page}
      onPage={setPage}
      onSignOut={() => {
        setSession(null);
        setPhase("login");
      }}
    >
      {page === "overview" ? <Dashboard session={session} /> : <Settings />}
    </Shell>
  );
}

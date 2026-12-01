import type { ReactNode } from "react";
import { logout } from "./api.ts";
import { Mark } from "./Mark.tsx";

export type PageName = "overview" | "settings";

type Props = {
  page: PageName;
  onPage: (page: PageName) => void;
  onSignOut: () => void;
  children: ReactNode;
};

export function Shell({ page, onPage, onSignOut, children }: Props) {
  async function signOut() {
    await logout();
    onSignOut();
  }

  return (
    <div className="shell">
      <aside className="rail">
        <p className="brand">
          <Mark />
          AutoDash
        </p>
        <nav>
          <button
            className={page === "overview" ? "nav-button current" : "nav-button"}
            type="button"
            onClick={() => onPage("overview")}
          >
            Overview
          </button>
          <button
            className={page === "settings" ? "nav-button current" : "nav-button"}
            type="button"
            onClick={() => onPage("settings")}
          >
            Settings
          </button>
        </nav>
        <button className="text-button" type="button" onClick={() => void signOut()}>
          Sign out
        </button>
      </aside>
      <main className="workspace">{children}</main>
    </div>
  );
}

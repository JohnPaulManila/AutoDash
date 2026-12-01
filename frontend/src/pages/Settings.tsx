import { useEffect, useState, type FormEvent } from "react";
import { ApiError, api } from "../api.ts";
import { label, when } from "../format.ts";

type Connection = {
  id: string;
  provider: string;
  display_name: string;
  status: string;
  account_label: string | null;
  hint: string | null;
  created_at: string;
};

const PROVIDERS = [
  { id: "openai", name: "OpenAI" },
  { id: "anthropic", name: "Claude" },
  { id: "azure_openai", name: "Azure OpenAI" },
];

export function Settings() {
  const [items, setItems] = useState<Connection[]>([]);
  const [provider, setProvider] = useState("openai");
  const [displayName, setDisplayName] = useState("Company OpenAI");
  const [apiKey, setApiKey] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [prompt, setPrompt] = useState("");
  const [reply, setReply] = useState("");
  const [selected, setSelected] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [pending, setPending] = useState(false);
  const [loading, setLoading] = useState(true);

  async function load() {
    const page = await api<{ items: Connection[] }>("/api/connections");
    setItems(page.items);
    const usable = page.items.find((item) => item.status === "connected" && (item.provider === "openai" || item.provider === "anthropic"));
    setSelected((current) => current || usable?.id || "");
  }

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const microsoft = params.get("microsoft");
    if (microsoft === "connected") setNotice("Microsoft 365 is connected. The key stays in the company vault.");
    if (microsoft === "error") setNotice("Microsoft 365 was not connected. Try again after an administrator grants consent.");
    let cancelled = false;
    load()
      .catch((caught) => {
        if (!cancelled) setError(caught instanceof ApiError ? caught.message : "Connections could not be loaded.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  async function saveKey(event: FormEvent) {
    event.preventDefault();
    setError("");
    setNotice("");
    setPending(true);
    try {
      await api("/api/connections/ai", {
        method: "POST",
        body: JSON.stringify({
          provider,
          display_name: displayName.trim(),
          api_key: apiKey,
          base_url: provider === "azure_openai" ? baseUrl.trim() : null,
        }),
      });
      setApiKey("");
      setNotice("Key saved. AutoDash will not show it again. The provider bills the account that owns this key.");
      await load();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "The key could not be saved.");
    } finally {
      setPending(false);
    }
  }

  async function connectMicrosoft() {
    setError("");
    setNotice("");
    setPending(true);
    try {
      const body = await api<{ authorization_url: string }>("/api/connections/microsoft/start");
      window.location.assign(body.authorization_url);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Microsoft 365 could not be started.");
      setPending(false);
    }
  }

  async function remove(id: string) {
    setError("");
    setPending(true);
    try {
      await api(`/api/connections/${id}`, { method: "DELETE" });
      if (selected === id) setSelected("");
      await load();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "The connection could not be removed.");
    } finally {
      setPending(false);
    }
  }

  async function ask(event: FormEvent) {
    event.preventDefault();
    if (!selected) {
      setError("Save an OpenAI or Claude key first.");
      return;
    }
    setError("");
    setReply("");
    setPending(true);
    try {
      const body = await api<{ reply: string }>(`/api/connections/${selected}/ask`, {
        method: "POST",
        body: JSON.stringify({ prompt }),
      });
      setReply(body.reply);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "The provider did not answer.");
    } finally {
      setPending(false);
    }
  }

  const chatKeys = items.filter(
    (item) => item.status === "connected" && (item.provider === "openai" || item.provider === "anthropic"),
  );

  return (
    <>
      <header className="workspace-head">
        <div>
          <p className="eyebrow">Workspace</p>
          <h1>Settings</h1>
        </div>
      </header>
      <p className="lede-quiet">
        Save the company’s own AI key. OpenAI, Claude, and Azure OpenAI bill that key’s account. AutoDash does not pay for the usage, and the full key is never shown again after you save it.
      </p>

      {notice ? <p className="form-note">{notice}</p> : null}
      {error ? (
        <p className="form-error" role="alert">
          {error}
        </p>
      ) : null}

      <section className="columns settings-grid">
        <article className="board">
          <header>
            <h2>AI key</h2>
          </header>
          <form className="stack" onSubmit={saveKey}>
            <label>
              Provider
              <select value={provider} onChange={(event) => setProvider(event.target.value)}>
                {PROVIDERS.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Name
              <input value={displayName} onChange={(event) => setDisplayName(event.target.value)} required maxLength={200} />
            </label>
            {provider === "azure_openai" ? (
              <label>
                Resource URL
                <input
                  value={baseUrl}
                  onChange={(event) => setBaseUrl(event.target.value)}
                  placeholder="https://your-resource.openai.azure.com"
                  required
                />
              </label>
            ) : null}
            <label>
              API key
              <input
                type="password"
                autoComplete="off"
                value={apiKey}
                onChange={(event) => setApiKey(event.target.value)}
                required
                minLength={8}
              />
            </label>
            <button className="primary" type="submit" disabled={pending}>
              {pending ? "Checking the key…" : "Save key"}
            </button>
          </form>
        </article>

        <article className="board">
          <header>
            <h2>Saved connections</h2>
            <span>{items.length}</span>
          </header>
          {loading ? <p className="loading">Loading connections…</p> : null}
          {!loading && items.length === 0 ? (
            <p className="empty">No keys yet. A saved key appears here as a hint, such as the last four characters.</p>
          ) : (
            <ul className="rows">
              {items.map((item) => (
                <li key={item.id}>
                  <div>
                    <strong>{item.display_name}</strong>
                    <small>
                      {label(item.provider)}
                      {item.account_label ? ` · ${item.account_label}` : ""}
                      {item.hint ? ` · ${item.hint}` : ""}
                    </small>
                  </div>
                  <div className="meta">
                    <span className={`pill ${item.status === "connected" ? "good" : "quiet"}`}>{label(item.status)}</span>
                    <time dateTime={item.created_at}>{when(item.created_at)}</time>
                    <button className="text-button dark" type="button" disabled={pending} onClick={() => void remove(item.id)}>
                      Remove
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </article>
      </section>

      <section className="columns settings-grid">
        <article className="board">
          <header>
            <h2>Microsoft 365</h2>
          </header>
          <div className="stack">
            <p className="empty">
              Outlook, Word, Excel, PowerPoint, Teams, OneDrive, and Copilot stay on the company’s Microsoft licenses. This is a sign-in and consent, not a pasted key. AutoDash does not pay Microsoft for those services.
            </p>
            <p className="empty">
              A request such as “summarize this spreadsheet” or “show everything about this person” needs permission to read that company’s files and mail. Those reads are not connected yet, so this page cannot list a person’s records.
            </p>
            <button className="primary" type="button" disabled={pending} onClick={() => void connectMicrosoft()}>
              Connect Microsoft 365
            </button>
          </div>
        </article>

        <article className="board">
          <header>
            <h2>Try a saved key</h2>
          </header>
          <form className="stack" onSubmit={ask}>
            <label>
              Key
              <select value={selected} onChange={(event) => setSelected(event.target.value)} required>
                <option value="">Choose a key</option>
                {chatKeys.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.display_name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Prompt
              <textarea
                value={prompt}
                onChange={(event) => setPrompt(event.target.value)}
                maxLength={1000}
                required
                placeholder="Ask a short question. This does not search mail, files, or a person."
              />
            </label>
            <button className="primary" type="submit" disabled={pending || chatKeys.length === 0}>
              Send with their key
            </button>
            {reply ? <p className="reply">{reply}</p> : null}
          </form>
        </article>
      </section>
    </>
  );
}

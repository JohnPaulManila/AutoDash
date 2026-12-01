import { useState, type FormEvent } from "react";
import { ApiError, login } from "../api.ts";
import { Mark } from "../Mark.tsx";

type Props = {
  onSuccess: () => void;
};

export function Login({ onSuccess }: Props) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError("");
    setPending(true);
    try {
      await login(email.trim(), password);
      onSuccess();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Sign-in failed. Try again.");
      setPending(false);
    }
  }

  return (
    <main className="login">
      <section className="stage" aria-hidden="false">
        <p className="brand">
          <Mark />
          AutoDash
        </p>
        <h1>A workflow can wait for a person.</h1>
        <p className="lede">
          Publish a trigger, a condition, and an approval. AutoDash runs the steps, then holds the result until someone in the workspace decides.
        </p>
        <figure className="sample">
          <figcaption>Example run</figcaption>
          <ol>
            <li>
              <span>Trigger</span>
              <strong>Manual</strong>
              <em>Received</em>
            </li>
            <li>
              <span>Condition</span>
              <strong>Subject contains Invoice</strong>
              <em>Matched</em>
            </li>
            <li className="current">
              <span>Approval</span>
              <strong>Waiting for a decision</strong>
              <em>Held</em>
            </li>
          </ol>
        </figure>
      </section>

      <section className="panel">
        <form className="card" onSubmit={onSubmit}>
          <p className="eyebrow">Workspace</p>
          <h2>Sign in</h2>
          <p className="hint">Use the account registered for this company.</p>

          <label>
            Email
            <input
              type="email"
              name="email"
              autoComplete="username"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              required
              autoFocus
            />
          </label>

          <label>
            Password
            <span className="password">
              <input
                type={showPassword ? "text" : "password"}
                name="password"
                autoComplete="current-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                required
              />
              <button
                type="button"
                className="ghost"
                aria-pressed={showPassword}
                onClick={() => setShowPassword((value) => !value)}
              >
                {showPassword ? "Hide" : "Show"}
              </button>
            </span>
          </label>

          {error ? (
            <p className="form-error" role="alert">
              {error}
            </p>
          ) : null}

          <button className="primary" type="submit" disabled={pending}>
            {pending ? "Signing in…" : "Continue"}
          </button>
        </form>
      </section>
    </main>
  );
}


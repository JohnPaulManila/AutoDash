import { useEffect, useState } from "react";
import {
  ApiError,
  userIdFromAccess,
  type Member,
  type Membership,
  type Session,
  type Workflow,
  type WorkflowRun,
  api,
} from "../api.ts";
import { label, tone, when } from "../format.ts";

type Props = {
  session: Session;
};

type Page<T> = {
  items: T[];
  total: number;
};

export function Dashboard({ session }: Props) {
  const [membership, setMembership] = useState<Membership | null>(null);
  const [person, setPerson] = useState<Member | null>(null);
  const [workflows, setWorkflows] = useState<Workflow[]>([]);
  const [workflowTotal, setWorkflowTotal] = useState(0);
  const [runs, setRuns] = useState<WorkflowRun[]>([]);
  const [runTotal, setRunTotal] = useState(0);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const memberships = await api<Membership[]>("/api/organizations");
        const current = memberships[0] ?? null;
        const [workflowPage, runPage, members] = await Promise.all([
          api<Page<Workflow>>("/api/workflows"),
          api<Page<WorkflowRun>>("/api/runs"),
          api<Member[]>("/api/organizations/members").catch(() => [] as Member[]),
        ]);
        if (cancelled) return;
        const userId = userIdFromAccess(session.access);
        setMembership(current);
        setPerson(members.find((member) => member.user_id === userId) ?? null);
        setWorkflows(workflowPage.items);
        setWorkflowTotal(workflowPage.total);
        setRuns(runPage.items);
        setRunTotal(runPage.total);
      } catch (caught) {
        if (!cancelled) setError(caught instanceof ApiError ? caught.message : "The workspace could not be loaded.");
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [session.access]);

  const enabled = workflows.filter((workflow) => workflow.status === "enabled").length;
  const waiting = runs.filter((run) => run.status === "waiting_approval").length;
  const names = new Map(workflows.map((workflow) => [workflow.id, workflow.name]));

  return (
    <>
        <header className="workspace-head">
          <div>
            <p className="eyebrow">{membership?.organization.name ?? "Workspace"}</p>
            <h1>{person ? `Hello, ${person.full_name.split(" ")[0]}` : "Overview"}</h1>
          </div>
          {membership ? (
            <p className="identity">
              <span>{label(membership.role)}</span>
              <span>{label(membership.organization.plan)}</span>
              <span>{label(membership.organization.status)}</span>
            </p>
          ) : null}
        </header>

        {error ? (
          <p className="form-error" role="alert">
            {error}
          </p>
        ) : null}

        {loading ? <p className="loading">Loading the workspace…</p> : null}

        {!loading && !error ? (
          <>
            <section className="stats" aria-label="Workspace totals">
              <article>
                <span>Workflows</span>
                <strong>{workflowTotal}</strong>
              </article>
              <article>
                <span>Enabled</span>
                <strong>{enabled}</strong>
              </article>
              <article>
                <span>Runs</span>
                <strong>{runTotal}</strong>
              </article>
              <article>
                <span>Waiting</span>
                <strong>{waiting}</strong>
              </article>
            </section>

            <section className="columns">
              <article className="board">
                <header>
                  <h2>Workflows</h2>
                  <span>{workflowTotal}</span>
                </header>
                {workflows.length === 0 ? (
                  <p className="empty">No workflows yet. The manual approval template is the first one to publish.</p>
                ) : (
                  <ul className="rows">
                    {workflows.map((workflow) => (
                      <li key={workflow.id}>
                        <div>
                          <strong>{workflow.name}</strong>
                          <small>{workflow.description || "No description"}</small>
                        </div>
                        <div className="meta">
                          <span className={`pill ${tone(workflow.status)}`}>{label(workflow.status)}</span>
                          <time dateTime={workflow.updated_at}>{when(workflow.updated_at)}</time>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </article>

              <article className="board">
                <header>
                  <h2>Recent runs</h2>
                  <span>{runTotal}</span>
                </header>
                {runs.length === 0 ? (
                  <p className="empty">No runs yet. Enable a workflow, then start one from the API.</p>
                ) : (
                  <ul className="rows">
                    {runs.map((run) => (
                      <li key={run.id}>
                        <div>
                          <strong>{names.get(run.workflow_id) ?? "Workflow"}</strong>
                          <small>{label(run.trigger_type)}</small>
                        </div>
                        <div className="meta">
                          <span className={`pill ${tone(run.status)}`}>{label(run.status)}</span>
                          <time dateTime={run.created_at}>{when(run.created_at)}</time>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </article>
            </section>
          </>
        ) : null}
    </>
  );
}

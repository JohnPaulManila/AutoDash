const LABELS: Record<string, string> = {
  owner: "Owner",
  administrator: "Administrator",
  workflow_editor: "Workflow editor",
  approver: "Approver",
  read_only: "Read only",
  draft: "Draft",
  enabled: "Enabled",
  disabled: "Disabled",
  queued: "Queued",
  running: "Running",
  waiting_approval: "Waiting for approval",
  succeeded: "Succeeded",
  failed: "Failed",
  skipped: "Skipped",
  manual: "Manual",
  schedule: "Schedule",
  webhook: "Webhook",
  active: "Active",
  trial: "Trial",
  openai: "OpenAI",
  anthropic: "Claude",
  azure_openai: "Azure OpenAI",
  microsoft365: "Microsoft 365",
  connected: "Connected",
  disconnected: "Disconnected",
};

export function label(value: string) {
  return LABELS[value] ?? value.replaceAll("_", " ");
}

export function when(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(date);
}

export function tone(status: string) {
  if (status === "enabled" || status === "succeeded" || status === "active") return "good";
  if (status === "failed" || status === "disabled") return "bad";
  if (status === "waiting_approval" || status === "running" || status === "queued") return "wait";
  return "quiet";
}

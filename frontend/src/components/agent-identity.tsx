import { BedDouble, Plane, Sparkles, WalletCards, type LucideIcon } from "lucide-react";

export type AgentId = "flight" | "stay" | "activity" | "budget" | "manager";
export type AgentStatus = "idle" | "working" | "complete" | "error";

const agentDetails: Record<AgentId, { label: string; icon: LucideIcon }> = {
  flight: { label: "Flight specialist", icon: Plane },
  stay: { label: "Stay specialist", icon: BedDouble },
  activity: { label: "Activity specialist", icon: Sparkles },
  budget: { label: "Budget specialist", icon: WalletCards },
  manager: { label: "Trip manager", icon: Sparkles },
};

const statusLabels: Record<AgentStatus, string> = {
  idle: "Idle",
  working: "Working",
  complete: "Done",
  error: "Failed",
};

export function AgentIdentity({ agent, status }: { agent: AgentId; status: AgentStatus }) {
  const detail = agentDetails[agent];
  const Icon = detail.icon;

  return (
    <div className="flex items-center gap-3" data-status={status}>
      <Icon aria-hidden="true" className="shrink-0 text-brand-foreground" size={18} />
      <span className="font-medium text-ink">{detail.label}</span>
      <span className="ml-auto text-sm text-ink-muted">{statusLabels[status]}</span>
    </div>
  );
}

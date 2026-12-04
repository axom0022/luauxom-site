export type PlanTier = "free" | "pro" | "vip";

export const PLAN_TIERS: { id: PlanTier; name: string; maxInputBytes: number; inputLabel: string; cooldownSeconds: number; cooldownLabel: string }[] = [
  { id: "free", name: "Free", maxInputBytes: 1024 * 1024, inputLabel: "1 MiB", cooldownSeconds: 300, cooldownLabel: "5 minutes" },
  { id: "pro", name: "Pro", maxInputBytes: 3 * 1024 * 1024, inputLabel: "3 MiB", cooldownSeconds: 180, cooldownLabel: "3 minutes" },
  { id: "vip", name: "VIP", maxInputBytes: 10 * 1024 * 1024, inputLabel: "10 MiB", cooldownSeconds: 5, cooldownLabel: "5 seconds" },
];

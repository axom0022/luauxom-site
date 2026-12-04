let handoff: string | null = null;
export function setHandoff(code: string) { handoff = code; }
export function takeHandoff(): string | null { const v = handoff; handoff = null; return v; }

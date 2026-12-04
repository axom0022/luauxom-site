export function LogoMark({ size = 30 }: { size?: number }) {
  return (
    <svg className="brand-mark" width={size} height={size} viewBox="0 0 64 64" fill="none" aria-hidden="true">
      <rect x="2" y="2" width="60" height="60" rx="4" fill="var(--bg-raised)" stroke="var(--line-strong)" strokeWidth="2" />
      <path d="M18 20h28v4H22v16h20v4H22v0h-4V20z" fill="var(--accent)" />
      <path d="M38 28h8v16h-4V32h-4v-4z" fill="var(--fg)" opacity="0.85" />
      <path d="M18 44h28v2H18z" fill="var(--line-strong)" />
    </svg>
  );
}

export function Wordmark() {
  return <span className="brand-word">LuauXom <span>Site</span></span>;
}

import { useEffect, useState } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import { Github, Menu, MessageCircle, Moon, Sun, X } from "lucide-react";
import { LogoMark, Wordmark } from "./Logo";
import { useTheme } from "../lib/theme";

const NAV = [
  { to: "/", label: "Home", end: true },
  { to: "/tools", label: "Tools" },
  { to: "/anti-tamper-inspector", label: "Inspector" },
  { to: "/plans", label: "Plans" },
  { to: "/api", label: "API" },
  { to: "/updates", label: "Updates" },
];

export function Header() {
  const { theme, toggle } = useTheme();
  const [open, setOpen] = useState(false);
  const location = useLocation();
  useEffect(() => setOpen(false), [location.pathname]);

  return (
    <header className="site-header">
      <div className="shell header-inner">
        <Link to="/" className="brand" aria-label="LuauXom Site home">
          <LogoMark />
          <Wordmark />
        </Link>

        <nav className="nav-desktop" aria-label="Primary">
          {NAV.map((item) => (
            <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}>
              {item.label}
            </NavLink>
          ))}
        </nav>

        <div className="header-actions">
          <button type="button" className="icon-btn" onClick={toggle} aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}>
            {theme === "dark" ? <Sun size={15} /> : <Moon size={15} />}
          </button>
          <a href="https://discord.gg/hX4sbTbXyM" target="_blank" rel="noreferrer noopener" className="btn btn-ghost btn-sm hide-sm">
            <MessageCircle size={13} /> Discord
          </a>
          <a href="https://github.com/axom0022" target="_blank" rel="noreferrer noopener" className="btn btn-ghost btn-sm hide-sm">
            <Github size={13} /> GitHub
          </a>
          <Link to="/tools" className="btn btn-primary btn-sm hide-sm">Open a tool</Link>
          <button type="button" className="icon-btn mobile-toggle" onClick={() => setOpen((o) => !o)} aria-label="Toggle navigation" aria-expanded={open}>
            {open ? <X size={16} /> : <Menu size={16} />}
          </button>
        </div>
      </div>

      <div className={`mobile-nav ${open ? "open" : ""}`}>
        <nav className="mobile-nav-inner" aria-label="Mobile">
          {NAV.map((item) => (
            <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}>
              {item.label}
            </NavLink>
          ))}
        </nav>
      </div>
    </header>
  );
}

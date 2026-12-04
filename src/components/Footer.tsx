import { Link } from "react-router-dom";
import { MessageCircle, ShieldCheck } from "lucide-react";
import { LogoMark, Wordmark } from "./Logo";
import { TOOLS } from "../lib/tools";

export function Footer() {
  return (
    <footer className="site-footer">
      <div className="shell footer-grid">
        <div className="footer-about">
          <div className="brand"><LogoMark size={26} /><Wordmark /></div>
          <p>A free Lua and Luau deobfuscation toolkit. Real tools, real output, classic interface. Detect, deobfuscate, rename, beautify, and fetch bootstrapped scripts in your browser.</p>
          <div className="footer-note"><ShieldCheck size={13} /> No sign up required</div>
          <a href="https://discord.gg/hX4sbTbXyM" target="_blank" rel="noreferrer noopener" className="btn btn-ghost btn-sm" style={{ marginTop: 14, width: "fit-content" }}><MessageCircle size={13} /> Join Discord</a>
        </div>
        <div className="footer-col">
          <h4>Tools</h4>
          <ul>
            {TOOLS.slice(0, 8).map((t) => <li key={t.slug}><Link to={`/tool/${t.slug}`}>{t.short}</Link></li>)}
          </ul>
        </div>
        <div className="footer-col">
          <h4>Site</h4>
          <ul>
            <li><Link to="/api">API reference</Link></li>
            <li><Link to="/updates">Changelog</Link></li>
            <li><Link to="/tools">All tools</Link></li>
            <li><Link to="/detector-source">Detector source</Link></li>
            <li><Link to="/anti-tamper-inspector">Anti-tamper Inspector</Link></li>
            <li><Link to="/plans">Plans &amp; redeem</Link></li>
          </ul>
        </div>
      </div>
      <div className="shell footer-bottom">
        <span>LuauXom Site, {new Date().getFullYear()}. Built for the Luau reversing community.</span>
      </div>
    </footer>
  );
}

import { Link } from "react-router-dom";
import { Github, ShieldCheck } from "lucide-react";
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
        </div>
        <div className="footer-col">
          <h4>Tools</h4>
          <ul>
            {TOOLS.slice(0, 8).map((t) => <li key={t.slug}><Link to={`/tool/${t.slug}`}>{t.short}</Link></li>)}
          </ul>
        </div>
        <div className="footer-col">
          <h4>References</h4>
          <ul>
            <li><a href="https://github.com/axom0022" target="_blank" rel="noreferrer noopener"><Github size={12} style={{ verticalAlign: "middle" }} /> axom0022</a></li>
            <li><a href="https://github.com/prostone4/Prometheus-Deobfuscator" target="_blank" rel="noreferrer noopener">Prometheus prostone4</a></li>
            <li><a href="https://github.com/Bytecoded1337/Deobfuscators-and-Dumpers/" target="_blank" rel="noreferrer noopener">Bytecoded1337</a></li>
            <li><a href="https://github.com/memcpython/lua-deobfuscators" target="_blank" rel="noreferrer noopener">memcpython</a></li>
          </ul>
        </div>
        <div className="footer-col">
          <h4>Site</h4>
          <ul>
            <li><Link to="/api">API reference</Link></li>
            <li><Link to="/updates">Changelog</Link></li>
            <li><Link to="/tools">All tools</Link></li>
            <li><Link to="/detector-source">Detector source</Link></li>
          </ul>
        </div>
      </div>
      <div className="shell footer-bottom">
        <span>LuauXom Site, {new Date().getFullYear()}. Built for the Luau reversing community.</span>
        <span>Upstream code belongs to its authors.</span>
      </div>
    </footer>
  );
}

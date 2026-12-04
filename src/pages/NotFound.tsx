import { Link } from "react-router-dom";

export function NotFound() {
  return (
    <section className="section">
      <div className="shell" style={{ textAlign: "center", padding: "60px 0" }}>
        <div className="eyebrow">404</div>
        <h1 style={{ marginTop: 12, fontSize: "clamp(2rem,5vw,3rem)" }}>Page not found</h1>
        <p className="muted" style={{ marginTop: 16 }}>The page you requested does not exist.</p>
        <div style={{ marginTop: 24 }}><Link to="/" className="btn btn-primary">Go home</Link></div>
      </div>
    </section>
  );
}

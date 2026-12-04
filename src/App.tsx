import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useEffect } from "react";
import { ThemeProvider } from "./lib/theme";
import { Header } from "./components/Header";
import { Footer } from "./components/Footer";
import { Home } from "./pages/Home";
import { ToolsPage } from "./pages/ToolsPage";
import { ToolPage } from "./pages/ToolPage";
import { FetcherPage } from "./pages/FetcherPage";
import { ApiDocsPage } from "./pages/ApiDocsPage";
import { UpdatesPage } from "./pages/UpdatesPage";
import { DetectorSourcePage } from "./pages/DetectorSourcePage";
import { AntiTamperInspectorPage } from "./pages/AntiTamperInspectorPage";
import { EnvironmentLoggerPage } from "./pages/EnvironmentLoggerPage";
import { NotFound } from "./pages/NotFound";

function ScrollToTop() {
  const { pathname, hash } = useLocation();
  useEffect(() => {
    if (hash) {
      const el = document.querySelector(hash);
      if (el) { el.scrollIntoView({ behavior: "smooth", block: "start" }); return; }
    }
    window.scrollTo(0, 0);
  }, [pathname, hash]);
  return null;
}

export default function App() {
  return (
    <ThemeProvider>
      <BrowserRouter>
        <ScrollToTop />
        <div className="page">
          <Header />
          <main className="page-main">
            <Routes>
              <Route path="/" element={<Home />} />
              <Route path="/tools" element={<ToolsPage />} />
              <Route path="/tool/fetcher" element={<FetcherPage />} />
              <Route path="/tool/anti-tamper-inspector" element={<AntiTamperInspectorPage />} />
              <Route path="/tool/environment-logger" element={<EnvironmentLoggerPage />} />
              <Route path="/tool/:slug" element={<ToolPage />} />
              <Route path="/api" element={<ApiDocsPage />} />
              <Route path="/updates" element={<UpdatesPage />} />
              <Route path="/detector-source" element={<DetectorSourcePage />} />
              <Route path="/anti-tamper-inspector" element={<Navigate to="/tool/anti-tamper-inspector" replace />} />
              <Route path="*" element={<NotFound />} />
            </Routes>
          </main>
          <Footer />
        </div>
      </BrowserRouter>
    </ThemeProvider>
  );
}

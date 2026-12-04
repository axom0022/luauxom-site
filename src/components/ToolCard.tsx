import { Link } from "react-router-dom";
import { ArrowRight, Ban, Binary, Braces, Download, FileSearch, Flame, Layers, Moon, Package, Radar, Server, Shield, Wand2, Activity, Gauge, CircleSlash } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import type { Tool } from "../lib/tools";

const ICONS: Record<string, LucideIcon> = { Radar, Flame, Layers, Binary, Braces, Wand2, Moon, Shield, Server, Activity, Gauge, CircleSlash, Download, FileSearch, Package };

export function toolIcon(name: string): LucideIcon { return ICONS[name] ?? Package; }

export function ToolCard({ tool, index = 0 }: { tool: Tool; index?: number }) {
  const Icon = toolIcon(tool.icon);
  return (
    <Link to={`/tool/${tool.slug}`} className="tool-card">
      <div className="tool-card-top">
        <div className="tool-icon">
          {tool.emblem ? <img src={tool.emblem} alt="" width={30} height={30} loading="lazy" /> : <Icon size={21} style={{ color: tool.accent }} />}
        </div>
        <div>
          <div className="tool-num">{String(index + 1).padStart(2, "0")}</div>
          <div className="status-chip ok">available</div>
        </div>
      </div>
      <h3>{tool.name}</h3>
      <p>{tool.tagline}</p>
      <div className="tag-row">
        {tool.tags.slice(0, 3).map((tag) => <span key={tag} className="chip">{tag}</span>)}
      </div>
      <div className="tool-card-foot">
        <span>{tool.runtime}</span>
        <span className="tool-card-action">{tool.actionLabel} <ArrowRight size={12} /></span>
      </div>
    </Link>
  );
}

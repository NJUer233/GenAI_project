import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { auth } from "../api/client";
import { api } from "../api/endpoints";
import { Button, useConfirm, useToast } from "../components/ui";
import { errMsg } from "../lib/hooks";
import { parseDate } from "../lib/format";
import { useMeta } from "../lib/meta";

const NAV = [
  { to: "/", label: "仪表盘", icon: "◎", end: true },
  { to: "/applications", label: "我的投递", icon: "▤", end: false },
  { to: "/assistant", label: "求职助手", icon: "✦", end: false },
  { to: "/documents", label: "简历与 JD", icon: "▧", end: false },
];

function remaining(): string {
  const d = parseDate(auth.expiresAt());
  if (!d) return "";
  const h = (d.getTime() - Date.now()) / 3_600_000;
  if (h <= 0) return "已过期";
  return h >= 1 ? `${Math.floor(h)} 小时后自动删除` : `${Math.max(1, Math.floor(h * 60))} 分钟后自动删除`;
}

export default function Layout() {
  const toast = useToast();
  const { confirm, node } = useConfirm();
  const meta = useMeta();
  const [left, setLeft] = useState(remaining());
  const [menuOpen, setMenuOpen] = useState(false);
  const loc = useLocation();

  useEffect(() => {
    const t = setInterval(() => setLeft(remaining()), 60_000);
    return () => clearInterval(t);
  }, []);
  useEffect(() => setMenuOpen(false), [loc.pathname]);

  const destroy = async () => {
    const ok = await confirm("删除全部数据", "将立即删除当前会话的简历、JD、投递、练习记录和对话，且无法恢复。建议先导出数据。", true);
    if (!ok) return;
    try {
      await api.deleteSession();
    } catch (e) {
      toast(errMsg(e), "error");
      return;
    }
    auth.clear();
  };

  return (
    <div className="shell">
      <aside className={`sidebar ${menuOpen ? "open" : ""}`}>
        <div className="brand">
          <span className="brand-logo">C</span>
          <span>CareerPilot</span>
        </div>
        <nav className="nav">
          {NAV.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
              <span className="nav-icon">{n.icon}</span>
              {n.label}
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-foot">
          {meta && !meta.features.web_search && (
            <div className="hint-box">后端未配置网页搜索（Tavily），公司调研不可用。</div>
          )}
          <div className="muted small">会话数据 {left}</div>
          <div className="row gap-sm">
            <Button
              size="sm"
              variant="ghost"
              onClick={() => api.exportData().catch((e) => toast(errMsg(e), "error"))}
            >
              导出数据
            </Button>
            <Button size="sm" variant="ghost" className="text-danger" onClick={destroy}>
              删除数据
            </Button>
          </div>
        </div>
      </aside>
      <div className="main">
        <header className="topbar-mobile">
          <button className="icon-btn" onClick={() => setMenuOpen((v) => !v)} aria-label="菜单">
            ☰
          </button>
          <span className="brand">
            <span className="brand-logo">C</span>CareerPilot
          </span>
        </header>
        <main className="content">
          <Outlet />
        </main>
      </div>
      {menuOpen && <div className="sidebar-mask" onClick={() => setMenuOpen(false)} />}
      {node}
    </div>
  );
}

import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet } from "react-router-dom";
import { fetchNotifications, type NotificationItem } from "../lib/api";
import { when } from "../lib/format";

const NAV = [
  ["/now", "Now"],
  ["/chat", "Chat"],
  ["/tasks", "Tasks"],
  ["/bots", "Bots"],
  ["/skills", "Skills"],
  ["/trips", "Trips"],
  ["/team", "Team"],
  ["/usage", "Usage"],
  ["/memory", "Memory"],
  ["/files", "Files"],
  ["/apps", "Apps"],
  ["/settings", "Settings"],
] as const;

const KIND: Record<string, string> = {
  reminder: "Reminder",
  daily_brief: "Morning brief",
  approval: "Needs your OK",
  task: "Task",
};

export default function Shell() {
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<NotificationItem[]>([]);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    fetchNotifications(30).then((r) => setItems(r.filter((n) => n.status !== "skipped" && n.status !== "deduped"))).catch(() => setItems([]));
  }, []);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === "Escape" : !box.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);

  const failed = items.filter((n) => n.status === "failed").length;

  return (
    <div className="app">
      <header className="header">
        <Link to="/now" className="brand">
          Jarvis
        </Link>
        <nav className="nav" aria-label="Main">
          {NAV.map(([to, label]) => (
            <NavLink key={to} to={to} className={({ isActive }) => (isActive ? "active" : "")}>
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="header-end" ref={box}>
          <button
            className="icon-btn"
            aria-expanded={open}
            aria-label={`Notifications, ${items.length}`}
            onClick={() => setOpen(!open)}
          >
            <svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
              <path d="M6 9a6 6 0 0 1 12 0c0 6 2.5 7 2.5 7h-17S6 15 6 9ZM10 20a2.2 2.2 0 0 0 4 0" />
            </svg>
            {failed > 0 && <span className="badge">{failed}</span>}
          </button>
          {open && (
            <div className="popover page" role="dialog" aria-label="Notifications">
              <h2 style={{ fontSize: 20, padding: "4px 6px 10px" }}>What I sent you</h2>
              {items.length === 0 && <p className="muted" style={{ padding: 6 }}>Nothing yet. Reminders, routines and your morning brief show up here.</p>}
              {items.map((n) => (
                <div key={n.id} className="list-row" style={{ padding: "12px 6px", alignItems: "flex-start" }}>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <strong style={{ fontWeight: 600 }}>{KIND[n.kind] ?? n.kind.replace(/_/g, " ")}</strong>
                    {n.body && <p className="small" style={{ overflowWrap: "anywhere", whiteSpace: "pre-line" }}>{n.body}</p>}
                    <span className="muted small">
                      {when(n.sent_at ?? n.created_at)} by {n.channel === "telegram" ? "Telegram" : n.channel}
                    </span>
                  </div>
                  {n.status === "failed" && <span className="chip fail" title={n.error ?? ""}>Didn’t send</span>}
                </div>
              ))}
            </div>
          )}
        </div>
      </header>
      <Outlet />
    </div>
  );
}

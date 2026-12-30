// Logins from another password manager's CSV file. It is read here, in the browser; the file itself is never sent.

export type FoundLogin = { name: string; url: string; host: string; username: string; password: string };

const COLUMNS = {
  url: ["url", "website", "web site", "login_uri", "login uri", "uri", "login url", "hostname", "website address"],
  username: ["username", "login_username", "user name", "login name", "login", "user", "email", "e-mail"],
  password: ["password", "login_password"],
  name: ["name", "title", "account", "item name"],
};

/** Quoted values may hold separators, line breaks and doubled quotes. */
function rowsOf(text: string): string[][] {
  const first = text.slice(0, text.search(/[\r\n]|$/));
  const sep = [",", ";", "\t"].reduce((a, b) => (first.split(b).length > first.split(a).length ? b : a));
  const rows: string[][] = [];
  let row: string[] = [], cell = "", quoted = false;
  const endCell = () => { row.push(cell); cell = ""; };
  const endRow = () => { endCell(); if (row.some((c) => c !== "")) rows.push(row); row = []; };
  for (let i = 0; i < text.length; i++) {
    const c = text[i]!;
    if (quoted) {
      if (c !== '"') cell += c;
      else if (text[i + 1] === '"') { cell += '"'; i++; }
      else quoted = false;
    } else if (c === '"' && cell === "") quoted = true;
    else if (c === sep) endCell();
    else if (c === "\n" || c === "\r") { if (c === "\r" && text[i + 1] === "\n") i++; endRow(); }
    else cell += c;
  }
  endRow();
  return rows;
}

/** One entry can list several addresses. Old http ones become https, since a login is only ever filled in there. */
function website(value: string): URL | null {
  for (const part of value.split(/[\s,]+/)) {
    if (!part || (/^[a-z][\w+.-]*:/i.test(part) && !/^https?:\/\//i.test(part) && !/^[\w.-]+:\d+/.test(part))) continue;
    try {
      const url = new URL(/^https?:\/\//i.test(part) ? part.replace(/^http:/i, "https:") : `https://${part}`);
      if (url.hostname.includes(".") && !/^[\d.]+$/.test(url.hostname) && !url.port) return url;
    } catch { /* not an address */ }
  }
  return null;
}

export function readLogins(text: string): { logins: FoundLogin[]; skipped: number } {
  const [head = [], ...rows] = rowsOf(text.replace(/^\uFEFF/, ""));
  const names = head.map((h) => h.trim().toLowerCase());
  const at = (key: keyof typeof COLUMNS) => { for (const n of COLUMNS[key]) { const i = names.indexOf(n); if (i >= 0) return i; } return -1; };
  const [url, username, password, name] = [at("url"), at("username"), at("password"), at("name")];
  if (url < 0 || password < 0) throw new Error("This file has no columns for a website and a password. Export your passwords as CSV and choose that file.");
  const logins: FoundLogin[] = [];
  for (const row of rows) {
    const site = website(row[url] ?? "");
    const word = row[password] ?? "";
    if (!site || !word) continue;
    const host = site.hostname.replace(/^www\./, "");
    logins.push({ name: (name >= 0 && row[name]?.trim()) || host, url: site.origin + site.pathname, host, username: (username >= 0 ? row[username] ?? "" : "").trim(), password: word });
  }
  logins.sort((a, b) => a.host.localeCompare(b.host) || a.username.localeCompare(b.username));
  return { logins, skipped: rows.length - logins.length };
}

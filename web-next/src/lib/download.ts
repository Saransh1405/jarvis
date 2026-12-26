/** Save text as a file on this device. */
export function download(name: string, text: string, type = "text/plain") {
  const url = URL.createObjectURL(new Blob([text], { type: `${type};charset=utf-8` }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** A title as a safe file name. */
export const fileName = (title: string, ext = "md") => `${title.replace(/[^\p{L}\p{N} .,-]+/gu, " ").replace(/\s+/g, " ").trim().slice(0, 80) || "Jarvis"}.${ext}`;

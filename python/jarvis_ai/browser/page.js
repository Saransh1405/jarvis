// Runs inside each frame. Pages are read as text with numbered controls, and every number stays on
// its element (data-jarvis-ref), so another process can find the element again.
(() => {
  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
  const FIELD = "input,textarea,select,[contenteditable=''],[contenteditable='true'],[role=textbox]";
  const CONTROL = `a[href],button,summary,${FIELD},[role=button],[role=link],[role=option],[role=menuitem],[role=tab],[role=checkbox],[role=radio],[role=switch],[role=combobox],[role=gridcell],[onclick]`;

  const visible = (el) => {
    const box = el.getBoundingClientRect();
    if (box.width < 1 || box.height < 1) return false;
    const style = getComputedStyle(el);
    return style.visibility !== "hidden" && style.display !== "none" && Number(style.opacity) > 0.05;
  };

  const wordsOf = (label) => {
    const copy = label.cloneNode(true); // a label can wrap its own field
    for (const inner of copy.querySelectorAll("select,textarea,button,script,style")) inner.remove();
    return copy.textContent;
  };

  const labelOf = (el) => {
    const by = clean((el.getAttribute("aria-labelledby") || "").split(/\s+/).map((id) => id && el.getRootNode().getElementById?.(id)?.textContent).join(" "));
    const own = el.matches(FIELD) ? "" : clean(el.innerText);
    const submit = el.matches("input[type=submit],input[type=button],input[type=reset],input[type=image]") ? clean(el.value || el.alt) : "";
    const tied = el.labels ? clean([...el.labels].map(wordsOf).join(" ")) : "";
    const full = (submit || own || by || clean(el.getAttribute("aria-label")) || tied || clean(el.placeholder) || clean(el.title) ||
      clean(el.querySelector?.("img[alt],svg title")?.alt || el.querySelector?.("svg title")?.textContent) || clean(el.name));
    return full.replace(/\s*[:*]+$/, "").slice(0, 160);
  };

  const secret = (el) => {
    if (el.type === "password") return true;
    const auto = (el.autocomplete || "").toLowerCase();
    if (/cc-|one-time-code|password/.test(auto)) return true;
    const words = `${labelOf(el)} ${el.name || ""} ${el.id || ""} ${el.placeholder || ""}`.toLowerCase().replace(/[_-]+/g, " ");
    return /card ?(number|no\b)|\bcvv|\bcvc|security code|expiry|expiration|\botp\b|one.?time|pass(word|code|phrase)|\bpin\b(?! ?code)|\bmpin\b|\bupi\b|aadhaa?r|\bpan\b|passport|social security|\bssn\b|account ?(number|no\b)|\bifsc\b|\biban\b/.test(words);
  };

  const searchy = (el) => {
    const words = `${labelOf(el)} ${el.name || ""} ${el.id || ""} ${el.placeholder || ""} ${el.getAttribute("role") || ""}`;
    return el.type === "search" || el.getAttribute("role") === "searchbox" || el.name === "q" || /search/i.test(words);
  };

  // Details about a person or words meant for someone, as opposed to a date or a place to search for.
  const personal = (el) => {
    if (searchy(el)) return false;
    if (el.matches("textarea,[contenteditable],[role=textbox]") || ["email", "tel"].includes(el.type)) return true;
    if (/name|email|tel|address|bday|postal/.test((el.autocomplete || "").toLowerCase())) return true;
    return /\bname|e-?mail|phone|mobile|address|message|comment|birth|passenger|contact/i.test(`${labelOf(el)} ${el.name || ""} ${el.placeholder || ""}`);
  };

  // Small and Large mean little without the question they answer.
  const groupOf = (el) => {
    if (!["checkbox", "radio"].includes(el.type) && !["checkbox", "radio"].includes(el.getAttribute("role"))) return "";
    const box = el.closest("fieldset,[role=radiogroup],[role=group]");
    return clean(box?.querySelector("legend")?.textContent || box?.getAttribute("aria-label")).slice(0, 80);
  };

  const valueOf = (el) => {
    if (el.matches("select")) return clean([...el.selectedOptions].map((o) => o.text).join(", "));
    if (["checkbox", "radio"].includes(el.type)) return el.checked ? "ticked" : "";
    if (el.type === "file") return [...el.files].map((f) => f.name).join(", ");
    return "value" in el ? el.value : el.innerText.trim();
  };

  const each = (root, fn) => {
    for (const el of root.querySelectorAll("*")) {
      fn(el);
      if (el.shadowRoot) each(el.shadowRoot, fn);
    }
  };
  const fields = (root) => {
    const found = [];
    each(root, (el) => el.matches(FIELD) && el.type !== "hidden" && !el.matches("input[type=submit],input[type=button],input[type=reset],input[type=image]") && found.push(el));
    return found;
  };

  const read = (start) => {
    each(document, (el) => el.removeAttribute("data-jarvis-ref"));
    let next = start;
    const lines = [];
    let line = "";
    const flush = () => {
      if (clean(line)) lines.push(clean(line));
      line = "";
    };
    const control = (el) => {
      el.setAttribute("data-jarvis-ref", String(next));
      const role = el.getAttribute("role");
      const kind = el.matches("select") ? "dropdown" : ["checkbox", "radio", "file"].includes(el.type) ? el.type
        : el.matches("input[type=submit],input[type=button],input[type=reset],input[type=image]") ? "button"
        : el.matches(FIELD) ? "field" : el.matches("a[href]") && role !== "button" ? "link" : role || "button";
      let text = ` [${next}] ${kind} "${labelOf(el)}"`;
      if (groupOf(el)) text += ` for "${groupOf(el)}"`;
      if (el.matches(FIELD) && kind !== "button") {
        const value = secret(el) ? (valueOf(el) ? "(hidden)" : "") : valueOf(el);
        if (["checkbox", "radio"].includes(kind)) text += value ? " (ticked)" : "";
        else if (value) text += ` = "${clean(value).slice(0, 200)}"`;
        if (kind === "dropdown") text += ` options: ${[...el.options].slice(0, 25).map((o) => clean(o.text)).join(" | ")}`;
        if (el.type === "date") text += " (YYYY-MM-DD)";
      }
      if (el.disabled || el.getAttribute("aria-disabled") === "true") text += " (disabled)";
      if (el.getAttribute("aria-selected") === "true" || el.getAttribute("aria-checked") === "true") text += " (selected)";
      next += 1;
      line += `${text} `;
    };
    const walk = (node) => {
      if (node.nodeType === Node.TEXT_NODE) {
        line += node.textContent;
        return;
      }
      if (node.nodeType !== Node.ELEMENT_NODE) return;
      if (node.matches("script,style,noscript,template,svg,head")) return;
      const style = getComputedStyle(node);
      if (style.display === "none") return;
      const block = !/^inline/.test(style.display) && style.display !== "contents";
      if (block) flush();
      const shown = style.visibility !== "hidden";
      if (shown && node.matches(CONTROL) && visible(node) && node.type !== "hidden") {
        control(node);
        // A whole row or card can be one control. Its label is cut short, so read what is inside too.
        const inside = !node.matches(FIELD) && (clean(node.innerText).length > 100 || node.querySelector(CONTROL));
        if (inside) for (const child of node.childNodes) walk(child);
      } else if (node.tagName === "IMG") {
        if (clean(node.alt)) line += ` (image: ${clean(node.alt).slice(0, 100)}) `;
      } else if (shown || node.children.length) {
        if (/^H[1-6]$/.test(node.tagName)) line += "# ";
        for (const child of node.shadowRoot ? node.shadowRoot.childNodes : node.tagName === "SLOT" && node.assignedNodes().length ? node.assignedNodes() : node.childNodes) walk(child);
      }
      if (block || node.tagName === "BR") flush();
    };
    if (document.body) walk(document.body);
    flush();
    return { lines, next };
  };

  // Pizza size: Medium can arrive as the number of any button in the group. Returns the one meant, or 0.
  const pick = (el, value) => {
    const box = el.closest("fieldset,[role=radiogroup],[role=group]");
    const same = [...(box || el.form || document).querySelectorAll("input")].filter((x) => x.type === el.type && (box || x.name === el.name));
    const want = clean(value).toLowerCase();
    return Number(same.find((x) => labelOf(x).toLowerCase() === want)?.getAttribute("data-jarvis-ref") || 0);
  };

  const missed = (around) => {
    const names = around.filter((f) => visible(f) && !f.disabled && !valueOf(f) && !(f.type === "radio" && around.some((o) => o.name === f.name && o.checked)))
      .filter((f) => !(f.type === "checkbox" && groupOf(f) && around.some((o) => o.checked && groupOf(o) === groupOf(f))))
      .map((f) => groupOf(f) || labelOf(f) || "Unnamed field");
    return [...new Set(names)];
  };

  const facts = (el) => {
    const form = el.form || el.closest("form");
    const around = fields(form || document);
    const filled = around.filter((f) => visible(f) && valueOf(f));
    const link = el.closest("a[href]");
    const href = link ? link.getAttribute("href") : "";
    return {
      label: labelOf(el),
      group: groupOf(el),
      missed: missed(around),
      field: el.matches(FIELD) && !el.matches("input[type=submit],input[type=button],input[type=reset],input[type=image]"),
      tag: el.tagName.toLowerCase(),
      type: (el.type || "").toLowerCase(),
      role: el.getAttribute("role") || "",
      link: !!link && link.getAttribute("role") !== "button" && !/^(#|javascript:)/i.test(href.trim()) && !!href,
      submits: !!form && el.matches("button:not([type=button]):not([type=reset]),input[type=submit],input[type=image]"),
      secret: el.matches(FIELD) && secret(el),
      searchy: el.matches(FIELD) && searchy(el),
      asksSecret: around.some((f) => visible(f) && secret(f)),
      personal: filled.some(personal),
      filled: filled.map((f) => [`${groupOf(f) ? `${groupOf(f)}, ` : ""}${labelOf(f) || "Unnamed field"}`, secret(f) ? "(hidden)" : valueOf(f)]),
    };
  };
  return { read, facts, pick };
})()

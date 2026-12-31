// The row of filters above the list. Both pages use it, each with its own groups. What someone types fills
// the filters in, and clicking one changes the search without having to know its words.
//
// A group is {label, parts}. A part is one of:
//   {kind: "many", key, options: [[value, text, short]]}   any number of them
//   {kind: "one", key, options}                            one of them, or none
//   {kind: "menu", key, label, options}                    a menu; "" is any
//   {kind: "numbers", key, options: [[value, text, short]]}  a number for each, or none

function make(tag, props = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) if (k === "onclick" || k === "onchange") node[k] = v; else node.setAttribute(k, v);
  node.append(...kids);
  return node;
}

/** Build the row once. Returns a function that shows the filters in use: {key: value}. */
export function filterRow(box, groups, change, clear) {
  let values = {};
  const drawn = [];
  const set = (key, value, now = value) => { values = { ...values, [key]: value }; show(); change(key, now); };

  function part(p, group) {
    const has = (v) => (p.kind === "many" ? (values[p.key] ?? []).includes(v) : values[p.key] === v);
    if (p.kind === "many" || p.kind === "one") {
      const buttons = p.options.map(([v, text]) => make("button", { type: "button", class: "choice", onclick: () => {
        if (p.kind === "one") return set(p.key, has(v) ? null : v);
        return set(p.key, p.options.map(([o]) => o).filter((o) => (o === v ? !has(v) : has(o))));
      } }, text));
      drawn.push(() => buttons.forEach((b, i) => b.setAttribute("aria-pressed", String(has(p.options[i][0])))));
      return make("div", { class: "choices", role: "group", "aria-label": p.label ?? group.label }, ...buttons);
    }
    if (p.kind === "menu") {
      const menu = make("select", { onchange: () => set(p.key, typeof p.options[1][0] === "number" ? Number(menu.value) || null : menu.value) });
      drawn.push(() => {
        const now = values[p.key] ?? "", known = p.options.some(([v]) => String(v) === String(now));
        menu.replaceChildren(...(known ? p.options : [...p.options, [now, values[`${p.key}_text`] ?? String(now)]]).map(([v, text]) => make("option", { value: v }, text)));
        menu.value = String(now);
      });
      return make("label", { class: "field" }, make("span", {}, p.label), make("span", { class: "menu" }, menu));
    }
    return make("div", { class: "fields" }, ...p.options.map(([v, text]) => {
      const input = make("input", { type: "number", min: 0, max: 100, step: "any", inputmode: "decimal", placeholder: "Any", onchange: () => {
        if (!input.reportValidity()) return;
        const n = input.value === "" ? null : Number(input.value);
        set(p.key, { ...values[p.key], [v]: n }, { [v]: n });
      } });
      drawn.push(() => { if (document.activeElement !== input || !input.value) input.value = values[p.key]?.[v] ?? ""; });
      return make("label", { class: "field" }, make("span", {}, text), input);
    }));
  }

  /** What a group is set to, in a few words. */
  const said = (group) => group.parts.flatMap((p) => {
    const now = values[p.key];
    if (p.kind === "numbers") return p.options.filter(([v]) => now?.[v] != null).map(([v, , short]) => short.replace("#", now[v]));
    if (p.kind === "menu") {
      if (!now) return [];
      const text = p.options.find(([v]) => v === now)?.[1] ?? values[`${p.key}_text`] ?? String(now);
      return [p.short ? p.short.replace("#", text) : text];
    }
    return p.options.filter(([v]) => (p.kind === "many" ? now?.includes(v) : now === v)).map(([, text, short]) => short ?? text);
  });

  const panels = groups.map((g, i) => make("div", { class: "panel", id: `filter-${i}`, hidden: "" }, ...g.parts.map((p) => part(p, g))));
  const buttons = groups.map((g, i) => make("button", { type: "button", class: "filter", "aria-expanded": "false", "aria-controls": `filter-${i}`, onclick: () => open(panels[i].hidden ? i : -1) }, make("span", {})));
  const wipe = make("button", { type: "button", class: "quiet", onclick: () => { open(-1); clear(); } }, "Clear all");
  function open(at) {
    panels.forEach((p, i) => { p.hidden = i !== at; });
    buttons.forEach((b, i) => b.setAttribute("aria-expanded", String(i === at)));
  }
  function show() {
    for (const draw of drawn) draw();
    groups.forEach((g, i) => {
      const words = said(g), all = words.join(", ");
      buttons[i].firstChild.textContent = !words.length ? g.label : `${g.label}: ${all.length <= 24 ? all : `${words.length} picked`}`;
      buttons[i].classList.toggle("set", words.length > 0);
    });
  }
  box.addEventListener("keydown", (e) => {
    const at = panels.findIndex((p) => !p.hidden);
    if (e.key === "Escape" && at >= 0) { open(-1); buttons[at].focus(); }
  });
  box.replaceChildren(make("div", { class: "filter-row", role: "group", "aria-label": "Filters" }, ...buttons, wipe), ...panels);
  return (now, active) => { values = now; wipe.hidden = !active; show(); };
}

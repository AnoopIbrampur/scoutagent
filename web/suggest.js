// Tab in the search box writes down what it suggests: the gray example when it's empty, or the rest of
// what's being typed. The public page and the real-player page both use this, each with its own words.

/** The rest of what someone seems to be typing, or "" when nothing fits. */
export function finish(typed, { queries, phrases, schools }) {
  const low = typed.toLowerCase(), rest = (whole, part) => (whole.length > part.length && whole.toLowerCase().startsWith(part) ? whole.slice(part.length) : "");
  if (low.trim().length < 2) return "";
  for (const q of queries) if (rest(q, low)) return rest(q, low);
  for (const { index } of typed.matchAll(/\S+/g)) { // the longest ending first: "who can sh" before "sh"
    const part = low.slice(index);
    if (part.length < 2) break;
    const phrase = phrases.find((x) => rest(x, part));
    if (phrase) return rest(phrase, part);
    // Ordinary words can start a school's name too, so it takes a capital letter or a longer start.
    const school = part.length >= (/^\p{Lu}/u.test(typed.slice(index)) ? 3 : 5) && schools.find((x) => rest(x, part));
    if (school) return rest(school, part);
  }
  return "";
}

/**
 * Start suggesting in the page's search box. `words` gives {queries, phrases, schools}, or nothing while they load.
 * Once a suggestion is used, or after Escape, Tab moves on as usual, so nobody using the keyboard gets stuck.
 * Returns a function that takes the suggestion away.
 */
export function suggestIn(box, words) {
  const $ = (id) => document.getElementById(id);
  const keys = matchMedia("(hover: hover) and (pointer: fine)"); // phones have no Tab key
  const atEnd = () => box.selectionStart === box.value.length;
  let offered = "", accepting = false;
  function offer(rest) {
    offered = keys.matches ? rest : "";
    $("typed").textContent = box.value;
    $("rest").textContent = box.value ? offered : ""; // when it's empty, the gray example is already there
    $("typing").classList.toggle("offering", Boolean(offered));
    $("offer").textContent = offered ? `Suggestion: ${box.value}${offered}. Press Tab to use it, or Escape to skip it.` : "";
  }
  const clear = () => offer("");
  async function suggest() {
    if (!box.value) return offer(box.placeholder);
    clear();
    const known = await words();
    if (!known || document.activeElement !== box) return;
    clear();
    if (!atEnd() || box.scrollWidth > box.clientWidth) return; // text that has scrolled can't line up with it
    offer(finish(box.value, known));
    const [typed, room] = [$("typed"), document.querySelector(".ghost")].map((n) => n.getBoundingClientRect().width);
    if (offered && room - typed < 32) clear(); // never offer words there's no room to show
  }
  box.addEventListener("input", (e) => { if (e.isComposing || accepting) clear(); else suggest(); });
  box.addEventListener("focus", () => { if (!box.value) suggest(); });
  box.addEventListener("blur", clear);
  box.form.addEventListener("submit", clear);
  box.addEventListener("keydown", (e) => {
    if (!offered || e.isComposing) return;
    if (e.key === "Escape") { e.preventDefault(); clear(); }
    if (e.key !== "Tab" || e.shiftKey || e.ctrlKey || e.altKey || e.metaKey || !atEnd()) return;
    e.preventDefault();
    const text = offered, whole = box.value + text;
    accepting = true;
    if (!document.execCommand("insertText", false, text)) box.value = whole; // typed in, so Undo takes it back out
    accepting = false;
    clear();
  });
  return clear;
}

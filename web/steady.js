// Opening a player beside the list, or closing him, changes the list's width and how it scrolls. This keeps
// the row someone clicked where it was on screen. Both pages use it.

const rowOf = (id) => (id ? document.querySelector(`#shortlist a[data-id="${CSS.escape(id)}"]`) : null);

/** Call before the change. It returns what to call after it, with whether a player is open now. */
export function steady(id) {
  const from = scrollY, seen = rowOf(id)?.getBoundingClientRect().top;
  return (opened) => {
    const list = document.getElementById("shortlist"), row = rowOf(id), move = (y) => scrollTo({ top: y, behavior: "instant" });
    if (opened) { // his page starts at the top of the split, so don't open it above the screen
      const top = document.getElementById("split").getBoundingClientRect().top + scrollY - 12;
      if (from > top) move(top);
    }
    if (!row || seen === undefined) return;
    const target = Math.max(16, Math.min(seen, innerHeight - 96)), off = () => row.getBoundingClientRect().top - target;
    if (!opened || Math.abs(off()) > 24) list.scrollTop += off(); // a few pixels aren't worth cutting off the column names
    if (!opened) move(scrollY + off());
  };
}

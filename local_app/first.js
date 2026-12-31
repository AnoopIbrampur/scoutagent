// Runs before anything is drawn. A page with a player open starts in its final layout, so nothing jumps.
// (It's a file because the page allows no inline scripts.)
{
  const u = new URLSearchParams(location.search);
  document.body.classList.toggle("reading", u.has("p") || u.has("c"));
}

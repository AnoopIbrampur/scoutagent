// Runs before anything is drawn. A page that already has a search or a player opens in its final layout,
// so it doesn't show the headline first and then jump. (It's a file because the page allows no inline scripts.)
{
  const u = new URLSearchParams(location.search), one = u.has("p") || u.has("c"), look = document.body.classList;
  look.toggle("searched", one || u.has("v") || Boolean(history.state?.q));
  look.toggle("reading", one);
}

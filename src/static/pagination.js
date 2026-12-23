// Keep the button usable for keyboard navigation, retries and browsers without observers.
export function setupLoadMore(button, automatic) {
  let next;
  const observer = automatic && typeof IntersectionObserver === 'function'
    ? new IntersectionObserver(entries => {
      if (entries.at(-1).isIntersecting) load(false);
    }, {rootMargin:'0px 0px 300px'})
    : null;

  function load(manual) {
    if (!next || button.disabled) return;
    observer?.disconnect();
    next(manual);
  }
  button.onclick = () => load(true);

  // Observe again after each successful batch, even if it didn't fill the screen.
  return callback => {
    observer?.disconnect();
    observer?.takeRecords();
    next = callback;
    button.hidden = !next;
    if (next) observer?.observe(button);
  };
}

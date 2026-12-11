// Wiegen: Die Liste der Wettkämpfer beim Tippen im Suchfeld filtern, ohne Neuladen.
(() => {
  const input = document.querySelector("[data-weigh-search]");
  if (!input) return;
  const rows = [...document.querySelectorAll("[data-weigh-row]")];
  const empty = document.querySelector("[data-weigh-empty]");
  input.addEventListener("input", () => {
    const words = input.value.toLowerCase().split(/\s+/).filter(Boolean);
    let shown = 0;
    for (const row of rows) {
      const text = (row.dataset.search || "").toLowerCase();
      const match = words.every((word) => text.includes(word));
      row.hidden = !match;
      if (match) shown += 1;
    }
    if (empty) empty.classList.toggle("hidden", shown > 0 || rows.length === 0);
  });
})();

// Gruppen-Seite: Wettkämpfer zwischen den Karten ziehen (SortableJS, Gruppe „competitors“). Nach dem Ablegen geht
// ein POST an die Verschieben-Adresse; die Antwort enthält die neu gerenderten Karten (Quelle und Ziel), die die
// alten ersetzen. Schlägt es fehl (z. B. Gruppe mit Kämpfen), lädt die Seite neu und zeigt die Meldung.
// Ohne JavaScript bleibt die Auswahl „In Gruppe …“ je Wettkämpfer.
(() => {
  const root = document.getElementById("groups");
  if (!root || typeof window.Sortable !== "function") return;
  const url = root.dataset.moveUrl;
  const status = document.getElementById("groups-status");
  const csrf = () => root.querySelector("input[name=csrfmiddlewaretoken]")?.value ?? "";

  const bind = (list) => {
    window.Sortable.create(list, {
      group: "competitors",
      draggable: "li[data-competitor]",
      animation: 150,
      filter: "select, button, input, a, label",
      preventOnFilter: false,
      onEnd: (event) => {
        if (event.from === event.to) return;
        move(event.item.dataset.competitor, event.to.dataset.group);
      },
    });
  };

  const bindAll = (scope) => scope.querySelectorAll("ul.group-members").forEach(bind);

  // Eine Anfrage nach der anderen, damit sich schnelle Züge nicht überholen.
  let queue = Promise.resolve();
  const move = (competitor, group) => {
    const body = new URLSearchParams({ competitor, group, csrfmiddlewaretoken: csrf() });
    queue = queue
      .then(() =>
        fetch(url, {
          method: "POST",
          body,
          credentials: "same-origin",
          headers: { "X-CSRFToken": csrf(), "X-Requested-With": "fetch" },
        }),
      )
      .then(async (response) => {
        if (!response.ok) throw new Error(String(response.status));
        const html = new DOMParser().parseFromString(await response.text(), "text/html");
        for (const card of html.querySelectorAll("section[id^=group-]")) {
          const old = document.getElementById(card.id);
          if (!old) continue;
          old.replaceWith(card);
          bindAll(card);
        }
        if (status) status.textContent = "Wettkämpfer verschoben.";
      })
      .catch(() => window.location.reload());
  };

  bindAll(root);
})();

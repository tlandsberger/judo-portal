import { expect, test } from "@playwright/test";
import { ADMIN_STATE, expectNoA11yViolations, importMembers, localDateTime, moreAction } from "./helpers";

// Turnier vom Termin bis zu den Ergebnissen (ADR zum Turniermanagement, Stufe 1): Wettkämpfer übernehmen, Klassen,
// Waage per Einmalcode koppeln und wiegen, Gruppen vorschlagen und per Ziehen ändern, auslosen, Kampfplan, Ergebnis.
test("Turnier: Wettkämpfer, Waage koppeln, Gruppen, Auslosen, Kampfplan und Ergebnis", async ({ browser }) => {
  // hohes Fenster: beim Ziehen müssen Karten und Ziel gleichzeitig sichtbar sein
  const admin = await (await browser.newContext({ storageState: ADMIN_STATE, viewport: { width: 1280, height: 1800 } })).newPage();
  await importMembers(admin);

  // Veranstaltung mit einem Termin
  await admin.goto("/veranstaltungen/neu/");
  await admin.getByLabel("Titel").fill("Kreisturnier E2E");
  await admin.getByLabel("Art", { exact: true }).selectOption({ label: "Wettkampf" });
  // Zielgruppe nur für diese Veranstaltung und nur für Erwachsene, damit die Eltern in den anderen Specs den Termin
  // nicht sehen; keine Vorlage, denn andere Specs legen „Kinder und Jugend“ selbst an.
  await admin.getByRole("button", { name: "Weitere Zielgruppe hinzufügen" }).click();
  await admin.getByLabel("Bezeichnung").fill("Erwachsene");
  await admin.getByLabel("Alter ab").fill("30");
  await admin.getByLabel("Einmalig").check();
  await admin.getByLabel("Beginn", { exact: true }).fill(localDateTime(20, "10:00"));
  await admin.getByLabel("Ende", { exact: true }).fill(localDateTime(20, "16:00"));
  await admin.getByRole("button", { name: "Speichern" }).click();
  await expect(admin.getByText("„Kreisturnier E2E“ angelegt mit 1 Termin.")).toBeVisible();
  await admin.getByRole("link", { name: /10:00–16:00 Uhr/ }).first().click();

  // Vier Mitglieder als Ausnahme anmelden
  for (const name of ["Mia", "Ben", "Clara", "David"]) {
    await admin.getByRole("link", { name: "Ausnahme eintragen" }).click();
    await admin.getByLabel("Name").fill(name);
    await admin.getByRole("button", { name: "Suchen" }).click();
    await admin.getByRole("button", { name: new RegExp(`${name}.* anmelden`) }).first().click();
    await expect(admin.getByText(/ist angemeldet \(Ausnahme\)\./)).toBeVisible();
  }
  await expect(admin.getByRole("heading", { name: "Teilnehmer (4)" })).toBeVisible();

  // Turnier anlegen
  await moreAction(admin, "button", "Turnier anlegen");
  await expect(admin.getByRole("heading", { level: 1 })).toContainText("Kreisturnier E2E");
  const overview = admin.url();
  await expectNoA11yViolations(admin);

  await moreAction(admin, "link", "Einstellungen");
  await expect(admin.getByRole("heading", { level: 1, name: "Einstellungen" })).toBeVisible();
  await expectNoA11yViolations(admin);

  // Wettkämpfer übernehmen
  await admin.goto(overview);
  await admin.getByRole("link", { name: /Wettkämpfer/ }).first().click();
  await expect(admin.getByRole("heading", { level: 1, name: "Wettkämpfer" })).toBeVisible();
  await admin.getByRole("button", { name: "Übernehmen" }).click();
  await expect(admin.getByText("4 Wettkämpfer übernommen.")).toBeVisible();
  await expect(admin.getByRole("link", { name: "Mia Muster", exact: true })).toBeVisible();
  await expectNoA11yViolations(admin);

  // Klassen aus der DJB-Vorlage
  await admin.goto(overview);
  await admin.getByRole("link", { name: /Klassen/ }).first().click();
  await expect(admin.getByRole("heading", { level: 1, name: "Klassen" })).toBeVisible();
  await moreAction(admin, "button", "DJB-Vorlage laden");
  await expect(admin.getByText("Die DJB-Klassen sind geladen.")).toBeVisible();
  await expectNoA11yViolations(admin);

  // Waage anlegen und in einem zweiten Browser per Einmalcode koppeln
  await admin.goto(overview);
  await admin.getByRole("link", { name: /Geräte/ }).first().click();
  await expect(admin.getByText("Noch kein Gerät gekoppelt.")).toBeVisible();
  await admin.getByRole("button", { name: "Waage hinzufügen" }).click();
  await expect(admin.getByText("Gerät angelegt.")).toBeVisible();
  await expectNoA11yViolations(admin);
  const label = (await admin.locator("p.font-mono[aria-label^='Einmalcode']").getAttribute("aria-label"))!;
  const code = label.replace("Einmalcode ", "").trim();
  expect(code).toMatch(/^[A-Z0-9-]{6,8}$/);

  const scale = await (await browser.newContext()).newPage();
  await scale.goto("/turnier/koppeln/");
  await expect(scale.getByRole("heading", { level: 1, name: "Gerät koppeln" })).toBeVisible();
  await expectNoA11yViolations(scale);
  await scale.getByLabel("Einmalcode").fill(code);
  await scale.getByRole("button", { name: "Koppeln" }).click();
  await expect(scale.getByRole("heading", { level: 1, name: "Wiegen" })).toBeVisible();
  await expectNoA11yViolations(scale);
  const row = scale.locator("[data-weigh-row]").filter({ hasText: "Mia Muster" });
  await row.getByLabel("Gewicht (kg)").fill("25,5");
  await row.getByRole("button", { name: "Eintragen" }).click();
  await expect(scale.getByText("Mia Muster: 25,5 kg eingetragen.")).toBeVisible();
  await expect(scale.locator("[data-weigh-row]").filter({ hasText: "Mia Muster" }).getByText("Gewogen:")).toBeVisible();
  await expectNoA11yViolations(scale);
  await scale.context().close();

  // Gekoppeltes Gerät in der Liste, Wiegen auch für die Turnierleitung
  await admin.reload();
  await expect(admin.getByText(/gekoppelt \d\d\.\d\d\./)).toBeVisible();
  await expectNoA11yViolations(admin);
  await admin.goto(overview);
  await admin.getByRole("link", { name: /Wiegen/ }).first().click();
  await expect(admin.getByRole("heading", { level: 1, name: "Wiegen" })).toBeVisible();
  await expectNoA11yViolations(admin);

  // Gruppen: Vorschlag übernehmen
  await admin.goto(overview);
  await admin.getByRole("link", { name: /Gruppen/ }).first().click();
  await expect(admin.getByRole("heading", { level: 1, name: "Gruppen" })).toBeVisible();
  await admin.getByRole("button", { name: "Vorschlag übernehmen" }).click();
  await expect(admin.getByText(/Vorschlag übernommen: \d+ neue Gruppen\./)).toBeVisible();
  await expectNoA11yViolations(admin);

  // Mia per Ziehen in die benachbarte Karte legen (der Weg führt über keine andere Karte); die Karten werden neu gezeichnet
  const benCard = admin.locator("section[id^='group-']").filter({ has: admin.locator("li[data-competitor]", { hasText: "Ben Beispiel" }) });
  const inBenCard = (name: string) => benCard.locator("li[data-competitor]", { hasText: name });
  const mover = "Mia Muster";
  const moverCard = admin.locator("#groups > section").filter({ has: admin.locator("li[data-competitor]", { hasText: mover }) });
  const before = moverCard.locator("xpath=preceding-sibling::section[1]");
  const target = (await before.count()) > 0 ? before : moverCard.locator("xpath=following-sibling::section[1]");
  const targetId = (await target.getAttribute("id"))!;
  // am Namen anfassen: Auswahlfelder und Knöpfe der Karte sind vom Ziehen ausgenommen
  const handle = (await admin.locator("li[data-competitor]", { hasText: mover }).locator("strong").boundingBox())!;
  const drop = (await target.locator("ul.group-members").boundingBox())!;
  await admin.mouse.move(handle.x + handle.width / 2, handle.y + handle.height / 2);
  await admin.mouse.down();
  await admin.mouse.move(handle.x + 20, handle.y + 20, { steps: 5 });
  await admin.mouse.move(drop.x + drop.width / 2, drop.y + drop.height - 10, { steps: 15 });
  await admin.mouse.move(drop.x + drop.width / 2, drop.y + drop.height - 5, { steps: 5 });
  await admin.mouse.up();
  await expect(admin.locator("#groups-status")).toHaveText("Wettkämpfer verschoben.");
  await expect(admin.locator("li[data-competitor]", { hasText: mover })).toHaveCount(1);
  await expect(admin.locator(`#${targetId}`).locator("li[data-competitor]", { hasText: mover })).toBeVisible();
  await expectNoA11yViolations(admin);

  // Alle in die Gruppe von Ben legen und David allein abteilen: So gibt es sicher eine Einzelgruppe mit
  // Freundschaftskämpfen und Ben bleibt mit zwei anderen auslosbar.
  const benGroup = ((await benCard.getByRole("heading", { level: 2 }).textContent()) ?? "").trim();
  for (const name of ["Mia Muster", "Clara Clever", "David Dachs"]) {
    if ((await inBenCard(name).count()) === 0) {
      await admin.getByLabel(`${name} in Gruppe …`).selectOption({ label: benGroup });
      await admin.locator("li[data-competitor]", { hasText: name }).getByRole("button", { name: "Verschieben" }).click();
      await expect(inBenCard(name)).toBeVisible();
    }
  }
  await benCard.getByText("Teilen oder zusammenlegen").click();
  await benCard.getByLabel("David Dachs abteilen").check();
  await benCard.getByRole("button", { name: "Ausgewählte abteilen" }).click();
  await expect(admin.getByText(/ angelegt\./).first()).toBeVisible();
  await admin.getByRole("link", { name: "Freundschaftskämpfe vorschlagen" }).click();
  await expect(admin.getByRole("heading", { level: 1, name: "Freundschaftskämpfe" })).toBeVisible();
  await expectNoA11yViolations(admin);
  await admin.getByRole("link", { name: "Zu den Gruppen" }).click();

  // Auslosen
  await benCard.getByRole("button", { name: "Auslosen" }).click();
  await expect(admin.getByText(/ausgelost\./).first()).toBeVisible();
  await expect(benCard.getByText("Kämpfe ausgelost")).toBeVisible();
  await expectNoA11yViolations(admin);

  // Kampfplan: Matten verteilen
  await admin.goto(overview);
  await admin.getByRole("link", { name: /Kampfplan/ }).first().click();
  await expect(admin.getByRole("heading", { level: 1, name: "Kampfplan" })).toBeVisible();
  await admin.getByRole("button", { name: "Matten verteilen" }).click();
  await expect(admin.getByText("Die Gruppen sind auf die Matten verteilt.")).toBeVisible();
  await expectNoA11yViolations(admin);

  // Ein Ergebnis eintragen
  await admin.getByRole("link", { name: /^Ergebnis eintragen:/ }).first().click();
  await expect(admin.getByRole("heading", { level: 1, name: "Ergebnis eintragen" })).toBeVisible();
  await expectNoA11yViolations(admin);
  await admin.getByRole("radio", { name: /^Weiß:/ }).check();
  await admin.getByRole("radio", { name: "Ippon" }).check();
  await admin.getByRole("button", { name: "Speichern" }).click();
  await expect(admin.getByText("Ergebnis gespeichert.")).toBeVisible();
  await expectNoA11yViolations(admin);

  // Nach der Auslosung verlangt „nicht erschienen“ eine Bestätigung; wir brechen ab
  await admin.goto(overview);
  await admin.getByRole("link", { name: /Wettkämpfer/ }).first().click();
  await admin.getByLabel("Status von Ben Beispiel").selectOption({ label: "nicht erschienen" });
  await admin.getByRole("row", { name: /Ben Beispiel/ }).getByRole("button", { name: "Setzen" }).click();
  await expect(admin.getByRole("heading", { level: 1, name: /Ben Beispiel: nicht erschienen\?/ })).toBeVisible();
  await expect(admin.getByRole("alert")).toContainText("Offene Kämpfe gehen an die Gegner");
  await expectNoA11yViolations(admin);
  await admin.getByRole("link", { name: "Abbrechen" }).click();
  await expect(admin.getByRole("heading", { level: 1, name: "Wettkämpfer" })).toBeVisible();

  // Ergebnisse: Platzierungen der Gruppe mit dem Ergebnis, die anderen noch ohne
  await admin.goto(overview);
  await admin.getByRole("link", { name: /Ergebnisse/ }).first().click();
  await expect(admin.getByRole("heading", { level: 1, name: "Ergebnisse" })).toBeVisible();
  await expect(admin.getByRole("columnheader", { name: "Platz" }).first()).toBeVisible();
  await expect(admin.getByRole("link", { name: "Excel" })).toBeVisible();
  await expectNoA11yViolations(admin);

  // Aufräumen: Die Anmeldungen am Termin bleiben nicht stehen (andere Specs prüfen „Nur angemeldete“ der Eltern).
  // Die Wettkämpfer im Turnier bleiben.
  await admin.goto(overview);
  await admin.getByRole("link", { name: "Zum Termin" }).click();
  for (const name of ["Mia", "Ben", "Clara", "David"]) {
    await admin.getByRole("button", { name: new RegExp(`${name}.* abmelden`) }).click();
    await expect(admin.getByText(/ist abgemeldet\./)).toBeVisible();
  }

  await admin.context().close();
});

import { expect, test } from "@playwright/test";
import { ADMIN_STATE, acceptInvitation, expectNoA11yViolations, freshNotificationPermission, loginWithPassword, moreAction, setPassword } from "./helpers";

const pages = [
  { path: "/", heading: /^Hallo/ },
  { path: "/verwaltung/benutzer/", heading: "Benutzer" },
  { path: "/zugang/anmeldung/", heading: "Meine Anmeldung" },
  { path: "/bausteine/", heading: "Bausteine" },
  { path: "/mitglieder/", heading: "Mitglieder" },
  { path: "/mitglieder/import/", heading: "CSV-Import" },
  { path: "/mitglieder/neu/", heading: "Mitglied anlegen" },
  { path: "/meine-daten/", heading: "Meine Daten" },
  { path: "/mitglieder/interessen/", heading: "Interessen" },
  { path: "/termine/", heading: "Termine" },
  { path: "/termine/kalender/", heading: "Kalender abonnieren" },
  { path: "/trainingstausch/", heading: "Trainingstausch" },
  { path: "/veranstaltungen/", heading: "Veranstaltungen" },
  { path: "/veranstaltungen/neu/", heading: "Veranstaltung anlegen" },
  { path: "/zielgruppen/", heading: "Zielgruppen-Vorlagen" },
  { path: "/zielgruppen/neu/", heading: "Vorlage anlegen" },
  { path: "/rollen/", heading: "Rollen" },
  { path: "/rollen/neu/", heading: "Rolle anlegen" },
  { path: "/veranstaltungsarten/", heading: "Veranstaltungsarten" },
  { path: "/veranstaltungsarten/neu/", heading: "Veranstaltungsart anlegen" },
  { path: "/abrechnung/alle/", heading: "Abrechnungen" },
  { path: "/abrechnung/alle/pruefen/", heading: "Prüfansicht" },
  { path: "/abrechnung/saetze/", heading: "Stundensätze" },
  { path: "/protokoll/", heading: "Protokoll" },
  { path: "/meine-daten/auskunft/", heading: "Datenauskunft (Art. 15 DSGVO)" },
  { path: "/zugang/loeschen/", heading: "Meinen Zugang löschen" },
  { path: "/erklaerungen/uebersicht/", heading: "Erklärungen und Nachweise" },
  { path: "/erklaerungen/pruefen/", heading: "Prüfen" },
  { path: "/erklaerungen/vorlagen/", heading: "Vorlagen" },
  { path: "/hilfe/", heading: "Hilfe" },
  { path: "/hilfe/erste-schritte/", heading: "Erste Schritte" },
  { path: "/hilfe/veranstaltungen/", heading: "Veranstaltungen planen" },
  { path: "/turnier/koppeln/", heading: "Gerät koppeln" },
  { path: "/uke/", heading: "KI-Assistent Uke" },
  { path: "/hilfe/uke/", heading: "Uke, der Assistent" },
];

for (const scheme of ["light", "dark"] as const) {
  test.describe(`Barrierefreiheit (${scheme === "light" ? "hell" : "dunkel"})`, () => {
    test.use({ colorScheme: scheme });

    test("Anmeldeseite", async ({ page }) => {
      await page.goto("/anmeldung/login/");
      await expectNoA11yViolations(page);
    });

    for (const { path, heading } of pages) {
      test(`Seite ${path}`, async ({ browser }) => {
        const context = await browser.newContext({ storageState: ADMIN_STATE, colorScheme: scheme });
        const page = await context.newPage();
        await page.goto(path);
        await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
        await expectNoA11yViolations(page);
        await context.close();
      });
    }
  });
}

test("Push-Benachrichtigungen lassen sich einschalten; die Startseite bietet sie an", async ({ browser }) => {
  const context = await browser.newContext({ storageState: ADMIN_STATE });
  await freshNotificationPermission(context);
  const page = await context.newPage();
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Benachrichtigungen aufs Handy?" })).toBeVisible();
  await page.goto("/zugang/anmeldung/");
  const section = page.getByRole("region", { name: "Benachrichtigungen" });
  await expect(section.getByRole("button", { name: "Push-Benachrichtigungen auf diesem Gerät einschalten" })).toBeVisible();
  await expectNoA11yViolations(page);
  // „Nein danke“ auf der Startseite blendet den Hinweis auf diesem Gerät dauerhaft aus
  await page.goto("/");
  await page.getByRole("button", { name: "Nein danke" }).click();
  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: /^Hallo/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Benachrichtigungen aufs Handy?" })).toBeHidden();
  await context.close();
});

test("Klick auf den eigenen Benutzer in der Seitenleiste öffnet „Meine Anmeldung“", async ({ browser }) => {
  const context = await browser.newContext({ storageState: ADMIN_STATE });
  const page = await context.newPage();
  await page.goto("/");
  await page.getByRole("link", { name: /^Meine Anmeldung: .*admin@test\.local/ }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Meine Anmeldung" })).toBeVisible();
  await expect(page.getByRole("link", { name: /Meine Anmeldung:/ })).toHaveAttribute("aria-current", "page");
  await context.close();
});

test("Umschalter zwischen hellem und dunklem Design merkt sich die Wahl", async ({ page }) => {
  await page.goto("/anmeldung/login/");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "wtsv-light");
  const toggle = page.getByRole("checkbox", { name: "Dunkles Design" });
  await page.locator("label:has(input.theme-controller)").click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "wtsv-dark");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "wtsv-dark");
  await expect(toggle).toBeChecked();
});

test("Seitenleiste am Handy: öffnet über das Menü und schließt mit Escape", async ({ browser }) => {
  const context = await browser.newContext({ storageState: ADMIN_STATE, viewport: { width: 390, height: 844 } });
  const page = await context.newPage();
  await page.goto("/");
  const navigation = page.getByRole("navigation", { name: "Hauptnavigation" });
  await expect(navigation).toBeHidden();
  await page.getByRole("button", { name: "Navigation öffnen" }).click();
  await expect(navigation.getByRole("link", { name: "Benutzer" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(navigation).toBeHidden();
  await context.close();
});

test("Hauptaktion am Handy verdeckt den Footer nicht", async ({ browser }) => {
  const context = await browser.newContext({ storageState: ADMIN_STATE, viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const page = await context.newPage();
  await page.goto("/verwaltung/benutzer/einladen/");
  const footer = page.locator("footer");
  await footer.scrollIntoViewIfNeeded();
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  const footerBox = await footer.boundingBox();
  const barBox = await page.locator(".action-bar").boundingBox();
  expect(footerBox && barBox).toBeTruthy();
  expect(footerBox!.y + footerBox!.height).toBeLessThanOrEqual(barBox!.y + 1);
  await context.close();
});

test("Schmales Fenster am PC: Hauptaktion bleibt im Seitenkopf (#104)", async ({ browser }) => {
  const context = await browser.newContext({ storageState: ADMIN_STATE, viewport: { width: 700, height: 800 } });
  const page = await context.newPage();
  await page.goto("/mitglieder/");
  const bar = page.locator(".action-bar");
  await expect(bar).toHaveCSS("position", "static");
  const titleBox = await page.getByRole("heading", { level: 1 }).boundingBox();
  const barBox = await bar.boundingBox();
  expect(barBox!.y).toBeLessThan(titleBox!.y + 2 * titleBox!.height);
  await context.close();
});

test("Portal ist als App installierbar (Manifest und Service Worker)", async ({ page, request }) => {
  const manifest = await (await request.get("/manifest.webmanifest")).json();
  expect(manifest.name).toBe("Wedeler TSV Judo");
  expect(manifest.display).toBe("standalone");
  await page.goto("/anmeldung/login/");
  const registered = await page.evaluate(async () => {
    await navigator.serviceWorker.ready;
    return (await navigator.serviceWorker.getRegistrations()).length;
  });
  expect(registered).toBe(1);
});

test("Uke beantwortet eine Frage ohne Neuladen und zeigt Links zu den Terminen", async ({ browser }) => {
  // In den Tests antwortet statt eines Sprachmodells PORTAL_ASSISTANT_URL=fake (feste Antworten, echte Werkzeuge)
  const context = await browser.newContext({ storageState: ADMIN_STATE });
  const page = await context.newPage();
  await page.goto("/uke/");
  const log = page.getByRole("log", { name: "Gespräch mit Uke" });
  await page.getByLabel("Deine Frage").fill("Welche Termine gibt es?");
  await page.getByLabel("Deine Frage").press("Enter");
  await expect(log.getByText("Welche Termine gibt es?")).toBeVisible();
  await expect(log.getByText(/Termine gefunden|keine Termine gefunden/)).toBeVisible();
  await expect(page.getByLabel("Deine Frage")).toHaveValue("");
  await expectNoA11yViolations(page);
  // Nach dem Neuladen steht das Gespräch noch da; „Neues Gespräch“ fängt von vorn an
  await page.reload();
  await expect(log.getByText("Welche Termine gibt es?")).toBeVisible();
  await page.getByRole("button", { name: "Neues Gespräch" }).click();
  await expect(log.getByText("Welche Termine gibt es?")).toHaveCount(0);
  await context.close();
});

test("Uke öffnet sich von jeder Seite als Fenster, ohne die Seite zu sperren", async ({ browser }) => {
  const context = await browser.newContext({ storageState: ADMIN_STATE, viewport: { width: 1280, height: 800 } });
  const page = await context.newPage();
  await page.goto("/termine/");
  const fab = page.getByRole("button", { name: "Uke fragen" });
  await expect(fab).toHaveAttribute("aria-expanded", "false");
  await fab.click();
  const panel = page.getByRole("dialog", { name: /Uke/ });
  await expect(panel).toBeVisible();
  await expect(fab).toHaveAttribute("aria-expanded", "true");
  await expect(panel.getByLabel("Deine Frage")).toBeFocused();
  await panel.getByLabel("Deine Frage").fill("Welche Termine gibt es?");
  await panel.getByRole("button", { name: "Senden" }).click();
  await expect(panel.getByText(/Termine gefunden|keine Termine gefunden/)).toBeVisible();
  await expectNoA11yViolations(page);
  // Nicht-modal: die Seite dahinter bleibt bedienbar, und beim Seitenwechsel ist das Gespräch wieder offen
  await page.getByRole("link", { name: "Hilfe" }).first().click();
  await expect(page.getByRole("heading", { level: 1, name: "Hilfe" })).toBeVisible();
  await expect(panel.getByText("Welche Termine gibt es?")).toBeVisible();
  // Escape schließt, der Fokus geht zurück auf den Knopf
  await panel.getByLabel("Deine Frage").press("Escape");
  await expect(panel).toBeHidden();
  await expect(fab).toBeFocused();
  await page.reload();
  await expect(panel).toBeHidden();
  await context.close();
});

test("Uke am Handy: Knopf über der Aktionsleiste, Fenster füllt den Bildschirm", async ({ browser }) => {
  const context = await browser.newContext({ storageState: ADMIN_STATE, viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const page = await context.newPage();
  await page.goto("/mitglieder/");
  const fab = page.getByRole("button", { name: "Uke fragen" });
  const bar = page.locator(".action-bar");
  const fabBox = await fab.boundingBox();
  const barBox = await bar.boundingBox();
  expect(fabBox!.y + fabBox!.height).toBeLessThanOrEqual(barBox!.y);
  await fab.click();
  const panel = page.getByRole("dialog", { name: /Uke/ });
  await expect(panel).toBeVisible();
  const box = await panel.boundingBox();
  expect(box!.width).toBe(390);
  await panel.getByRole("button", { name: "Schließen" }).click();
  await expect(panel).toBeHidden();
  await context.close();
});

for (const scheme of ["light", "dark"] as const) {
  test(`Benutzeransicht mit verknüpften Mitgliedern (${scheme === "light" ? "hell" : "dunkel"})`, async ({ browser }) => {
    const context = await browser.newContext({ storageState: ADMIN_STATE, colorScheme: scheme });
    const page = await context.newPage();
    await page.goto("/verwaltung/benutzer/");
    await page.locator("main td a.link").first().click();
    await expect(page.getByRole("region", { name: "Verknüpfte Mitglieder" })).toBeVisible();
    await expectNoA11yViolations(page);
    // Bestätigungsseite zum Löschen (für den eigenen Benutzer mit Hinweis statt Knopf)
    await page.goto(new URL("loeschen/", page.url()).toString());
    await expect(page.getByRole("heading", { level: 1, name: /löschen$/ })).toBeVisible();
    await expectNoA11yViolations(page);
    await context.close();
  });
}

test("Erklärungen und Nachweise: Seiten der Übungsleiter und Vorlagen sind barrierefrei", async ({ browser }) => {
  const trainer = { email: "pia@test.local", password: "Sicher-Pia-24680" };
  const admin = await (await browser.newContext({ storageState: ADMIN_STATE })).newPage();

  // Übungsleiterin mit eigenem Mitgliedsprofil
  await admin.goto("/verwaltung/benutzer/einladen/");
  await admin.getByLabel("E-Mail").fill(trainer.email);
  await admin.getByLabel("Vorname").fill("Pia");
  await admin.getByLabel("Nachname").fill("Pauli");
  await admin.getByLabel("Übungsleiter").check();
  await admin.getByRole("button", { name: "Einladung senden" }).click();
  const trainerContext = await browser.newContext();
  const page = await trainerContext.newPage();
  await acceptInvitation(page, trainer.email);
  await setPassword(page, trainer.password);
  await admin.goto("/mitglieder/neu/");
  await admin.getByLabel("Vorname").fill("Pia");
  await admin.getByLabel("Nachname").fill("Pauli");
  await admin.getByLabel("Geburtsdatum").fill("1990-06-01");
  await admin.getByRole("button", { name: "Speichern" }).click();
  await admin.getByLabel("Pia selbst").check();
  await admin.getByLabel("E-Mail").fill(trainer.email);
  await admin.getByRole("button", { name: "Zugang geben" }).click();
  await expect(admin.getByText(`Eigenes Profil · ${trainer.email}`)).toBeVisible();

  // Die mitgelieferten Vorlagen sind inaktiv: zwei davon (mit Textversion) aktivieren
  const names = ["Ehrenkodex / Selbstverpflichtung", "Erste-Hilfe-Kurs"];
  const setActive = async (active: boolean) => {
    for (const name of names) {
      await admin.goto("/erklaerungen/vorlagen/");
      await admin.getByRole("link", { name, exact: true }).click();
      await admin.getByLabel("Aktiv").setChecked(active);
      await admin.getByRole("button", { name: "Speichern" }).click();
      await expect(admin.getByText(`Die Vorlage „${name}“ ist gespeichert.`)).toBeVisible();
    }
  };
  await setActive(true);
  try {
    for (const scheme of ["light", "dark"] as const) {
      const context = await browser.newContext({ colorScheme: scheme });
      const p = await context.newPage();
      await loginWithPassword(p, trainer.email, trainer.password);
      await p.goto("/erklaerungen/");
      await expect(p.getByRole("heading", { level: 1, name: "Erklärungen und Nachweise" })).toBeVisible();
      await expectNoA11yViolations(p);
      await p.getByRole("link", { name: /Ehrenkodex/ }).first().click();
      await expect(p.getByRole("heading", { level: 1 })).toBeVisible();
      await expectNoA11yViolations(p);
      await p.goto("/erklaerungen/");
      await p.getByRole("link", { name: /Erste-Hilfe-Kurs/ }).first().click();
      await expect(p.getByRole("heading", { level: 1 })).toBeVisible();
      await expectNoA11yViolations(p);
      await context.close();

      const adminContext = await browser.newContext({ storageState: ADMIN_STATE, colorScheme: scheme });
      const a = await adminContext.newPage();
      await a.goto("/erklaerungen/vorlagen/");
      await a.getByRole("link", { name: "Erste-Hilfe-Kurs", exact: true }).click();
      await expect(a.getByRole("heading", { level: 1, name: "Erste-Hilfe-Kurs" })).toBeVisible();
      await expectNoA11yViolations(a);
      await a.getByRole("link", { name: "Neue Textversion" }).click();
      await expect(a.getByRole("heading", { level: 1, name: "Neue Textversion" })).toBeVisible();
      await expectNoA11yViolations(a);
      await adminContext.close();
    }
  } finally {
    await setActive(false);
    // Aufräumen: die Übungsleiterin soll andere Tests (Mitgliederliste, Referenzbilder) nicht beeinflussen
    await admin.goto("/mitglieder/");
    await admin.getByRole("link", { name: "Pauli, Pia" }).click();
    await moreAction(admin, "link", "Mitglied löschen");
    await admin.getByRole("button", { name: "Endgültig löschen" }).click();
    await admin.getByLabel("Ich habe verstanden, dass die Daten endgültig gelöscht werden.").check();
    await admin.getByRole("button", { name: "Endgültig löschen" }).click();
    await expect(admin.getByText("Pia Pauli ist gelöscht.")).toBeVisible();
  }
});

import { expect, test } from "@playwright/test";
import { ADMIN_STATE, ensureYouthGroup, freshNotificationPermission, importMembers } from "./helpers";

// Visuelle Regressionstests: fangen ungewollte Änderungen am Erscheinungsbild ab (z. B. durch Updates).
// Neue Referenzbilder: siehe e2e/README.md (--update-snapshots im Playwright-Container).
// „handy“ mit Touch-Emulation: Die feste Aktionsleiste unten gilt nur für schmale Touch-Geräte (#104).
const viewports = {
  desktop: { viewport: { width: 1280, height: 900 } },
  handy: { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true },
};

for (const scheme of ["light", "dark"] as const) {
  for (const [device, emulation] of Object.entries(viewports)) {
    const name = `${device}-${scheme === "light" ? "hell" : "dunkel"}`;
    test.describe(name, () => {
      test.use({ colorScheme: scheme, ...emulation });

      test("Anmeldeseite", async ({ page }) => {
        await page.goto("/anmeldung/login/");
        await page.evaluate(() => document.fonts.ready);
        await expect(page).toHaveScreenshot(`anmeldung-${name}.png`, { fullPage: true });
      });

      test("Startseite", async ({ browser }) => {
        const context = await browser.newContext({ storageState: ADMIN_STATE, colorScheme: scheme, ...emulation });
        await freshNotificationPermission(context);
        const page = await context.newPage();
        await page.goto("/");
        // Der Hinweis auf Push-Benachrichtigungen erscheint per JavaScript, sobald der Service Worker bereit ist
        await expect(page.getByRole("heading", { name: "Benachrichtigungen aufs Handy?" })).toBeVisible();
        await page.evaluate(() => document.fonts.ready);
        await expect(page).toHaveScreenshot(`start-${name}.png`, { fullPage: true });
        await context.close();
      });

      test("Bausteine", async ({ browser }) => {
        const context = await browser.newContext({ storageState: ADMIN_STATE, colorScheme: scheme, ...emulation });
        const page = await context.newPage();
        await page.goto("/bausteine/");
        await page.evaluate(() => document.fonts.ready);
        await expect(page).toHaveScreenshot(`bausteine-${name}.png`, { fullPage: true });
        await context.close();
      });

      test("Mitgliederliste", async ({ browser }) => {
        const context = await browser.newContext({ storageState: ADMIN_STATE, colorScheme: scheme, ...emulation });
        const page = await context.newPage();
        await importMembers(page);
        await page.goto("/mitglieder/");
        await page.evaluate(() => document.fonts.ready);
        await expect(page).toHaveScreenshot(`mitglieder-${name}.png`, { fullPage: true });
        await context.close();
      });

      test("Zielgruppen-Vorlagen", async ({ browser }) => {
        const context = await browser.newContext({ storageState: ADMIN_STATE, colorScheme: scheme, ...emulation });
        const page = await context.newPage();
        await importMembers(page);
        await ensureYouthGroup(page);
        await page.goto("/zielgruppen/");
        await page.evaluate(() => document.fonts.ready);
        await expect(page).toHaveScreenshot(`zielgruppen-${name}.png`, { fullPage: true });
        await page.goto("/veranstaltungen/neu/");
        await page.getByRole("button", { name: "Übernehmen" }).click();
        await page.evaluate(() => document.fonts.ready);
        await expect(page).toHaveScreenshot(`veranstaltung-anlegen-${name}.png`, { fullPage: true });
        await context.close();
      });
    });
  }
}

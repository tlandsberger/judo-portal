import { expect, test } from "@playwright/test";
import { ADMIN_STATE } from "./helpers";

// Katalogwerte per Pfeil sortieren (ohne Neuladen) und löschen. Am Ende steht die Reihenfolge wie vorher.
test.use({ storageState: ADMIN_STATE });

test("Veranstaltungsarten per Pfeil sortieren", async ({ page }) => {
  await page.goto("/veranstaltungsarten/");
  const names = () => page.locator("#h-arten ~ ul > li .list-col-grow > a").allTextContents();
  expect((await names()).slice(0, 2)).toEqual(["Training", "Wettkampf"]);
  await expect(page.getByRole("button", { name: "„Training“ nach oben" })).toBeDisabled();

  const saved = (path: string) => page.waitForResponse((response) => response.url().includes(path) && response.status() === 204);
  let done = saved("/veranstaltungsarten/reihenfolge/");
  await page.getByRole("button", { name: "„Wettkampf“ nach oben" }).click();
  await expect(page.locator("#sort-status")).toHaveText("„Wettkampf“ nach oben verschoben.");
  expect((await names()).slice(0, 2)).toEqual(["Wettkampf", "Training"]);
  await done;

  done = saved("/veranstaltungsarten/reihenfolge/");
  await page.getByRole("button", { name: "„Wettkampf“ nach unten" }).click();
  expect((await names()).slice(0, 2)).toEqual(["Training", "Wettkampf"]);
  await done; // Reihenfolge gespeichert, bevor die Seite wechselt

  // Im Formular gibt es kein Feld „Reihenfolge“ mehr
  await page.goto("/veranstaltungsarten/neu/");
  await expect(page.getByLabel("Reihenfolge")).toHaveCount(0);
});

test("Interessen: anlegen, per Pfeil verschieben, unbenutzt löschen", async ({ page }) => {
  await page.goto("/mitglieder/interessen/");
  for (const name of ["E2E Erstes", "E2E Zweites"]) {
    await page.getByLabel("Name").fill(name);
    await page.getByRole("button", { name: "Speichern" }).click();
    await expect(page.getByText(`Interesse „${name}“ gespeichert.`)).toBeVisible();
  }
  const names = () => page.locator("#h-interessen ~ ul > li .list-col-grow > a").allTextContents();
  const last = async () => (await names()).slice(-2);
  expect(await last()).toEqual(["E2E Erstes", "E2E Zweites"]);

  // Ohne Neuladen verschoben und nach dem Neuladen noch so
  // Erst neu laden, wenn die neue Reihenfolge gespeichert ist (fetch im Hintergrund, Antwort 204)
  const saved = page.waitForResponse((response) => response.url().includes("/interessen/reihenfolge/") && response.status() === 204);
  await page.getByRole("button", { name: "„E2E Zweites“ nach oben" }).click();
  expect(await last()).toEqual(["E2E Zweites", "E2E Erstes"]);
  await expect(page.locator("#sort-status")).toHaveText("„E2E Zweites“ nach oben verschoben.");
  await saved;
  await page.reload();
  expect(await last()).toEqual(["E2E Zweites", "E2E Erstes"]);

  // Unbenutzte Interessen löschen: Mülleimer mit Rückfrage
  for (const name of ["E2E Zweites", "E2E Erstes"]) {
    await page.getByRole("button", { name: `„${name}“ löschen` }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Löschen" }).click();
    await expect(page.getByText(`Interesse „${name}“ gelöscht.`)).toBeVisible();
  }
  expect(await names()).not.toContain("E2E Erstes");
});

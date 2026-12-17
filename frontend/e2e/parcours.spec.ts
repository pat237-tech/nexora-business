import { createHmac } from "node:crypto";

import { expect, test } from "@playwright/test";

function base32Decode(s: string): Buffer {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const c of s.replace(/=+$/, "")) bits += alphabet.indexOf(c).toString(2).padStart(5, "0");
  const bytes = bits.match(/.{8}/g) ?? [];
  return Buffer.from(bytes.map((b) => parseInt(b, 2)));
}

function totp(secret: string, offset = 0): string {
  const counter = Math.floor(Date.now() / 1000 / 30) + offset;
  const msg = Buffer.alloc(8);
  msg.writeBigUInt64BE(BigInt(counter));
  const h = createHmac("sha1", base32Decode(secret)).update(msg).digest();
  const o = h[h.length - 1] & 0xf;
  const code = ((h.readUInt32BE(o) & 0x7fffffff) % 1_000_000).toString();
  return code.padStart(6, "0");
}

test("inscription, double authentification, codes de secours, reconnexion", async ({ page }) => {
  const email = `e2e-${Date.now()}@exemple.cm`;
  const password = "Parcours-solide-2026";
  await page.goto("/");
  await page.getByRole("button", { name: "Créer mon entreprise" }).click();
  await page.getByLabel("Raison sociale").fill("Boutique Parcours");
  await page.getByLabel("Nom de votre première boutique").fill("Akwa");
  await page.getByLabel("Votre nom complet").fill("Testeur Parcours");
  await page.getByLabel("Adresse e-mail").fill(email);
  await page.getByLabel("Mot de passe").fill(password);
  await page.getByRole("button", { name: "Créer mon entreprise" }).click();

  const secret = (await page.locator(".secret code").innerText()).trim();
  await page.getByLabel("Code à 6 chiffres").fill(totp(secret));
  await page.getByRole("button", { name: "Valider" }).click();

  // Les codes de secours sont affichés une seule fois, avant l'accueil.
  await expect(page.locator("ul.recovery code")).toHaveCount(10);
  const recoveryCodes = await page.locator("ul.recovery code").allInnerTexts();
  await page.getByRole("button", { name: "J'ai conservé mes codes, continuer" }).click();

  await expect(page.getByText("Boutique Parcours")).toBeVisible();
  await expect(page.getByText("Akwa")).toBeVisible();
  await expect(page.getByText("tenant.created")).toBeVisible();

  // Reconnexion avec le code de l'application (code suivant : anti-rejeu).
  await page.getByRole("button", { name: "Se déconnecter" }).click();
  await page.getByLabel("Adresse e-mail").fill(email);
  await page.getByLabel("Mot de passe").fill(password);
  await page.getByRole("button", { name: "Se connecter" }).click();
  await page.getByLabel("Code à 6 chiffres").fill(totp(secret, 1));
  await page.getByRole("button", { name: "Valider" }).click();
  await expect(page.getByText("Bienvenue, Testeur Parcours")).toBeVisible();

  // Reconnexion de secours : un code de secours remplace le code de l'application, puis il est refusé.
  await page.getByRole("button", { name: "Se déconnecter" }).click();
  await page.getByLabel("Adresse e-mail").fill(email);
  await page.getByLabel("Mot de passe").fill(password);
  await page.getByRole("button", { name: "Se connecter" }).click();
  await page.getByLabel("Code à 6 chiffres").fill(recoveryCodes[0]);
  await page.getByRole("button", { name: "Valider" }).click();
  await expect(page.getByText("Bienvenue, Testeur Parcours")).toBeVisible();
  await page.getByRole("button", { name: "Se déconnecter" }).click();
  await page.getByLabel("Adresse e-mail").fill(email);
  await page.getByLabel("Mot de passe").fill(password);
  await page.getByRole("button", { name: "Se connecter" }).click();
  await page.getByLabel("Code à 6 chiffres").fill(recoveryCodes[0]);
  await page.getByRole("button", { name: "Valider" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.getByText("Bienvenue, Testeur Parcours")).toHaveCount(0);
});

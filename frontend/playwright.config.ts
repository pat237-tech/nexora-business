import { defineConfig } from "@playwright/test";

// Parcours dans le navigateur : nécessite l'application lancée (docker compose up).
export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  use: { baseURL: process.env.NEXORA_E2E_URL ?? "http://localhost:5173", locale: "fr-FR" },
});

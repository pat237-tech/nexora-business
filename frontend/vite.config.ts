import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import { VitePWA } from "vite-plugin-pwa";

// L'API est servie sous /api par le même origine (proxy en développement) :
// le cookie de session reste « SameSite=Strict » et aucun CORS n'est nécessaire.
export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      registerType: "prompt",
      includeAssets: ["icon.svg"],
      manifest: {
        name: "Nexora Business",
        short_name: "Nexora",
        description: "Gestion commerciale pour les entreprises camerounaises",
        lang: "fr",
        start_url: "/",
        display: "standalone",
        background_color: "#0f172a",
        theme_color: "#0f766e",
        icons: [{ src: "icon.svg", sizes: "any", type: "image/svg+xml", purpose: "any maskable" }],
      },
      workbox: {
        // Phase 1 : seule l'interface est mise en cache. Aucune donnée d'API n'est stockée localement.
        navigateFallbackDenylist: [/^\/api\//],
        runtimeCaching: [],
      },
    }),
  ],
  server: {
    port: 5173,
    proxy: { "/api": { target: process.env.NEXORA_API_URL ?? "http://localhost:8000", changeOrigin: false } },
    // Surveillance par interrogation, uniquement dans le conteneur Docker local (Windows ne propage pas toujours
    // les notifications de fichiers dans les montages). Désactivée par défaut.
    watch: process.env.NEXORA_VITE_POLLING === "1" ? { usePolling: true, interval: 500 } : undefined,
  },
  // Tests unitaires uniquement dans src/ : e2e/ contient des tests Playwright, exécutés à part (npm run e2e).
  test: { environment: "jsdom", include: ["src/**/*.test.{ts,tsx}"] },
});

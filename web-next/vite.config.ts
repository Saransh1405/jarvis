import path from "node:path";
import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.join(here, ".."); // the .env both web apps share

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, root, ["VITE_", "GATEWAY_PORT"]);
  const gateway = env.VITE_GATEWAY_URL || `http://localhost:${env.GATEWAY_PORT || 8080}`;
  return {
    envDir: root,
    plugins: [react(), tailwindcss()],
    resolve: { alias: { "@": path.join(here, "src") } },
    // The live app in ../web uses 5173, so both can run together.
    server: { port: 5174, proxy: { "/api": { target: gateway, changeOrigin: true } } },
    build: {
      rollupOptions: {
        output: {
          // Libraries change far less often than our code, so browsers can keep them between releases.
          manualChunks: { react: ["react", "react-dom", "react-router-dom"], motion: ["motion/react"], radix: ["radix-ui"] },
        },
      },
    },
  };
});

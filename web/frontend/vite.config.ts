import path from "node:path"
import react from "@vitejs/plugin-react"
import tailwindcss from "@tailwindcss/vite"
import { defineConfig } from "vite"

// Four separate bundles: the public site (customer + user) never ships admin code, and site.html is for the site servers.
// nginx serves index.html on the public host, admin.html on the admin host, and phone.html on the host for phones.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": path.resolve(import.meta.dirname, "./src") } },
  build: {
    outDir: "dist",
    sourcemap: false,
    rollupOptions: {
      input: {
        public: path.resolve(import.meta.dirname, "index.html"),
        admin: path.resolve(import.meta.dirname, "admin.html"),
        phone: path.resolve(import.meta.dirname, "phone.html"),
        site: path.resolve(import.meta.dirname, "site.html"),
      },
    },
  },
  server: {
    proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: false } },
  },
})

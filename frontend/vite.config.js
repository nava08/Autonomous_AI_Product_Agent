import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development, any request to /api is forwarded to the FastAPI server,
// so the browser sees one origin and we need no CORS setup.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://localhost:8000" } },
});

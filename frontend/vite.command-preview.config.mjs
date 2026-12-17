import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Separate static example build. Never bundles auth, service worker, API or live data.
export default defineConfig({
  root: 'command-preview',
  publicDir: false,
  plugins: [react()],
  build: { outDir: '../dist-command-preview', emptyOutDir: true },
});

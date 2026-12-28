import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  // Metadata/favicon/OG image live under backend/app/static so the FastAPI
  // function bundle always contains them. Vite copies them into dist too.
  publicDir: '../backend/app/static',
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
  },
});

import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  server: {
    port: 3000, // Match your React development port
    proxy: {
      '/api': {
        target: 'http://localhost:5000', // Proxy Flask backend
        changeOrigin: true,
        secure: false,
      },
    },
  },
  build: {
    outDir: 'build', // Output directory for production build
  },
});

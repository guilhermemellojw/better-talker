import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
export default defineConfig({
  plugins: [react()],
  base: './',
  build: {
    outDir: '../scripts/panel_v2/3d',
    emptyOutDir: true,
    assetsInlineLimit: 0,
    rollupOptions: {
      output: {
        entryFileNames: 'bt-3d.js',
        chunkFileNames: 'bt-3d-[name].js',
        assetFileNames: 'bt-3d-[name].[ext]',
      },
    },
  },
});

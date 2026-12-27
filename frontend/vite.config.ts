import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';
// 管理台版本号来自 package.json，构建时注入为字面量；不在页面里手写，避免与发布物漂移。
import packageJson from './package.json';

export default defineConfig({
  define: { __APP_VERSION__: JSON.stringify(packageJson.version) },
  plugins: [{
    name: 'vueuc-nonce-styles',
    enforce: 'pre',
    resolveId(source, importer) {
      if (source === './cssr' && importer?.replaceAll('\\', '/').endsWith('/vueuc/es/shared/index.js'))
        return new URL('./src/vueucStyles.ts', import.meta.url).pathname;
    },
  }, vue()],
  // 让开发模式也经过同一适配器，避免 Vite 预打包绕过 resolveId。
  optimizeDeps: { exclude: ['vueuc'] },
  build: { outDir: '../target/frontend', emptyOutDir: true },
  server: { proxy: { '/api': 'http://127.0.0.1:8088' } },
});

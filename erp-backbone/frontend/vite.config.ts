import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  resolve: { dedupe: ["vue"] },
  base: '/static/',
  plugins: [vue()],
  build: {
    target: 'es2020',
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes("node_modules/echarts") || id.includes("node_modules/zrender")) {
            return "vendor-charts"
          }
          if (id.includes("node_modules/vue") || id.includes("node_modules/vue-router")) {
            return "vendor-vue"
          }
        },
      },
    },
  },
})

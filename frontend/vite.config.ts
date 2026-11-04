import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
export default defineConfig({plugins:[react()],server:{host:'127.0.0.1',port:5176,strictPort:true,proxy:{'/api':{target:loadEnv('development', '.', 'MANDATE_').MANDATE_API_TARGET || 'http://127.0.0.1:8766',changeOrigin:true}}},build:{sourcemap:false}});

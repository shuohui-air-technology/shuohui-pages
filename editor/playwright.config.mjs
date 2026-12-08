import { defineConfig } from '@playwright/test';

const port = process.env.SHUOHUI_EDITOR_TEST_PORT ?? '8765';
if (!/^\d{1,5}$/.test(port) || Number(port) < 1 || Number(port) > 65535) throw new Error('Invalid editor test port');
export const baseURL = `http://127.0.0.1:${port}`;

export default defineConfig({
  testDir: './test/browser',
  workers: 1,
  timeout: 45000,
  use: { channel: 'chrome', viewport: { width: 1440, height: 900 }, locale: 'zh-CN', baseURL },
  webServer: { command: `python3 -m http.server ${port} --bind 127.0.0.1 --directory ../static`, url: baseURL + '/admin/', reuseExistingServer: false },
});

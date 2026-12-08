import { test, expect } from '@playwright/test';
import { openCMS, openEntry, readSaved } from '../fixtures/cms.mjs';
import { parseSourceFile } from '../../src/source-format.mjs';
import { readFileSync } from 'node:fs';
const source = '---\ntitle: fixture\ndate: 2026-10-01T10:00:00\nmath: false\ndraft: false\ncomments: true\n---\nfirst\n\nlast\n';

async function clickPoint(line, offset) {
  await line.scrollIntoViewIfNeeded();
  return line.evaluate((element, offset) => {
    const range = element.ownerDocument.createRange();
    range.setStart(element.firstChild, offset);
    range.collapse(true);
    const rect = range.getBoundingClientRect();
    return { x: rect.x, y: rect.y + rect.height / 2 };
  }, offset);
}

test('default writing mode moves one visible row with ArrowUp', async ({ page }) => {
  const paragraph = '段落逐行折返'.repeat(40);
  const body = '同一段内的上一行\n' + paragraph;
  await openCMS(page, { 'content/acgn/fixture.md': source.replace('first\n\nlast\n', body) });
  await page.getByText('随笔', { exact: true }).first().click();
  await openEntry(page, 'fixture');
  const editor = page.getByRole('textbox', { name: '正文源码' });
  const line = editor.getByText(paragraph, { exact: true });
  await line.click({ trial: true });
  const start = await clickPoint(line, 140);
  await page.mouse.click(start.x, start.y);
  const caret = () => editor.evaluate(element => {
    const selection = element.ownerDocument.getSelection();
    const range = selection.getRangeAt(0);
    return { y: range.getBoundingClientRect().top, offset: range.startOffset };
  });
  const before = await caret();
  await page.keyboard.press('ArrowUp');
  const after = await caret();
  expect(after.offset).toBeLessThan(before.offset);
  expect(before.y - after.y).toBeGreaterThan(0);
  expect(before.y - after.y).toBeLessThan(36);
});

test('default writing mode places the caret mid-paragraph and replaces a cross-paragraph mouse selection', async ({ page }) => {
  const path = 'content/acgn/fixture.md';
  const body = '开头\n\nabcdefghi\n\njklmnopqr\n';
  await openCMS(page, { [path]: source.replace('first\n\nlast\n', body) });
  await page.getByText('随笔', { exact: true }).first().click();
  await openEntry(page, 'fixture');
  const editor = page.getByRole('textbox', { name: '正文源码' });
  const line = editor.getByText('abcdefghi', { exact: true });
  await line.click({ trial: true });
  const point = (text, offset) => clickPoint(editor.getByText(text, { exact: true }), offset);
  const start = await point('abcdefghi', 3);
  await page.mouse.click(start.x, start.y);
  await page.keyboard.insertText('X');
  await expect(page.locator('.cm-content')).toContainText('abcXdefghi');
  const anchor = await point('abcXdefghi', 4);
  const end = await point('jklmnopqr', 3);
  await page.mouse.move(anchor.x, anchor.y);
  await page.mouse.down();
  await page.mouse.move(end.x, end.y, { steps: 8 });
  await page.mouse.up();
  await page.keyboard.insertText('选中替换');
  await expect(page.getByRole('region', { name: '文章预览' })).toContainText('abcX选中替换mnopqr');
  await page.getByRole('button', { name: /^(Save|保存)$/ }).click();
  await expect.poll(async () => parseSourceFile(await readSaved(page, path)).body).toBe('开头\n\nabcX选中替换mnopqr\n');
});

for (const eol of ['\n', '\r\n']) test('collapse_insert_positions_caret_inside_content_' + (eol === '\n' ? 'LF' : 'CRLF'), async ({ page }) => {
  await openCMS(page, { 'content/acgn/fixture.md': source.replace(/\n/g, eol) });
  await page.getByText('随笔', { exact: true }).first().click(); await openEntry(page, 'fixture');
  await page.getByRole('combobox', { name: '写作模式' }).selectOption('source');
  await page.getByRole('textbox', { name: '正文源码' }).focus(); await page.keyboard.press('Home');
  await page.locator('.shuohui-writing-toolbar > details').filter({ hasText: '更多' }).locator('summary').click();
  await page.getByRole('button', { name: '插入折叠内容', exact: true }).click(); await page.keyboard.insertText('INS');
  await page.getByRole('button', { name: /^(Save|保存)$/ }).click();
  await expect.poll(async () => parseSourceFile(await readSaved(page, 'content/acgn/fixture.md')).body).toBe('{{< collapse summary="查看详细内容" >}}\n\nINS\n\n{{< /collapse >}}first\n\nlast\n'.replace(/\n/g, eol));
});
test('actual_CMS_uploaded_image_path_is_valid_markdown_after_save', async ({ page }) => {
  await openCMS(page, { 'content/acgn/fixture.md': source });
  await page.getByText('随笔', { exact: true }).first().click(); await openEntry(page, 'fixture');
  await page.getByRole('combobox', { name: '写作模式' }).selectOption('source');
  await page.getByRole('textbox', { name: '正文源码' }).focus(); await page.keyboard.press('Home');
  await page.locator('.shuohui-writing-toolbar > details').filter({ hasText: '更多' }).locator('summary').click();
  await page.getByRole('button', { name: '插入图片', exact: true }).click();
  const chooser = page.waitForEvent('filechooser');
  await page.getByRole('button', { name: /^(Upload|上传)$/ }).click();
  await (await chooser).setFiles({ name: 'my picture(1).png', mimeType: 'image/png', buffer: readFileSync(new URL('../../../static/images/lemniscate.png', import.meta.url)) });
  await page.getByRole('button', { name: /^(Insert|插入)$/ }).click();
  await page.getByRole('button', { name: /^(Save|保存)$/ }).click();
  await expect.poll(async () => parseSourceFile(await readSaved(page, 'content/acgn/fixture.md')).body).toMatch(/^!\[图片\]\(\/images\/my%20picture%281%29\.png\)first\n\nlast\n$/);
});

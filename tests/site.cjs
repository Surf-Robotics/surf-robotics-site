// Run with Node and playwright-core installed, using local Chrome.
const { chromium } = require('playwright-core');
const { pathToFileURL, fileURLToPath } = require('node:url');
const { existsSync } = require('node:fs');
const assert = require('node:assert/strict');
const root = pathToFileURL(process.cwd() + '/');
const pages = ['index','about','season','robot','outreach','live-media','sponsors','blog','404','team','AI','whiteboard','SI','suspension','surf-robotics-blog-1234abcd-editing'];
const issues = [];

async function check(browser, width) {
  const page = await browser.newPage({ viewport: { width, height: 820 }, reducedMotion: 'reduce' });
  page.setDefaultTimeout(3500);
  await page.route(/^https?:/, route => route.abort());
  page.on('pageerror', err => issues.push([page.url(),err.message]));
  for (const name of pages) {
    await page.goto(new URL(name+'.html',root).href,{waitUntil:'domcontentloaded'});
    const report = await page.evaluate(() => {
      const ids = Array.from(document.querySelectorAll('[id]'), el => el.id);
      const files = [...document.querySelectorAll('a[href],link[href],img[src],script[src],source[src],video[src]')]
        .map(el => el.href || el.src).filter(url => url?.startsWith('file:'));
      return {
        files, overflow: document.documentElement.scrollWidth - innerWidth,
        duplicates: [...new Set(ids.filter((id,i) => ids.indexOf(id) !== i))],
        missing: Array.from(document.querySelectorAll('a[href^="#"]'), a => a.hash.slice(1))
          .filter(id => id && !document.getElementById(id))
      };
    });
    const broken = [...new Set(report.files.filter(url => !existsSync(fileURLToPath(url))))];
    if (broken.length || report.missing.length || report.duplicates.length || report.overflow > 1)
      issues.push({name,width,broken,...report,files:undefined});
  }
  async function open(name) {
    await page.goto(new URL(name+'.html',root).href,{waitUntil:'domcontentloaded'});
  }
  await open('index');
  if (width < 600) {
    await page.click('#navToggle');
    await page.keyboard.press('Escape');
    assert.equal(await page.getAttribute('#navToggle','aria-expanded'),'false');
    await page.click('#navToggle');
  }
  await page.click('#navLinks a[href="outreach.html"]');
  assert.equal(await page.locator('.program-links a:visible').count(),7);
  await page.click('[data-notify]');
  assert(await page.isChecked('.notify input[value^="Free"]'));
  await page.keyboard.press('Escape');
  if (width < 600) await page.click('#navToggle');
  await page.click('#navLinks a[href="live-media.html"]');
  await page.click('[data-notify]');
  assert(await page.isChecked('.notify input[value^="FTC"]'));
  await page.keyboard.press('Escape');
  await open('season');
  assert.equal(await page.locator('.timeline > .tl-item').count(),8);
  await open('blog');
  const posts = await page.locator('.blog-grid > article').count();
  await page.fill('#blog-search','no-such-post-9999');
  assert(await page.isVisible('#blog-empty'));
  await page.click('button[type=reset]');
  assert.equal(await page.locator('.blog-card:visible').count(),posts);
  await open('surf-robotics-blog-1234abcd-editing');
  assert(await page.isDisabled('#download'));
  await page.setInputFiles('#file-input','blog.html');
  await page.waitForFunction(() => document.querySelector('#status').textContent.startsWith('Opened') ||
    document.querySelector('#status').dataset.error === 'true');
  assert(await page.isEnabled('#download'),await page.innerText('#status'));
  assert.equal(await page.frameLocator('#preview').locator('.blog-grid > article').count(),posts);
  await page.close();
}

(async () => {
  const browser = await chromium.launch({channel:'chrome'});
  try {
    for (const width of [375,1280]) await check(browser,width);
    assert.deepEqual(issues,[]);
    console.log('Passed desktop and mobile checks for',pages.length,'pages');
  } finally { await browser.close(); }
})();

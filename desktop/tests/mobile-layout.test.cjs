const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFile } = require('node:fs/promises');
const path = require('node:path');
const { chromium } = require('playwright');

const root = path.resolve(__dirname, '../..');

test('mobile download card stays inside its bounds and chat conversation list scrolls', async () => {
  const css = await Promise.all([
    'app/static/style.css',
    'surf_chat/static/app.css',
    'surf_chat/static/surf-chat.css',
    'surf_chat/static/team.css',
    'app/static/surf-chat-downloads.css',
  ].map(file => readFile(path.join(root, file), 'utf8')));
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 375, height: 667 }, deviceScaleFactor: 2, isMobile: true });
    await page.setContent(`<style>${css.join('\n')}</style>
      <main class="section section-sand"><div class="container download-content"><div class="download-grid">
        <section class="download-card"><p class="section-eyebrow">Surf Chat for desktop</p><h2>Mac (Apple Silicon)</h2>
          <p>macOS 13 or later on an Apple Silicon Mac. No browser installation is needed.</p>
          <p>Extract the ZIP in Finder, drag Surf Chat.app into Applications, then open it.</p>
          <a class="btn btn-primary" href="#">Download for Mac (Apple Silicon)</a><small>ZIP · 92 MB · Confirmation before download</small>
        </section></div></div></main>
      <div class="app-shell" style="margin-top:20px"><aside class="sidebar"><div class="sidebar-top">
        <div class="sidebar-intro"><span>MEMBERS ONLY</span><h2>Team chat</h2></div>
        <div class="sidebar-actions"><button class="sidebar-action">New DM</button><button class="sidebar-action">Create channel</button></div>
        <label class="search-box"><input placeholder="Search conversations"></label><div class="conversation-tabs"><button>All</button></div>
      </div><button class="sidebar-search-action">Search all messages</button><button class="sidebar-search-action">Scheduled messages</button>
      <div class="conversation-list">${Array.from({length: 30}, (_, i) => `<button class="conversation-item">Channel ${i + 1}</button>`).join('')}</div>
      <div class="sidebar-bottom">Profile</div></aside></div>`);
    const card = await page.locator('.download-card').boundingBox();
    const button = await page.locator('.download-card .btn').boundingBox();
    assert.ok(card && button);
    assert.ok(button.x >= card.x && button.x + button.width <= card.x + card.width + 1, 'download button fits inside card');
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, 'page has no horizontal overflow');
    const listMetrics = await page.locator('.conversation-list').evaluate(el => ({
      clientHeight: el.clientHeight, scrollHeight: el.scrollHeight,
      overflowY: getComputedStyle(el).overflowY,
    }));
    assert.ok(listMetrics.clientHeight > 0, 'conversation list receives a visible mobile viewport');
    assert.ok(listMetrics.scrollHeight > listMetrics.clientHeight, 'conversation list can scroll through its items');
    assert.match(listMetrics.overflowY, /auto|scroll/);
  } finally {
    await browser.close();
  }
});

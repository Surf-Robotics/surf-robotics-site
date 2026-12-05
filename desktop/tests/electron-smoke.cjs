const { _electron } = require('playwright');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { mkdtemp, mkdir } = require('node:fs/promises');
const { existsSync, readFileSync } = require('node:fs');
const path = require('node:path');
const net = require('node:net');

(async () => {
  const root = path.resolve(__dirname, '../..');
  await mkdir(path.join(root, 'desktop/build'), { recursive: true });
  const temporary = await mkdtemp(path.join(root, 'desktop/build/smoke-'));
  const listener = net.createServer();
  await new Promise(resolve => listener.listen(0, '127.0.0.1', resolve));
  const port = listener.address().port; await new Promise(resolve => listener.close(resolve));
  const origin = `http://127.0.0.1:${port}`;
  const python = path.join(root, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');
  const server = spawn(python, [path.join(root,'tests/electron_server.py'), '--data', path.join(temporary,'server'), '--port', String(port)], { cwd: root, windowsHide: true, stdio: ['ignore','pipe','pipe'] });
  let logs = ''; server.stderr.on('data', chunk => logs += chunk); server.stdout.on('data', chunk => logs += chunk);
  let electronApp, page;
  try {
    let ready = false;
    for (let i=0; i<150; i++) {
      if (server.exitCode !== null) throw new Error(logs);
      try { ready = (await fetch(origin + '/health')).ok; } catch {}
      if (ready) break;
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    assert.ok(ready, 'Synthetic server did not start: ' + logs);
    const env = { ...process.env, SURF_CHAT_TEST_MODE:'1', SURF_CHAT_TEST_PROFILE:path.join(temporary,'profile') };
    delete env.ELECTRON_RUN_AS_NODE;
    const launch = () => _electron.launch({ args:[path.join(root,'desktop'), '--site', origin], env, chromiumSandbox:true, timeout:30000 });
    electronApp = await launch();
    const spy = () => electronApp.evaluate(({ shell }) => { globalThis.openedBrowsers = []; shell.openExternal = async url => { globalThis.openedBrowsers.push(url); }; });
    await spy();
    page = await electronApp.firstWindow();
    page.setDefaultTimeout(20000);
    await page.locator('#site-signin-link').click();
    await page.locator('input[name="email"]').fill('attygt520@gmail.com');
    await page.locator('input[name="password"]').fill('testing-member-password');
    await page.locator('#remember-device').check();
    await page.locator('#member-login-form button[type="submit"]').click();
    await page.locator('#profile-onboarding[open]').waitFor();
    await page.locator('#onboarding-name').fill('Native desktop test');
    await page.locator('#onboarding-form button[type="submit"]').click();
    await page.locator('#profile-onboarding[open]').waitFor({state:'hidden'});
    await page.locator('#app-shell:not(.hidden)').waitFor();
    assert.deepEqual(await electronApp.evaluate(() => globalThis.openedBrowsers), []);
    await electronApp.close(); electronApp = await launch(); await spy();
    page = await electronApp.firstWindow(); page.setDefaultTimeout(20000);
    await page.locator('#app-shell:not(.hidden)').waitFor();
    await page.locator('#logout-button').click();
    await page.locator('#site-signin-link').click();
    await page.locator('#remember-device').check();
    await page.locator('#desktop-google-button').click();
    let urls = [];
    for (let i=0;i<100;i++) { urls = await electronApp.evaluate(() => globalThis.openedBrowsers); if (urls.length) break; await page.waitForTimeout(100); }
    assert.equal(urls.length,1);
    const authorization = new URL(urls[0]);
    assert.equal(authorization.origin, origin);
    assert.match(authorization.pathname, /^\/auth\/desktop\/google\/[\w-]{43}$/);
    const id = authorization.pathname.split('/').pop();
    const approved = await fetch(origin + '/__test/approve', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({id}) });
    assert.ok(approved.ok);
    await page.locator('#profile-onboarding[open]').waitFor();
    await page.locator('#onboarding-name').fill('Google desktop test');
    await page.locator('#onboarding-form button[type="submit"]').click();
    await page.locator('#profile-onboarding[open]').waitFor({state:'hidden'});
    await page.locator('#app-shell:not(.hidden)').waitFor();
    const identity = await page.evaluate(async () => (await fetch('/chat/api/me')).json());
    assert.equal(identity.user.username, 'Google desktop test');
    const attachment = await page.evaluate(async () => {
      const me = await (await fetch('/chat/api/me')).json();
      const conversations = await (await fetch('/chat/api/conversations')).json();
      const form = new FormData(); form.append('body', 'Desktop file test');
      form.append('file', new File(['Surf Chat native download'], 'desktop-test.txt', {type:'text/plain'}));
      const response = await fetch(`/chat/api/conversations/${conversations.conversations[0].id}/messages`, {method:'POST',headers:{'X-CSRF-Token':me.csrf_token},body:form});
      return (await response.json()).message.attachment;
    });
    const saved = path.join(temporary,'desktop-test.txt');
    await electronApp.evaluate(({ BrowserWindow }, destination) => {
      BrowserWindow.getAllWindows()[0].webContents.session.on('will-download', (_event,item) => item.setSavePath(destination));
    }, saved);
    await page.evaluate(url => { const link = document.createElement('a'); link.href=url; link.download='desktop-test.txt'; document.body.append(link); link.click(); link.remove(); }, origin + attachment.url);
    for (let i=0;i<100 && (!existsSync(saved) || readFileSync(saved).toString() !== 'Surf Chat native download'); i++) await page.waitForTimeout(100);
    assert.equal(readFileSync(saved).toString(), 'Surf Chat native download');
    const popup = electronApp.waitForEvent('window');
    await page.evaluate(url => window.open(url, '_blank'), origin + '/__test/link');
    const viewer = await popup;
    await viewer.locator('h1').waitFor();
    assert.equal(await viewer.evaluate(() => typeof window.surfDesktop), 'undefined');
    assert.equal((await electronApp.evaluate(() => globalThis.openedBrowsers)).length,1);
    await viewer.close();
    await page.screenshot({path:path.join(root,'desktop/build/electron-smoke.png')});
    console.log('PASS: native password login, persistent login, Google-only external browser handoff, cookie exchange, native downloads, and isolated in-app links.');
  } catch (error) {
    if (page && !page.isClosed()) {
      console.error('Failure at app URL:', page.url());
      await page.screenshot({path:path.join(root,'desktop/build/electron-failure.png')}).catch(() => {});
    }
    throw error;
  } finally {
    if (electronApp) await electronApp.close();
    server.kill();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });

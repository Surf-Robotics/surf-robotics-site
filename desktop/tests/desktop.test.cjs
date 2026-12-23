const test = require('node:test');
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const { siteOrigin, internalPage, httpLink, googleUrl, profileId, attachmentUrl } = require('../electron/policy.cjs');
const { googleSignIn } = require('../electron/google-signin.cjs');

test('navigation confines the app to chat and password authentication', () => {
  const origin = siteOrigin('https://www.surfbots.org/');
  for (const path of ['/chat/?desktop=1', '/chat/login', '/team', '/login']) assert.ok(internalPage(origin + path, origin));
  for (const url of [origin + '/admin', origin + '/auth/google/callback', 'https://accounts.google.com/', 'javascript:alert(1)', 'https://www.surfbots.org.evil/chat/']) {
    assert.equal(internalPage(url, origin), false, url);
  }
  assert.equal(httpLink('file:///private/file'), false);
  assert.equal(httpLink('https://user:password@untrusted.test'), false);
  assert.notEqual(profileId(origin), profileId('http://localhost:8000'));
  assert.throws(() => siteOrigin('http://untrusted.test'));
  assert.ok(attachmentUrl(origin + '/chat/api/attachments/123', origin));
  assert.equal(attachmentUrl('https://untrusted.test/chat/api/attachments/123', origin), false);
  assert.equal(attachmentUrl(origin + '/chat/api/attachments/123?preview=true', origin), false);
});

test('only a fixed same-site Google handoff URL may reach the system browser', () => {
  const id = 'a'.repeat(43), origin = 'https://www.surfbots.org';
  assert.equal(googleUrl(origin, { id, authorize_path: `/auth/desktop/google/${id}` }), `${origin}/auth/desktop/google/${id}`);
  for (const path of ['https://evil.test/', '//evil.test/', '/admin', `/auth/desktop/google/${id}?redirect=https://evil.test`]) {
    assert.throws(() => googleUrl(origin, { id, authorize_path: path }));
  }
});

test('Google handoff keeps the verifier out of the browser and binds the exchange', async () => {
  const calls = [], opened = [], id = 'b'.repeat(43);
  const request = async (url, options) => {
    const body = JSON.parse(options.body); calls.push({ url, body });
    return { ok: true, json: async () => url.endsWith('/start') ? { id, authorize_path: `/auth/desktop/google/${id}`, expires_in: 300 } : { status: calls.length === 2 ? 'pending' : 'signed_in' } };
  };
  assert.equal(await googleSignIn({ origin: 'https://www.surfbots.org', request, openBrowser: async url => opened.push(url), rememberDevice: true, signal: new AbortController().signal, pollDelay: 0 }), true);
  assert.equal(opened.length, 1);
  assert.equal(calls[0].body.remember_device, true);
  assert.equal(createHash('sha256').update(calls[1].body.verifier).digest('hex'), calls[0].body.challenge);
  assert.ok(!opened[0].includes(calls[1].body.verifier));
  assert.equal(calls[1].body.verifier, calls[2].body.verifier);
});

test('cancelled Google handoff stops polling', async () => {
  const controller = new AbortController();
  let requests = 0;
  await assert.rejects(googleSignIn({ origin: 'https://www.surfbots.org', rememberDevice: false,
    request: async () => { requests++; return { ok: true, json: async () => ({ id: 'c'.repeat(43), authorize_path: '/auth/desktop/google/' + 'c'.repeat(43) }) }; },
    openBrowser: async () => controller.abort(), signal: controller.signal }), { name: 'AbortError' });
  assert.equal(requests, 1);
});

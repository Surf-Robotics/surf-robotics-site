const { randomBytes, createHash } = require('node:crypto');
const { setTimeout: delay } = require('node:timers/promises');
const { googleUrl } = require('./policy.cjs');

async function googleSignIn({ origin, request, openBrowser, rememberDevice, signal, pollDelay = 1200 }) {
  const verifier = randomBytes(32).toString('base64url');
  const challenge = createHash('sha256').update(verifier).digest('hex');
  async function post(path, body) {
    const response = await request(origin + path, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      credentials: 'include', redirect: 'error',
      signal: AbortSignal.any([signal, AbortSignal.timeout(15000)]),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || data.detail || 'Google sign-in could not connect. Try again.');
    return data;
  }
  const start = await post('/auth/desktop/start', { challenge, remember_device: Boolean(rememberDevice) });
  const url = googleUrl(origin, start);
  // This is the only operation in Surf Chat that opens the system browser.
  await openBrowser(url);
  const deadline = Date.now() + Math.min(Number(start.expires_in) || 300, 300) * 1000;
  while (Date.now() < deadline) {
    signal.throwIfAborted();
    const status = await post('/auth/desktop/exchange', { id: start.id, verifier });
    if (status.status === 'signed_in') return true;
    if (status.status !== 'pending') throw new Error('Unexpected Google sign-in response. Try again.');
    await delay(pollDelay, undefined, { signal });
  }
  throw new Error('Google sign-in timed out. Choose Continue with Google to try again.');
}
module.exports = { googleSignIn };

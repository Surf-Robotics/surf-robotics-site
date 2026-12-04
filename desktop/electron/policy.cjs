const { createHash } = require('node:crypto');

function siteOrigin(value) {
  const url = new URL(value);
  if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password ||
      !['', '/'].includes(url.pathname) || url.search || url.hash ||
      (url.protocol === 'http:' && !['localhost', '127.0.0.1', '[::1]'].includes(url.hostname))) {
    throw new Error('Use an HTTPS site origin, or HTTP on localhost for development.');
  }
  return url.origin;
}

function internalPage(value, origin) {
  try {
    const url = new URL(value);
    return url.origin === origin && (/^\/chat\/(?:login)?$/.test(url.pathname) ||
      ['/team', '/team.html', '/members', '/members.html', '/login', '/change-password'].includes(url.pathname));
  } catch { return false; }
}

function httpLink(value) {
  try { const url = new URL(value); return ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password; }
  catch { return false; }
}

function googleUrl(origin, data) {
  if (!data || !/^[A-Za-z0-9_-]{43}$/.test(data.id) || data.authorize_path !== `/auth/desktop/google/${data.id}`) {
    throw new Error('The server returned an invalid Google sign-in link.');
  }
  return new URL(data.authorize_path, origin).href;
}

const profileId = origin => createHash('sha256').update(origin).digest('hex').slice(0, 16);
function attachmentUrl(value, origin) {
  try { const url = new URL(value); return url.origin === origin && /^\/chat\/api\/attachments\/\d+$/.test(url.pathname) && !url.search; }
  catch { return false; }
}
module.exports = { siteOrigin, internalPage, httpLink, googleUrl, profileId, attachmentUrl };

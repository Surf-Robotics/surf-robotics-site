const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('surfDesktop', {
  signInWithGoogle: remember => ipcRenderer.invoke('surf:google', Boolean(remember)),
  cancelGoogle: () => ipcRenderer.invoke('surf:cancel-google'),
  retry: () => ipcRenderer.invoke('surf:retry'),
});
window.addEventListener('DOMContentLoaded', () => {
  document.addEventListener('click', event => {
    const link = event.target.closest('a[download]');
    if (!link) return;
    const url = new URL(link.href, location.href);
    if (url.origin === location.origin && /^\/chat\/api\/attachments\/\d+$/.test(url.pathname) && !url.search) {
      event.preventDefault();
      ipcRenderer.invoke('surf:download', url.href);
    }
  }, true);
  const button = document.getElementById('desktop-google-button');
  const status = document.getElementById('desktop-google-status');
  let pending = false;
  button?.addEventListener('click', async () => {
    if (pending) { await ipcRenderer.invoke('surf:cancel-google'); return; }
    pending = true; button.textContent = 'Cancel Google sign-in';
    status.textContent = 'Finish Google sign-in and confirm access in your browser, then return here.';
    try {
      const result = await ipcRenderer.invoke('surf:google', Boolean(document.getElementById('remember-device')?.checked));
      if (result.signedIn) window.location.assign('/chat/?desktop=1');
    } catch (error) {
      status.textContent = error.message.includes('abort') ? 'Google sign-in cancelled. You can try again.' : error.message;
    } finally { pending = false; button.textContent = 'Continue with Google'; }
  });
  document.getElementById('retry-connection')?.addEventListener('click', () => ipcRenderer.invoke('surf:retry'));
});

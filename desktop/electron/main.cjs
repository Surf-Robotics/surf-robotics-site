const { app, BrowserWindow, Menu, session, ipcMain, shell, dialog, clipboard } = require('electron');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { siteOrigin, internalPage, httpLink, profileId, attachmentUrl } = require('./policy.cjs');
const { googleSignIn } = require('./google-signin.cjs');

app.setName('Surf Chat');
app.setAppUserModelId('org.surfbots.surfchat');
app.enableSandbox();
const testMode = !app.isPackaged && process.env.SURF_CHAT_TEST_MODE === '1';
if (testMode && process.env.SURF_CHAT_TEST_PROFILE) app.setPath('userData', process.env.SURF_CHAT_TEST_PROFILE);
let mainWindow, chatSession, googleController;
let origin;
try {
  const index = process.argv.indexOf('--site');
  origin = siteOrigin(index >= 0 ? process.argv[index + 1] : (process.env.SURF_CHAT_SITE || 'https://www.surfbots.org'));
} catch (error) {
  app.whenReady().then(() => { dialog.showErrorBox('Surf Chat', error.message); app.quit(); });
}
const home = origin + '/chat/?desktop=1';
const offline = path.join(__dirname, 'offline.html');
const offlineUrl = pathToFileURL(offline).href;

function trusted(event, allowOffline = false) {
  return mainWindow && event.sender === mainWindow.webContents &&
    event.senderFrame === event.sender.mainFrame &&
    (internalPage(event.senderFrame.url, origin) || (allowOffline && event.senderFrame.url === offlineUrl));
}

function restrictPermissions(target) {
  target.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
  target.setPermissionCheckHandler(() => false);
  target.on('will-download', (_event, item) => {
    item.setSaveDialogOptions({ title: 'Save file from Surf Chat' });
  });
}

function viewLink(value) {
  if (!httpLink(value)) {
    if (/^(mailto:|tel:)/i.test(value)) { clipboard.writeText(value); }
    return;
  }
  // Links never launch an external browser. They have no app bridge or app cookies.
  const viewer = new BrowserWindow({ title: 'Surf Chat — Link', width: 1050, height: 780, show: !testMode,
    autoHideMenuBar: true, webPreferences: { nodeIntegration: false, contextIsolation: true, sandbox: true } });
  viewer.webContents.on('will-attach-webview', event => event.preventDefault());
  viewer.webContents.on('will-navigate', (event, url) => { if (!httpLink(url)) event.preventDefault(); });
  viewer.webContents.on('will-redirect', (event, url) => { if (!httpLink(url)) event.preventDefault(); });
  viewer.webContents.setWindowOpenHandler(({ url }) => { viewLink(url); return { action: 'deny' }; });
  viewer.loadURL(value).catch(() => {});
}

async function createMainWindow() {
  chatSession = session.fromPartition('persist:surf-chat-' + profileId(origin));
  restrictPermissions(chatSession);
  chatSession.setUserAgent(chatSession.getUserAgent() + ' SurfChatDesktop/2.0.0');
  await chatSession.cookies.set({ url: origin, name: 'surf_chat_desktop', value: '1', path: '/',
    httpOnly: true, secure: origin.startsWith('https:'), sameSite: 'lax', expirationDate: Date.now()/1000 + 31536000 });
  mainWindow = new BrowserWindow({ title: 'Surf Chat', width: 1280, height: 850, minWidth: 760, minHeight: 580, show: !testMode,
    backgroundColor: '#0d1f28', icon: path.join(__dirname, 'icon.png'), autoHideMenuBar: true,
    webPreferences: { session: chatSession, preload: path.join(__dirname, 'preload.cjs'),
      nodeIntegration: false, contextIsolation: true, sandbox: true, webSecurity: true } });
  const contents = mainWindow.webContents;
  contents.on('will-attach-webview', event => event.preventDefault());
  for (const name of ['will-navigate', 'will-redirect']) {
    contents.on(name, (event, url) => { if (!internalPage(url, origin)) { event.preventDefault(); viewLink(url); } });
  }
  contents.on('page-title-updated', event => { event.preventDefault(); mainWindow.setTitle('Surf Chat'); });
  contents.setWindowOpenHandler(({ url }) => {
    if (internalPage(url, origin)) mainWindow.loadURL(url).catch(() => {});
    else viewLink(url);
    return { action: 'deny' };
  });
  contents.on('did-fail-load', (_event, code, _description, _url, isMainFrame) => {
    if (isMainFrame && code !== -3) mainWindow.loadFile(offline).catch(() => {});
  });
  mainWindow.on('closed', () => { googleController?.abort(); mainWindow = null; });
  await mainWindow.loadURL(home).catch(() => {});
}

ipcMain.handle('surf:google', async (event, remember) => {
  if (!trusted(event) || typeof remember !== 'boolean') throw new Error('Invalid sign-in request.');
  if (googleController) throw new Error('Google sign-in is already open.');
  googleController = new AbortController();
  try {
    await googleSignIn({ origin, request: (url, options) => chatSession.fetch(url, options),
      openBrowser: url => shell.openExternal(url), rememberDevice: remember, signal: googleController.signal });
    await chatSession.flushStorageData();
    return { signedIn: true };
  } finally { googleController = null; }
});
ipcMain.handle('surf:cancel-google', event => { if (trusted(event)) googleController?.abort(); });
ipcMain.handle('surf:retry', async event => { if (trusted(event, true)) await mainWindow.loadURL(home).catch(() => {}); });
ipcMain.handle('surf:download', (event, url) => {
  if (trusted(event) && attachmentUrl(url, origin)) mainWindow.webContents.downloadURL(url);
});

if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on('second-instance', () => { if (mainWindow) { if (mainWindow.isMinimized()) mainWindow.restore(); mainWindow.show(); mainWindow.focus(); } });
  app.whenReady().then(async () => {
    if (!origin) return;
    restrictPermissions(session.defaultSession);
    Menu.setApplicationMenu(Menu.buildFromTemplate([
      ...(process.platform === 'darwin' ? [{ label: 'Surf Chat', submenu: [{ role: 'about' }, { type: 'separator' }, { role: 'quit' }] }] : []),
      { label: 'Edit', submenu: [{ role: 'undo' }, { role: 'redo' }, { type: 'separator' }, { role: 'cut' }, { role: 'copy' }, { role: 'paste' }, { role: 'selectAll' }] },
      { label: 'View', submenu: [{ role: 'reload' }, { role: 'resetZoom' }, { role: 'zoomIn' }, { role: 'zoomOut' }] },
    ]));
    await createMainWindow();
    app.on('activate', () => { if (!mainWindow) createMainWindow(); });
  });
}
app.on('window-all-closed', () => { if (process.platform !== 'darwin') app.quit(); });
app.on('before-quit', () => googleController?.abort());

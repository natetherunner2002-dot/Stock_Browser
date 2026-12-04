// Electron main process: opens the window and runs a small local HTTP server
// that agents send trade events to. Events are forwarded to the window.
const { app, BrowserWindow } = require('electron');
const path = require('path');
const http = require('http');
const { normalizeEvent } = require('./events');

const PORT = Number(process.env.TOWERS_PORT) || 7777;
const HOST = '127.0.0.1'; // local only: nothing outside this computer can send events
let win;

function createWindow() {
  win = new BrowserWindow({
    width: 1280,
    height: 800,
    backgroundColor: '#0b0e14',
    title: 'Agent Towers',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });
  win.loadFile(path.join(__dirname, 'index.html'));
  win.webContents.on('did-finish-load', () => {
    win.webContents.send('server-status', { port: PORT, ok: serverOk, error: serverError });
    // Dev/test hook: TOWERS_SCREENSHOT=out.png starts the demo, saves a screenshot, and quits.
    const shot = process.env.TOWERS_SCREENSHOT;
    if (shot) {
      win.webContents.executeJavaScript("document.getElementById('demo').click()");
      setTimeout(async () => {
        require('fs').writeFileSync(shot, (await win.webContents.capturePage()).toPNG());
        app.quit();
      }, Number(process.env.TOWERS_SCREENSHOT_DELAY) || 10000);
    }
  });
}

let serverOk = false;
let serverError = null;

function startServer() {
  const server = http.createServer((req, res) => {
    const send = (code, obj) => {
      res.writeHead(code, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify(obj));
    };
    if (req.method === 'GET' && req.url === '/health') return send(200, { ok: true });
    if (req.method !== 'POST' || req.url !== '/events') return send(404, { error: 'POST /events' });

    let body = '';
    req.on('data', (c) => {
      body += c;
      if (body.length > 1e6) req.destroy();
    });
    req.on('end', () => {
      let items;
      try {
        const t = body.trim();
        // Accept one JSON object, a JSON array, or JSON lines.
        if (t.startsWith('[')) items = JSON.parse(t);
        else if (t.includes('\n')) items = t.split('\n').filter(Boolean).map((l) => JSON.parse(l));
        else items = [JSON.parse(t)];
      } catch (e) {
        return send(400, { error: 'invalid JSON: ' + e.message });
      }
      const accepted = [];
      const errors = [];
      for (const raw of items) {
        const r = normalizeEvent(raw);
        if (r.error) errors.push(r.error);
        else accepted.push(r.event);
      }
      if (accepted.length && win) win.webContents.send('trade-events', accepted);
      send(errors.length && !accepted.length ? 400 : 200, { accepted: accepted.length, errors });
    });
  });
  server.on('error', (e) => {
    serverOk = false;
    serverError = e.code === 'EADDRINUSE' ? `Port ${PORT} is already in use` : e.message;
    if (win) win.webContents.send('server-status', { port: PORT, ok: false, error: serverError });
  });
  server.listen(PORT, HOST, () => {
    serverOk = true;
    if (win) win.webContents.send('server-status', { port: PORT, ok: true });
  });
}

app.whenReady().then(() => {
  startServer();
  createWindow();
});
app.on('window-all-closed', () => app.quit());

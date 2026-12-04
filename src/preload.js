const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('towers', {
  onTradeEvents: (cb) => ipcRenderer.on('trade-events', (_e, events) => cb(events)),
  onServerStatus: (cb) => ipcRenderer.on('server-status', (_e, s) => cb(s)),
});

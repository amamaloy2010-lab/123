const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("electronAPI", {
  platform: process.platform,
  startLocalWorker: () => ipcRenderer.invoke("worker:start-local"),
  stopLocalWorker: () => ipcRenderer.invoke("worker:stop-local"),
  getLocalWorkerStatus: () => ipcRenderer.invoke("worker:local-status"),
  openExternal: (url) => ipcRenderer.invoke("app:open-external", url),
  notify: (payload) => ipcRenderer.invoke("app:notify", payload),
  updateDesktopUI: () => ipcRenderer.invoke("app:update-ui"),
  getUiVersion: () => ipcRenderer.invoke("app:get-ui-version"),
  onLocalWorkerStatus: (cb) => {
    const handler = (_e, data) => cb(data);
    ipcRenderer.on("worker:local-status", handler);
    return () => ipcRenderer.removeListener("worker:local-status", handler);
  },
  onLocalWorkerLog: (cb) => {
    const handler = (_e, line) => cb(line);
    ipcRenderer.on("worker:local-log", handler);
    return () => ipcRenderer.removeListener("worker:local-log", handler);
  },
});

// What the pages may ask the desktop app for. The pages check for this and fall back to the browser way.
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("routerbroDesktop", {
  // Shows a Save dialog. Resolves to the saved path, or null if cancelled.
  saveFile: (suggestedName, text) => ipcRenderer.invoke("save-file", suggestedName, text),
});

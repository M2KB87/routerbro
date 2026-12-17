// RouterBro desktop: starts the Python backend and shows its pages in a window.
// The backend is the same local server main.py runs; this only adds the window.

const { app, BrowserWindow, dialog, ipcMain, shell } = require("electron");
const { spawn } = require("child_process");
const fs = require("fs");
const http = require("http");
const path = require("path");

const ROOT = path.resolve(__dirname, "..");   // the routerbro folder, when not packaged
const START_TIMEOUT_MS = 20000;

let backend = null;
let backendOutput = "";
let quitting = false;

function readEnvPort() {
  // Same rule as routerbro/settings.py: a real environment variable wins over .env.
  if (process.env.APP_PORT) return process.env.APP_PORT;
  if (!app.isPackaged) {
    try {
      const line = fs.readFileSync(path.join(ROOT, ".env"), "utf8").split(/\r?\n/)
        .find(l => /^\s*APP_PORT\s*=/.test(l));
      if (line) return line.split("=")[1].trim();
    } catch { /* no .env */ }
  }
  return "8770";   // routerbro/settings.py default; kept fixed so saved settings in the pages stay
}

const PORT = readEnvPort();
const URL_BASE = `http://127.0.0.1:${PORT}`;
const DATA_DIR = path.join(app.getPath("documents"), "RouterBro");

function backendCommand() {
  if (app.isPackaged) {
    const exe = process.platform === "win32" ? "routerbro-server.exe" : "routerbro-server";
    return { cmd: path.join(process.resourcesPath, "backend", exe), args: ["--no-browser"], cwd: DATA_DIR };
  }
  const python = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
  return { cmd: python, args: [path.join(ROOT, "main.py"), "--no-browser"], cwd: ROOT };
}

function answers() {
  return new Promise(resolve => {
    const req = http.get(URL_BASE + "/", res => { res.resume(); resolve(res.statusCode === 200); });
    req.on("error", () => resolve(false));
    req.setTimeout(1000, () => { req.destroy(); resolve(false); });
  });
}

async function waitForBackend() {
  const until = Date.now() + START_TIMEOUT_MS;
  while (Date.now() < until) {
    if (!backend) return false;
    if (await answers()) return true;
    await new Promise(r => setTimeout(r, 200));
  }
  return false;
}

function fail(message) {
  dialog.showErrorBox("RouterBro", message);
  quitting = true;
  app.quit();
}

function startBackend() {
  fs.mkdirSync(DATA_DIR, { recursive: true });
  const { cmd, args, cwd } = backendCommand();
  const env = {
    ...process.env,
    APP_PORT: PORT,
    BACKUP_DIR: path.join(DATA_DIR, "backups"),   // absolute paths: the packaged app's own folder is read-only
    LOG_DIR: path.join(DATA_DIR, "logs"),
    PYTHONUNBUFFERED: "1",
  };
  backend = spawn(cmd, args, { cwd, env, windowsHide: true });
  const keep = chunk => { backendOutput = (backendOutput + chunk).slice(-2000); };
  backend.stdout.on("data", keep);
  backend.stderr.on("data", keep);
  backend.on("error", err => { backend = null; if (!quitting) fail(`Couldn't start the RouterBro backend:\n${err.message}`); });
  backend.on("exit", code => {
    backend = null;
    if (!quitting) fail(`The RouterBro backend stopped (code ${code}).\n\n${backendOutput.trim()}`);
  });
}

function stopBackend() {
  quitting = true;
  if (backend) backend.kill();   // one process (PyInstaller onedir), so this is enough on Windows too
}

function openWindow() {
  const win = new BrowserWindow({
    width: 1400,
    height: 900,
    minWidth: 900,
    minHeight: 600,
    title: "RouterBro",
    backgroundColor: "#111418",
    webPreferences: { preload: path.join(__dirname, "preload.js"), contextIsolation: true, sandbox: true },
  });
  // Only RouterBro's own pages open in the window; anything else goes to the browser.
  win.webContents.setWindowOpenHandler(({ url }) => { shell.openExternal(url); return { action: "deny" }; });
  win.webContents.on("will-navigate", (event, url) => {
    if (!url.startsWith(URL_BASE)) { event.preventDefault(); shell.openExternal(url); }
  });
  win.loadURL(URL_BASE + "/");
}

ipcMain.handle("save-file", async (event, suggestedName, text) => {
  const win = BrowserWindow.fromWebContents(event.sender);
  const showsDir = path.join(DATA_DIR, "shows");
  fs.mkdirSync(showsDir, { recursive: true });
  const { canceled, filePath } = await dialog.showSaveDialog(win, {
    defaultPath: path.join(showsDir, path.basename(String(suggestedName))),
    filters: [{ name: "RouterBro show", extensions: ["json"] }],
  });
  if (canceled || !filePath) return null;
  fs.writeFileSync(filePath, String(text));
  return filePath;
});

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    const win = BrowserWindow.getAllWindows()[0];
    if (win) { if (win.isMinimized()) win.restore(); win.focus(); }
  });

  app.whenReady().then(async () => {
    if (await answers()) {
      return fail(`Something is already using port ${PORT}: probably RouterBro started from Terminal ` +
                  `or RouterBro.command. Quit that one, then open RouterBro again.`);
    }
    startBackend();
    if (!(await waitForBackend())) {
      if (!quitting) fail(`The RouterBro backend didn't start.\n\n${backendOutput.trim()}`);
      return;
    }
    openWindow();
    app.on("activate", () => { if (!BrowserWindow.getAllWindows().length) openWindow(); });
  });

  app.on("window-all-closed", () => app.quit());   // the backend goes with the window, on the Mac too
  app.on("will-quit", stopBackend);
}

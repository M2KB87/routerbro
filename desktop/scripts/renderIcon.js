// Draws build/icon.svg into build/icon.png (1024 px). electron-builder makes the Mac .icns and Windows .ico from it.
// Run with: npm run icon   (uses Electron's own renderer, so nothing else needs installing)

const { app, BrowserWindow } = require("electron");
const fs = require("fs");
const path = require("path");

const SIZE = 1024;
const buildDir = path.resolve(__dirname, "..", "build");
const svg = fs.readFileSync(path.join(buildDir, "icon.svg"), "utf8");
const page = `<html><body style="margin:0;background:transparent">${svg}</body></html>`;

app.disableHardwareAcceleration();
app.whenReady().then(async () => {
  const win = new BrowserWindow({
    width: SIZE, height: SIZE, show: false, frame: false, transparent: true, useContentSize: true,
    webPreferences: { offscreen: true },
  });
  await win.loadURL("data:text/html;charset=utf-8," + encodeURIComponent(page));
  await new Promise(r => setTimeout(r, 300));
  let image = await win.webContents.capturePage();
  if (image.getSize().width !== SIZE) image = image.resize({ width: SIZE, height: SIZE, quality: "best" });
  fs.writeFileSync(path.join(buildDir, "icon.png"), image.toPNG());
  console.log(`Wrote build/icon.png (${image.getSize().width}×${image.getSize().height})`);
  app.quit();
});

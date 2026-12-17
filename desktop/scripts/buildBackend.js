// Freezes the Python backend (main.py + routerbro/ + web/) with PyInstaller into backend-dist/routerbro-server/.
// PyInstaller can't cross-compile: run this on each platform you package for.

const { execFileSync } = require("child_process");
const path = require("path");

const root = path.resolve(__dirname, "..", "..");
const out = path.resolve(__dirname, "..", "backend-dist");
const work = path.join(out, "work");
const python = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
const sep = process.platform === "win32" ? ";" : ":";

execFileSync(python, [
  "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir",
  "--name", "routerbro-server",
  "--distpath", out, "--workpath", work, "--specpath", work,
  "--add-data", `${path.join(root, "web")}${sep}web`,
  path.join(root, "main.py"),
], { stdio: "inherit", cwd: root });

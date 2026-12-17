const { app, BrowserWindow, ipcMain, Menu, nativeImage, Notification, shell, Tray } = require("electron");
const path = require("path");
const fs = require("fs");
const http = require("http");
const https = require("https");
const os = require("os");
const { execFile, spawn } = require("child_process");

let tray = null;
let isQuitting = false;

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
}

function createTargetIcon() {
  const w = 32;
  const h = 32;
  const buf = Buffer.alloc(w * h * 4);
  for (let y = 0; y < h; y += 1) {
    for (let x = 0; x < w; x += 1) {
      const idx = (y * w + x) * 4;
      const inCorner =
        (x < 4 && y < 4 && (x - 4) ** 2 + (y - 4) ** 2 > 16) ||
        (x >= w - 4 && y < 4 && (x - (w - 5)) ** 2 + (y - 4) ** 2 > 16) ||
        (x < 4 && y >= h - 4 && (x - 4) ** 2 + (y - (h - 5)) ** 2 > 16) ||
        (x >= w - 4 && y >= h - 4 && (x - (w - 5)) ** 2 + (y - (h - 5)) ** 2 > 16);
      if (inCorner) {
        buf[idx + 3] = 0;
        continue;
      }
      const isTopBar = y >= 7 && y <= 11 && x >= 7 && x <= 24;
      const isStem = y >= 11 && y <= 25 && x >= 14 && x <= 17;
      if (isTopBar || isStem) {
        // #22C55E (BGRA)
        buf[idx] = 0x5e;
        buf[idx + 1] = 0xc5;
        buf[idx + 2] = 0x22;
        buf[idx + 3] = 0xff;
      } else {
        // #111114 (BGRA)
        buf[idx] = 0x14;
        buf[idx + 1] = 0x11;
        buf[idx + 2] = 0x11;
        buf[idx + 3] = 0xff;
      }
    }
  }
  return nativeImage.createFromBitmap(buf, { width: w, height: h });
}

function compareSemver(a, b) {
  const pa = String(a || "").replace(/^v/i, "").split(".").map(Number);
  const pb = String(b || "").replace(/^v/i, "").split(".").map(Number);
  for (let i = 0; i < Math.max(pa.length, pb.length); i += 1) {
    const va = pa[i] || 0;
    const vb = pb[i] || 0;
    if (va > vb) return 1;
    if (va < vb) return -1;
  }
  return 0;
}

function getBundledVersion() {
  try {
    return JSON.parse(fs.readFileSync(path.join(__dirname, "package.json"), "utf8")).version || "1.0.0";
  } catch {
    return "1.0.0";
  }
}

function isValidDistDir(dir) {
  try {
    const idx = path.join(dir, "index.html");
    const js = path.join(dir, "assets", "app.js");
    const css = path.join(dir, "assets", "app.css");
    if (!fs.existsSync(idx) || !fs.existsSync(js) || !fs.existsSync(css)) return false;
    return fs.statSync(idx).size > 100 && fs.statSync(js).size > 10000 && fs.statSync(css).size > 1000;
  } catch {
    return false;
  }
}

function getActiveDistInfo() {
  const bundledVer = getBundledVersion();
  const bundledIndex = path.join(__dirname, "dist", "index.html");
  const overrideDir = path.join(app.getPath("userData"), "ui-dist");
  const overrideIndex = path.join(overrideDir, "index.html");
  const verFile = path.join(overrideDir, "ui-version.json");
  try {
    if (isValidDistDir(overrideDir) && fs.existsSync(verFile)) {
      const ov = JSON.parse(fs.readFileSync(verFile, "utf8")).version || "0.0.0";
      if (compareSemver(ov, bundledVer) > 0) {
        return { indexPath: overrideIndex, version: ov, isOverride: true };
      }
      fs.rmSync(overrideDir, { recursive: true, force: true });
    } else if (fs.existsSync(overrideDir)) {
      fs.rmSync(overrideDir, { recursive: true, force: true });
    }
  } catch {
    // fallback to bundled
  }
  return { indexPath: bundledIndex, version: bundledVer, isOverride: false };
}

function downloadFile(url, dest, redirects = 5) {
  const httpDownload = () =>
    new Promise((resolve, reject) => {
      const mod = url.startsWith("https:") ? https : http;
      let settled = false;
      const done = (err) => {
        if (settled) return;
        settled = true;
        clearTimeout(overallTimer);
        if (err) reject(err);
        else resolve();
      };
      const overallTimer = setTimeout(() => {
        req.destroy(new Error("Таймаут скачивания обновления (60 сек)"));
      }, 60000);
      const req = mod.get(url, { headers: { "User-Agent": "FunPayTarget-Updater" }, timeout: 30000 }, (res) => {
        if (res.statusCode >= 300 && res.statusCode < 400 && res.headers.location && redirects > 0) {
          res.resume();
          clearTimeout(overallTimer);
          settled = true;
          return downloadFile(res.headers.location, dest, redirects - 1).then(resolve, reject);
        }
        if (res.statusCode !== 200) {
          res.resume();
          return done(new Error(`HTTP ${res.statusCode}`));
        }
        const out = fs.createWriteStream(dest);
        res.on("aborted", () => {
          out.destroy();
          done(new Error("Соединение при скачивании прервано сервером"));
        });
        res.on("error", (err) => {
          out.destroy();
          done(err);
        });
        res.pipe(out);
        out.on("finish", () => {
          out.close(() => {
            if (!res.complete) {
              done(new Error("Архив скачался не полностью"));
            } else {
              done();
            }
          });
        });
        out.on("error", done);
      });
      req.on("timeout", () => req.destroy(new Error("Таймаут сокета при скачивании")));
      req.on("error", done);
    });

  // На Windows/Linux curl значительно стабильнее Node https при chunked-ответе GitHub
  return new Promise((resolve, reject) => {
    execFile(
      "curl",
      ["-fsSL", "--connect-timeout", "15", "--max-time", "60", "--retry", "2", "-o", dest, url],
      { timeout: 65000, windowsHide: true },
      (err) => {
        if (!err && fs.existsSync(dest) && fs.statSync(dest).size > 1000) {
          return resolve();
        }
        httpDownload().then(resolve, reject);
      }
    );
  });
}

function runTarExtract(tgzPath, outDir) {
  return new Promise((resolve, reject) => {
    execFile("tar", ["-xzf", tgzPath, "-C", outDir], (err, _stdout, stderr) => {
      if (err) reject(new Error(stderr || err.message));
      else resolve();
    });
  });
}

const isDev = !app.isPackaged;
if (process.platform === "win32") {
  app.setAppUserModelId("com.funpay.target");
}

let mainWindow = null;
let localWorkerProc = null;
let localWorkerStatus = "stopped"; // stopped | starting | running | error
let localWorkerLogs = [];

function pushWorkerLog(line) {
  const text = String(line || "").trim();
  if (!text) return;
  localWorkerLogs.push(`[${new Date().toLocaleTimeString()}] ${text}`);
  if (localWorkerLogs.length > 200) {
    localWorkerLogs = localWorkerLogs.slice(-200);
  }
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send("worker:local-log", text);
  }
}

function setWorkerStatus(status, detail = "") {
  localWorkerStatus = status;
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send("worker:local-status", { status, detail });
  }
}

function checkLocalHealth(port = 8000) {
  return new Promise((resolve) => {
    const req = http.get(`http://127.0.0.1:${port}/health`, { timeout: 1500 }, (res) => {
      resolve(res.statusCode >= 200 && res.statusCode < 400);
    });
    req.on("error", () => resolve(false));
    req.on("timeout", () => {
      req.destroy();
      resolve(false);
    });
  });
}

function findWorkerPaths() {
  const candidates = [
    path.resolve(__dirname, "..", "worker"),
    path.resolve(process.resourcesPath || "", "worker"),
    path.resolve(app.getAppPath(), "..", "worker"),
  ];
  for (const dir of candidates) {
    if (fs.existsSync(path.join(dir, "app", "main.py"))) {
      const venvPy = path.join(dir, ".venv", "Scripts", "python.exe");
      const pythonBin = fs.existsSync(venvPy) ? venvPy : "python";
      return { workerDir: dir, pythonBin };
    }
  }
  return null;
}

async function startLocalWorker() {
  if (await checkLocalHealth(8000)) {
    setWorkerStatus("running", "http://127.0.0.1:8000");
    return { ok: true, url: "http://127.0.0.1:8000", alreadyRunning: true };
  }

  if (localWorkerProc && localWorkerStatus === "starting") {
    return { ok: true, url: "http://127.0.0.1:8000", starting: true };
  }

  const found = findWorkerPaths();
  if (!found) {
    const msg = "Папка worker не найдена рядом с приложением";
    setWorkerStatus("error", msg);
    return { ok: false, error: msg };
  }

  setWorkerStatus("starting", "Запуск локального сервера...");
  pushWorkerLog(`Starting local worker in ${found.workerDir}`);

  localWorkerProc = spawn(
    found.pythonBin,
    ["-m", "uvicorn", "app.main:socket_app", "--host", "127.0.0.1", "--port", "8000"],
    {
      cwd: found.workerDir,
      windowsHide: true,
      env: {
        ...process.env,
        PYTHONUNBUFFERED: "1",
        WORKER_KEY: "ft_local_dev_token",
        BILLING_ENABLED: "false",
      },
    }
  );

  localWorkerProc.stdout.on("data", (d) => pushWorkerLog(d.toString("utf8")));
  localWorkerProc.stderr.on("data", (d) => pushWorkerLog(d.toString("utf8")));
  localWorkerProc.on("exit", (code) => {
    pushWorkerLog(`Local worker exited with code ${code}`);
    localWorkerProc = null;
    setWorkerStatus("stopped", `Код выхода: ${code}`);
  });

  for (let i = 0; i < 30; i++) {
    if (await checkLocalHealth(8000)) {
      setWorkerStatus("running", "http://127.0.0.1:8000");
      return { ok: true, url: "http://127.0.0.1:8000" };
    }
    await new Promise((r) => setTimeout(r, 500));
  }

  const errMsg = "Локальный воркер не ответил на 127.0.0.1:8000";
  setWorkerStatus("error", errMsg);
  return { ok: false, error: errMsg };
}

function stopLocalWorker() {
  if (localWorkerProc) {
    try {
      localWorkerProc.kill();
    } catch {
      // ignore
    }
    localWorkerProc = null;
  }
  setWorkerStatus("stopped", "");
  return { ok: true };
}

function createWindow() {
  const appIcon = createTargetIcon();
  mainWindow = new BrowserWindow({
    width: 1320,
    height: 840,
    minWidth: 1024,
    minHeight: 680,
    backgroundColor: "#09090B",
    autoHideMenuBar: true,
    icon: appIcon,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      webSecurity: false,
    },
  });

  mainWindow.on("close", (e) => {
    if (!isQuitting) {
      e.preventDefault();
      mainWindow.hide();
    }
  });

  const { indexPath, isOverride } = getActiveDistInfo();
  const bundledIndex = path.join(__dirname, "dist", "index.html");
  if (isOverride) {
    mainWindow.webContents.once("did-fail-load", () => {
      try {
        fs.rmSync(path.join(app.getPath("userData"), "ui-dist"), { recursive: true, force: true });
      } catch {}
      if (mainWindow && !mainWindow.isDestroyed()) {
        mainWindow.loadFile(bundledIndex);
      }
    });
  }
  if (isDev) {
    const probe = http.get("http://localhost:5173", { timeout: 600 }, () => {
      mainWindow.loadURL("http://localhost:5173");
    });
    probe.on("error", () => {
      mainWindow.loadFile(indexPath);
    });
    probe.on("timeout", () => {
      probe.destroy();
      mainWindow.loadFile(indexPath);
    });
  } else {
    mainWindow.loadFile(indexPath);
  }
}

app.whenReady().then(() => {
  ipcMain.handle("worker:start-local", () => startLocalWorker());
  ipcMain.handle("worker:stop-local", () => stopLocalWorker());
  ipcMain.handle("worker:local-status", async () => ({
    status: (await checkLocalHealth(8000)) ? "running" : localWorkerStatus,
    logs: localWorkerLogs.slice(-80),
  }));
  ipcMain.handle("app:open-external", (_e, url) => {
    if (typeof url === "string" && /^https?:\/\//i.test(url)) {
      return shell.openExternal(url);
    }
    return false;
  });
  ipcMain.handle("app:get-ui-version", () => getActiveDistInfo().version);
  ipcMain.handle("app:update-ui", async () => {
    const tmpBase = fs.mkdtempSync(path.join(os.tmpdir(), "ft-ui-"));
    const tgzPath = path.join(tmpBase, "main.tar.gz");
    try {
      await downloadFile("https://github.com/amamaloy2010-lab/123/archive/refs/heads/main.tar.gz", tgzPath);
      await runTarExtract(tgzPath, tmpBase);
      const srcDist = path.join(tmpBase, "123-main", "desktop", "dist");
      const srcPkg = path.join(tmpBase, "123-main", "desktop", "package.json");
      if (!isValidDistDir(srcDist)) {
        return { ok: false, error: "В архиве GitHub неполный desktop/dist (проверьте наличие index.html, assets/app.js и assets/app.css)" };
      }
      const nextVer = fs.existsSync(srcPkg)
        ? JSON.parse(fs.readFileSync(srcPkg, "utf8")).version || getBundledVersion()
        : getBundledVersion();
      const overrideDir = path.join(app.getPath("userData"), "ui-dist");
      fs.rmSync(overrideDir, { recursive: true, force: true });
      fs.cpSync(srcDist, overrideDir, { recursive: true });
      fs.writeFileSync(path.join(overrideDir, "ui-version.json"), JSON.stringify({ version: nextVer }), "utf8");
      if (mainWindow && !mainWindow.isDestroyed()) {
        mainWindow.loadFile(path.join(overrideDir, "index.html"));
      }
      return { ok: true, version: nextVer };
    } catch (err) {
      return { ok: false, error: err?.message || "Ошибка обновления UI" };
    } finally {
      fs.rmSync(tmpBase, { recursive: true, force: true });
    }
  });
  ipcMain.handle("app:notify", (_e, { title, body, silent }) => {
    if (!Notification.isSupported()) {
      return { ok: false, error: "Системные уведомления не поддерживаются" };
    }
    try {
      const n = new Notification({
        title: title || "FunPay Target",
        body: body || "",
        silent: Boolean(silent),
      });
      n.show();
      return { ok: true };
    } catch (err) {
      return { ok: false, error: err?.message || "Ошибка показа уведомления" };
    }
  });

  createWindow();

  const showMainWindow = () => {
    if (!mainWindow || mainWindow.isDestroyed()) {
      createWindow();
      return;
    }
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.show();
    mainWindow.focus();
  };

  if (!tray) {
    tray = new Tray(createTargetIcon());
    tray.setToolTip("FunPay Target");
    tray.setContextMenu(
      Menu.buildFromTemplate([
        { label: "Открыть FunPay Target", click: showMainWindow },
        { type: "separator" },
        {
          label: "Выход",
          click: () => {
            isQuitting = true;
            stopLocalWorker();
            app.quit();
          },
        },
      ])
    );
    tray.on("click", showMainWindow);
    tray.on("double-click", showMainWindow);
  }

  app.on("second-instance", showMainWindow);

  app.on("activate", showMainWindow);
});

app.on("before-quit", () => {
  isQuitting = true;
  stopLocalWorker();
});

app.on("window-all-closed", () => {
  if (isQuitting) {
    stopLocalWorker();
    if (process.platform !== "darwin") {
      app.quit();
    }
  }
});

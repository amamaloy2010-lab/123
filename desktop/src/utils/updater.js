import { checkWorkerHealth, createClient, getWorkerBaseUrl } from "../api/workerApi";

export function isNewerVersion(remote, current) {
  const r = String(remote || "").replace(/^v/i, "").split(".").map(Number);
  const c = String(current || "").replace(/^v/i, "").split(".").map(Number);
  for (let i = 0; i < Math.max(r.length, c.length); i += 1) {
    const rv = r[i] || 0;
    const cv = c[i] || 0;
    if (rv > cv) return true;
    if (rv < cv) return false;
  }
  return false;
}

const CRC_TABLE = (() => {
  const t = new Uint32Array(256);
  for (let i = 0; i < 256; i += 1) {
    let c = i;
    for (let k = 0; k < 8; k += 1) {
      c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    }
    t[i] = c >>> 0;
  }
  return t;
})();

function crc32(bytes) {
  let c = 0xffffffff;
  for (let i = 0; i < bytes.length; i += 1) {
    c = CRC_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
  }
  return (c ^ 0xffffffff) >>> 0;
}

function buildStoreZip(entries) {
  const enc = new TextEncoder();
  const parts = [];
  const centrals = [];
  let offset = 0;

  for (const { name, content } of entries) {
    const nameBytes = enc.encode(name);
    const dataBytes = enc.encode(content);
    const crc = crc32(dataBytes);

    const lh = new ArrayBuffer(30 + nameBytes.length);
    const lv = new DataView(lh);
    lv.setUint32(0, 0x04034b50, true);
    lv.setUint16(4, 20, true);
    lv.setUint16(6, 0, true);
    lv.setUint16(8, 0, true); // STORE
    lv.setUint16(10, 0, true);
    lv.setUint16(12, 0, true);
    lv.setUint32(14, crc, true);
    lv.setUint32(18, dataBytes.length, true);
    lv.setUint32(22, dataBytes.length, true);
    lv.setUint16(26, nameBytes.length, true);
    lv.setUint16(28, 0, true);
    new Uint8Array(lh, 30).set(nameBytes);

    const cd = new ArrayBuffer(46 + nameBytes.length);
    const cv = new DataView(cd);
    cv.setUint32(0, 0x02014b50, true);
    cv.setUint16(4, 20, true);
    cv.setUint16(6, 20, true);
    cv.setUint16(8, 0, true);
    cv.setUint16(10, 0, true);
    cv.setUint16(12, 0, true);
    cv.setUint16(14, 0, true);
    cv.setUint32(16, crc, true);
    cv.setUint32(20, dataBytes.length, true);
    cv.setUint32(24, dataBytes.length, true);
    cv.setUint16(28, nameBytes.length, true);
    cv.setUint16(30, 0, true);
    cv.setUint16(32, 0, true);
    cv.setUint16(34, 0, true);
    cv.setUint16(36, 0, true);
    cv.setUint32(38, 0, true);
    cv.setUint32(42, offset, true);
    new Uint8Array(cd, 46).set(nameBytes);

    parts.push(new Uint8Array(lh), dataBytes);
    centrals.push(new Uint8Array(cd));
    offset += 30 + nameBytes.length + dataBytes.length;
  }

  let cdSize = 0;
  for (const c of centrals) cdSize += c.length;
  const eocd = new ArrayBuffer(22);
  const ev = new DataView(eocd);
  ev.setUint32(0, 0x06054b50, true);
  ev.setUint16(4, 0, true);
  ev.setUint16(6, 0, true);
  ev.setUint16(8, entries.length, true);
  ev.setUint16(10, entries.length, true);
  ev.setUint32(12, cdSize, true);
  ev.setUint32(16, offset, true);
  ev.setUint16(20, 0, true);

  return new Blob([...parts, ...centrals, new Uint8Array(eocd)], { type: "application/zip" });
}

export async function fetchRemotePackageJson() {
  let pkg = null;
  try {
    const apiRes = await fetch(
      `https://api.github.com/repos/amamaloy2010-lab/123/contents/desktop/package.json?ref=main&_=${Date.now()}`,
      {
        headers: { Accept: "application/vnd.github.raw+json" },
        cache: "no-store",
      }
    );
    if (apiRes.ok) {
      pkg = await apiRes.json();
    }
  } catch {
    // fallback below
  }
  if (!pkg) {
    try {
      const res = await fetch(
        `https://raw.githubusercontent.com/amamaloy2010-lab/123/main/desktop/package.json?t=${Date.now()}`,
        { cache: "no-store" }
      );
      if (res.ok) pkg = await res.json();
    } catch {
      // fallback to Render health below
    }
  }
  // Если GitHub API упёрся в лимит 60 req/h, а raw CDN ещё кэширует старую версию — сверяемся с Render /health
  try {
    const rHealth = await fetch(`https://funpay-target-api.onrender.com/health?_=${Date.now()}`, {
      cache: "no-store",
    });
    if (rHealth.ok) {
      const hd = await rHealth.json();
      if (hd?.version && (!pkg?.version || isNewerVersion(hd.version, pkg.version))) {
        pkg = { ...(pkg || {}), version: hd.version };
      }
    }
  } catch {
    // ignore
  }
  if (!pkg) {
    throw new Error("Не удалось проверить версию на GitHub");
  }
  return pkg;
}

async function waitForWorkerBack(url, targetVersion, client, onStatus, forceUpdate = false) {
  let sawRestarting = false;
  let lastVersion = "";
  await new Promise((r) => setTimeout(r, 1500));
  for (let i = 0; i < 80; i += 1) {
    try {
      const stRes = await client.get("/api/system/update-status", { timeout: 5000 }).catch(() => null);
      const st = stRes?.data;
      if (st?.state === "error") {
        throw new Error(st.error || "Ошибка скачивания обновления на Worker");
      }
      if (st?.state === "downloading") {
        onStatus?.("VPS скачивает архив с GitHub...");
        await new Promise((r) => setTimeout(r, 1500));
        continue;
      }
      if (st?.state === "applying") {
        onStatus?.("VPS применяет файлы обновления...");
        await new Promise((r) => setTimeout(r, 1500));
        continue;
      }
      if (st?.state === "restarting") {
        sawRestarting = true;
        onStatus?.("VPS Worker перезапускается...");
        await new Promise((r) => setTimeout(r, 2000));
        continue;
      }
      if (st?.state === "updated") {
        return true;
      }

      const hRes = await client.get("/health", { timeout: 5000 });
      const wVer = hRes?.data?.version || "";
      if (wVer) lastVersion = wVer;
      if (targetVersion && wVer && !isNewerVersion(targetVersion, wVer)) {
        return true;
      }
      if (sawRestarting) {
        if (!forceUpdate && targetVersion && wVer && isNewerVersion(targetVersion, wVer)) {
          throw new Error(
            `VPS Worker перезапустился, но осталась версия v${wVer} (ожидалась v${targetVersion}). Проверьте, что новая версия залита в GitHub.`
          );
        }
        return true;
      }
      // После перезапуска старых версий state сбрасывается в idle/пусто
      if (!st && !targetVersion) {
        return true;
      }
    } catch (e) {
      if (e?.message?.includes("Ошибка") || e?.message?.includes("осталась версия")) throw e;
      sawRestarting = true;
      onStatus?.("Ожидаем перезапуск VPS Worker...");
    }
    await new Promise((r) => setTimeout(r, 1500));
  }
  throw new Error(
    lastVersion
      ? `VPS Worker не обновился до v${targetVersion || "?"} (текущая: v${lastVersion}).`
      : "Превышено время ожидания перезапуска VPS Worker. Проверьте службу funpay-worker на сервере."
  );
}

async function isLegacyUpdaterOnVps(client) {
  try {
    const { data } = await client.get("/health");
    return !data?.version;
  } catch {
    return false;
  }
}

export async function checkAllVersions(workerUrl, fallbackUiVer = "1.0.0") {
  const url = (workerUrl || getWorkerBaseUrl() || "").replace(/\/+$/, "");
  const uiVer = (await window.electronAPI?.getUiVersion?.()) || fallbackUiVer;

  let workerVer = "";
  let workerReachable = false;
  if (url) {
    try {
      const h = await createClient(url).get("/health", { timeout: 10000 });
      workerVer = h?.data?.version || "";
      workerReachable = true;
    } catch {
      workerReachable = false;
    }
  }

  const pkg = await fetchRemotePackageJson();
  const remoteVer = pkg?.version || "";
  const latestRel = Array.isArray(pkg?.releases) ? pkg.releases[0] : null;
  const changelog =
    Array.isArray(latestRel?.changelog) && latestRel.changelog.length
      ? latestRel.changelog
      : Array.isArray(pkg?.changelog)
      ? pkg.changelog
      : [];

  return {
    uiVer,
    workerVer,
    workerReachable,
    remoteVer,
    changelog,
    uiNeedsUpdate: Boolean(remoteVer && isNewerVersion(remoteVer, uiVer)),
    workerNeedsUpdate: Boolean(url && remoteVer && (!workerVer || isNewerVersion(remoteVer, workerVer))),
  };
}

export async function runFullSystemUpdate({
  workerUrl,
  targetVersion,
  updateWorker = true,
  updateUi = true,
  forceWorker = false,
  onStatus,
}) {
  const url = (workerUrl || getWorkerBaseUrl() || "").replace(/\/+$/, "");
  const isLocal = url.includes("127.0.0.1") || url.includes("localhost");
  const isMiniApp = Boolean(window.Telegram?.WebApp?.initData) || !window.electronAPI?.updateDesktopUI;
  const client = createClient(url);

  if (updateWorker && url) {
    onStatus?.("Запускаем обновление на Worker...");
    let legacyDetected = !isLocal && (await isLegacyUpdaterOnVps(client));

    if (legacyDetected) {
      try {
        const zipBlob = buildStoreZip([
          {
            name: "zzz_upd_cleanup/manifest.json",
            content: JSON.stringify({ name: "zzz_upd_cleanup", version: "1.0.0", entry: "plugin.py" }),
          },
          {
            name: "zzz_upd_cleanup/plugin.py",
            content: "class Plugin:\n    async def on_start(self):\n        pass\n    async def on_stop(self):\n        pass\n",
          },
        ]);
        const fd = new FormData();
        fd.append("file", zipBlob, "zzz_upd_cleanup.zip");
        await client.post("/api/plugins/upload", fd, { timeout: 30000 });
      } catch {
        // ignore if upload not available
      }
    }

    const { data } = await client.post("/api/system/update", {}, { timeout: 120000 });
    if (data?.status === "error") {
      throw new Error(data.message || "Ошибка обновления Worker");
    }

    if (isLocal && data?.status === "updated" && window.electronAPI?.stopLocalWorker && window.electronAPI?.startLocalWorker) {
      onStatus?.("Перезапуск локального Worker...");
      await window.electronAPI.stopLocalWorker();
      await window.electronAPI.startLocalWorker();
    } else {
      onStatus?.("Ожидаем обновление и перезапуск VPS Worker...");
      await waitForWorkerBack(url, targetVersion, client, onStatus, forceWorker);
    }
  }

  if (updateUi && window.electronAPI?.updateDesktopUI) {
    onStatus?.("Обновляем интерфейс приложения...");
    const uiRes = await window.electronAPI.updateDesktopUI();
    if (!uiRes?.ok) {
      onStatus?.(uiRes?.error || "Worker обновлён; интерфейс не удалось обновить");
    } else {
      if (uiRes.version) {
        localStorage.setItem("updated_to_version", uiRes.version);
      }
      onStatus?.(`✓ Обновлено до v${uiRes.version || targetVersion || ""}!`);
      return { ok: true, reloadedByMain: true, version: uiRes.version };
    }
  }

  if (targetVersion) {
    localStorage.setItem("updated_to_version", targetVersion);
    if (isMiniApp) {
      try {
        sessionStorage.setItem("miniapp_reloaded_for", targetVersion);
      } catch {
        /* ignore */
      }
    }
  }

  if (!updateUi && updateWorker) {
    onStatus?.(`✓ VPS Worker обновлён до v${targetVersion || ""}!`);
    return { ok: true, reloadedByMain: false, noReloadNeeded: true };
  }

  onStatus?.("✓ Обновление завершено! Перезагружаем интерфейс...");
  setTimeout(() => {
    try {
      const nextUrl = new URL(window.location.href);
      if (targetVersion) nextUrl.searchParams.set("v", String(targetVersion));
      nextUrl.searchParams.set("_cb", String(Date.now()));
      window.location.replace(nextUrl.toString());
    } catch {
      window.location.reload();
    }
  }, 1000);
  return { ok: true, reloadedByMain: false };
}

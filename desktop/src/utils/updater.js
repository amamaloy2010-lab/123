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

export async function runFullSystemUpdate({ workerUrl, targetVersion, onStatus }) {
  const url = (workerUrl || getWorkerBaseUrl() || "").replace(/\/+$/, "");
  const isLocal = url.includes("127.0.0.1") || url.includes("localhost");

  onStatus?.("Скачиваем обновление на Worker...");
  const { data } = await createClient().post("/api/system/update");

  if (isLocal && data?.status === "updated" && window.electronAPI?.stopLocalWorker && window.electronAPI?.startLocalWorker) {
    onStatus?.("Перезапуск локального Worker...");
    await window.electronAPI.stopLocalWorker();
    await window.electronAPI.startLocalWorker();
  } else {
    onStatus?.("Ожидаем перезапуск VPS Worker...");
    await new Promise((r) => setTimeout(r, 3500));
    for (let i = 0; i < 20; i += 1) {
      try {
        await checkWorkerHealth(url);
        break;
      } catch {
        await new Promise((r) => setTimeout(r, 1500));
      }
    }
  }

  if (window.electronAPI?.updateDesktopUI) {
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
  }
  onStatus?.("✓ Worker обновлён! Перезагрузка...");
  setTimeout(() => window.location.reload(), 1200);
  return { ok: true, reloadedByMain: false };
}

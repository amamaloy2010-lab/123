import { useEffect, useState } from "react";
import appPkg from "../../../package.json";
import { checkWorkerHealth } from "../../api/workerApi";
import { usePulse } from "../../context/PulseContext";
import { isNewerVersion, runFullSystemUpdate } from "../../utils/updater";

export default function UpdatesTab() {
  const { workerUrl, appPrefs, updateAppPrefs } = usePulse();
  const [autoUpdate, setAutoUpdate] = useState(appPrefs.autoUpdate ?? true);
  const [scheduledOnly, setScheduledOnly] = useState(appPrefs.scheduledUpdateOnly ?? false);
  const [statusText, setStatusText] = useState("");
  const [checking, setChecking] = useState(false);
  const [updateInfo, setUpdateInfo] = useState(null);
  const [modalOpen, setModalOpen] = useState(false);

  const APP_VERSION = appPkg.version || "1.0.0";
  const [curUiVersion, setCurUiVersion] = useState(APP_VERSION);
  const [workerOutdated, setWorkerOutdated] = useState(false);
  const [workerVerLabel, setWorkerVerLabel] = useState("");
  const isLocal = workerUrl.includes("127.0.0.1") || workerUrl.includes("localhost");

  useEffect(() => {
    window.electronAPI?.getUiVersion?.().then((v) => {
      if (v) setCurUiVersion(v);
    });
    (async () => {
      try {
        const { createClient } = await import("../../api/workerApi");
        const hRes = await createClient().get("/health");
        const wVer = hRes?.data?.version || "";
        setWorkerVerLabel(wVer);
        const ghRes = await fetch(
          `https://raw.githubusercontent.com/amamaloy2010-lab/123/main/desktop/package.json?t=${Date.now()}`
        );
        if (ghRes.ok) {
          const pkg = await ghRes.json();
          if (pkg?.version && (!wVer || isNewerVersion(pkg.version, wVer))) {
            setWorkerOutdated(true);
          }
        }
      } catch {
        // ignore
      }
    })();
  }, [workerUrl]);

  const checkUpdatesNow = async () => {
    setChecking(true);
    setStatusText("Проверка обновлений...");
    try {
      const activeVer = (await window.electronAPI?.getUiVersion?.()) || curUiVersion;
      setCurUiVersion(activeVer);
      await checkWorkerHealth(workerUrl);
      const res = await fetch(
        `https://raw.githubusercontent.com/amamaloy2010-lab/123/main/desktop/package.json?t=${Date.now()}`
      );
      if (res.ok) {
        const pkg = await res.json();
        if (pkg?.version && isNewerVersion(pkg.version, activeVer)) {
          setUpdateInfo({
            version: pkg.version,
            changelog: Array.isArray(pkg.changelog) ? pkg.changelog : [],
          });
          setModalOpen(true);
          setStatusText(`Доступна новая версия v${pkg.version}. Нажмите «Обновить Worker».`);
          return;
        }
      }
      setUpdateInfo(null);
      setStatusText("Установлена актуальная стабильная версия.");
    } catch {
      setStatusText("Не удалось проверить обновления.");
    } finally {
      setChecking(false);
    }
  };

  const updateRemoteWorker = async () => {
    setChecking(true);
    try {
      await runFullSystemUpdate({
        workerUrl,
        targetVersion: updateInfo?.version,
        onStatus: setStatusText,
      });
    } catch (e) {
      setStatusText(e?.response?.data?.detail || e?.message || "Не удалось обновить Worker");
    } finally {
      setChecking(false);
    }
  };

  const restartLocalWorker = async () => {
    if (!window.electronAPI?.stopLocalWorker || !window.electronAPI?.startLocalWorker) return;
    setStatusText("Перезапуск локального воркера...");
    await window.electronAPI.stopLocalWorker();
    const res = await window.electronAPI.startLocalWorker();
    setStatusText(res?.ok ? "Локальный Worker перезапущен!" : res?.error || "Ошибка перезапуска");
  };

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-base font-bold text-white">Обновления</h2>
        <p className="text-xs text-zinc-400">Управление стабильными релизами и автообновлением Target.</p>
      </div>

      <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 flex items-center justify-between gap-4">
        <div>
          <div className="text-xs font-semibold text-white">Target Desktop</div>
          <div className="text-[11px] text-zinc-400">Приложение на этом компьютере • Установлена v{curUiVersion}</div>
        </div>
        <button
          type="button"
          disabled={checking}
          onClick={checkUpdatesNow}
          className="px-3.5 py-2 rounded-xl bg-[#18181D] border border-[#27272E] text-xs text-white hover:bg-[#22222A]"
        >
          {checking ? "Проверка..." : "↻ Проверить обновления"}
        </button>
      </div>

      <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 flex items-center justify-between gap-4">
        <div>
          <div className="text-xs font-semibold text-white">{isLocal ? "Локальный Worker" : "VPS Worker"}</div>
          <div className="text-[11px] text-zinc-400">{workerUrl}</div>
        </div>
        <div className="flex items-center gap-2">
          <span
            className={`px-2.5 py-1 rounded-lg border text-[11px] ${
              updateInfo || workerOutdated
                ? "bg-amber-500/10 border-amber-500/30 text-amber-300"
                : "bg-[#13251B] border-[#1F3D2B] text-[#22C55E]"
            }`}
          >
            {updateInfo
              ? `Доступна v${updateInfo.version}`
              : workerOutdated
              ? `Требуется обновление${workerVerLabel ? ` (v${workerVerLabel})` : ""}`
              : `Актуален${workerVerLabel ? ` v${workerVerLabel}` : ""}`}
          </span>
          <button
            type="button"
            disabled={checking}
            onClick={updateRemoteWorker}
            className="px-3 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 disabled:opacity-60"
          >
            ↻ Обновить Worker
          </button>
          {isLocal && (
            <button
              type="button"
              onClick={restartLocalWorker}
              className="px-3 py-1.5 rounded-xl bg-[#18181D] border border-[#27272E] text-xs text-white hover:bg-[#22222A]"
            >
              Перезапустить Worker
            </button>
          )}
        </div>
      </div>

      <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
        <div className="text-xs font-semibold text-white">📅 Автообновления Worker</div>
        <div className="flex items-center justify-between py-2 border-t border-[#1A1A20]">
          <span className="text-xs text-zinc-200">Автоматически устанавливать обновления</span>
          <button
            type="button"
            onClick={() => setAutoUpdate((v) => !v)}
            className={`w-10 h-5 rounded-full transition relative ${autoUpdate ? "bg-[#22C55E]" : "bg-zinc-700"}`}
          >
            <span className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition ${autoUpdate ? "left-5" : "left-0.5"}`} />
          </button>
        </div>
        <div className="flex items-center justify-between py-2 border-t border-[#1A1A20]">
          <span className="text-xs text-zinc-200">Только в ночное время (02:00 – 05:00 UTC)</span>
          <button
            type="button"
            onClick={() => setScheduledOnly((v) => !v)}
            className={`w-10 h-5 rounded-full transition relative ${scheduledOnly ? "bg-[#22C55E]" : "bg-zinc-700"}`}
          >
            <span className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition ${scheduledOnly ? "left-5" : "left-0.5"}`} />
          </button>
        </div>
        <div className="flex items-center justify-between pt-2">
          <span className="text-xs text-[#22C55E]">{statusText}</span>
          <button
            type="button"
            onClick={() => {
              updateAppPrefs({ autoUpdate, scheduledUpdateOnly: scheduledOnly });
              setStatusText("Настройки автообновления сохранены");
              setTimeout(() => setStatusText(""), 2500);
            }}
            className="px-4 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200"
          >
            Сохранить
          </button>
        </div>
      </div>
      {modalOpen && updateInfo && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="w-full max-w-md bg-[#111114] border border-[#27272A] rounded-2xl p-6 space-y-4 shadow-2xl">
            <div className="flex items-start justify-between gap-3">
              <div>
                <div className="text-base font-semibold text-white">🚀 Доступно обновление • v{updateInfo.version}</div>
                <div className="text-xs text-zinc-400 mt-0.5">Текущая версия: v{curUiVersion}</div>
              </div>
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="w-7 h-7 rounded-lg text-zinc-400 hover:text-white hover:bg-[#1C1C22] flex items-center justify-center text-xs"
              >
                ✕
              </button>
            </div>
            <div className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3.5 space-y-1.5">
              <div className="text-xs font-medium text-zinc-300">Что нового:</div>
              {updateInfo.changelog?.length > 0 ? (
                <ul className="space-y-1 text-xs text-zinc-400 list-disc list-inside">
                  {updateInfo.changelog.map((note, idx) => (
                    <li key={idx}>{note}</li>
                  ))}
                </ul>
              ) : (
                <div className="text-xs text-zinc-400">Исправления ошибок и улучшения стабильности.</div>
              )}
            </div>
            <div className="flex items-center justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="px-3.5 py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-zinc-300 hover:text-white transition"
              >
                Позже
              </button>
              <button
                type="button"
                disabled={checking}
                onClick={async () => {
                  setModalOpen(false);
                  await updateRemoteWorker();
                }}
                className="px-4 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 transition disabled:opacity-60"
              >
                Обновить сейчас
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

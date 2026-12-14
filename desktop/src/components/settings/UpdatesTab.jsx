import { useEffect, useState } from "react";
import appPkg from "../../../package.json";
import { formatWorkerError } from "../../api/workerApi";
import { usePulse } from "../../context/PulseContext";
import { checkAllVersions, runFullSystemUpdate } from "../../utils/updater";

export default function UpdatesTab() {
  const { workerUrl, appPrefs, updateAppPrefs } = usePulse();
  const [autoUpdate, setAutoUpdate] = useState(appPrefs.autoUpdate ?? true);
  const [scheduledOnly, setScheduledOnly] = useState(appPrefs.scheduledUpdateOnly ?? false);
  const [statusText, setStatusText] = useState("");
  const [busy, setBusy] = useState(false);
  const [verInfo, setVerInfo] = useState({
    uiVer: appPkg.version || "1.0.0",
    workerVer: "",
    workerReachable: true,
    remoteVer: "",
    changelog: [],
    uiNeedsUpdate: false,
    workerNeedsUpdate: false,
  });
  const [modalOpen, setModalOpen] = useState(false);

  const isLocal = workerUrl.includes("127.0.0.1") || workerUrl.includes("localhost");
  const hasAnyUpdate = verInfo.uiNeedsUpdate || verInfo.workerNeedsUpdate;

  const refreshVersions = async () => {
    const info = await checkAllVersions(workerUrl, appPkg.version || "1.0.0");
    setVerInfo(info);
    return info;
  };

  useEffect(() => {
    refreshVersions().catch(() => {});
  }, [workerUrl]);

  const handleUnifiedCheckOrUpdate = async () => {
    setBusy(true);
    setStatusText("Проверяем версии Desktop, Worker и GitHub...");
    try {
      const info = await refreshVersions();
      if (info.uiNeedsUpdate || info.workerNeedsUpdate) {
        setStatusText(`Найдено обновление v${info.remoteVer}`);
        setModalOpen(true);
      } else {
        setStatusText(
          `✓ Всё актуально: Desktop v${info.uiVer}, Worker ${info.workerVer ? `v${info.workerVer}` : "подключён"}`
        );
      }
    } catch (e) {
      setStatusText(formatWorkerError(e, "Не удалось проверить обновления"));
    } finally {
      setBusy(false);
    }
  };

  const applySystemUpdate = async ({ forceAll = false } = {}) => {
    setBusy(true);
    setModalOpen(false);
    try {
      const isWeb = !window.electronAPI?.updateDesktopUI;
      const updateWorker =
        forceAll ||
        verInfo.workerNeedsUpdate ||
        !verInfo.workerVer;
      const updateUi = forceAll || verInfo.uiNeedsUpdate;

      if (isWeb && !updateWorker && verInfo.uiNeedsUpdate) {
        try {
          const alreadyReloaded = sessionStorage.getItem("miniapp_reloaded_for") === verInfo.remoteVer;
          if (alreadyReloaded) {
            setStatusText(
              `VPS Worker уже обновлён (v${verInfo.workerVer}). Интерфейс Mini App (v${verInfo.remoteVer}) появится после деплоя сервера Render.`
            );
            return;
          }
        } catch {
          /* ignore */
        }
      }

      await runFullSystemUpdate({
        workerUrl,
        targetVersion: verInfo.remoteVer,
        updateWorker,
        updateUi,
        forceWorker: forceAll,
        onStatus: setStatusText,
      });
      await refreshVersions().catch(() => {});
    } catch (e) {
      setStatusText(formatWorkerError(e, "Не удалось установить обновление"));
    } finally {
      setBusy(false);
    }
  };

  const restartLocalWorker = async () => {
    if (!window.electronAPI?.stopLocalWorker || !window.electronAPI?.startLocalWorker) return;
    setBusy(true);
    setStatusText("Перезапуск локального воркера...");
    try {
      await window.electronAPI.stopLocalWorker();
      const res = await window.electronAPI.startLocalWorker();
      setStatusText(res?.ok ? "Локальный Worker перезапущен!" : res?.error || "Ошибка перезапуска");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-base font-bold text-white">Обновления</h2>
        <p className="text-xs text-zinc-400">
          Единое обновление интерфейса и {isLocal ? "локального" : "VPS"} Worker по одной кнопке.
        </p>
      </div>

      {/* Единая карточка проверки и обновления */}
      <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-sm font-semibold text-white">Система Target</div>
            <div className="text-xs text-zinc-400 mt-0.5">
              {hasAnyUpdate
                ? `Доступна новая версия v${verInfo.remoteVer} — обновим нужные файлы автоматически`
                : verInfo.remoteVer
                ? `Установлена актуальная версия (GitHub: v${verInfo.remoteVer})`
                : "Нажмите кнопку справа, чтобы проверить и обновить все компоненты"}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {hasAnyUpdate ? (
              <button
                type="button"
                disabled={busy}
                onClick={() => applySystemUpdate({ forceAll: false })}
                className="px-4 py-2 rounded-xl bg-[#22C55E] text-black text-xs font-semibold hover:brightness-110 disabled:opacity-60"
              >
                {busy ? "Обновление..." : `⬇️ Обновить всё до v${verInfo.remoteVer}`}
              </button>
            ) : (
              <button
                type="button"
                disabled={busy}
                onClick={handleUnifiedCheckOrUpdate}
                className="px-4 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 disabled:opacity-60"
              >
                {busy ? "Проверка..." : "🔄 Проверить и обновить"}
              </button>
            )}

            <button
              type="button"
              disabled={busy}
              onClick={() => applySystemUpdate({ forceAll: true })}
              title="Принудительно скачать актуальный код на Worker и в интерфейс"
              className="px-3 py-2 rounded-xl bg-[#18181D] border border-[#27272E] text-xs text-zinc-300 hover:text-white disabled:opacity-60"
            >
              Переустановить
            </button>

            {isLocal && (
              <button
                type="button"
                disabled={busy}
                onClick={restartLocalWorker}
                className="px-3 py-2 rounded-xl bg-[#18181D] border border-[#27272E] text-xs text-zinc-300 hover:text-white disabled:opacity-60"
              >
                Перезапустить Worker
              </button>
            )}
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-2 border-t border-[#1A1A20]">
          <div className="rounded-xl bg-[#0C0C0E] border border-[#1F1F24] px-3.5 py-2.5 flex items-center justify-between gap-2">
            <div>
              <div className="text-xs font-medium text-white">Target Desktop (UI)</div>
              <div className="text-[11px] text-zinc-500">Интерфейс на этом ПК</div>
            </div>
            <span
              className={`px-2 py-0.5 rounded-lg border text-[11px] ${
                verInfo.uiNeedsUpdate
                  ? "bg-amber-500/10 border-amber-500/30 text-amber-300"
                  : "bg-[#13251B] border-[#1F3D2B] text-[#22C55E]"
              }`}
            >
              v{verInfo.uiVer}
              {verInfo.uiNeedsUpdate ? ` → v${verInfo.remoteVer}` : ""}
            </span>
          </div>

          <div className="rounded-xl bg-[#0C0C0E] border border-[#1F1F24] px-3.5 py-2.5 flex items-center justify-between gap-2">
            <div className="min-w-0">
              <div className="text-xs font-medium text-white">{isLocal ? "Локальный Worker" : "VPS Worker"}</div>
              <div className="text-[11px] text-zinc-500 truncate">{workerUrl || "Не подключён"}</div>
            </div>
            <span
              className={`px-2 py-0.5 rounded-lg border text-[11px] shrink-0 ${
                !verInfo.workerReachable
                  ? "bg-rose-500/10 border-rose-500/30 text-rose-300"
                  : verInfo.workerNeedsUpdate
                  ? "bg-amber-500/10 border-amber-500/30 text-amber-300"
                  : "bg-[#13251B] border-[#1F3D2B] text-[#22C55E]"
              }`}
            >
              {!verInfo.workerReachable
                ? "нет связи"
                : verInfo.workerVer
                ? `v${verInfo.workerVer}`
                : "неизвестно"}
              {verInfo.workerReachable && verInfo.workerNeedsUpdate && verInfo.remoteVer ? ` → v${verInfo.remoteVer}` : ""}
            </span>
          </div>
        </div>

        {statusText && (
          <div className="text-xs text-[#22C55E] pt-1">{statusText}</div>
        )}
      </div>

      {/* Настройки автообновлений */}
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
        <div className={`flex items-center justify-between py-2 border-t border-[#1A1A20] ${!autoUpdate ? "opacity-55" : ""}`}>
          <span className="text-xs text-zinc-200">Только в ночное время (02:00 – 05:00 UTC)</span>
          <button
            type="button"
            disabled={!autoUpdate}
            onClick={() => {
              if (autoUpdate) setScheduledOnly((v) => !v);
            }}
            className={`w-10 h-5 rounded-full transition relative ${
              scheduledOnly ? "bg-[#22C55E]" : "bg-zinc-700"
            } ${!autoUpdate ? "opacity-40 cursor-not-allowed" : ""}`}
          >
            <span
              className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition ${
                scheduledOnly ? "left-5" : "left-0.5"
              }`}
            />
          </button>
        </div>
        <div className="flex items-center justify-end pt-2">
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

      {modalOpen && verInfo.remoteVer && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="w-full max-w-md bg-[#111114] border border-[#27272A] rounded-2xl p-6 space-y-4 shadow-2xl">
            <div className="flex items-start justify-between gap-3">
              <div>
                <div className="text-base font-semibold text-white">🚀 Доступно обновление • v{verInfo.remoteVer}</div>
                <div className="text-xs text-zinc-400 mt-0.5">
                  Desktop: v{verInfo.uiVer} · Worker: {verInfo.workerVer ? `v${verInfo.workerVer}` : "неизвестно"}
                </div>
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
              {verInfo.changelog?.length > 0 ? (
                <ul className="space-y-1 text-xs text-zinc-400 list-disc list-inside">
                  {verInfo.changelog.map((note, idx) => (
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
                disabled={busy}
                onClick={() => applySystemUpdate({ forceAll: false })}
                className="px-4 py-2 rounded-xl bg-[#22C55E] text-black text-xs font-semibold hover:brightness-110 transition disabled:opacity-60"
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

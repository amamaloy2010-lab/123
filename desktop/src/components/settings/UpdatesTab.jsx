import { useState } from "react";
import { checkWorkerHealth } from "../../api/workerApi";
import { usePulse } from "../../context/PulseContext";

export default function UpdatesTab() {
  const { workerUrl, appPrefs, updateAppPrefs } = usePulse();
  const [autoUpdate, setAutoUpdate] = useState(appPrefs.autoUpdate ?? true);
  const [scheduledOnly, setScheduledOnly] = useState(appPrefs.scheduledUpdateOnly ?? false);
  const [statusText, setStatusText] = useState("");
  const [checking, setChecking] = useState(false);

  const isLocal = workerUrl.includes("127.0.0.1") || workerUrl.includes("localhost");

  const checkUpdatesNow = async () => {
    setChecking(true);
    setStatusText("Проверка обновлений...");
    try {
      await checkWorkerHealth(workerUrl);
      const res = await fetch(
        `https://raw.githubusercontent.com/amamaloy2010-lab/123/main/desktop/package.json?t=${Date.now()}`
      );
      if (res.ok) {
        const pkg = await res.json();
        if (pkg?.version && pkg.version !== "1.0.0") {
          setStatusText(`Доступна новая версия v${pkg.version}. Нажмите «Обновить Worker».`);
          return;
        }
      }
      setStatusText("Установлена актуальная стабильная версия.");
    } catch {
      setStatusText("Не удалось проверить обновления.");
    } finally {
      setChecking(false);
    }
  };

  const updateRemoteWorker = async () => {
    setChecking(true);
    setStatusText("Обновление VPS Worker с GitHub...");
    try {
      const { createClient } = await import("../../api/workerApi");
      const { data } = await createClient().post("/api/system/update");
      setStatusText(data?.message || "Обновление запущено, воркер перезапускается...");
    } catch (e) {
      setStatusText(e?.response?.data?.detail || "Не удалось обновить VPS Worker");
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
          <div className="text-[11px] text-zinc-400">Приложение на этом компьютере • Установлена v1.0.0</div>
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
          <span className="px-2.5 py-1 rounded-lg bg-[#13251B] border border-[#1F3D2B] text-[11px] text-[#22C55E]">
            Актуален
          </span>
          {!isLocal && (
            <button
              type="button"
              disabled={checking}
              onClick={updateRemoteWorker}
              className="px-3 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 disabled:opacity-60"
            >
              ↻ Обновить Worker
            </button>
          )}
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
    </div>
  );
}

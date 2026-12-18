import { useEffect, useRef, useState } from "react";
import {
  discoverAllLots,
  formatWorkerError,
  getLots,
  getLotsDiscoverStatus,
  importLotSource,
} from "../../api/workerApi";
import { usePulse } from "../../context/PulseContext";

export function mergeAvailableLots(stateLots, globalLots) {
  const byId = new Map();
  for (const l of Array.isArray(stateLots) ? stateLots : []) {
    if (!l || !l.id) continue;
    byId.set(String(l.id), {
      ...l,
      id: String(l.id),
      title: String(l.title || l.description || `Лот #${l.id}`),
    });
  }
  for (const l of Array.isArray(globalLots) ? globalLots : []) {
    if (!l || !l.id) continue;
    const id = String(l.id);
    const prev = byId.get(id) || {};
    byId.set(id, {
      ...prev,
      ...l,
      id,
      title: String(l.description || l.title || prev.title || `Лот #${id}`),
      subcategory: String(l.subcategory || prev.subcategory || ""),
      price: Number(l.price ?? prev.price ?? 0),
      active: l.active !== undefined ? Boolean(l.active) : Boolean(prev.active),
    });
  }
  return Array.from(byId.values());
}

export default function FunPayLotDiscoveryBar({ compact = false, onLotsUpdated, onNotify }) {
  const { setLotsData } = usePulse();
  const [discoverStatus, setDiscoverStatus] = useState(null);
  const [importOpen, setImportOpen] = useState(false);
  const [importInput, setImportInput] = useState("");
  const [importing, setImporting] = useState(false);
  const [statusMsg, setStatusMsg] = useState("");
  const wasRunningRef = useRef(false);

  const syncLotsCache = async () => {
    try {
      const fresh = await getLots(false);
      if (fresh && Array.isArray(fresh.lots)) {
        setLotsData?.(fresh);
      }
    } catch {}
  };

  useEffect(() => {
    let alive = true;
    const poll = async () => {
      try {
        const st = await getLotsDiscoverStatus();
        if (!alive) return;
        setDiscoverStatus(st);
        if (st?.running) {
          wasRunningRef.current = true;
        } else if (wasRunningRef.current) {
          wasRunningRef.current = false;
          await syncLotsCache();
          await onLotsUpdated?.(st?.message || "Глубокий поиск лотов завершён");
        }
      } catch {}
    };
    poll();
    const timer = setInterval(poll, discoverStatus?.running ? 1300 : 8000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [discoverStatus?.running]);

  const handleStartDiscover = async () => {
    try {
      const st = await discoverAllLots("all", false, false);
      setDiscoverStatus(st);
      setStatusMsg("");
      onNotify?.("Запущен глубокий поиск всех лотов (включая выключенные и старые категории)...", "info");
    } catch (e) {
      const msg = formatWorkerError(e, "Не удалось запустить глубокий поиск лотов");
      setStatusMsg(msg);
      onNotify?.(msg, "error");
    }
  };

  const handleStopDiscover = async () => {
    try {
      const st = await discoverAllLots("all", false, true);
      setDiscoverStatus(st);
    } catch {}
  };

  const handleImport = async () => {
    if (!importInput.trim()) return;
    setImporting(true);
    setStatusMsg("");
    try {
      const res = await importLotSource(importInput.trim());
      if (Array.isArray(res?.lots)) {
        setLotsData?.((prev) => ({
          ...(prev || {}),
          total_lots_count: res.total_lots_count ?? res.lots.length,
          active_lots_count: res.lots.filter((l) => l.active).length,
          lots: res.lots,
        }));
      } else {
        await syncLotsCache();
      }
      const msg = res?.message || `Добавлено лотов: ${res?.added_lots_count ?? 0}`;
      setStatusMsg(msg);
      onNotify?.(msg, (res?.added_lots_count || 0) > 0 ? "success" : "info");
      await onLotsUpdated?.(msg);
      if ((res?.added_lots_count || 0) > 0) {
        setImportInput("");
      }
    } catch (e) {
      const msg = formatWorkerError(e, "Не удалось найти лоты по ссылке/категории");
      setStatusMsg(msg);
      onNotify?.(msg, "error");
    } finally {
      setImporting(false);
    }
  };

  const running = Boolean(discoverStatus?.running);
  const checked = Number(discoverStatus?.checked_subcats || 0);
  const total = Number(discoverStatus?.total_subcats || 0);
  const foundLots = Number(discoverStatus?.total_lots || 0);
  const pct = total > 0 ? Math.min(100, Math.round((checked / total) * 100)) : 0;

  return (
    <div className={compact ? "space-y-2" : "space-y-2.5"}>
      <div className="flex flex-wrap items-center gap-2">
        {!running ? (
          <button
            type="button"
            onClick={handleStartDiscover}
            className="px-2.5 py-1.5 rounded-xl bg-[#13251B] border border-[#22C55E]/40 text-[11px] font-medium text-[#22C55E] hover:bg-[#193525] transition"
            title="Сканирует все категории FunPay (включая Telegram, выключенные и скрытые лоты)"
          >
            🔍 Найти скрытые лоты
          </button>
        ) : (
          <button
            type="button"
            onClick={handleStopDiscover}
            className="px-2.5 py-1.5 rounded-xl bg-amber-500/15 border border-amber-500/40 text-[11px] font-medium text-amber-300 hover:bg-amber-500/25 transition"
          >
            ⏳ {total > 0 ? `${checked}/${total}` : "..."} • лотов: {foundLots} · ⏹ Стоп
          </button>
        )}

        <button
          type="button"
          onClick={() => setImportOpen((v) => !v)}
          className={`px-2.5 py-1.5 rounded-xl border text-[11px] transition ${
            importOpen
              ? "bg-cyan-500/15 border-cyan-500/50 text-cyan-200"
              : "bg-[#111114] border-[#27272A] text-zinc-300 hover:text-white"
          }`}
          title="Вставить ссылку funpay.com/lots/.../trade, offer?id=... или название категории (Telegram, Steam...)"
        >
          ➕ По ссылке / категории
        </button>

        {statusMsg && <span className="text-[11px] text-cyan-300">{statusMsg}</span>}
      </div>

      {running && (
        <div className="rounded-xl bg-[#09090B] border border-[#22C55E]/30 px-3 py-2 space-y-1.5">
          <div className="flex items-center justify-between text-[11px]">
            <span className="text-zinc-200 truncate pr-2">{discoverStatus?.phase || "Сканирование категорий FunPay..."}</span>
            <span className="text-[#22C55E] shrink-0 font-mono">
              {checked}/{total || "?"} ({pct}%) · {foundLots} лотов
            </span>
          </div>
          <div className="w-full h-1.5 rounded-full bg-[#18181B] overflow-hidden">
            <div
              className="h-full bg-[#22C55E] transition-all duration-300"
              style={{ width: `${Math.max(4, pct)}%` }}
            />
          </div>
        </div>
      )}

      {!running && discoverStatus?.message && !statusMsg && (
        <div className="text-[11px] text-zinc-400">{discoverStatus.message}</div>
      )}

      {importOpen && (
        <div className="flex flex-wrap items-center gap-2 rounded-xl bg-[#09090B] border border-[#23232A] p-2">
          <input
            value={importInput}
            onChange={(e) => setImportInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                handleImport();
              }
            }}
            placeholder="Вставьте https://funpay.com/lots/.../trade, offerEdit?offer=... или напишите Telegram"
            className="flex-1 min-w-[220px] bg-[#111114] border border-[#27272A] rounded-lg px-2.5 py-1.5 text-[11px] text-white outline-none focus:border-cyan-400"
          />
          <button
            type="button"
            disabled={importing || !importInput.trim()}
            onClick={handleImport}
            className="px-3 py-1.5 rounded-lg bg-cyan-600 text-white text-[11px] font-medium hover:bg-cyan-500 disabled:opacity-45"
          >
            {importing ? "Поиск..." : "Найти и добавить"}
          </button>
        </div>
      )}
    </div>
  );
}

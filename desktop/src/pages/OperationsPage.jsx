import { useMemo, useState } from "react";
import { usePulse } from "../context/PulseContext";

export default function OperationsPage() {
  const { logs, clearLogs } = usePulse();
  const [filter, setFilter] = useState("all");
  const [query, setQuery] = useState("");

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const isPluginEntry = (l) => {
      if (l.category === "plugins") return true;
      const p = String(l.plugin || "").toLowerCase();
      return ["autorobux", "cardinal", "autoraise", "autodelivery", "autoreply"].some((k) => p.includes(k));
    };
    return [...logs].reverse().filter((l) => {
      const lvl = String(l.level || "info").toLowerCase();
      if (filter === "error" && lvl !== "error" && lvl !== "warn") return false;
      if (filter === "plugins" && !isPluginEntry(l)) return false;
      if (filter === "services" && isPluginEntry(l)) return false;
      if (q) {
        const hay = `${l.message || ""} ${l.plugin || ""} ${l.account || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [logs, filter, query]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">История действий</h1>
          <p className="text-xs text-zinc-400 mt-0.5">События автовыдачи, плагинов и операций на FunPay.</p>
        </div>
        <button
          type="button"
          onClick={clearLogs}
          className="px-3 py-2 rounded-xl bg-[#111114] border border-[#1F1F24] text-xs text-zinc-300 hover:text-white transition"
        >
          Очистить журнал
        </button>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          {[
            ["all", "Все действия"],
            ["plugins", "🔌 Плагины"],
            ["services", "⚙️ Сервисы"],
            ["error", "⚠️ Ошибки"],
          ].map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setFilter(id)}
              className={`px-3 py-1.5 rounded-xl text-xs font-medium border transition ${
                filter === id
                  ? "bg-[#13251B] border-[#22C55E] text-white"
                  : "bg-[#111114] border-[#1F1F24] text-zinc-400 hover:text-zinc-200"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="🔍 Поиск по действиям или плагину"
          className="w-full sm:w-72 bg-[#111114] border border-[#1F1F24] rounded-xl px-3.5 py-2 text-xs text-white outline-none focus:border-[#22C55E]"
        />
      </div>

      <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4">
        {filtered.length === 0 ? (
          <div className="py-12 text-center text-xs text-zinc-500">Журнал пока пуст</div>
        ) : (
          <div className="divide-y divide-[#1A1A20] max-h-[60vh] overflow-y-auto">
            {filtered.map((l, idx) => (
              <div key={idx} className="py-2.5 flex items-center justify-between gap-3 text-xs">
                <div className="flex items-center gap-2.5 min-w-0">
                  <span
                    className={`w-2 h-2 rounded-full shrink-0 ${
                      String(l.level).toLowerCase() === "error"
                        ? "bg-rose-400"
                        : String(l.level).toLowerCase() === "warn"
                        ? "bg-amber-400"
                        : "bg-[#22C55E]"
                    }`}
                  />
                  <span className="px-2 py-0.5 rounded bg-[#18181B] border border-[#27272A] text-[10px] text-zinc-300 shrink-0">
                    {l.plugin || "Worker"}
                  </span>
                  <span className="text-zinc-200 truncate">{l.message}</span>
                </div>
                <span className="text-[11px] text-zinc-500 shrink-0 font-mono">{l.timestamp || l.ts || ""}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

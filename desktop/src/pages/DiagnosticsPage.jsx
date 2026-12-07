import { useState } from "react";
import { usePulse } from "../context/PulseContext";

export default function DiagnosticsPage({ onNavigate }) {
  const { workerUrl, socketConnected, profile, plugins, orders, logs } = usePulse();
  const [copied, setCopied] = useState(false);

  const isLocal = workerUrl.includes("127.0.0.1") || workerUrl.includes("localhost");
  const activePlugins = plugins.filter((p) => p.running || p.enabled || p.status === "running");
  const stoppedPlugins = plugins.filter((p) => !(p.running || p.enabled || p.status === "running"));
  const paidOrders = (orders || []).filter((o) => String(o.status || "").toUpperCase().includes("PAID"));

  const copyReport = () => {
    const report = {
      app_version: "1.0.0",
      worker_url: workerUrl,
      mode: isLocal ? "local" : "vps",
      socket_connected: socketConnected,
      funpay_user: profile?.funpay_username || null,
      active_plugins: activePlugins.map((p) => p.name),
      recent_logs: logs.slice(-30),
      collected_at: new Date().toISOString(),
    };
    navigator.clipboard?.writeText?.(JSON.stringify(report, null, 2)).catch(() => {});
    setCopied(true);
    setTimeout(() => setCopied(false), 2500);
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">Подключение и диагностика</h1>
          <p className="text-xs text-zinc-400 mt-0.5">Связь с Worker и состояние служб Target.</p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => onNavigate?.("settings")}
            className="px-3.5 py-2 rounded-xl bg-[#111114] border border-[#1F1F24] text-xs text-zinc-200 hover:border-[#22C55E]/50"
          >
            ⚙ Настройки Worker
          </button>
          <button
            type="button"
            onClick={copyReport}
            className="px-4 py-2 rounded-xl bg-white text-black text-xs font-semibold hover:bg-zinc-200 transition"
          >
            {copied ? "✓ Отчёт скопирован" : "Скопировать отчёт"}
          </button>
        </div>
      </div>

      {/* Worker Connection Diagram */}
      <div className="bg-[#111114] border border-[#1E2E24] rounded-2xl p-5 space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <div className="text-sm font-semibold text-white">
              {socketConnected ? "Worker на связи" : "Ожидание ответа Worker"}
            </div>
            <div className="text-xs text-zinc-400">
              {socketConnected ? "Worker отвечает, доступ к данным подтверждён." : "Проверьте, запущен ли воркер."}
            </div>
          </div>
          <span className={`text-xs font-medium ${socketConnected ? "text-[#22C55E]" : "text-amber-400"}`}>
            • {isLocal ? "Local" : "VPS 24/7"}
          </span>
        </div>

        <div className="bg-[#0B0B0D] border border-[#1A1A20] rounded-xl p-4 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-lg bg-[#13251B] border border-[#1F3D2B] flex items-center justify-center text-[#22C55E] font-bold">
              T
            </div>
            <div>
              <div className="text-xs font-semibold text-white">Target</div>
              <div className="text-[11px] text-zinc-500">Это устройство</div>
            </div>
          </div>
          <div className="flex-1 h-px bg-[#22C55E]/50 mx-4" />
          <div className="text-right">
            <div className="text-xs font-semibold text-white">{isLocal ? "Worker (Dev-режим ПК)" : "Worker на VPS"}</div>
            <div className="text-[11px] text-zinc-500">{workerUrl}</div>
          </div>
        </div>
      </div>

      {/* Notices */}
      {(paidOrders.length > 0 || stoppedPlugins.length > 0) && (
        <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4 space-y-2.5">
          <div className="text-xs font-semibold text-zinc-300">Замечания по службам</div>
          {paidOrders.length > 0 && (
            <div className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3.5 py-2.5 flex items-center justify-between text-xs">
              <div>
                <div className="text-amber-400 font-medium">⏳ {paidOrders.length} оплаченных заказов ждут обработки</div>
                <div className="text-[11px] text-zinc-500">Проверьте заказы и чаты с покупателями.</div>
              </div>
              <button
                type="button"
                onClick={() => onNavigate?.("orders")}
                className="px-3 py-1.5 rounded-lg bg-[#18181B] border border-[#27272A] text-white"
              >
                Открыть заказы ↗
              </button>
            </div>
          )}
          {stoppedPlugins.map((p) => (
            <div key={p.name} className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3.5 py-2.5 flex items-center justify-between text-xs">
              <div>
                <div className="text-zinc-200 font-medium">⚠ {p.name} остановлен</div>
                <div className="text-[11px] text-zinc-500">Плагин выключен пользователем.</div>
              </div>
              <button
                type="button"
                onClick={() => onNavigate?.("plugins")}
                className="px-3 py-1.5 rounded-lg bg-[#18181B] border border-[#27272A] text-white"
              >
                Открыть плагин ↗
              </button>
            </div>
          ))}
        </div>
      )}

      {/* Services Table */}
      <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4 divide-y divide-[#1A1A20] text-xs">
        <div className="py-2.5 flex items-center justify-between">
          <span className="text-zinc-300">Связь с Worker</span>
          <span className={socketConnected ? "text-[#22C55E]" : "text-amber-400"}>
            • {socketConnected ? "Норма" : "Переподключение"}
          </span>
        </div>
        <div className="py-2.5 flex items-center justify-between">
          <span className="text-zinc-300">Аккаунты FunPay</span>
          <span className={profile ? "text-[#22C55E]" : "text-zinc-400"}>
            • {profile ? `${profile.funpay_username} (работает)` : "Не привязан"}
          </span>
        </div>
        <div className="py-2.5 flex items-center justify-between">
          <span className="text-zinc-300">Плагины</span>
          <span className="text-zinc-300">{activePlugins.length} из {plugins.length} работают</span>
        </div>
      </div>
    </div>
  );
}

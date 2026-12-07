import { useState } from "react";
import { getStatsSummary } from "../api/workerApi";
import { usePulse } from "../context/PulseContext";

export default function FinancialsPage({ workspaceMode = "funpay", onOpenAccountMode }) {
  const { stats, profile, orders } = usePulse();
  const [period, setPeriod] = useState("week");
  const [localStats, setLocalStats] = useState(null);
  const [opFilter, setOpFilter] = useState("all");
  const [opQuery, setOpQuery] = useState("");

  const data = localStats || stats || {};
  const chart = data.revenue_chart || [];
  const maxVal = Math.max(...chart.map((c) => Number(c.revenue || 0)), 1);

  const changePeriod = async (p) => {
    setPeriod(p);
    try {
      const res = await getStatsSummary(p);
      setLocalStats(res);
    } catch {
      // ignore
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-bold text-white">
            {workspaceMode === "target" ? "Финансы площадок" : "Финансы"}
          </h1>
          <p className="text-xs text-zinc-400">
            {workspaceMode === "target"
              ? "Баланс и прибыль по аккаунтам"
              : `Баланс и операции аккаунта ${profile?.funpay_username || "FunPay"}`}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {workspaceMode === "target" ? (
            <button
              type="button"
              onClick={() => onOpenAccountMode?.()}
              className="px-3 py-1.5 rounded-lg bg-[#111114] border border-[#1F1F24] text-xs text-zinc-200 hover:border-[#22C55E]/50 transition"
            >
              Открыть финансы FunPay ↗
            </button>
          ) : (
            <button
              type="button"
              onClick={() => window.electronAPI?.openExternal?.("https://funpay.com/account/balance")}
              className="px-3 py-1.5 rounded-lg bg-white text-black text-xs font-semibold hover:bg-zinc-200 transition"
            >
              ↑ Вывести
            </button>
          )}
          <div className="flex gap-1.5">
          {[
            ["day", "Сегодня"],
            ["week", "7 дней"],
            ["month", "30 дней"],
          ].map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => changePeriod(id)}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium border ${
                period === id
                  ? "bg-[#18181D] border-[#2E2E38] text-white"
                  : "bg-[#111114] border-[#1F1F24] text-zinc-400"
              }`}
            >
              {label}
            </button>
          ))}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
        <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4">
          <div className="text-xs text-zinc-400">Текущий баланс</div>
          <div className="text-xl font-bold text-white mt-1">{Number(profile?.balance || 0).toFixed(2)} ₽</div>
        </div>
        <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4">
          <div className="text-xs text-zinc-400">Выручка ({period})</div>
          <div className="text-xl font-bold text-[#22C55E] mt-1">{Number(data.total_revenue || 0).toFixed(2)} ₽</div>
        </div>
        <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4">
          <div className="text-xs text-zinc-400">Заказов</div>
          <div className="text-xl font-bold text-white mt-1">{data.total_orders || 0}</div>
        </div>
        <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4">
          <div className="text-xs text-zinc-400">Средний чек</div>
          <div className="text-xl font-bold text-white mt-1">{Number(data.average_check || 0).toFixed(2)} ₽</div>
        </div>
      </div>

      <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-4">
        <div className="text-sm font-semibold text-white">График выручки</div>
        {chart.length === 0 ? (
          <div className="text-xs text-zinc-500 py-8 text-center">Пока нет данных по продажам за выбранный период.</div>
        ) : (
          <div className="flex items-end gap-2 h-40 pt-4">
            {chart.map((row) => {
              const h = Math.max(6, Math.round((Number(row.revenue || 0) / maxVal) * 120));
              return (
                <div key={row.date} className="flex-1 flex flex-col items-center gap-1.5">
                  <div className="text-[10px] text-zinc-400">{Number(row.revenue || 0).toFixed(0)}₽</div>
                  <div className="w-full max-w-[36px] rounded-t-md bg-[#22C55E]/80" style={{ height: `${h}px` }} />
                  <div className="text-[10px] text-zinc-500">{String(row.date).slice(5)}</div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
        <div className="text-sm font-semibold text-white">Топ товаров по выручке</div>
        {(data.top_products || []).length === 0 ? (
          <div className="text-xs text-zinc-500">Нет завершённых продаж за период.</div>
        ) : (
          <div className="divide-y divide-[#1A1A20]">
            {data.top_products.map((tp) => (
              <div key={tp.title} className="py-2.5 flex items-center justify-between gap-4 text-xs">
                <div className="truncate text-zinc-200">{tp.title}</div>
                <div className="flex items-center gap-4 shrink-0">
                  <span className="text-zinc-400">{tp.count} шт.</span>
                  <span className="font-semibold text-[#22C55E]">{Number(tp.revenue || 0).toFixed(2)} ₽</span>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Operations History */}
      <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="text-sm font-semibold text-white">История операций</div>
            <div className="text-[11px] text-zinc-400">Поступления и возвраты по заказам FunPay</div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {[
              ["all", "Все"],
              ["income", "Поступления"],
              ["refund", "Возвраты"],
            ].map(([id, label]) => (
              <button
                key={id}
                type="button"
                onClick={() => setOpFilter(id)}
                className={`px-2.5 py-1 rounded-lg text-[11px] font-medium border transition ${
                  opFilter === id
                    ? "bg-[#18181D] border-[#22C55E]/50 text-white"
                    : "bg-[#0C0C0E] border-[#1F1F24] text-zinc-400"
                }`}
              >
                {label}
              </button>
            ))}
            <input
              type="text"
              value={opQuery}
              onChange={(e) => setOpQuery(e.target.value)}
              placeholder="🔍 Поиск операции..."
              className="bg-[#0C0C0E] border border-[#1F1F24] rounded-lg px-2.5 py-1 text-[11px] text-white outline-none focus:border-[#22C55E]"
            />
          </div>
        </div>

        {(() => {
          const q = opQuery.trim().toLowerCase();
          const list = (orders || []).filter((o) => {
            const st = String(o.status || "").toUpperCase();
            if (opFilter === "refund" && !st.includes("REFUND")) return false;
            if (opFilter === "income" && st.includes("REFUND")) return false;
            if (q) {
              const hay = `${o.order_id} ${o.buyer || ""} ${o.description || ""}`.toLowerCase();
              if (!hay.includes(q)) return false;
            }
            return true;
          });
          if (!list.length) {
            return <div className="py-6 text-center text-xs text-zinc-500">Операций пока нет</div>;
          }
          return (
            <div className="divide-y divide-[#1A1A20]">
              {list.slice(0, 25).map((o) => {
                const st = String(o.status || "").toUpperCase();
                const isRefund = st.includes("REFUND");
                const isPaid = st.includes("PAID");
                return (
                  <div key={o.order_id} className="py-2.5 flex items-center justify-between gap-3 text-xs">
                    <div className="min-w-0">
                      <div className="text-zinc-200 font-medium truncate">
                        Заказ #{o.order_id} <span className="text-zinc-500">• {o.buyer || "Покупатель"}</span>
                      </div>
                      <div className="text-[11px] text-zinc-500 truncate">{o.date || ""} • {o.description}</div>
                    </div>
                    <div className="text-right shrink-0">
                      <div className={`font-semibold ${isRefund ? "text-zinc-400" : "text-[#22C55E]"}`}>
                        {isRefund ? "-" : "+"}{Number(o.price || 0).toFixed(2)} ₽
                      </div>
                      <div className={`text-[10px] ${isRefund ? "text-rose-400" : isPaid ? "text-amber-400" : "text-[#22C55E]"}`}>
                        • {isRefund ? "Отменено" : isPaid ? "В обработке" : "Выполнено"}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          );
        })()}
      </div>
    </div>
  );
}

import { useState } from "react";
import { changeOrderStatus, deliverOrder, getChatByUsername } from "../api/workerApi";
import { usePulse } from "../context/PulseContext";

export default function OrdersPage({ onOpenChat }) {
  const { orders, syncAll, syncing } = usePulse();
  const [filter, setFilter] = useState("active"); // active | closed | all
  const [search, setSearch] = useState("");
  const [busyId, setBusyId] = useState("");

  const activeCount = orders.filter((o) => {
    const st = String(o.status || "").toUpperCase();
    return st === "PAID" || st === "OPEN" || st === "PENDING";
  }).length;
  const closedCount = orders.length - activeCount;

  const filtered = orders.filter((o) => {
    const st = String(o.status || "").toUpperCase();
    const isAct = st === "PAID" || st === "OPEN" || st === "PENDING";
    if (filter === "active" && !isAct) return false;
    if (filter === "closed" && isAct) return false;
    const q = search.trim().toLowerCase();
    if (!q) return true;
    return (
      String(o.order_id || "").toLowerCase().includes(q) ||
      String(o.buyer || "").toLowerCase().includes(q) ||
      String(o.description || "").toLowerCase().includes(q)
    );
  });

  const handleOpenBuyerChat = async (order) => {
    if (order.buyer_chat_id && onOpenChat) {
      onOpenChat(order.buyer_chat_id);
      return;
    }
    if (!order.buyer || !onOpenChat) return;
    setBusyId(order.order_id);
    try {
      const res = await getChatByUsername(order.buyer);
      if (res?.chat_id) onOpenChat(res.chat_id);
    } finally {
      setBusyId("");
    }
  };

  const handleDeliver = async (orderId) => {
    const text = window.prompt(`Сообщение / товар для выдачи по заказу #${orderId}:`);
    if (!text) return;
    setBusyId(orderId);
    try {
      await deliverOrder(orderId, text);
      await syncAll(true);
    } finally {
      setBusyId("");
    }
  };

  const handleRefund = async (orderId) => {
    if (!window.confirm(`Оформить возврат по заказу #${orderId}?`)) return;
    setBusyId(orderId);
    try {
      await changeOrderStatus(orderId, "refund");
      await syncAll(true);
    } finally {
      setBusyId("");
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          {[
            ["active", `Активные (${activeCount})`],
            ["closed", `Закрытые (${closedCount})`],
            ["all", `Все (${orders.length})`],
          ].map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setFilter(id)}
              className={`px-3.5 py-1.5 rounded-lg text-xs font-medium border transition ${
                filter === id
                  ? "bg-[#18181D] border-[#2E2E38] text-white"
                  : "bg-[#111114] border-[#1F1F24] text-zinc-400 hover:text-zinc-200"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2">
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Поиск #ID, покупателя..."
            className="bg-[#111114] border border-[#1F1F24] rounded-lg px-3 py-1.5 text-xs text-white focus:outline-none focus:border-[#22C55E]"
          />
          <button
            type="button"
            onClick={() => syncAll(true)}
            disabled={syncing}
            className="px-3.5 py-1.5 rounded-lg bg-[#18181D] border border-[#27272E] text-xs text-white hover:bg-[#22222A]"
          >
            {syncing ? "Обновление..." : "↻ Обновить"}
          </button>
        </div>
      </div>

      {filtered.length === 0 ? (
        <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-8 text-center text-xs text-zinc-400">
          Заказов в этой категории пока нет.
        </div>
      ) : (
        <div className="space-y-2.5">
          {filtered.map((o) => (
            <div
              key={o.order_id}
              className="bg-[#111114] border border-[#1F1F24] rounded-xl p-4 flex flex-wrap items-center justify-between gap-4"
            >
              <div className="space-y-1 min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span className="text-xs font-mono text-zinc-400">#{o.order_id}</span>
                  <span className="px-2 py-0.5 rounded bg-[#18181D] text-[10px] font-semibold text-zinc-300">
                    {o.status}
                  </span>
                  {o.subcategory && <span className="text-[11px] text-zinc-500">{o.subcategory}</span>}
                </div>
                <div className="text-sm font-medium text-white truncate">{o.description || "Заказ"}</div>
                <div className="text-xs text-zinc-400">
                  Покупатель: {o.buyer || "—"} {o.date ? `• ${o.date}` : ""}
                </div>
              </div>

              <div className="flex items-center gap-2.5">
                <div className="text-sm font-bold text-[#22C55E] mr-1">{Number(o.price || 0).toFixed(2)} ₽</div>
                {o.buyer && (
                  <button
                    type="button"
                    disabled={busyId === o.order_id}
                    onClick={() => handleOpenBuyerChat(o)}
                    className="px-3 py-1.5 rounded-lg bg-[#13251B] border border-[#1F3D2B] text-xs text-[#22C55E] hover:bg-[#193325]"
                  >
                    Чат
                  </button>
                )}
                <button
                  type="button"
                  disabled={busyId === o.order_id}
                  onClick={() => handleDeliver(o.order_id)}
                  className="px-3 py-1.5 rounded-lg bg-[#18181D] border border-[#27272E] text-xs text-white hover:bg-[#23232B]"
                >
                  Выдать
                </button>
                <button
                  type="button"
                  disabled={busyId === o.order_id}
                  onClick={() => handleRefund(o.order_id)}
                  className="px-3 py-1.5 rounded-lg bg-[#18181D] border border-rose-900/50 text-xs text-rose-300 hover:bg-rose-950/40"
                >
                  Возврат
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

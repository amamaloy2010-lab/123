import { useEffect, useState } from "react";
import { fetchAutoRobuxState } from "../api/pluginsApi";
import { changeOrderStatus, deliverOrder, getChatByUsername } from "../api/workerApi";
import ManualRobuxDeliverForm from "../components/ManualRobuxDeliverForm";
import { usePulse } from "../context/PulseContext";

export default function OrdersPage({ onOpenChat }) {
  const { orders, syncAll, syncing } = usePulse();
  const [filter, setFilter] = useState("active"); // active | closed | all
  const [search, setSearch] = useState("");
  const [busyId, setBusyId] = useState("");
  const [error, setError] = useState("");
  const [manualOrderId, setManualOrderId] = useState("");
  const [manualNoticeById, setManualNoticeById] = useState({});
  const [autoState, setAutoState] = useState(null);

  const loadAutoState = async () => {
    try {
      const st = await fetchAutoRobuxState(false);
      setAutoState(st);
    } catch {
      // AutoRobux может быть не настроен — не блокируем список заказов
    }
  };

  useEffect(() => {
    loadAutoState();
  }, []);

  const autoById = {};
  for (const ao of autoState?.orders || []) {
    if (ao?.order_id) autoById[ao.order_id] = ao;
  }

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
    if (!onOpenChat) return;
    if (order.buyer_chat_id) {
      onOpenChat(Number(order.buyer_chat_id));
      return;
    }
    if (!order.buyer) return;
    setBusyId(order.order_id);
    try {
      const res = await getChatByUsername(order.buyer);
      if (res?.chat_id) {
        onOpenChat(Number(res.chat_id));
      } else {
        setError(`Чат с ${order.buyer} не найден`);
      }
    } catch (e) {
      // Раньше здесь не было catch: ошибка 404 «проглатывалась» и переход не происходил
      setError(e?.response?.data?.detail || `Не удалось открыть чат с ${order.buyer}`);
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

      {error && (
        <div className="mb-3 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 flex items-center justify-between gap-2">
          <div className="text-xs text-amber-200">{error}</div>
          <button type="button" onClick={() => setError("")} className="text-amber-300 hover:text-white text-xs">
            ✕
          </button>
        </div>
      )}

      {filtered.length === 0 ? (
        <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-8 text-center text-xs text-zinc-400">
          Заказов в этой категории пока нет.
        </div>
      ) : (
        <div className="space-y-2.5">
          {filtered.map((o) => {
            const st = String(o.status || "").toUpperCase();
            const isPaid = st === "PAID" || st === "OPEN" || st === "PENDING";
            const ao = autoById[o.order_id] || null;
            const subLow = String(o.subcategory || "").toLowerCase();
            const descLow = String(o.description || "").toLowerCase();
            const isRobuxOrder = Boolean(
              ao ||
                subLow.includes("робукс") ||
                subLow.includes("robux") ||
                descLow.includes("робукс") ||
                descLow.includes("robux") ||
                /\b\d+\s*rbx\b/i.test(descLow)
            );
            const isManualOpen = isPaid && isRobuxOrder && manualOrderId === o.order_id;
            const okBanner = manualNoticeById[o.order_id];
            return (
              <div
                key={o.order_id}
                className="bg-[#111114] border border-[#1F1F24] rounded-xl p-4 space-y-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div className="space-y-1 min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs font-mono text-zinc-400">#{o.order_id}</span>
                      <span className="px-2 py-0.5 rounded bg-[#18181D] text-[10px] font-semibold text-zinc-300">
                        {o.status}
                      </span>
                      {ao && (
                        <span
                          className={`px-2 py-0.5 rounded text-[10px] font-medium ${
                            ao.state === "completed"
                              ? "bg-[#22C55E]/15 text-[#22C55E]"
                              : ao.state === "processing"
                              ? "bg-sky-500/15 text-sky-300"
                              : "bg-zinc-800 text-zinc-300"
                          }`}
                        >
                          {ao.rbx_status || ao.state}
                          {ao.roblox_username ? ` · ${ao.roblox_username}` : ""}
                        </span>
                      )}
                      {o.subcategory && <span className="text-[11px] text-zinc-500">{o.subcategory}</span>}
                    </div>
                    <div className="text-sm font-medium text-white truncate">{o.description || "Заказ"}</div>
                    <div className="text-xs text-zinc-400">
                      Покупатель: {o.buyer || "—"} {o.date ? `• ${o.date}` : ""}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2.5">
                    <div className="text-sm font-bold text-[#22C55E] mr-1">{Number(o.price || 0).toFixed(2)} ₽</div>
                    {isPaid && isRobuxOrder && ao?.state !== "completed" && (
                      <button
                        type="button"
                        disabled={busyId === o.order_id}
                        onClick={() => setManualOrderId(isManualOpen ? "" : o.order_id)}
                        className={`px-3 py-1.5 rounded-lg border text-xs font-medium transition ${
                          isManualOpen
                            ? "bg-[#22C55E] border-[#22C55E] text-black"
                            : "bg-[#121C15] border-[#22C55E]/40 text-[#22C55E] hover:border-[#22C55E]"
                        }`}
                      >
                        💎 Выдать R$
                      </button>
                    )}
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

                {okBanner && (
                  <div className="rounded-lg bg-[#121C15] border border-[#22C55E]/40 px-3 py-2 text-xs text-[#22C55E]">
                    {okBanner}
                  </div>
                )}

                {isManualOpen && (
                  <ManualRobuxDeliverForm
                    order={o}
                    autoOrder={ao}
                    autoCfg={autoState?.config}
                    onCancel={() => setManualOrderId("")}
                    onSuccess={async (res) => {
                      if (res?.state) setAutoState(res.state);
                      else await loadAutoState();
                      setManualOrderId("");
                      const rateTxt = res?.merchant_rate ? ` ($${Number(res.merchant_rate).toFixed(2)}/1k)` : "";
                      const chatTxt = res?.notified
                        ? "Покупатель оповещён в чате (и получит сообщение, когда робуксы придут)."
                        : "Заказ поставлен в очередь; сообщение при поступлении робуксов уйдёт автоматически (если найден чат).";
                      setManualNoticeById((prev) => ({
                        ...prev,
                        [o.order_id]: `✓ Заказ #${o.order_id} встал в очередь RBXCRATE${rateTxt}. ${chatTxt}`,
                      }));
                      await syncAll(true);
                    }}
                  />
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

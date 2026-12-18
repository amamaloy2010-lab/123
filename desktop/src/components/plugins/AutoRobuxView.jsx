import { useEffect, useMemo, useState } from "react";
import { formatWorkerError } from "../../api/workerApi";
import ManualRobuxDeliverForm from "../ManualRobuxDeliverForm";
import NumberInput from "../NumberInput";
import {
  cancelAutoRobuxOrder,
  checkAutoRobuxConnection,
  checkAutoRobuxMerchant,
  clearAutoRobuxOrders,
  createAutoRobuxTestSale,
  deleteAutoRobuxKey,
  deleteAutoRobuxMerchant,
  fetchAutoRobuxState,
  forceAutoRobuxOrder,
  greetAutoRobuxOrder,
  resumeAutoRobuxOrders,
  syncAutoRobuxOrder,
  updateAutoRobuxConfig,
  upsertAutoRobuxMerchant,
} from "../../api/pluginsApi";

const TABS = [
  { id: "overview", label: "Обзор" },
  { id: "settings", label: "Настройки" },
  { id: "messages", label: "Сообщения" },
  { id: "orders", label: "Заказы" },
  { id: "logs", label: "Логи" },
  { id: "guide", label: "📖 Инструкция" },
];

const TEMPLATE_LABELS = {
  ask_username: "Запрос Roblox username",
  invalid_username: "Неверный username",
  ask_place_id: "Запрос Place ID",
  invalid_place_id: "Неверный Place ID",
  confirm_data: "Подтверждение данных",
  confirm_hint: "Подсказка + / -",
  order_accepted: "Заказ принят RBXCRATE",
  order_in_progress: "Заказ уже в работе",
  order_completed: "Заказ выполнен",
  gamepass_not_found: "Game Pass не найден",
  regional_pricing: "Региональные цены",
  user_not_found: "Игрок не найден",
  owner_called: "Вызов владельца (нет баланса)",
  rate_too_high: "Курс выше лимита",
  cmd_guide: "Команда !гайд (как создать пасс)",
  cmd_mode: "Команда !режим (режим выдачи)",
};

const TEMPLATE_VARS = ["{order_id}", "{ordered_robux}", "{provider_robux}", "{roblox_username}", "{place_id}"];

function ToggleSwitch({ checked, onChange }) {
  return (
    <button
      type="button"
      onClick={() => onChange(!checked)}
      className={`w-10 h-5 rounded-full transition relative shrink-0 ${
        checked ? "bg-[#22C55E]" : "bg-[#27272A]"
      }`}
    >
      <span
        className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition-transform ${
          checked ? "left-5" : "left-0.5"
        }`}
      />
    </button>
  );
}

export default function AutoRobuxView({ plugin, onBack, onPluginToggled }) {
  const [tab, setTab] = useState("overview");
  const [state, setState] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");

  // Overview state
  const [queueFilter, setQueueFilter] = useState("all");
  const [queueSearch, setQueueSearch] = useState("");
  const [selectedOid, setSelectedOid] = useState("");
  const [editRobuxOpen, setEditRobuxOpen] = useState(false);
  const [editOrdRobux, setEditOrdRobux] = useState("");
  const [editProvRobux, setEditProvRobux] = useState("");
  const [manualOpen, setManualOpen] = useState(false);
  const [greetModalOpen, setGreetModalOpen] = useState(false);
  const [greetSelectedIds, setGreetSelectedIds] = useState([]);
  const [greetBusy, setGreetBusy] = useState(false);
  const [clearModalOpen, setClearModalOpen] = useState(false);
  const [clearSelectedIds, setClearSelectedIds] = useState([]);
  const [clearBusy, setClearBusy] = useState(false);

  // Settings local draft
  const [newKey, setNewKey] = useState("");
  const [cfgDraft, setCfgDraft] = useState(null);
  const [tplDraft, setTplDraft] = useState({});
  const [ruleKw, setRuleKw] = useState("");
  const [ruleMode, setRuleMode] = useState("after_fee");
  const [ruleOvr, setRuleOvr] = useState("");
  const [ruleMaxRate, setRuleMaxRate] = useState("");
  const [mEditId, setMEditId] = useState("");
  const [mRate, setMRate] = useState("");
  const [mName, setMName] = useState("");
  const [mKey, setMKey] = useState("");
  const [merchantsExpanded, setMerchantsExpanded] = useState(false);

  // Orders & logs filters
  const [ordersSearch, setOrdersSearch] = useState("");
  const [logFilter, setLogFilter] = useState("all");

  const load = async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const data = await fetchAutoRobuxState(!silent);
      setState(data);
      setCfgDraft((prev) => (silent && prev ? prev : data.config));
      setTplDraft((prev) => (silent && Object.keys(prev || {}).length ? prev : data.config?.templates || {}));
      setSelectedOid((prev) => {
        if (prev && (data.orders || []).some((o) => o.order_id === prev)) return prev;
        return data.orders?.[0]?.order_id || "";
      });
      setNotice((prev) =>
        prev && (prev === "Network Error" || prev.includes("связи с VPS") || prev.includes("ожидания")) ? "" : prev
      );
    } catch (e) {
      setNotice(formatWorkerError(e, "Ошибка загрузки"));
      // Пробуем получить хотя бы кэшированное состояние без refresh,
      // чтобы плагин не оставался навсегда на экране «Загрузка...»
      if (!silent && !state) {
        try {
          const fallback = await fetchAutoRobuxState(false);
          if (fallback) setState(fallback);
        } catch {
          /* ignore */
        }
      }
    } finally {
      if (!silent) setLoading(false);
    }
  };

  useEffect(() => {
    load();
    const id = setInterval(() => load(true), 5000);
    return () => clearInterval(id);
  }, []);

  const isRunning =
    typeof state?.config?.enabled === "boolean"
      ? state.config.enabled
      : Boolean(plugin?.running || plugin?.enabled || plugin?.status === "running");

  const toggleRun = async () => {
    setBusy(true);
    try {
      const nextEnabled = !isRunning;
      const next = await updateAutoRobuxConfig({ enabled: nextEnabled });
      setState(next);
      setCfgDraft(next.config);
      onPluginToggled?.(Boolean(next?.config?.enabled ?? nextEnabled));
      setNotice(nextEnabled ? "AutoRobux API запущен" : "AutoRobux API остановлен");
      setTimeout(() => setNotice(""), 2500);
    } finally {
      setBusy(false);
    }
  };

  const saveCfg = async (patch, msg = "Настройки сохранены") => {
    setBusy(true);
    try {
      const next = await updateAutoRobuxConfig(patch);
      setState(next);
      setCfgDraft(next.config);
      setTplDraft(next.config?.templates || {});
      setNotice(msg);
      setTimeout(() => setNotice(""), 2500);
    } finally {
      setBusy(false);
    }
  };

  const checkRbx = async () => {
    setBusy(true);
    try {
      const res = await checkAutoRobuxConnection();
      setState(res.state);
      if (res.market?.ok) {
        const minR = res.market.tiers?.[0]?.rate;
        setNotice(
          `RBXCRATE подключён: баланс $${Number(res.market.balance || 0).toFixed(2)}${
            minR ? `, лучший курс $${Number(minR).toFixed(2)}/1k` : ""
          }`
        );
      } else {
        setNotice(`Ошибка RBXCRATE: ${res.market?.err || "проверьте ключ"}`);
      }
    } finally {
      setBusy(false);
    }
  };

  const orders = state?.orders || [];
  const filteredQueue = useMemo(() => {
    const q = queueSearch.trim().toLowerCase();
    return orders.filter((o) => {
      if (queueFilter === "check" && !["await_start_cmd", "await_fix", "await_confirm", "await_username", "await_place_id"].includes(o.state)) return false;
      if (queueFilter === "wip" && o.state !== "processing") return false;
      if (queueFilter === "history" && !["completed", "cancelled"].includes(o.state)) return false;
      if (q) {
        const hay = `${o.order_id} ${o.buyer_username || ""} ${o.roblox_username || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [orders, queueFilter, queueSearch]);

  const selectedOrder = useMemo(() => {
    return filteredQueue.find((o) => o.order_id === selectedOid) || filteredQueue[0] || null;
  }, [filteredQueue, selectedOid]);

  const filteredTableOrders = useMemo(() => {
    const q = ordersSearch.trim().toLowerCase();
    if (!q) return orders;
    return orders.filter((o) =>
      `${o.order_id} ${o.buyer_username || ""} ${o.roblox_username || ""}`.toLowerCase().includes(q)
    );
  }, [orders, ordersSearch]);

  const filteredLogs = useMemo(() => {
    const list = state?.logs || [];
    if (logFilter === "normal") return list.filter((l) => l.level === "INFO");
    if (logFilter === "problems") return list.filter((l) => l.level !== "INFO");
    return list;
  }, [state?.logs, logFilter]);

  const rbxMarket = state?.rbx_market || {};
  const minRate = rbxMarket.tiers?.[0]?.rate;
  const previewOut = useMemo(() => {
    if (!cfgDraft) return 100;
    if (cfgDraft.calc_mode === "after_fee") return Math.ceil(100 / 0.7);
    if (cfgDraft.calc_mode === "add_percent") return Math.ceil(100 * (1 + Math.max(0, Number(cfgDraft.calc_percent || 0)) / 100));
    return 100;
  }, [cfgDraft]);

  const stepIndex = (st) => {
    if (["await_username", "await_place_id", "await_confirm"].includes(st)) return 0;
    if (st === "await_fix") return 1;
    if (st === "processing") return 2;
    if (st === "completed") return 3;
    return 0;
  };

  if (loading && !state) {
    return <div className="p-8 text-xs text-zinc-400">Загрузка AutoRobux API...</div>;
  }

  return (
    <div className="space-y-4">
      {/* Top Plugin Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={onBack}
            className="w-8 h-8 rounded-xl bg-[#111114] border border-[#1F1F24] text-zinc-300 hover:text-white flex items-center justify-center text-sm"
          >
            ←
          </button>
          <div className="w-9 h-9 rounded-xl bg-[#18181B] border border-[#27272A] flex items-center justify-center text-base">
            🎮
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-base font-bold text-white">AutoRobux API</h1>
              <span
                className={`px-2 py-0.5 rounded-full text-[10px] font-medium border ${
                  isRunning
                    ? "bg-[#22C55E]/10 text-[#22C55E] border-[#22C55E]/30"
                    : "bg-zinc-800 text-zinc-400 border-zinc-700"
                }`}
              >
                • {isRunning ? "Запущен" : "Остановлен"}
              </span>
            </div>
            <p className="text-[11px] text-zinc-400">Выдача Robux через RBXCRATE • FunPay</p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={async () => {
              await createAutoRobuxTestSale(30);
              await load(true);
              setNotice("Создана пробная продажа на 30 Robux");
            }}
            className="px-3 py-1.5 rounded-xl bg-[#111114] border border-[#1F1F24] text-xs text-zinc-200 hover:border-zinc-500 transition"
          >
            🧪 Пробная продажа
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => load(true)}
            className="px-3 py-1.5 rounded-xl bg-[#111114] border border-[#1F1F24] text-xs text-zinc-200 hover:border-zinc-500 transition"
          >
            🔄 Обновить
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={toggleRun}
            className={`px-3.5 py-1.5 rounded-xl text-xs font-semibold transition border ${
              isRunning
                ? "bg-[#18181B] border-[#27272A] text-white hover:border-red-500/50"
                : "bg-white text-black border-white hover:bg-zinc-200"
            }`}
          >
            {isRunning ? "⏸ Остановить" : "▶ Запустить"}
          </button>
        </div>
      </div>

      {notice && (
        <div className="rounded-xl border border-[#22C55E]/35 bg-[#22C55E]/10 px-3.5 py-2 text-xs text-[#22C55E]">
          {notice}
        </div>
      )}

      {/* Sub-navigation Tabs */}
      <div className="flex flex-wrap items-center gap-1 border-b border-[#1F1F24] pb-2">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setTab(t.id)}
            className={`px-3.5 py-1.5 rounded-xl text-xs font-medium transition ${
              tab === t.id
                ? "bg-[#18181B] text-white border border-[#22C55E]/50"
                : "text-zinc-400 hover:text-white"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* TAB 1: OVERVIEW */}
      {tab === "overview" && (
        <div className="space-y-4">
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4 flex flex-wrap items-center justify-between gap-4">
            <div className="flex flex-wrap items-center gap-6">
              <div>
                <div className="text-[11px] text-zinc-400">RBXCRATE</div>
                <div className="text-xs font-semibold text-white mt-0.5">Поставщик Robux</div>
              </div>
              <div className="border-l border-[#1F1F24] pl-5">
                <div className="text-[11px] text-zinc-400">API-ключи / Мерчанты</div>
                {(state?.config?.merchants || []).length > 0 ? (
                  <div className="text-xs font-medium mt-0.5 text-[#22C55E]">
                    • Мерчантов: {(state.config.merchants || []).filter((m) => m.enabled).length}/{state.config.merchants.length}
                    {" "}
                    (${Number(state.config.merchants[0].rate || 0).toFixed(2)} → $
                    {Number(state.config.merchants[state.config.merchants.length - 1].rate || 0).toFixed(2)}/1k)
                    {Number(state?.config?.max_rate_usd || 0) > 0 && (
                      <span className="text-amber-300 ml-1">
                        · макс ≤ ${Number(state.config.max_rate_usd).toFixed(2)}
                      </span>
                    )}
                  </div>
                ) : (
                  <div className={`text-xs font-medium mt-0.5 ${state?.config?.has_api_key ? "text-[#22C55E]" : "text-amber-400"}`}>
                    • {state?.config?.has_api_key ? `Ключ сохранён (${state.config.api_key_masked})` : "Не задан"}
                  </div>
                )}
              </div>
              {rbxMarket.ok && (
                <div className="border-l border-[#1F1F24] pl-5">
                  <div className="text-[11px] text-zinc-400">Баланс и лучший курс</div>
                  <div className="text-xs font-semibold text-white mt-0.5">
                    ${Number(rbxMarket.balance || 0).toFixed(2)}
                    {minRate ? ` · от $${Number(minRate).toFixed(2)}/1k` : ""}
                  </div>
                </div>
              )}
              <div className="border-l border-[#1F1F24] pl-5">
                <div className="text-[11px] text-zinc-400">Плагин</div>
                <div className={`text-xs font-medium mt-0.5 ${isRunning ? "text-[#22C55E]" : "text-zinc-400"}`}>
                  {isRunning ? "Запущен" : "Остановлен"}
                </div>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setTab("settings")}
              className="px-3.5 py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-xs font-medium text-white hover:border-[#22C55E]/50 transition"
            >
              Настройки RBXCRATE →
            </button>
          </div>

          {/* Orders Queue */}
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-semibold text-white">Очередь заказов</h3>
                <p className="text-[11px] text-zinc-400">Откройте заказ, чтобы увидеть текущий этап.</p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    const eligible = (orders || []).filter(
                      (o) => !["completed", "cancelled", "processing"].includes(o.state)
                    );
                    setGreetSelectedIds(
                      eligible.filter((o) => !o.greeted).map((o) => o.order_id)
                    );
                    setGreetModalOpen(true);
                  }}
                  className="text-xs px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-white hover:border-[#22C55E]/50"
                >
                  💬 Разослать приветствия
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setClearSelectedIds(
                      (orders || [])
                        .filter((o) => ["completed", "cancelled"].includes(o.state))
                        .map((o) => o.order_id)
                    );
                    setClearModalOpen(true);
                  }}
                  className="text-xs px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-zinc-300 hover:border-red-400/60 hover:text-red-300"
                >
                  🧹 Очистить очередь
                </button>
                <button
                  type="button"
                  onClick={() => setTab("orders")}
                  className="text-xs text-zinc-400 hover:text-[#22C55E] ml-1"
                >
                  Сверка заказов →
                </button>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2">
              <input
                type="text"
                value={queueSearch}
                onChange={(e) => setQueueSearch(e.target.value)}
                placeholder="🔍 Заказ, ник, статус..."
                className="w-full sm:w-64 bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3 py-1.5 text-xs text-white outline-none"
              />
              <div className="flex items-center gap-1.5 text-xs">
                {[
                  { id: "all", label: `Все ${orders.length}` },
                  { id: "check", label: "Нужна проверка" },
                  { id: "wip", label: "В работе" },
                  { id: "history", label: "История" },
                ].map((f) => (
                  <button
                    key={f.id}
                    type="button"
                    onClick={() => setQueueFilter(f.id)}
                    className={`px-2.5 py-1 rounded-lg transition ${
                      queueFilter === f.id ? "bg-[#18181B] text-white border border-[#27272A]" : "text-zinc-400 hover:text-white"
                    }`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-12 gap-3">
              <div className="lg:col-span-6 space-y-2 max-h-72 overflow-y-auto pr-1">
                {filteredQueue.length === 0 ? (
                  <div className="py-10 text-center text-xs text-zinc-500 border border-[#1F1F24] rounded-xl">
                    Заказов пока нет
                  </div>
                ) : (
                  filteredQueue.map((o) => {
                    const active = selectedOrder?.order_id === o.order_id;
                    return (
                      <div
                        key={o.order_id}
                        onClick={() => setSelectedOid(o.order_id)}
                        className={`cursor-pointer rounded-xl border p-3 flex items-center justify-between transition ${
                          active ? "border-[#22C55E]/60 bg-[#121C15]" : "border-[#1F1F24] bg-[#0D0D10] hover:border-[#2E2E38]"
                        }`}
                      >
                        <div>
                          <div className="text-xs font-semibold text-white">#{o.order_id}</div>
                          <div className="text-[11px] text-zinc-400">{o.buyer_username || o.account_label || "Покупатель"}</div>
                        </div>
                        <span className="text-[11px] text-[#22C55E]">• {o.rbx_status || o.state} &gt;</span>
                      </div>
                    );
                  })
                )}
              </div>

              <div className="lg:col-span-6 bg-[#0D0D10] border border-[#1F1F24] rounded-xl p-4">
                {!selectedOrder ? (
                  <div className="py-12 text-center text-xs text-zinc-500">Выберите заказ слева</div>
                ) : (
                  <div className="space-y-4">
                    <div className="flex items-start justify-between">
                      <div>
                        <div className="text-sm font-bold text-white">Заказ #{selectedOrder.order_id}</div>
                        <div className="text-[11px] text-zinc-400">
                          {selectedOrder.buyer_username || "Покупатель"} • {selectedOrder.roblox_username || "Ник не указан"}
                        </div>
                      </div>
                      <span className="text-[11px] text-zinc-500">{selectedOrder.updated_label || ""}</span>
                    </div>

                    <div className="space-y-2.5 text-xs">
                      {[
                        { t: "Данные покупателя", s: "Ник Roblox и Place ID игры" },
                        { t: "Заявка в RBXCRATE", s: "Передача поставщику GamePass" },
                        { t: "Выдача", s: "Ожидание выкупа GamePass" },
                        { t: "Итог", s: "Заказ выполнен" },
                      ].map((st, idx) => {
                        const cur = stepIndex(selectedOrder.state);
                        const done = idx < cur || (idx === 3 && selectedOrder.state === "completed");
                        const active = idx === cur && selectedOrder.state !== "completed";
                        return (
                          <div key={st.t} className="flex items-start gap-2.5">
                            <span
                              className={`w-3.5 h-3.5 rounded-full mt-0.5 shrink-0 border flex items-center justify-center text-[9px] ${
                                done
                                  ? "bg-[#22C55E] border-[#22C55E] text-black"
                                  : active
                                  ? "border-[#22C55E] bg-[#22C55E]/20"
                                  : "border-zinc-700"
                              }`}
                            >
                              {done ? "✓" : ""}
                            </span>
                            <div>
                              <div className={done || active ? "text-white font-medium" : "text-zinc-500"}>{st.t}</div>
                              {(active || idx === 0) && <div className="text-[11px] text-zinc-400">{st.s}</div>}
                            </div>
                          </div>
                        );
                      })}
                    </div>

                    <div className="grid grid-cols-3 gap-2 pt-3 border-t border-[#1F1F24] text-[11px]">
                      <div>
                        <div className="text-zinc-500">Поставщик</div>
                        <div className="text-white font-medium">
                          RBXCRATE
                          {selectedOrder.merchant_rate ? ` · $${Number(selectedOrder.merchant_rate).toFixed(2)}/1k` : ""}
                        </div>
                        {selectedOrder.merchant_name && (
                          <div className="text-[10px] text-zinc-400 truncate">{selectedOrder.merchant_name}</div>
                        )}
                      </div>
                      <div>
                        <div className="text-zinc-500">Robux</div>
                        <div className="text-white font-medium">
                          {selectedOrder.ordered_robux} → {selectedOrder.provider_robux}
                        </div>
                      </div>
                      <div>
                        <div className="text-zinc-500">ID заявки</div>
                        <div className="text-white font-mono">fp_{selectedOrder.order_id}</div>
                      </div>
                    </div>

                    <div className="flex flex-wrap gap-2">
                      {!String(selectedOrder.order_id).startsWith("TEST") && (
                        <button
                          type="button"
                          onClick={() =>
                            window.electronAPI?.openExternal?.(
                              `https://funpay.com/orders/${selectedOrder.order_id}/`
                            )
                          }
                          className="px-3 py-1.5 rounded-lg bg-[#18181B] border border-[#27272A] text-xs text-white hover:border-[#22C55E]/50"
                        >
                          Открыть на FunPay ↗
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={async () => {
                          await syncAutoRobuxOrder(selectedOrder.order_id);
                          await load(true);
                        }}
                        className="px-3 py-1.5 rounded-lg bg-[#18181B] border border-[#27272A] text-xs text-white hover:border-[#22C55E]/50"
                      >
                        🔄 Сверить
                      </button>
                      {!String(selectedOrder.order_id).startsWith("TEST") && (
                        <button
                          type="button"
                          onClick={async () => {
                            try {
                              const res = await greetAutoRobuxOrder(selectedOrder.order_id);
                              await load(true);
                              if (res?.ok === false) {
                                window.alert(res?.error || res?.detail || "Не удалось отправить сообщение покупателю");
                              } else {
                                window.alert("✓ Приветствие отправлено покупателю в чат FunPay");
                              }
                            } catch (e) {
                              window.alert(e?.response?.data?.detail || e?.message || "Ошибка отправки сообщения");
                            }
                          }}
                          className="px-3 py-1.5 rounded-lg bg-[#18181B] border border-[#27272A] text-xs text-white hover:border-[#22C55E]/50"
                        >
                          💬 Написать покупателю заново
                        </button>
                      )}
                      {selectedOrder.state !== "completed" && (
                        <button
                          type="button"
                          onClick={async () => {
                            try {
                              const r = await forceAutoRobuxOrder(selectedOrder.order_id);
                              await load(true);
                              if (r?.ok === false) {
                                window.alert(r?.res || r?.detail || "Не удалось отправить заказ в RBXCRATE");
                              }
                            } catch (e) {
                              window.alert(e?.response?.data?.detail || e?.message || "Ошибка отправки заказа");
                            }
                          }}
                          className="px-3 py-1.5 rounded-lg bg-[#18181B] border border-[#27272A] text-xs text-[#22C55E] hover:border-[#22C55E]"
                        >
                          🚀 Отправить в RBXCRATE
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={async () => {
                          try {
                            const { createClient } = await import("../../api/workerApi");
                            await createClient().post(`/api/autorobux/orders/${selectedOrder.order_id}/pause`, {
                              paused: !selectedOrder.paused,
                            });
                            await load(true);
                          } catch (e) {
                            window.alert(e?.response?.data?.detail || e?.message || "Не удалось изменить статус паузы");
                          }
                        }}
                        className={`px-3 py-1.5 rounded-lg bg-[#18181B] border text-xs ${
                          selectedOrder.paused
                            ? "border-[#22C55E]/50 text-[#22C55E]"
                            : "border-amber-500/40 text-amber-400 hover:border-amber-400"
                        }`}
                      >
                        {selectedOrder.paused ? "▶ Возобновить автовыдачу" : "⏸ Стоп автовыдачу"}
                      </button>
                      <button
                        type="button"
                        onClick={async () => {
                          if (!window.confirm(`Сбросить заказ #${selectedOrder.order_id} и начать выдачу полностью заново?`)) return;
                          try {
                            const { createClient } = await import("../../api/workerApi");
                            const { data } = await createClient().post(`/api/autorobux/orders/${selectedOrder.order_id}/reset`);
                            await load(true);
                            if (data?.ok === false) {
                              window.alert(data?.error || data?.detail || "Не удалось сбросить заказ");
                            } else {
                              window.alert("✓ Заказ сброшен, покупателю отправлено стартовое сообщение");
                            }
                          } catch (e) {
                            window.alert(e?.response?.data?.detail || e?.message || "Ошибка сброса заказа");
                          }
                        }}
                        className="px-3 py-1.5 rounded-lg bg-[#18181B] border border-[#27272A] text-xs text-sky-400 hover:border-sky-400"
                      >
                        🔄 Начать выдачу заново
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setEditOrdRobux(String(selectedOrder.ordered_robux || ""));
                          setEditProvRobux("");
                          setManualOpen(false);
                          setEditRobuxOpen((v) => !v);
                        }}
                        className="px-3 py-1.5 rounded-lg bg-[#18181B] border border-[#27272A] text-xs text-purple-300 hover:border-purple-400"
                      >
                        ✏️ Изменить R$
                      </button>
                      {selectedOrder.state !== "completed" && selectedOrder.state !== "cancelled" && (
                        <button
                          type="button"
                          onClick={() => {
                            setEditRobuxOpen(false);
                            setManualOpen((v) => !v);
                          }}
                          className={`px-3 py-1.5 rounded-lg border text-xs font-medium transition ${
                            manualOpen
                              ? "bg-[#22C55E] border-[#22C55E] text-black"
                              : "bg-[#121C15] border-[#22C55E]/40 text-[#22C55E] hover:border-[#22C55E]"
                          }`}
                        >
                          📝 Ввести данные и выдать
                        </button>
                      )}
                    </div>
                    {manualOpen && (
                      <ManualRobuxDeliverForm
                        order={selectedOrder}
                        autoOrder={selectedOrder}
                        autoCfg={state?.config}
                        onCancel={() => setManualOpen(false)}
                        onSuccess={async (res) => {
                          if (res?.state) setState(res.state);
                          else await load(true);
                          setManualOpen(false);
                          const rateTxt = res?.merchant_rate ? ` ($${Number(res.merchant_rate).toFixed(2)}/1k)` : "";
                          setNotice(
                            res?.notified
                              ? `Заказ #${selectedOrder.order_id} в очереди RBXCRATE${rateTxt}. Покупатель оповещён в чате.`
                              : `Заказ #${selectedOrder.order_id} в очереди RBXCRATE${rateTxt}.`
                          );
                          setTimeout(() => setNotice(""), 4000);
                        }}
                      />
                    )}
                    {editRobuxOpen && (
                      <div className="bg-[#0B0B0D] border border-[#27272A] rounded-xl p-3 space-y-2.5">
                        <div className="text-[11px] font-medium text-zinc-300">
                          Изменить сумму выдачи для #{selectedOrder.order_id} (покупателю уйдёт уведомление в чат + команда !выдать)
                        </div>
                        <div className="grid grid-cols-2 gap-2">
                          <div>
                            <div className="text-[10px] text-zinc-400 mb-1">Покупатель получит (R$)</div>
                            <input
                              type="number"
                              min="1"
                              value={editOrdRobux}
                              onChange={(e) => setEditOrdRobux(e.target.value)}
                              placeholder="Напр. 279"
                              className="w-full bg-[#111114] border border-[#27272A] rounded-lg px-2.5 py-1.5 text-xs text-white outline-none focus:border-purple-400"
                            />
                          </div>
                          <div>
                            <div className="text-[10px] text-zinc-400 mb-1">Сумма пасса R$ (пусто = авто)</div>
                            <input
                              type="number"
                              min="1"
                              value={editProvRobux}
                              onChange={(e) => setEditProvRobux(e.target.value)}
                              placeholder="Авто по комиссии"
                              className="w-full bg-[#111114] border border-[#27272A] rounded-lg px-2.5 py-1.5 text-xs text-white outline-none focus:border-purple-400"
                            />
                          </div>
                        </div>
                        <div className="flex justify-end gap-2">
                          <button
                            type="button"
                            onClick={() => setEditRobuxOpen(false)}
                            className="px-3 py-1.5 rounded-lg bg-[#18181B] border border-[#27272A] text-xs text-zinc-400 hover:text-white"
                          >
                            Отмена
                          </button>
                          <button
                            type="button"
                            onClick={async () => {
                              const orderedVal = parseInt(String(editOrdRobux || "").trim(), 10);
                              if (!orderedVal || orderedVal <= 0) {
                                window.alert("Укажите корректное число Robux");
                                return;
                              }
                              const provVal = String(editProvRobux || "").trim()
                                ? parseInt(String(editProvRobux).trim(), 10)
                                : null;
                              try {
                                const { createClient } = await import("../../api/workerApi");
                                const { data } = await createClient().post(`/api/autorobux/orders/${selectedOrder.order_id}/robux`, {
                                  ordered_robux: orderedVal,
                                  provider_robux: provVal && provVal > 0 ? provVal : null,
                                });
                                setEditRobuxOpen(false);
                                await load(true);
                                if (data?.ok === false) {
                                  window.alert(data?.error || data?.detail || "Не удалось изменить сумму");
                                } else {
                                  window.alert(
                                    data?.notified
                                      ? "✓ Сумма обновлена, покупатель уведомлён в чате (ждёт !выдать)"
                                      : "✓ Сумма обновлена (чат не найден — нажмите «Написать покупателю заново»)"
                                  );
                                }
                              } catch (e) {
                                window.alert(e?.response?.data?.detail || e?.message || "Ошибка обновления суммы");
                              }
                            }}
                            className="px-3 py-1.5 rounded-lg bg-purple-600 hover:bg-purple-500 text-xs font-semibold text-white"
                          >
                            💾 Применить и уведомить
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          </div>

          {/* 4 Bottom Stat Cards */}
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            {[
              { label: "Всего заказов FunPay", val: state?.stats?.total_orders || 0 },
              { label: "Подтверждено RBXCRATE", val: state?.stats?.confirmed_rbxcrate || 0 },
              { label: "Активные", val: state?.stats?.active_orders || 0 },
              { label: "Robux в выполненных заказах", val: state?.stats?.completed_robux || 0 },
            ].map((c) => (
              <div key={c.label} className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4">
                <div className="text-[11px] text-zinc-400">{c.label}</div>
                <div className="text-xl font-bold text-white mt-1.5">{c.val}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* TAB 2: SETTINGS */}
      {tab === "settings" && cfgDraft && (
        <div className="space-y-4">
          {/* RBXCRATE Multi-Merchant Ladder */}
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <h3 className="text-sm font-semibold text-white">📊 Мерчанты RBXCRATE (лесенка курсов)</h3>
                <p className="text-xs text-zinc-400 mt-0.5">
                  Привяжите ключи мерчантов и укажите их курс ($/1k). При выдаче бот начнёт с самого дешёвого и пойдёт вверх, пока не выкупит заказ.
                </p>
              </div>
              <button
                type="button"
                disabled={busy}
                onClick={checkRbx}
                className="px-3.5 py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-xs font-medium text-white hover:border-[#22C55E]/50"
              >
                🔄 Проверить всё
              </button>
            </div>

            {/* Максимальный курс (защита от минуса) — всегда на виду сверху */}
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-[#0C0C0E] border border-[#22C55E]/30 px-4 py-3">
              <div>
                <div className="text-xs font-semibold text-white">
                  🛡️ Максимальный курс покупки ($/1k) — защита от минуса
                </div>
                <div className="text-[11px] text-zinc-400 mt-0.5">
                  Бот не будет покупать через мерчантов дороже этой цены (0 = без ограничений).
                </div>
              </div>
              <div className="flex items-center gap-2">
                <NumberInput
                  step="0.1"
                  value={cfgDraft.max_rate_usd ?? 0}
                  onChange={(val) => setCfgDraft({ ...cfgDraft, max_rate_usd: val })}
                  className="w-24 bg-[#111114] border border-[#27272A] rounded-xl px-3 py-1.5 text-xs text-white outline-none focus:border-[#22C55E]"
                />
                <button
                  type="button"
                  onClick={() => saveCfg({ max_rate_usd: Number(cfgDraft.max_rate_usd || 0) }, "Макс. курс сохранён")}
                  className="px-3 py-1.5 rounded-xl bg-[#22C55E] text-black text-xs font-semibold hover:brightness-110"
                >
                  💾 Сохранить
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-12 gap-2">
              <input
                type="text"
                inputMode="decimal"
                value={mRate}
                onChange={(e) => setMRate(e.target.value)}
                placeholder="Курс $ (напр. 2.8)"
                className="md:col-span-2 bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3 py-2 text-xs text-white outline-none"
              />
              <input
                type="text"
                value={mName}
                onChange={(e) => setMName(e.target.value)}
                placeholder="Название (необяз.)"
                className="md:col-span-3 bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3 py-2 text-xs text-white outline-none"
              />
              <input
                type="password"
                value={mKey}
                onChange={(e) => setMKey(e.target.value)}
                placeholder={mEditId ? "Новый API-ключ (пусто = оставить текущий)" : "API-ключ мерчанта RBXCRATE"}
                className="md:col-span-5 bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3 py-2 text-xs text-white outline-none"
              />
              <div className="md:col-span-2 flex gap-1.5">
                <button
                  type="button"
                  disabled={busy || !mRate.trim() || (!mEditId && !mKey.trim())}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      const res = await upsertAutoRobuxMerchant({
                        id: mEditId || undefined,
                        name: mName.trim(),
                        rate: mRate.replace(",", ".").trim(),
                        api_key: mKey.trim() || undefined,
                        enabled: true,
                      });
                      setState(res.state);
                      setCfgDraft(res.state.config);
                      setMEditId("");
                      setMRate("");
                      setMName("");
                      setMKey("");
                      setNotice(
                        res.check?.ok
                          ? `Мерчант сохранён (баланс $${Number(res.check.balance || 0).toFixed(2)})`
                          : "Мерчант сохранён"
                      );
                      setTimeout(() => setNotice(""), 2500);
                    } catch (e) {
                      setNotice(e?.response?.data?.detail || e.message || "Ошибка сохранения мерчанта");
                    } finally {
                      setBusy(false);
                    }
                  }}
                  className="flex-1 px-3 py-2 rounded-xl bg-[#22C55E] text-black text-xs font-semibold hover:brightness-110 disabled:opacity-40"
                >
                  {mEditId ? "💾 Сохранить" : "+ Добавить"}
                </button>
                {mEditId && (
                  <button
                    type="button"
                    onClick={() => {
                      setMEditId("");
                      setMRate("");
                      setMName("");
                      setMKey("");
                    }}
                    className="px-2.5 py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-zinc-300"
                  >
                    ✕
                  </button>
                )}
              </div>
            </div>

            {(cfgDraft.merchants || []).length > 0 ? (
              (() => {
                const allMerchants = cfgDraft.merchants || [];
                const cap = Number(cfgDraft.max_rate_usd || 0);
                const visibleMerchants = merchantsExpanded ? allMerchants : allMerchants.slice(0, 2);
                const hiddenCount = Math.max(0, allMerchants.length - 2);
                const aboveCapCount = cap > 0 ? allMerchants.filter((x) => Number(x.rate || 0) > cap + 1e-6).length : 0;
                return (
                  <div className="space-y-2">
                    {visibleMerchants.map((m, idx) => {
                      const st = rbxMarket.merchants_status?.[m.id];
                      const aboveCap = cap > 0 && Number(m.rate || 0) > cap + 1e-6;
                      return (
                        <div
                          key={m.id}
                          className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5 text-xs ${
                            aboveCap
                              ? "bg-[#11100C] border-amber-500/30 opacity-70"
                              : m.enabled
                              ? "bg-[#0C0C0E] border-[#1F1F24]"
                              : "bg-[#09090B] border-[#18181B] opacity-60"
                          }`}
                        >
                          <div className="flex flex-wrap items-center gap-2.5 min-w-0">
                            <span className="px-1.5 py-0.5 rounded bg-[#18181B] text-[10px] font-mono text-zinc-400">
                              #{idx + 1}
                            </span>
                            <span
                              className={`px-2 py-0.5 rounded-lg font-semibold ${
                                aboveCap ? "bg-amber-500/15 text-amber-300" : "bg-[#22C55E]/15 text-[#22C55E]"
                              }`}
                            >
                              ${Number(m.rate || 0).toFixed(2)}/1k
                            </span>
                            <span className="font-medium text-white">{m.name}</span>
                            <span className="text-[11px] font-mono text-zinc-500">{m.api_key_masked}</span>
                            {aboveCap && (
                              <span className="px-2 py-0.5 rounded bg-amber-500/15 text-[10px] text-amber-300">
                                ⛔ Выше потолка (${cap.toFixed(2)})
                              </span>
                            )}
                            {st && (
                              <span
                                className={`text-[11px] ${st.ok ? "text-[#22C55E]" : "text-red-400"}`}
                                title={st.err || ""}
                              >
                                {st.ok ? `· $${Number(st.balance || 0).toFixed(2)}` : `· Ошибка: ${st.err}`}
                              </span>
                            )}
                          </div>
                          <div className="flex items-center gap-2">
                            <button
                              type="button"
                              title="Проверить ключ мерчанта"
                              onClick={async () => {
                                setBusy(true);
                                try {
                                  const res = await checkAutoRobuxMerchant(m.id);
                                  setState(res.state);
                                  setCfgDraft(res.state.config);
                                } finally {
                                  setBusy(false);
                                }
                              }}
                              className="px-2 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-zinc-300 hover:border-[#22C55E]/50"
                            >
                              🔄
                            </button>
                            <button
                              type="button"
                              title="Редактировать курс / ключ"
                              onClick={() => {
                                setMEditId(m.id);
                                setMRate(String(m.rate));
                                setMName(m.name || "");
                                setMKey("");
                              }}
                              className="px-2 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-zinc-300 hover:border-[#22C55E]/50"
                            >
                              ✏️
                            </button>
                            <ToggleSwitch
                              checked={Boolean(m.enabled)}
                              onChange={async (v) => {
                                const res = await upsertAutoRobuxMerchant({
                                  id: m.id,
                                  name: m.name,
                                  rate: m.rate,
                                  enabled: v,
                                });
                                setState(res.state);
                                setCfgDraft(res.state.config);
                              }}
                            />
                            <button
                              type="button"
                              title="Удалить мерчанта"
                              onClick={async () => {
                                const next = await deleteAutoRobuxMerchant(m.id);
                                setState(next);
                                setCfgDraft(next.config);
                              }}
                              className="px-2 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-zinc-400 hover:text-red-400"
                            >
                              ✕
                            </button>
                          </div>
                        </div>
                      );
                    })}

                    {hiddenCount > 0 && (
                      <button
                        type="button"
                        onClick={() => setMerchantsExpanded((v) => !v)}
                        className="w-full py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-zinc-300 hover:text-white hover:border-[#22C55E]/40 transition"
                      >
                        {merchantsExpanded
                          ? "▲ Свернуть список (оставить 2)"
                          : `▼ Развернуть остальных мерчантов (+${hiddenCount}, всего ${allMerchants.length}${aboveCapCount > 0 ? ` · выше макс. курса: ${aboveCapCount}` : ""})`}
                      </button>
                    )}
                  </div>
                );
              })()
            ) : (
              <div className="text-[11px] text-zinc-500 bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3.5 py-2.5">
                Мерчанты ещё не добавлены — пока используется один основной ключ ниже. Добавьте 2–9 ключей (напр. 2.8, 3.0, 3.2 ...), чтобы автоматически выкупать с самого выгодного курса.
              </div>
            )}

            {rbxMarket.ok && rbxMarket.tiers?.length > 0 && (
              <div className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3 text-xs space-y-1">
                <div className="text-zinc-300 font-medium">
                  Баланс: <span className="text-[#22C55E]">${Number(rbxMarket.balance || 0).toFixed(2)}</span> ·
                  Общий сток: {Number(rbxMarket.stock?.robuxAvailable || 0).toLocaleString()} R$
                </div>
                <div className="flex flex-wrap gap-2 pt-1">
                  {rbxMarket.tiers.slice(0, 8).map((t, i) => (
                    <span key={i} className="px-2 py-0.5 rounded bg-[#18181B] border border-[#27272A] text-[11px] text-zinc-300">
                      ${Number(t.rate).toFixed(2)}/1k · {Number(t.totalRobuxAmount).toLocaleString()} R$
                    </span>
                  ))}
                </div>
              </div>
            )}

            {/* Legacy / fallback single API key */}
            <details className="pt-1 border-t border-[#1F1F24]" open={(cfgDraft.merchants || []).length === 0}>
              <summary className="text-xs text-zinc-400 cursor-pointer hover:text-zinc-200 py-1">
                🔑 Резервный одиночный ключ RBXCRATE ({cfgDraft.has_api_key ? `сохранён ${cfgDraft.api_key_masked}` : "не задан"})
              </summary>
              <div className="pt-2 space-y-2">
                <div className="flex flex-wrap gap-2">
                  <input
                    type="password"
                    value={newKey}
                    onChange={(e) => setNewKey(e.target.value)}
                    placeholder="Введите API-ключ RBXCRATE (если не используете список мерчантов)"
                    className="flex-1 min-w-[240px] bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3.5 py-2 text-xs text-white outline-none"
                  />
                  <button
                    type="button"
                    disabled={busy || !newKey.trim()}
                    onClick={async () => {
                      await saveCfg({ api_key: newKey.trim() }, "API-ключ сохранён");
                      setNewKey("");
                    }}
                    className="px-3.5 py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-xs font-medium text-white hover:border-[#22C55E]/50"
                  >
                    🔑 Сохранить ключ
                  </button>
                </div>
                {cfgDraft.has_api_key && (
                  <button
                    type="button"
                    onClick={async () => {
                      const next = await deleteAutoRobuxKey();
                      setState(next);
                      setCfgDraft(next.config);
                    }}
                    className="text-xs text-zinc-400 hover:text-red-400"
                  >
                    🗑 Удалить резервный ключ
                  </button>
                )}
              </div>
            </details>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {/* Delivery */}
            <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-4">
              <div>
                <h3 className="text-sm font-semibold text-white">Выдача и защита от минуса</h3>
                <p className="text-xs text-zinc-400">Как RBXCRATE обрабатывает новый заказ.</p>
              </div>
              <div className="flex items-center justify-between text-xs">
                <div>
                  <div className="text-white font-medium">Предзаказ (isPreOrder)</div>
                  <div className="text-[11px] text-zinc-400">Ставить в очередь, если мгновенного остатка не хватает.</div>
                </div>
                <ToggleSwitch
                  checked={Boolean(cfgDraft.is_pre_order)}
                  onChange={(v) => saveCfg({ is_pre_order: v })}
                />
              </div>
              <div className="flex items-center justify-between text-xs">
                <div>
                  <div className="text-white font-medium">Проверять владельца GamePass</div>
                  <div className="text-[11px] text-zinc-400">Сверяет владельца пасса с ником (групповые пассы не выкупаются).</div>
                </div>
                <ToggleSwitch
                  checked={Boolean(cfgDraft.check_ownership)}
                  onChange={(v) => saveCfg({ check_ownership: v })}
                />
              </div>
              <div className="space-y-2 pt-2 border-t border-[#1F1F24]">
                <div className="flex items-center justify-between text-xs">
                  <div>
                    <div className="text-zinc-200 font-medium">Отключать лоты при низком балансе</div>
                    <div className="text-[11px] text-zinc-400">
                      Автоматически выключать лоты GamePass, если баланс RBXCRATE ниже порога
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      const next = !(cfgDraft.auto_disable_lots ?? true);
                      setCfgDraft({ ...cfgDraft, auto_disable_lots: next });
                      saveCfg({ auto_disable_lots: next });
                    }}
                    className={`w-10 h-5 rounded-full transition relative ${
                      (cfgDraft.auto_disable_lots ?? true) ? "bg-[#22C55E]" : "bg-zinc-700"
                    }`}
                  >
                    <span
                      className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition ${
                        (cfgDraft.auto_disable_lots ?? true) ? "left-5" : "left-0.5"
                      }`}
                    />
                  </button>
                </div>
                <div className="space-y-1">
                  <div className="text-xs text-zinc-400">Минимальный баланс RBXCRATE ($)</div>
                  <div className="flex gap-2">
                    <NumberInput
                      step="0.5"
                      value={cfgDraft.min_balance_usd ?? 4}
                      onChange={(val) => setCfgDraft({ ...cfgDraft, min_balance_usd: val })}
                      className="flex-1 bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3 py-2 text-xs text-white outline-none"
                    />
                    <button
                      type="button"
                      onClick={() => saveCfg({ min_balance_usd: Number(cfgDraft.min_balance_usd ?? 4) })}
                      className="px-3 py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-white"
                    >
                      Сохранить
                    </button>
                  </div>
                </div>
              </div>
              <div className="flex items-center justify-between text-xs pt-2 border-t border-[#1F1F24]">
                <div>
                  <div className="text-white font-medium">🔄 Авто-остаток (chips/99 и лоты)</div>
                  <div className="text-[11px] text-zinc-400">Обновляет наличие по балансу и лимиту курса.</div>
                </div>
                <ToggleSwitch
                  checked={Boolean(cfgDraft.auto_sync_stock)}
                  onChange={(v) => saveCfg({ auto_sync_stock: v })}
                />
              </div>
              <div className="text-[11px] text-zinc-400 pt-2 border-t border-[#1F1F24]">
                💡 Минимальный и максимальный курс нужно задать на сайте RBXcrate.
              </div>
            </div>

            {/* Calculation Mode */}
            <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
              <div>
                <h3 className="text-sm font-semibold text-white">Расчёт Robux</h3>
                <p className="text-xs text-zinc-400">Правило фиксируется в заказе при создании.</p>
              </div>
              {[
                { id: "exact", title: "Без учёта комиссии (точное количество)", sub: "100 → отправляется 100 (покупателю придёт 70)" },
                { id: "add_percent", title: "Добавить процент", sub: `100 + ${cfgDraft.calc_percent || 0}%` },
                { id: "after_fee", title: "Комиссия на продавце (чистыми)", sub: "100 / 0.7 → 143 R$ (покупатель получает ровно 100)" },
              ].map((m) => (
                <div
                  key={m.id}
                  onClick={() => saveCfg({ calc_mode: m.id })}
                  className={`cursor-pointer rounded-xl border p-3 transition ${
                    cfgDraft.calc_mode === m.id
                      ? "border-[#22C55E] bg-[#121C15]"
                      : "border-[#1F1F24] bg-[#0C0C0E] hover:border-[#2E2E38]"
                  }`}
                >
                  <div className="text-xs font-semibold text-white">{m.title}</div>
                  <div className="text-[11px] text-zinc-400 mt-0.5">{m.sub}</div>
                </div>
              ))}
              <div className="flex items-center justify-between gap-2 pt-1">
                <NumberInput
                  value={cfgDraft.calc_percent ?? 0}
                  onChange={(val) => setCfgDraft({ ...cfgDraft, calc_percent: val })}
                  className="w-28 bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3 py-1.5 text-xs text-white outline-none"
                  placeholder="%"
                />
                <div className="text-xs text-[#22C55E]">Заказ 100 → поставщику {previewOut} Robux</div>
              </div>
            </div>
          </div>

          {/* Per-lot rules & FunPay filters */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
              <h3 className="text-sm font-semibold text-white">📌 Правила для разных лотов</h3>
              <p className="text-xs text-zinc-400">Переопределяют общий режим расчёта по ключевому слову в названии лота.</p>
              <div className="flex flex-wrap gap-2">
                <input
                  type="text"
                  value={ruleKw}
                  onChange={(e) => setRuleKw(e.target.value)}
                  placeholder="Ключевое слово (напр. чистыми)"
                  className="flex-1 min-w-[140px] bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3 py-1.5 text-xs text-white outline-none"
                />
                <select
                  value={ruleMode}
                  onChange={(e) => setRuleMode(e.target.value)}
                  className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-2.5 py-1.5 text-xs text-white outline-none"
                >
                  <option value="after_fee">Комиссия на продавце</option>
                  <option value="exact">Без комиссии</option>
                  <option value="add_percent">+ %</option>
                </select>
                <NumberInput
                  value={ruleOvr}
                  onChange={(val) => setRuleOvr(val)}
                  placeholder="Фикс R$"
                  className="w-24 bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-2.5 py-1.5 text-xs text-white outline-none"
                />
                <input
                  type="text"
                  inputMode="decimal"
                  value={ruleMaxRate}
                  onChange={(e) => setRuleMaxRate(e.target.value)}
                  placeholder="Макс. $"
                  className="w-20 bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-2.5 py-1.5 text-xs text-white outline-none"
                />
                <button
                  type="button"
                  onClick={() => {
                    if (!ruleKw.trim()) return;
                    const maxR = Number(String(ruleMaxRate || "0").replace(",", ".")) || 0;
                    const nextRules = [
                      ...(cfgDraft.lot_rules || []),
                      {
                        keyword: ruleKw.trim(),
                        mode: ruleMode,
                        percent: Number(cfgDraft.calc_percent || 0),
                        robux_override: Number(ruleOvr || 0),
                        max_rate: maxR,
                      },
                    ];
                    setRuleKw("");
                    setRuleOvr("");
                    setRuleMaxRate("");
                    saveCfg({ lot_rules: nextRules });
                  }}
                  className="px-3 py-1.5 rounded-xl bg-white text-black text-xs font-semibold"
                >
                  + Добавить
                </button>
              </div>
              <div className="space-y-1.5">
                {(cfgDraft.lot_rules || []).map((r, i) => (
                  <div key={i} className="flex items-center justify-between bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3 py-2 text-xs">
                    <span className="text-zinc-200">
                      <code>{r.keyword}</code> → <b>{r.mode}</b> {r.robux_override ? `(${r.robux_override} R$)` : ""}
                      {r.max_rate ? ` · до $${Number(r.max_rate).toFixed(2)}/1k` : ""}
                    </span>
                    <button
                      type="button"
                      onClick={() => saveCfg({ lot_rules: (cfgDraft.lot_rules || []).filter((_, idx) => idx !== i) })}
                      className="text-zinc-500 hover:text-red-400"
                    >
                      ✕
                    </button>
                  </div>
                ))}
              </div>
            </div>

            <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
              <h3 className="text-sm font-semibold text-white">Лоты FunPay и интервал</h3>
              <div className="flex items-center justify-between text-xs">
                <span className="text-zinc-300">Только категория Robux</span>
                <ToggleSwitch
                  checked={Boolean(cfgDraft.only_robux_category)}
                  onChange={(v) => saveCfg({ only_robux_category: v })}
                />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="text-[11px] text-zinc-400">Мин. Robux</label>
                  <NumberInput
                    value={cfgDraft.min_robux ?? 1}
                    min={1}
                    fallback={1}
                    onChange={(val) => setCfgDraft({ ...cfgDraft, min_robux: val })}
                    className="w-full mt-1 bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3 py-1.5 text-xs text-white outline-none"
                  />
                </div>
                <div>
                  <label className="text-[11px] text-zinc-400">Макс. Robux</label>
                  <NumberInput
                    value={cfgDraft.max_robux ?? 100000}
                    min={1}
                    fallback={100000}
                    onChange={(val) => setCfgDraft({ ...cfgDraft, max_robux: val })}
                    className="w-full mt-1 bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3 py-1.5 text-xs text-white outline-none"
                  />
                </div>
              </div>
              <div>
                <label className="text-[11px] text-zinc-400">Ключевые слова через запятую</label>
                <input
                  type="text"
                  value={cfgDraft.robux_keywords || ""}
                  onChange={(e) => setCfgDraft({ ...cfgDraft, robux_keywords: e.target.value })}
                  className="w-full mt-1 bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3 py-1.5 text-xs text-white outline-none"
                />
              </div>
              <button
                type="button"
                onClick={() =>
                  saveCfg({
                    min_robux: Number(cfgDraft.min_robux || 1),
                    max_robux: Number(cfgDraft.max_robux || 100000),
                    robux_keywords: cfgDraft.robux_keywords || "",
                  })
                }
                className="px-4 py-2 rounded-xl bg-white text-black text-xs font-semibold"
              >
                Сохранить фильтры
              </button>
            </div>
          </div>
        </div>
      )}

      {/* TAB 3: MESSAGES */}
      {tab === "messages" && (
        <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-white">Сообщения покупателю</h3>
              <p className="text-xs text-zinc-400">
                Переменные подставляются при отправке. Неизвестная переменная станет пустой.
              </p>
            </div>
            <button
              type="button"
              disabled={busy}
              onClick={() => saveCfg({ templates: tplDraft }, "Шаблоны сообщений сохранены")}
              className="px-4 py-2 rounded-xl bg-white text-black text-xs font-semibold hover:bg-zinc-200"
            >
              💾 Сохранить шаблоны
            </button>
          </div>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {Object.entries(TEMPLATE_LABELS).map(([key, label]) => (
              <div key={key} className="space-y-1.5">
                <div className="text-xs font-medium text-zinc-200">{label}</div>
                <textarea
                  rows={3}
                  value={tplDraft[key] || ""}
                  onChange={(e) => setTplDraft({ ...tplDraft, [key]: e.target.value })}
                  className="w-full bg-[#0C0C0E] border border-[#1F1F24] focus:border-[#22C55E]/50 rounded-xl p-3 text-xs text-white outline-none"
                />
                <div className="flex flex-wrap gap-1.5">
                  {TEMPLATE_VARS.map((v) => (
                    <span
                      key={v}
                      className="px-2 py-0.5 rounded bg-[#18181B] border border-[#27272A] text-[10px] font-mono text-zinc-400"
                    >
                      {v}
                    </span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* TAB 4: ORDERS RECONCILIATION */}
      {tab === "orders" && (
        <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-4">
          <div>
            <h3 className="text-sm font-semibold text-white">Сверка заявок RBXCRATE</h3>
            <p className="text-xs text-zinc-400">Проверьте закупку, отмену или данные по конкретному заказу FunPay.</p>
          </div>
          <input
            type="text"
            value={ordersSearch}
            onChange={(e) => setOrdersSearch(e.target.value)}
            placeholder="Номер заказа или ник"
            className="w-full sm:w-72 bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3.5 py-2 text-xs text-white outline-none"
          />
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="text-zinc-500 border-b border-[#1F1F24]">
                  <th className="py-2 pr-3">FunPay</th>
                  <th className="py-2 pr-3">Покупатель</th>
                  <th className="py-2 pr-3">Robux</th>
                  <th className="py-2 pr-3">RBXCRATE</th>
                  <th className="py-2 pr-3">Обновлён</th>
                  <th className="py-2 text-right">Действия</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#1A1A20]">
                {filteredTableOrders.map((o) => (
                  <tr key={o.order_id}>
                    <td className="py-3 pr-3 font-semibold text-white">#{o.order_id}</td>
                    <td className="py-3 pr-3">
                      <div className="text-white">{o.buyer_username || "—"}</div>
                      <div className="text-[11px] text-zinc-500">{o.roblox_username || "ник не указан"}</div>
                    </td>
                    <td className="py-3 pr-3 text-zinc-300">
                      {o.ordered_robux} → {o.provider_robux}
                    </td>
                    <td className="py-3 pr-3">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-medium ${
                          o.state === "completed"
                            ? "bg-[#22C55E]/15 text-[#22C55E]"
                            : "bg-zinc-800 text-zinc-300"
                        }`}
                      >
                        {o.rbx_status || o.state}
                      </span>
                    </td>
                    <td className="py-3 pr-3 text-zinc-400">{o.updated_label || "—"}</td>
                    <td className="py-3 text-right space-x-1.5">
                      {o.state !== "completed" && o.state !== "cancelled" && (
                        <button
                          type="button"
                          title="Ввести данные вручную и выдать"
                          onClick={() => {
                            setSelectedOid(o.order_id);
                            setEditRobuxOpen(false);
                            setManualOpen(true);
                            setTab("overview");
                          }}
                          className="px-2 py-1 rounded-lg bg-[#121C15] border border-[#22C55E]/40 text-[#22C55E] hover:border-[#22C55E]"
                        >
                          📝
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={async () => {
                          await syncAutoRobuxOrder(o.order_id);
                          await load(true);
                        }}
                        className="px-2 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-zinc-200 hover:border-[#22C55E]"
                      >
                        🔄
                      </button>
                      {o.state !== "completed" && (
                        <button
                          type="button"
                          onClick={async () => {
                            await cancelAutoRobuxOrder(o.order_id);
                            await load(true);
                          }}
                          className="px-2 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-zinc-200 hover:border-red-400"
                        >
                          ✕
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* TAB 5: LOGS */}
      {tab === "logs" && (
        <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">Логи</h3>
            <div className="flex gap-1 bg-[#18181B] border border-[#27272A] rounded-xl p-1 text-xs">
              {[
                { id: "all", label: "Все" },
                { id: "normal", label: "Обычные" },
                { id: "problems", label: "Проблемы" },
              ].map((f) => (
                <button
                  key={f.id}
                  type="button"
                  onClick={() => setLogFilter(f.id)}
                  className={`px-2.5 py-1 rounded-lg ${
                    logFilter === f.id ? "bg-white text-black font-semibold" : "text-zinc-400"
                  }`}
                >
                  {f.label}
                </button>
              ))}
            </div>
          </div>
          <div className="space-y-1.5 max-h-96 overflow-y-auto">
            {filteredLogs.length === 0 ? (
              <div className="py-8 text-center text-xs text-zinc-500">Записей пока нет</div>
            ) : (
              filteredLogs.map((l, idx) => (
                <div
                  key={idx}
                  className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3.5 py-2 text-xs flex items-center gap-3"
                >
                  <span className="text-zinc-500 font-mono shrink-0">{l.ts}</span>
                  <span
                    className={`px-1.5 py-0.5 rounded text-[10px] font-bold shrink-0 ${
                      l.level === "ERROR"
                        ? "bg-red-500/20 text-red-400"
                        : l.level === "WARN"
                        ? "bg-amber-500/20 text-amber-400"
                        : "bg-zinc-800 text-zinc-300"
                    }`}
                  >
                    {l.level}
                  </span>
                  <span className="text-zinc-200">{l.message}</span>
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {/* TAB 6: GUIDE */}
      {tab === "guide" && (
        <div className="space-y-4">
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
            <h3 className="text-sm font-bold text-white">🚀 Быстрый старт (4 шага)</h3>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
              <div className="bg-[#18181B] border border-[#27272A] rounded-xl p-3.5 space-y-1">
                <div className="font-semibold text-[#22C55E]">1. Подключите мерчантов RBXCRATE</div>
                <p className="text-zinc-400">
                  Перейдите во вкладку <b className="text-zinc-200">Настройки → 📊 Мерчанты RBXCRATE</b>, добавьте один основной ключ или несколько мерчантов с разными курсами (<code className="text-zinc-300">2.8, 3.0, 3.2 ...</code>) и нажмите <b className="text-zinc-200">🔄 Проверить всё</b>.
                </p>
              </div>
              <div className="bg-[#18181B] border border-[#27272A] rounded-xl p-3.5 space-y-1">
                <div className="font-semibold text-[#22C55E]">2. Настройте расчёт и потолок курса</div>
                <p className="text-zinc-400">
                  Укажите, кто покрывает комиссию Roblox 30% (вы или покупатель), включите при необходимости <b className="text-zinc-200">Предзаказ</b> и задайте общий или по-лотовый потолок курса ($/1k).
                </p>
              </div>
              <div className="bg-[#18181B] border border-[#27272A] rounded-xl p-3.5 space-y-1">
                <div className="font-semibold text-[#22C55E]">3. Запустите плагин</div>
                <p className="text-zinc-400">
                  Нажмите кнопку <b className="text-zinc-200">▶ Запустить</b> в правом верхнем углу. Плагин начнёт отслеживать новые заказы FunPay и чаты покупателей автоматически.
                </p>
              </div>
              <div className="bg-[#18181B] border border-[#27272A] rounded-xl p-3.5 space-y-1">
                <div className="font-semibold text-[#22C55E]">4. Проверьте через «Пробную продажу»</div>
                <p className="text-zinc-400">
                  Нажмите <b className="text-zinc-200">✏️ Пробная продажа</b>, чтобы протестировать весь сценарий диалога, поиск Game Pass и расчёт суммы без реальной оплаты.
                </p>
              </div>
            </div>
          </div>

          {/* Multi-merchant Guide Card */}
          <div className="bg-[#111114] border border-[#22C55E]/30 rounded-2xl p-5 space-y-3 text-xs">
            <h3 className="text-sm font-bold text-white">📊 Мульти-мерчант RBXCRATE (лесенка курсов): для чего и как</h3>
            <div className="space-y-2 text-zinc-300 leading-relaxed">
              <p className="text-zinc-400">
                <b className="text-white">Зачем это нужно:</b> по самым низким курсам на RBXCRATE (например, <code className="text-[#22C55E]">$2.80</code> или <code className="text-[#22C55E]">$3.00</code> за 1k) часто лежит мало робуксов — крупный заказ не сможет там выкупиться. А если держать один ключ сразу на <code className="text-zinc-200">$3.60</code>, вы теряете прибыль, когда в моменте есть более дешёвый сток. Лесенка мерчантов автоматически выкупает каждый заказ <b className="text-white">по минимальному доступному курсу</b>.
              </p>
              <div className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3.5 space-y-1.5">
                <div className="font-semibold text-[#22C55E]">Как настроить за 3 шага:</div>
                <ol className="list-decimal list-inside space-y-1 text-zinc-300">
                  <li>В личном кабинете <b>RBXCRATE</b> создайте несколько мерчантов под разные максимальные курсы — например: <code className="text-zinc-200">2.8, 3.0, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8</code>.</li>
                  <li>В приложении во вкладке <b className="text-white">Настройки → 📊 Мерчанты RBXCRATE</b> добавьте каждый API-ключ и укажите его курс (<code className="text-zinc-200">$/1k</code>). Бот сам отсортирует их от дешёвого к дорогому (<code className="text-zinc-200">#1, #2, #3...</code>).</li>
                  <li>При необходимости ограничьте верхнюю границу: глобально в поле <b className="text-white">Глобальный потолок курса</b> или точечно для отдельных лотов в блоке <b className="text-white">📌 Правила для разных лотов</b> (поле <code className="text-zinc-200">Макс. $</code>).</li>
                </ol>
              </div>
              <div className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3.5 space-y-1.5">
                <div className="font-semibold text-white">Как бот выкупает заказ (пример с курсами 2.8 → 3.0 → 3.2):</div>
                <ul className="list-disc list-inside space-y-1 text-zinc-400">
                  <li>Бот пробует мгновенный выкуп через самого дешёвого мерчанта <code className="text-zinc-200">$2.80</code>. Если робуксов по 2.8 мало или курс не подходит — не зависает в очереди, а сразу переходит к <code className="text-zinc-200">$3.00</code>, затем к <code className="text-zinc-200">$3.20</code>.</li>
                  <li>Как только один из мерчантов выкупает заказ — лесенка останавливается, а в заказе сохраняется курс и ключ именно этого мерчанта (для дальнейшей сверки статуса и отмены).</li>
                  <li>Если проблема на стороне покупателя (не найден GamePass, включён Regional Pricing, неверный ник) — перебор останавливается на первом шаге и покупателю сразу уходит подсказка.</li>
                  <li>Если мгновенного стока нет ни у одного из мерчантов, при включённой опции <b className="text-zinc-200">Предзаказ (isPreOrder)</b> заказ ставится в очередь через старшего разрешённого мерчанта.</li>
                </ul>
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-2.5 text-xs">
              <h3 className="text-sm font-bold text-white">📦 Как оформлять лоты на FunPay</h3>
              <p className="text-zinc-400 leading-relaxed">
                Чтобы плагин автоматически определял количество Robux в заказе, укажите число в названии или описании лота:
              </p>
              <ul className="space-y-1.5 text-zinc-300 list-disc list-inside">
                <li><code className="text-[#22C55E]">1000 Robux</code>, <code className="text-[#22C55E]">500 R$</code> или <code className="text-[#22C55E]">250 робуксов</code></li>
                <li>При покупке нескольких единиц (<code className="text-zinc-400">× 2 шт.</code>) плагин сам умножит сумму.</li>
                <li>Если клиент купит лот, где не указано число — используйте шаблон или выдачу вручную во вкладке <b className="text-zinc-200">Заказы</b>.</li>
              </ul>
            </div>

            <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-2.5 text-xs">
              <h3 className="text-sm font-bold text-white">💬 Команды и переменные</h3>
              <p className="text-zinc-400">Доступные команды в чате для покупателей (распознаются даже с пробелами после <code className="text-zinc-300">!</code>):</p>
              <ul className="space-y-1 text-zinc-300">
                <li><code className="text-[#22C55E]">!выдать</code> / <code className="text-[#22C55E]">!старт</code> — запускает выдачу или показывает текущий шаг</li>
                <li><code className="text-[#22C55E]">!гайд</code> — отправляет пошаговую инструкцию, как создать Game Pass</li>
                <li><code className="text-[#22C55E]">!режим</code> — показывает текущий режим выдачи и комиссию</li>
              </ul>
              <p className="text-zinc-400 pt-1">Переменные для текстов во вкладке «Сообщения»:</p>
              <div className="flex flex-wrap gap-1.5">
                {TEMPLATE_VARS.map((v) => (
                  <code key={v} className="px-2 py-0.5 rounded bg-[#18181B] border border-[#27272A] text-[#22C55E] text-[11px]">
                    {v}
                  </code>
                ))}
              </div>
            </div>
          </div>

          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-2 text-xs">
            <h3 className="text-sm font-bold text-white">⚙️ Как проходит автовыдача</h3>
            <p className="text-zinc-400 leading-relaxed">
              1) После оплаты заказа бот запрашивает у покупателя <b>Roblox username</b> →
              2) Проверяет профиль и его <b>Place ID</b> →
              3) Просит подтвердить данные (<code className="text-[#22C55E]">+</code> или <code className="text-zinc-300">-</code> для изменения) →
              4) Ищет Game Pass на нужную сумму (с учётом 30% комиссии) →
              5) Создаёт заказ на <b>RBXCRATE</b> и отслеживает выполнение. Если не хватает баланса или курс выше лимита — заказ ставится в очередь «Нужна проверка».
            </p>
          </div>
        </div>
      )}

      {/* MODAL: Select orders to send greetings */}
      {greetModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4">
          <div className="w-full max-w-lg bg-[#111114] border border-[#27272A] rounded-2xl p-5 space-y-4 text-xs">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-sm font-semibold text-white">💬 Разослать приветствия</h3>
                <p className="text-[11px] text-zinc-400 mt-0.5">
                  Выберите заказы, которым нужно отправить стартовое сообщение в чат FunPay.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setGreetModalOpen(false)}
                className="text-zinc-400 hover:text-white text-sm"
              >
                ✕
              </button>
            </div>

            {(() => {
              const eligible = (orders || []).filter(
                (o) => !["completed", "cancelled", "processing"].includes(o.state)
              );
              const toggleId = (id) =>
                setGreetSelectedIds((prev) =>
                  prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
                );
              return (
                <>
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => setGreetSelectedIds(eligible.filter((o) => !o.greeted).map((o) => o.order_id))}
                      className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-zinc-300 hover:text-white"
                    >
                      Без приветствия ({eligible.filter((o) => !o.greeted).length})
                    </button>
                    <button
                      type="button"
                      onClick={() => setGreetSelectedIds(eligible.map((o) => o.order_id))}
                      className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-zinc-300 hover:text-white"
                    >
                      Выбрать все ({eligible.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => setGreetSelectedIds([])}
                      className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-zinc-400 hover:text-white"
                    >
                      Снять все
                    </button>
                  </div>

                  <div className="max-h-64 overflow-y-auto space-y-1.5 pr-1">
                    {eligible.length === 0 ? (
                      <div className="py-6 text-center text-zinc-500 border border-[#1F1F24] rounded-xl">
                        Нет активных заказов для приветствия
                      </div>
                    ) : (
                      eligible.map((o) => {
                        const checked = greetSelectedIds.includes(o.order_id);
                        return (
                          <div
                            key={o.order_id}
                            role="button"
                            tabIndex={0}
                            onClick={() => toggleId(o.order_id)}
                            onKeyDown={(e) => {
                              if (e.key === " " || e.key === "Enter") {
                                e.preventDefault();
                                toggleId(o.order_id);
                              }
                            }}
                            className={`flex items-center justify-between gap-3 rounded-xl border px-3 py-2 cursor-pointer select-none transition ${
                              checked
                                ? "border-[#22C55E]/70 bg-[#121C15] shadow-[0_0_16px_-8px_rgba(34,197,94,0.5)]"
                                : "border-[#1F1F24] bg-[#0C0C0E] hover:border-zinc-700"
                            }`}
                          >
                            <div className="flex items-center gap-2.5 min-w-0">
                              <div className="min-w-0">
                                <div className="text-white font-semibold flex items-center gap-2">
                                  <span>#{o.order_id} · {o.buyer_username || "Покупатель"}</span>
                                  {checked && (
                                    <span className="px-1.5 py-0.5 rounded-full text-[10px] bg-[#22C55E]/20 text-[#22C55E] border border-[#22C55E]/40">
                                      ✓ Выбран
                                    </span>
                                  )}
                                </div>
                                <div className="text-[11px] text-zinc-400">
                                  {o.ordered_robux} R$ → {o.provider_robux} R$ · {o.rbx_status || o.state}
                                </div>
                              </div>
                            </div>
                            <span
                              className={`text-[10px] px-2 py-0.5 rounded shrink-0 ${
                                o.greeted ? "bg-zinc-800 text-zinc-400" : "bg-[#22C55E]/15 text-[#22C55E]"
                              }`}
                            >
                              {o.greeted ? "Отправлялось" : "Не отправлено"}
                            </span>
                          </div>
                        );
                      })
                    )}
                  </div>

                  <div className="flex flex-wrap justify-end gap-2 pt-2 border-t border-[#1F1F24]">
                    <button
                      type="button"
                      disabled={greetBusy}
                      onClick={() => setGreetModalOpen(false)}
                      className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-zinc-300"
                    >
                      Отмена
                    </button>
                    <button
                      type="button"
                      disabled={greetBusy || greetSelectedIds.length === 0}
                      onClick={async () => {
                        setGreetBusy(true);
                        try {
                          const res = await resumeAutoRobuxOrders(greetSelectedIds, true);
                          if (res?.state) setState(res.state);
                          else await load(true);
                          setGreetModalOpen(false);
                          setNotice(`Отправлено приветствий: ${res?.sent ?? 0}`);
                          setTimeout(() => setNotice(""), 3000);
                        } catch (e) {
                          window.alert(e?.response?.data?.detail || e?.message || "Ошибка отправки");
                        } finally {
                          setGreetBusy(false);
                        }
                      }}
                      className="px-3.5 py-1.5 rounded-xl bg-[#22C55E] text-black font-semibold disabled:opacity-40"
                    >
                      {greetBusy ? "Отправка..." : `💬 Отправить выбранным (${greetSelectedIds.length})`}
                    </button>
                  </div>
                </>
              );
            })()}
          </div>
        </div>
      )}

      {/* MODAL: Clear orders queue */}
      {clearModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4">
          <div className="w-full max-w-lg bg-[#111114] border border-[#27272A] rounded-2xl p-5 space-y-4 text-xs">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-sm font-semibold text-white">🧹 Очистить очередь заказов</h3>
                <p className="text-[11px] text-zinc-400 mt-0.5">
                  Удаляет выбранные или все заказы из списка плагина (на FunPay заказы не затрагиваются).
                </p>
              </div>
              <button
                type="button"
                onClick={() => setClearModalOpen(false)}
                className="text-zinc-400 hover:text-white text-sm"
              >
                ✕
              </button>
            </div>

            {(() => {
              const toggleClear = (id) =>
                setClearSelectedIds((prev) =>
                  prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
                );
              return (
                <>
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() =>
                        setClearSelectedIds(
                          (orders || [])
                            .filter((o) => ["completed", "cancelled"].includes(o.state))
                            .map((o) => o.order_id)
                        )
                      }
                      className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-zinc-300 hover:text-white"
                    >
                      Завершённые/отменённые
                    </button>
                    <button
                      type="button"
                      onClick={() => setClearSelectedIds((orders || []).map((o) => o.order_id))}
                      className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-zinc-300 hover:text-white"
                    >
                      Выбрать все ({orders.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => setClearSelectedIds([])}
                      className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-zinc-400 hover:text-white"
                    >
                      Снять все
                    </button>
                  </div>

                  <div className="max-h-64 overflow-y-auto space-y-1.5 pr-1">
                    {orders.length === 0 ? (
                      <div className="py-6 text-center text-zinc-500 border border-[#1F1F24] rounded-xl">
                        Очередь уже пуста
                      </div>
                    ) : (
                      orders.map((o) => {
                        const checked = clearSelectedIds.includes(o.order_id);
                        return (
                          <div
                            key={o.order_id}
                            role="button"
                            tabIndex={0}
                            onClick={() => toggleClear(o.order_id)}
                            onKeyDown={(e) => {
                              if (e.key === " " || e.key === "Enter") {
                                e.preventDefault();
                                toggleClear(o.order_id);
                              }
                            }}
                            className={`flex items-center justify-between gap-3 rounded-xl border px-3 py-2 cursor-pointer select-none transition ${
                              checked
                                ? "border-red-500/60 bg-red-500/15 shadow-[0_0_16px_-8px_rgba(239,68,68,0.5)]"
                                : "border-[#1F1F24] bg-[#0C0C0E] hover:border-zinc-700"
                            }`}
                          >
                            <div className="min-w-0 flex-1">
                              <div className="text-white font-semibold flex items-center gap-2">
                                <span>#{o.order_id} · {o.buyer_username || "Покупатель"}</span>
                                {checked && (
                                  <span className="px-1.5 py-0.5 rounded-full text-[10px] bg-red-500/20 text-red-300 border border-red-400/40">
                                    ✓ К удалению
                                  </span>
                                )}
                              </div>
                              <div className="text-[11px] text-zinc-400">
                                {o.ordered_robux} → {o.provider_robux} R$ · {o.rbx_status || o.state}
                              </div>
                            </div>
                          </div>
                        );
                      })
                    )}
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-[#1F1F24]">
                    <button
                      type="button"
                      disabled={clearBusy || orders.length === 0}
                      onClick={async () => {
                        if (!window.confirm(`Очистить ВСЮ очередь (${orders.length} заказов)?`)) return;
                        setClearBusy(true);
                        try {
                          const res = await clearAutoRobuxOrders("all", []);
                          if (res?.state) setState(res.state);
                          else await load(true);
                          setSelectedOid("");
                          setClearModalOpen(false);
                          setNotice(`Очередь очищена (удалено: ${res?.removed ?? 0})`);
                          setTimeout(() => setNotice(""), 3000);
                        } finally {
                          setClearBusy(false);
                        }
                      }}
                      className="px-3 py-1.5 rounded-xl bg-red-500/15 border border-red-500/40 text-red-300 hover:bg-red-500/25 disabled:opacity-40"
                    >
                      🗑 Очистить всю очередь
                    </button>
                    <div className="flex gap-2">
                      <button
                        type="button"
                        disabled={clearBusy}
                        onClick={() => setClearModalOpen(false)}
                        className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-zinc-300"
                      >
                        Отмена
                      </button>
                      <button
                        type="button"
                        disabled={clearBusy || clearSelectedIds.length === 0}
                        onClick={async () => {
                          setClearBusy(true);
                          try {
                            const res = await clearAutoRobuxOrders("selected", clearSelectedIds);
                            if (res?.state) setState(res.state);
                            else await load(true);
                            setClearModalOpen(false);
                            setNotice(`Удалено заказов из очереди: ${res?.removed ?? 0}`);
                            setTimeout(() => setNotice(""), 3000);
                          } finally {
                            setClearBusy(false);
                          }
                        }}
                        className="px-3.5 py-1.5 rounded-xl bg-red-600 text-white font-semibold hover:bg-red-500 disabled:opacity-40"
                      >
                        {clearBusy ? "Удаление..." : `🗑 Удалить выбранные (${clearSelectedIds.length})`}
                      </button>
                    </div>
                  </div>
                </>
              );
            })()}
          </div>
        </div>
      )}
    </div>
  );
}

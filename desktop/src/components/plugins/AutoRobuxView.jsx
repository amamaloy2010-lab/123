import { useEffect, useMemo, useState } from "react";
import NumberInput from "../NumberInput";
import {
  cancelAutoRobuxOrder,
  checkAutoRobuxConnection,
  createAutoRobuxTestSale,
  deleteAutoRobuxKey,
  fetchAutoRobuxState,
  forceAutoRobuxOrder,
  greetAutoRobuxOrder,
  resumeAutoRobuxOrders,
  startPlugin,
  stopPlugin,
  syncAutoRobuxOrder,
  updateAutoRobuxConfig,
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

  // Settings local draft
  const [newKey, setNewKey] = useState("");
  const [cfgDraft, setCfgDraft] = useState(null);
  const [tplDraft, setTplDraft] = useState({});
  const [ruleKw, setRuleKw] = useState("");
  const [ruleMode, setRuleMode] = useState("after_fee");
  const [ruleOvr, setRuleOvr] = useState("");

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
      if (!selectedOid && data.orders?.length) {
        setSelectedOid(data.orders[0].order_id);
      }
    } catch (e) {
      setNotice(e?.response?.data?.detail || e.message || "Ошибка загрузки");
    } finally {
      if (!silent) setLoading(false);
    }
  };

  useEffect(() => {
    load();
    const id = setInterval(() => load(true), 5000);
    return () => clearInterval(id);
  }, []);

  const isRunning = Boolean(state?.config?.enabled || plugin?.running || plugin?.enabled);

  const toggleRun = async () => {
    setBusy(true);
    try {
      if (isRunning) {
        await stopPlugin(plugin.name);
        await updateAutoRobuxConfig({ enabled: false });
      } else {
        await startPlugin(plugin.name);
        await updateAutoRobuxConfig({ enabled: true });
      }
      await load(true);
      onPluginToggled?.(!isRunning);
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
                <div className="text-[11px] text-zinc-400">API-ключ</div>
                <div className={`text-xs font-medium mt-0.5 ${state?.config?.has_api_key ? "text-[#22C55E]" : "text-amber-400"}`}>
                  • {state?.config?.has_api_key ? `Ключ сохранён (${state.config.api_key_masked})` : "Не задан"}
                </div>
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
              <div className="flex items-center gap-3">
                <button
                  type="button"
                  onClick={async () => {
                    try {
                      const res = await resumeAutoRobuxOrders();
                      await load(true);
                      window.alert(`Готово: отправлено приветствий — ${res?.sent ?? 0}`);
                    } catch (e) {
                      window.alert(e?.response?.data?.detail || e?.message || "Ошибка отправки приветствий");
                    }
                  }}
                  className="text-xs px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-white hover:border-[#22C55E]/50"
                >
                  💬 Разослать приветствия
                </button>
                <button
                  type="button"
                  onClick={() => setTab("orders")}
                  className="text-xs text-zinc-400 hover:text-[#22C55E]"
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
                        <div className="text-white font-medium">RBXCRATE</div>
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
                            await forceAutoRobuxOrder(selectedOrder.order_id);
                            await load(true);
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
                          setEditRobuxOpen((v) => !v);
                        }}
                        className="px-3 py-1.5 rounded-lg bg-[#18181B] border border-[#27272A] text-xs text-purple-300 hover:border-purple-400"
                      >
                        ✏️ Изменить R$
                      </button>
                    </div>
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
          {/* RBXCRATE Key Card */}
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
            <div>
              <h3 className="text-sm font-semibold text-white">🔑 RBXCRATE</h3>
              <p className="text-xs text-zinc-400 mt-0.5">
                Один Merchant API-ключ для всех аккаунтов FunPay. Проверка покажет баланс, доступные курсы и сток.
              </p>
            </div>
            <div className="text-xs text-[#22C55E]">
              {cfgDraft.has_api_key ? `Ключ сохранён (${cfgDraft.api_key_masked})` : "Ключ не задан"}
            </div>
            <div className="flex flex-wrap gap-2">
              <input
                type="password"
                value={newKey}
                onChange={(e) => setNewKey(e.target.value)}
                placeholder="Введите новый API-ключ RBXCRATE для замены"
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
              <button
                type="button"
                disabled={busy}
                onClick={checkRbx}
                className="px-3.5 py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-xs font-medium text-white hover:border-[#22C55E]/50"
              >
                🔄 Проверить подключение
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
                🗑 Удалить сохранённый ключ
              </button>
            )}
            {rbxMarket.ok && rbxMarket.tiers?.length > 0 && (
              <div className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3 text-xs space-y-1">
                <div className="text-zinc-300 font-medium">
                  Баланс: <span className="text-[#22C55E]">${Number(rbxMarket.balance || 0).toFixed(2)}</span> ·
                  Общий сток: {Number(rbxMarket.stock?.robuxAvailable || 0).toLocaleString()} R$
                </div>
                <div className="flex flex-wrap gap-2 pt-1">
                  {rbxMarket.tiers.slice(0, 6).map((t, i) => (
                    <span key={i} className="px-2 py-0.5 rounded bg-[#18181B] border border-[#27272A] text-[11px] text-zinc-300">
                      ${Number(t.rate).toFixed(2)}/1k · {Number(t.totalRobuxAmount).toLocaleString()} R$
                    </span>
                  ))}
                </div>
              </div>
            )}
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
                <button
                  type="button"
                  onClick={() => {
                    if (!ruleKw.trim()) return;
                    const nextRules = [
                      ...(cfgDraft.lot_rules || []),
                      { keyword: ruleKw.trim(), mode: ruleMode, percent: Number(cfgDraft.calc_percent || 0), robux_override: Number(ruleOvr || 0) },
                    ];
                    setRuleKw("");
                    setRuleOvr("");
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
                <div className="font-semibold text-[#22C55E]">1. Подключите RBXCRATE API</div>
                <p className="text-zinc-400">
                  Перейдите во вкладку <b className="text-zinc-200">Настройки</b>, вставьте ваш API-ключ от RBXCRATE и нажмите <b className="text-zinc-200">Проверить и сохранить</b>. Убедитесь, что отображается баланс и курс.
                </p>
              </div>
              <div className="bg-[#18181B] border border-[#27272A] rounded-xl p-3.5 space-y-1">
                <div className="font-semibold text-[#22C55E]">2. Настройте курс и комиссию</div>
                <p className="text-zinc-400">
                  Задайте максимальный курс ($ за 1000 Robux), режим выдачи (Быстрая / Предзаказ) и укажите, кто покрывает комиссию Roblox 30% (вы или покупатель).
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
              <p className="text-zinc-400">Доступные команды в чате для покупателей:</p>
              <ul className="space-y-1 text-zinc-300">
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
    </div>
  );
}

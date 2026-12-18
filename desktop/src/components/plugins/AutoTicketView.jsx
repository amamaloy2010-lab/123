import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  clearAutoTicketCooldown,
  clearAutoTicketHistory,
  fetchAutoTicketState,
  scanAutoTicketOverdue,
  sendAutoTicket,
  testAutoTicketConnection,
  updateAutoTicketConfig,
} from "../../api/pluginsApi";
import { formatWorkerError } from "../../api/workerApi";

const TABS = [
  { id: "orders", label: "Просроченные заказы", icon: "📦" },
  { id: "settings", label: "Настройки и шаблон", icon: "⚙️" },
  { id: "history", label: "История тикетов", icon: "🎫" },
  { id: "logs", label: "Логи", icon: "📜" },
  { id: "guide", label: "Инструкция", icon: "📖" },
];

const inputCls =
  "w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white outline-none focus:border-[#22C55E]";
const cardCls = "bg-[#111114] border border-[#1F1F24] rounded-2xl p-4";

function Switch({ checked, onChange, disabled = false }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={Boolean(checked)}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={`w-10 h-5 rounded-full transition-colors duration-300 relative shrink-0 disabled:opacity-40 disabled:cursor-not-allowed ${
        checked ? "bg-[#22C55E]" : "bg-zinc-700"
      }`}
    >
      <span
        className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition-all duration-300 ${
          checked ? "left-5" : "left-0.5"
        }`}
      />
    </button>
  );
}

function formatAgeHours(hours) {
  const h = Number(hours || 0);
  if (h < 24) return `${h.toFixed(1)} ч`;
  const days = Math.floor(h / 24);
  const rem = Math.round(h % 24);
  return `${days} дн.${rem ? ` ${rem} ч` : ""}`;
}

function formatTs(ts) {
  if (!ts) return "—";
  return new Date(Number(ts) * 1000).toLocaleString("ru-RU", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function openExternal(url) {
  if (!url) return;
  if (window.electronAPI?.openExternal) window.electronAPI.openExternal(url);
  else window.open(url, "_blank", "noopener,noreferrer");
}

export default function AutoTicketView({ onBack, onPluginToggled } = {}) {
  const [tab, setTab] = useState("orders");
  const [state, setState] = useState(null);
  const [draft, setDraft] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState(null); // { type: 'success'|'warn'|'error'|'info', text }

  const [orderSearch, setOrderSearch] = useState("");
  const [orderFilter, setOrderFilter] = useState("all"); // all | eligible | cooldown | excluded
  const [selectedIds, setSelectedIds] = useState([]);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [newCatInput, setNewCatInput] = useState("");
  const [newKwInput, setNewKwInput] = useState("");
  const stateGenRef = useRef(0);

  const setBanner = (text, type = "success") => {
    if (!text) {
      setNotice(null);
      return;
    }
    setNotice(typeof text === "string" ? { type, text } : text);
  };

  const applyState = useCallback(
    (next, msg = "", type = "success") => {
      if (next) {
        stateGenRef.current += 1;
        setState(next);
        setDraft(JSON.parse(JSON.stringify(next.config || {})));
        if (typeof next?.config?.enabled === "boolean") {
          onPluginToggled?.(next.config.enabled);
        }
      }
      if (msg) setBanner(msg, type);
    },
    [onPluginToggled]
  );

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    const gen = stateGenRef.current;
    try {
      const data = await fetchAutoTicketState();
      if (silent && gen !== stateGenRef.current) return;
      setState(data);
      setDraft((prev) => (silent && prev ? prev : JSON.parse(JSON.stringify(data.config || {}))));
    } catch (e) {
      if (!silent) setBanner(formatWorkerError(e, "Не удалось загрузить AutoTicket"), "error");
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    load(false);
    const t = setInterval(() => load(true), 12000);
    return () => clearInterval(t);
  }, [load]);

  const cfg = draft || state?.config || {};
  const enabled = Boolean(state?.config?.enabled ?? cfg.enabled);
  const support = state?.support || {};
  const stats = state?.stats || {};
  const overdueOrders = state?.overdue_orders || [];
  const history = state?.tickets_history || [];
  const logs = state?.logs || [];

  const filteredOrders = useMemo(() => {
    const q = orderSearch.trim().toLowerCase();
    return overdueOrders.filter((o) => {
      if (orderFilter === "eligible" && (o.excluded || o.in_cooldown)) return false;
      if (orderFilter === "cooldown" && (!o.in_cooldown || o.excluded)) return false;
      if (orderFilter === "excluded" && !o.excluded) return false;
      if (q) {
        const hay = `${o.order_id} ${o.description} ${o.buyer} ${o.subcategory_name} ${o.subcategory_id}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [overdueOrders, orderFilter, orderSearch]);

  const eligibleOrders = useMemo(
    () => overdueOrders.filter((o) => !o.excluded && !o.in_cooldown),
    [overdueOrders]
  );

  const setCfgField = (k, v) => setDraft((prev) => ({ ...(prev || cfg), [k]: v }));

  const saveConfig = async (patch = null, okMsg = "Настройки AutoTicket сохранены") => {
    setBusy(true);
    try {
      let payload = patch;
      if (!payload) {
        const { enabled: _omit, ...rest } = cfg;
        payload = rest;
      }
      const next = await updateAutoTicketConfig(payload);
      applyState(next, okMsg, "success");
    } catch (e) {
      setBanner(formatWorkerError(e, "Не удалось сохранить настройки"), "error");
    } finally {
      setBusy(false);
    }
  };

  const toggleSelect = (oid) => {
    setSelectedIds((prev) => (prev.includes(oid) ? prev.filter((x) => x !== oid) : [...prev, oid]));
  };

  const previewText = useMemo(() => {
    const sampleIds =
      selectedIds.length > 0
        ? selectedIds.slice(0, 5)
        : eligibleOrders.slice(0, 3).map((o) => o.order_id);
    const ids = sampleIds.length ? sampleIds : ["ABC12345", "XYZ67890"];
    const tpl = String(cfg.message_template || "1. {order_ids}\n2. Нету");
    return tpl
      .replaceAll("{order_ids}", ids.map((id) => `#${id}`).join(", "))
      .replaceAll("{order_ids_plain}", ids.join(", "))
      .replaceAll("{count}", String(ids.length))
      .replaceAll("{username}", support.username || "Seller");
  }, [cfg.message_template, selectedIds, eligibleOrders, support.username]);

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={onBack}
            className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-zinc-300 hover:text-white transition"
          >
            ← Плагины
          </button>
          <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-emerald-500/25 to-cyan-500/20 border border-emerald-400/35 flex items-center justify-center text-lg">
            🎫
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-lg font-bold text-white">AutoTicket</h1>
              <span
                className={`px-2 py-0.5 rounded-full text-[10px] border font-medium ${
                  enabled
                    ? "bg-[#22C55E]/15 text-[#22C55E] border-[#22C55E]/30"
                    : "bg-zinc-800 text-zinc-400 border-zinc-700"
                }`}
              >
                {enabled ? "Активен" : "Остановлен"}
              </span>
            </div>
            <p className="text-[11px] text-zinc-400">
              Автоматические тикеты в support.funpay.com по просроченным заказам (&gt; {cfg.min_order_age_hours || 24} ч)
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              setBanner("Проверяем авторизацию на support.funpay.com...", "info");
              try {
                const res = await testAutoTicketConnection();
                applyState(
                  res.state,
                  res.ok
                    ? `✅ Подключено к support.funpay.com (${res.username || "OK"})`
                    : `Ошибка support.funpay.com: ${res.error}`,
                  res.ok ? "success" : "error"
                );
              } catch (e) {
                setBanner(formatWorkerError(e, "Не удалось проверить support.funpay.com"), "error");
              } finally {
                setBusy(false);
              }
            }}
            className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-cyan-300 hover:border-cyan-400/50 disabled:opacity-45"
          >
            🔗 Проверить поддержку
          </button>
          <div className="flex items-center gap-2 bg-[#111114] border border-[#1F1F24] rounded-xl px-3 py-1.5">
            <span className="text-xs text-zinc-300">Авторабота</span>
            <Switch
              checked={enabled}
              disabled={busy}
              onChange={(val) => saveConfig({ enabled: val }, val ? "AutoTicket включён" : "AutoTicket остановлен")}
            />
          </div>
        </div>
      </div>

      {notice && (
        <div
          className={`rounded-xl border px-3.5 py-2 text-xs flex items-center justify-between gap-2 ${
            notice.type === "error"
              ? "border-rose-500/40 bg-rose-500/10 text-rose-300"
              : notice.type === "warn"
              ? "border-amber-500/40 bg-amber-500/10 text-amber-300"
              : notice.type === "info"
              ? "border-sky-500/40 bg-sky-500/10 text-sky-300"
              : "border-[#22C55E]/35 bg-[#22C55E]/10 text-[#22C55E]"
          }`}
        >
          <span>{notice.text}</span>
          <button type="button" onClick={() => setNotice(null)} className="opacity-70 hover:opacity-100 shrink-0">
            ✕
          </button>
        </div>
      )}

      {/* KPI */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <div className={cardCls}>
          <div className="text-[11px] text-zinc-400">Готовы к тикету</div>
          <div className="text-xl font-bold text-[#22C55E] mt-1">{stats.eligible ?? 0}</div>
          <div className="text-[10px] text-zinc-500 mt-0.5">Всего просрочено: {stats.total_overdue ?? 0}</div>
        </div>
        <div className={cardCls}>
          <div className="text-[11px] text-zinc-400">В кулдауне / Искл.</div>
          <div className="text-xl font-bold text-amber-300 mt-1">
            {stats.in_cooldown ?? 0} <span className="text-xs font-normal text-zinc-500">/ {stats.excluded ?? 0}</span>
          </div>
          <div className="text-[10px] text-zinc-500 mt-0.5">Антидубль: {cfg.order_cooldown_hours || 24} ч</div>
        </div>
        <div className={cardCls}>
          <div className="text-[11px] text-zinc-400">Поддержка FunPay</div>
          <div className="text-sm font-bold text-white mt-1.5 truncate">
            {support.username || (support.error ? "Ошибка входа" : "Не проверено")}
          </div>
          <div className="text-[10px] text-zinc-500 mt-0.5 truncate">
            {support.error ? support.error : support.checked_at ? `Проверено ${formatTs(support.checked_at)}` : "Нажмите «Проверить»"}
          </div>
        </div>
        <div className={cardCls}>
          <div className="text-[11px] text-zinc-400">Отправлено тикетов</div>
          <div className="text-xl font-bold text-cyan-300 mt-1">{stats.sent_tickets_total ?? 0}</div>
          <div className="text-[10px] text-zinc-500 mt-0.5">
            {stats.next_auto_send_at
              ? `След. авто: ${formatTs(stats.next_auto_send_at)}`
              : cfg.auto_send_enabled
              ? "По расписанию"
              : "Автоотправка выкл."}
          </div>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex flex-wrap gap-1.5 border-b border-[#1F1F24] pb-2">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setTab(t.id)}
            className={`px-3 py-1.5 rounded-xl text-xs font-medium transition ${
              tab === t.id
                ? "bg-[#18181B] text-white border border-[#22C55E]/40"
                : "text-zinc-400 hover:text-white hover:bg-[#141418]"
            }`}
          >
            {t.icon} {t.label}
          </button>
        ))}
      </div>

      {loading && !state ? (
        <div className="py-12 text-center text-xs text-zinc-500">Загрузка AutoTicket...</div>
      ) : tab === "orders" ? (
        <div className={`${cardCls} space-y-3`}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-white">Зависшие неодобренные заказы</h3>
              <p className="text-[11px] text-zinc-400">
                Показаны оплаченные заказы старше {cfg.min_order_age_hours || 24} ч. Последняя проверка:{" "}
                {cfg.last_check_at ? formatTs(cfg.last_check_at) : "ещё не запускалась"}
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  setBanner("Сканируем оплаченные заказы на FunPay...", "info");
                  try {
                    const next = await scanAutoTicketOverdue();
                    applyState(
                      next,
                      `Найдено просроченных заказов: ${next?.stats?.total_overdue ?? 0} (готово к тикету: ${next?.stats?.eligible ?? 0})`
                    );
                  } catch (e) {
                    setBanner(formatWorkerError(e, "Ошибка проверки заказов"), "error");
                  } finally {
                    setBusy(false);
                  }
                }}
                className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-white hover:border-cyan-400/50 disabled:opacity-45"
              >
                🔍 Проверить заказы
              </button>
              <button
                type="button"
                disabled={busy || (selectedIds.length === 0 && eligibleOrders.length === 0)}
                onClick={async () => {
                  setBusy(true);
                  const targets = selectedIds.length > 0 ? selectedIds : null;
                  setBanner("Отправляем тикет в support.funpay.com...", "info");
                  try {
                    const res = await sendAutoTicket(targets, { respectCooldown: targets === null });
                    setSelectedIds([]);
                    applyState(
                      res.state,
                      `🎫 Тикет #${res?.ticket?.ticket_id || "создан"} отправлен (${res?.ticket?.order_ids?.length || 0} заказ.)`
                    );
                  } catch (e) {
                    setBanner(formatWorkerError(e, "Не удалось отправить тикет"), "error");
                    load(true);
                  } finally {
                    setBusy(false);
                  }
                }}
                className="px-3.5 py-1.5 rounded-xl bg-[#22C55E] text-[#09090B] text-xs font-semibold hover:brightness-110 disabled:opacity-45"
              >
                {selectedIds.length > 0
                  ? `🎫 Отправить тикет (${selectedIds.length})`
                  : `🚀 Отправить пакет (до ${cfg.auto_send_order_limit || 5})`}
              </button>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2">
            <input
              type="text"
              value={orderSearch}
              onChange={(e) => setOrderSearch(e.target.value)}
              placeholder="🔍 Поиск по #ID, товару, покупателю, категории..."
              className="w-full sm:w-72 bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-1.5 text-xs text-white outline-none focus:border-[#22C55E]"
            />
            <div className="flex flex-wrap items-center gap-1.5 text-xs">
              {[
                { id: "all", label: `Все (${overdueOrders.length})` },
                { id: "eligible", label: `К отправке (${stats.eligible ?? 0})` },
                { id: "cooldown", label: `В кулдауне (${stats.in_cooldown ?? 0})` },
                { id: "excluded", label: `Исключены (${stats.excluded ?? 0})` },
              ].map((f) => (
                <button
                  key={f.id}
                  type="button"
                  onClick={() => setOrderFilter(f.id)}
                  className={`px-2.5 py-1 rounded-lg transition ${
                    orderFilter === f.id ? "bg-[#18181B] text-white border border-[#27272A]" : "text-zinc-400 hover:text-white"
                  }`}
                >
                  {f.label}
                </button>
              ))}
              {(stats.in_cooldown ?? 0) > 0 && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      const next = await clearAutoTicketCooldown(null);
                      applyState(next, "Кулдаун повтора сброшен для всех заказов");
                    } finally {
                      setBusy(false);
                    }
                  }}
                  className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-amber-500/35 text-amber-300 text-[11px] hover:border-amber-400"
                >
                  ♻ Сбросить кулдауны
                </button>
              )}
            </div>
          </div>

          {filteredOrders.length === 0 ? (
            <div className="py-10 text-center text-xs text-zinc-500 border border-dashed border-[#23232A] rounded-xl">
              {overdueOrders.length === 0
                ? "Просроченных заказов не найдено. Нажмите «🔍 Проверить заказы» для сканирования FunPay."
                : "По фильтру ничего не найдено."}
            </div>
          ) : (
            <div className="space-y-2 max-h-[460px] overflow-y-auto pr-1">
              {filteredOrders.map((o) => {
                const picked = selectedIds.includes(o.order_id);
                return (
                  <div
                    key={o.order_id}
                    role="button"
                    tabIndex={0}
                    onClick={() => toggleSelect(o.order_id)}
                    onKeyDown={(e) => {
                      if (e.key === " " || e.key === "Enter") {
                        e.preventDefault();
                        toggleSelect(o.order_id);
                      }
                    }}
                    className={`rounded-xl border p-3 flex flex-wrap items-center justify-between gap-2 text-xs transition cursor-pointer select-none ${
                      picked
                        ? "border-cyan-400/70 bg-cyan-500/[0.08] shadow-[0_0_20px_-8px_rgba(34,211,238,0.55)]"
                        : "border-[#1F1F24] bg-[#0C0C0E] hover:border-zinc-600/80 hover:bg-[#121218]"
                    }`}
                  >
                    <div className="flex items-start gap-2.5 min-w-0 flex-1">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              openExternal(o.url);
                            }}
                            className="font-mono font-bold text-cyan-300 hover:underline"
                          >
                            #{o.order_id} ↗
                          </button>
                          <span className="text-white font-medium truncate max-w-[320px]" title={o.description}>
                            {o.description || "Заказ FunPay"}
                          </span>
                          <span className="text-zinc-400">· {Number(o.price || 0).toFixed(2)} ₽</span>
                          {picked && (
                            <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-cyan-500/20 border border-cyan-400/45 text-cyan-200">
                              ✓ Выбран
                            </span>
                          )}
                        </div>
                        <div className="text-[11px] text-zinc-400 mt-0.5 flex flex-wrap items-center gap-2">
                          <span>Покупатель: {o.buyer || "—"}</span>
                          {o.subcategory_name && (
                            <span className="text-zinc-500">
                              · {o.subcategory_name}
                              {o.subcategory_id ? ` (ID: ${o.subcategory_id})` : ""}
                            </span>
                          )}
                          <span className="text-amber-300">· Возраст: {formatAgeHours(o.age_hours)}</span>
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center gap-2 shrink-0" onClick={(e) => e.stopPropagation()}>
                      {o.excluded ? (
                        <span className="px-2 py-0.5 rounded-full text-[10px] bg-zinc-800 border border-zinc-700 text-zinc-400">
                          Исключён ({o.excluded_reason})
                        </span>
                      ) : o.in_cooldown ? (
                        <>
                          <span className="px-2 py-0.5 rounded-full text-[10px] bg-amber-500/15 border border-amber-500/30 text-amber-300">
                            Отправлен {formatTs(o.sent_at)}
                          </span>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={async () => {
                              setBusy(true);
                              try {
                                const next = await clearAutoTicketCooldown(o.order_id);
                                applyState(next, `Кулдаун для #${o.order_id} сброшен`);
                              } finally {
                                setBusy(false);
                              }
                            }}
                            className="px-2 py-0.5 rounded bg-[#18181B] border border-[#27272A] text-[10px] text-zinc-300 hover:text-white"
                          >
                            Сбросить
                          </button>
                        </>
                      ) : (
                        <span className="px-2 py-0.5 rounded-full text-[10px] bg-[#22C55E]/15 border border-[#22C55E]/30 text-[#22C55E]">
                          Готов к тикету
                        </span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      ) : tab === "settings" ? (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
          <div className={`${cardCls} space-y-2.5`}>
            <h3 className="text-sm font-semibold text-white">Расписание и лимиты</h3>

            <div
              onClick={() => setCfgField("auto_send_enabled", !Boolean(cfg.auto_send_enabled))}
              className="flex items-center justify-between bg-[#09090B] border border-[#1F1F24] rounded-xl px-3 py-2 cursor-pointer select-none hover:border-zinc-700"
            >
              <div>
                <div className="text-xs font-medium text-white">Автоотправка тикетов по расписанию</div>
                <div className="text-[10px] text-zinc-400">Работает, когда плагин включён тумблером сверху</div>
              </div>
              <Switch
                checked={Boolean(cfg.auto_send_enabled)}
                onChange={(v) => setCfgField("auto_send_enabled", v)}
              />
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5 text-xs">
              <label className="space-y-1">
                <span className="text-[11px] text-zinc-400 block truncate">Мин. возраст (ч)</span>
                <input
                  type="number"
                  min={1}
                  max={720}
                  value={cfg.min_order_age_hours ?? 24}
                  onChange={(e) => setCfgField("min_order_age_hours", e.target.value)}
                  className={inputCls}
                />
              </label>
              <label className="space-y-1">
                <span className="text-[11px] text-zinc-400 block truncate">Заказов в тикете</span>
                <input
                  type="number"
                  min={1}
                  max={100}
                  value={cfg.auto_send_order_limit ?? 5}
                  onChange={(e) => setCfgField("auto_send_order_limit", e.target.value)}
                  className={inputCls}
                />
              </label>
              <label className="space-y-1 col-span-2 sm:col-span-1">
                <span className="text-[11px] text-zinc-400 block truncate">Антидубль (ч)</span>
                <input
                  type="number"
                  min={1}
                  max={720}
                  value={cfg.order_cooldown_hours ?? 24}
                  onChange={(e) => setCfgField("order_cooldown_hours", e.target.value)}
                  className={inputCls}
                />
              </label>
            </div>

            <div className="grid grid-cols-2 gap-2.5 text-xs">
              <label className="space-y-1">
                <span className="text-[11px] text-zinc-400 block truncate">Интервал проверки (мин)</span>
                <input
                  type="number"
                  min={1}
                  max={120}
                  value={cfg.check_interval_minutes ?? 5}
                  onChange={(e) => setCfgField("check_interval_minutes", e.target.value)}
                  className={inputCls}
                />
              </label>
              <label className="space-y-1">
                <span className="text-[11px] text-zinc-400 block truncate">Интервал автоотправки (мин)</span>
                <input
                  type="number"
                  min={5}
                  max={10080}
                  value={cfg.auto_send_interval_minutes ?? 60}
                  onChange={(e) => setCfgField("auto_send_interval_minutes", e.target.value)}
                  className={inputCls}
                />
              </label>
            </div>

            <div className="bg-[#09090B] border border-[#1F1F24] rounded-xl px-3 py-2 space-y-2 text-xs">
              <div className="text-[11px] font-medium text-white">Уведомления в Telegram</div>
              <div className="grid grid-cols-3 gap-2 text-[11px] text-zinc-300">
                <div
                  onClick={() => setCfgField("notify_tg", !Boolean(cfg.notify_tg))}
                  className="flex items-center justify-between gap-1.5 rounded-lg border border-[#1F1F24] bg-[#111114] px-2.5 py-1.5 cursor-pointer hover:border-zinc-700"
                >
                  <span className="truncate">Вкл</span>
                  <Switch checked={Boolean(cfg.notify_tg)} onChange={(v) => setCfgField("notify_tg", v)} />
                </div>
                <div
                  onClick={() => setCfgField("notify_on_success", !Boolean(cfg.notify_on_success))}
                  className="flex items-center justify-between gap-1.5 rounded-lg border border-[#1F1F24] bg-[#111114] px-2.5 py-1.5 cursor-pointer hover:border-zinc-700"
                >
                  <span className="truncate">Успех</span>
                  <Switch checked={Boolean(cfg.notify_on_success)} onChange={(v) => setCfgField("notify_on_success", v)} />
                </div>
                <div
                  onClick={() => setCfgField("notify_on_error", !Boolean(cfg.notify_on_error))}
                  className="flex items-center justify-between gap-1.5 rounded-lg border border-[#1F1F24] bg-[#111114] px-2.5 py-1.5 cursor-pointer hover:border-zinc-700"
                >
                  <span className="truncate">Ошибки</span>
                  <Switch checked={Boolean(cfg.notify_on_error)} onChange={(v) => setCfgField("notify_on_error", v)} />
                </div>
              </div>
            </div>
          </div>

          <div className={`${cardCls} space-y-2.5`}>
            <h3 className="text-sm font-semibold text-white">Текст обращения</h3>

            <label className="block space-y-1 text-xs">
              <span className="text-[11px] text-zinc-400">Шаблон текста тикета</span>
              <textarea
                rows={3}
                value={cfg.message_template ?? "1. {order_ids}\n2. Нету"}
                onChange={(e) => setCfgField("message_template", e.target.value)}
                className={inputCls}
              />
            </label>
            <div className="flex flex-wrap gap-1.5 text-[10px]">
              {[
                ["{order_ids}", "Заказы с #"],
                ["{order_ids_plain}", "Заказы без #"],
                ["{count}", "Кол-во"],
                ["{username}", "Ник"],
              ].map(([token, desc]) => (
                <button
                  key={token}
                  type="button"
                  onClick={() => setCfgField("message_template", `${cfg.message_template || ""}${cfg.message_template ? " " : ""}${token}`)}
                  className="px-2 py-0.5 rounded-lg bg-[#18181B] border border-[#27272A] text-cyan-300 hover:border-cyan-400/50"
                  title={desc}
                >
                  {token} · {desc}
                </button>
              ))}
            </div>

            <div className="bg-[#09090B] border border-[#1A1A20] rounded-xl px-2.5 py-2 text-[11px]">
              <div className="text-[10px] text-zinc-500 mb-0.5">Предпросмотр сообщения:</div>
              <pre className="text-zinc-200 whitespace-pre-wrap font-sans leading-snug">{previewText}</pre>
            </div>

            <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] overflow-hidden">
              <button
                type="button"
                onClick={() => setShowAdvanced((v) => !v)}
                className="w-full flex items-center justify-between px-3 py-2 text-xs font-medium text-zinc-300 hover:text-white hover:bg-white/[0.03] transition"
              >
                <span className="flex items-center gap-2">
                  <span>Дополнительные настройки</span>
                  {((cfg.excluded_categories || []).length + (cfg.excluded_keywords || []).length) > 0 && (
                    <span className="px-1.5 py-0.5 rounded-full text-[10px] bg-cyan-500/15 text-cyan-300 border border-cyan-400/30">
                      {(cfg.excluded_categories || []).length + (cfg.excluded_keywords || []).length}
                    </span>
                  )}
                </span>
                <span className="text-[11px] text-zinc-500">{showAdvanced ? "▲ Скрыть" : "▼ Исключения"}</span>
              </button>

              {showAdvanced && (
                <div className="p-3 pt-2 border-t border-[#1F1F24] space-y-2.5">
                  <div className="space-y-1.5 text-xs">
                    <div className="text-[11px] text-zinc-300 font-medium">Исключённые категории (ID или часть названия)</div>
                    <div className="flex gap-2">
                      <input
                        value={newCatInput}
                        onChange={(e) => setNewCatInput(e.target.value)}
                        placeholder="Напр.: 256 или Steam"
                        className={inputCls}
                      />
                      <button
                        type="button"
                        onClick={() => {
                          const v = newCatInput.trim();
                          if (!v) return;
                          const cur = cfg.excluded_categories || [];
                          if (!cur.includes(v)) setCfgField("excluded_categories", [...cur, v]);
                          setNewCatInput("");
                        }}
                        className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-white shrink-0"
                      >
                        + Добавить
                      </button>
                    </div>
                    {(cfg.excluded_categories || []).length > 0 && (
                      <div className="flex flex-wrap gap-1.5">
                        {(cfg.excluded_categories || []).map((c) => (
                          <span key={c} className="px-2 py-0.5 rounded-full bg-zinc-800 border border-zinc-700 text-[11px] text-zinc-200 inline-flex items-center gap-1.5">
                            {c}
                            <button
                              type="button"
                              onClick={() => setCfgField("excluded_categories", (cfg.excluded_categories || []).filter((x) => x !== c))}
                              className="text-zinc-400 hover:text-rose-400"
                            >
                              ✕
                            </button>
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="space-y-1.5 text-xs">
                    <div className="text-[11px] text-zinc-300 font-medium">Исключения по ключевым словам (товар / покупатель)</div>
                    <div className="flex gap-2">
                      <input
                        value={newKwInput}
                        onChange={(e) => setNewKwInput(e.target.value)}
                        placeholder="Напр.: Предзаказ"
                        className={inputCls}
                      />
                      <button
                        type="button"
                        onClick={() => {
                          const v = newKwInput.trim();
                          if (!v) return;
                          const cur = cfg.excluded_keywords || [];
                          if (!cur.includes(v)) setCfgField("excluded_keywords", [...cur, v]);
                          setNewKwInput("");
                        }}
                        className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-white shrink-0"
                      >
                        + Добавить
                      </button>
                    </div>
                    {(cfg.excluded_keywords || []).length > 0 && (
                      <div className="flex flex-wrap gap-1.5">
                        {(cfg.excluded_keywords || []).map((kw) => (
                          <span key={kw} className="px-2 py-0.5 rounded-full bg-zinc-800 border border-zinc-700 text-[11px] text-zinc-200 inline-flex items-center gap-1.5">
                            {kw}
                            <button
                              type="button"
                              onClick={() => setCfgField("excluded_keywords", (cfg.excluded_keywords || []).filter((x) => x !== kw))}
                              className="text-zinc-400 hover:text-rose-400"
                            >
                              ✕
                            </button>
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>

            <div className="pt-1 flex justify-end">
              <button
                type="button"
                disabled={busy}
                onClick={() => saveConfig()}
                className="px-4 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 disabled:opacity-45"
              >
                💾 Сохранить настройки
              </button>
            </div>
          </div>
        </div>
      ) : tab === "history" ? (
        <div className={`${cardCls} space-y-3`}>
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-white">История созданных тикетов ({history.length})</h3>
            {history.length > 0 && (
              <button
                type="button"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    const next = await clearAutoTicketHistory();
                    applyState(next, "История тикетов очищена");
                  } finally {
                    setBusy(false);
                  }
                }}
                className="px-3 py-1 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-zinc-300 hover:text-rose-300"
              >
                🧹 Очистить историю
              </button>
            )}
          </div>
          {history.length === 0 ? (
            <div className="py-10 text-center text-xs text-zinc-500">Тикеты ещё не отправлялись.</div>
          ) : (
            <div className="space-y-2 max-h-[460px] overflow-y-auto pr-1">
              {history.map((h) => (
                <div key={h.id} className="rounded-xl border border-[#1F1F24] bg-[#0C0C0E] p-3 space-y-1.5 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] border ${
                          h.status === "sent"
                            ? "bg-[#22C55E]/15 border-[#22C55E]/30 text-[#22C55E]"
                            : "bg-rose-500/15 border-rose-500/30 text-rose-300"
                        }`}
                      >
                        {h.status === "sent" ? `✓ Тикет #${h.ticket_id || "отправлен"}` : "✕ Ошибка"}
                      </span>
                      <span className="px-2 py-0.5 rounded-full text-[10px] bg-zinc-800 text-zinc-300">
                        {h.mode === "auto" ? "Авто" : "Вручную"}
                      </span>
                      {h.url && (
                        <button
                          type="button"
                          onClick={() => openExternal(h.url)}
                          className="text-cyan-300 hover:underline text-[11px]"
                        >
                          Открыть тикет ↗
                        </button>
                      )}
                    </div>
                    <span className="text-[11px] text-zinc-500">{formatTs(h.created_at)}</span>
                  </div>
                  <div className="text-[11px] text-zinc-300">
                    Заказы ({h.order_ids?.length || 0}):{" "}
                    <span className="font-mono text-white">{(h.order_ids || []).map((id) => `#${id}`).join(", ")}</span>
                  </div>
                  {h.error ? (
                    <div className="text-[11px] text-rose-300">Причина: {h.error}</div>
                  ) : (
                    <div className="text-[11px] text-zinc-400 whitespace-pre-wrap bg-[#09090B] border border-[#18181F] rounded-lg px-2.5 py-1.5">
                      {h.message}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      ) : tab === "logs" ? (
        <div className={`${cardCls} space-y-2`}>
          <h3 className="text-sm font-semibold text-white">Журнал работы AutoTicket</h3>
          {logs.length === 0 ? (
            <div className="py-8 text-center text-xs text-zinc-500">Записей пока нет</div>
          ) : (
            <div className="space-y-1.5 max-h-[420px] overflow-y-auto pr-1 text-[11px]">
              {logs.map((l, idx) => (
                <div key={`${l.ts}_${idx}`} className="bg-[#09090B] border border-[#18181F] rounded-lg px-2.5 py-1.5 flex items-start gap-2">
                  <span className="text-zinc-500 font-mono shrink-0">{l.ts}</span>
                  <span
                    className={
                      l.level === "ERROR"
                        ? "text-rose-300"
                        : l.level === "WARN"
                        ? "text-amber-300"
                        : "text-zinc-200"
                    }
                  >
                    {l.message}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-4">
          <div className="rounded-2xl border border-[#1F1F24] bg-[#111114] p-5 space-y-3">
            <h3 className="text-sm font-semibold text-white">🚀 Быстрый старт (4 шага)</h3>
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
                <div className="text-[#22C55E] font-semibold">Шаг 1 · Проверьте поддержку</div>
                <div className="text-zinc-400">
                  Нажмите <span className="text-zinc-200">🔗 Проверить поддержку</span> — плагин войдёт в{" "}
                  <code className="text-white">support.funpay.com</code> через ваш <code className="text-white">golden_key</code>.
                </div>
              </div>
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
                <div className="text-[#22C55E] font-semibold">Шаг 2 · Найдите заказы</div>
                <div className="text-zinc-400">
                  Нажмите <span className="text-zinc-200">🔍 Проверить заказы</span>, чтобы собрать оплаченные сделки, которые покупатель не подтвердил дольше порога (24+ ч).
                </div>
              </div>
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
                <div className="text-[#22C55E] font-semibold">Шаг 3 · Настройте шаблон</div>
                <div className="text-zinc-400">
                  Во вкладке «Настройки и шаблон» задайте текст обращения с <code className="text-emerald-300">{"{order_ids}"}</code>, лимит на 1 тикет (1–100) и интервал автоотправки.
                </div>
              </div>
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
                <div className="text-[#22C55E] font-semibold">Шаг 4 · Ручная или авто-работа</div>
                <div className="text-zinc-400">
                  Кликните по нужным заказам и отправьте пакет вручную, либо включите <span className="text-zinc-200">Авторабота</span> и расписание.
                </div>
              </div>
            </div>
          </div>

          <div className="rounded-2xl border border-[#22C55E]/30 bg-[#111114] p-5 space-y-3 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-white">🎫 Правила FunPay и переменные шаблона</h3>
              <span className="px-2 py-0.5 rounded-full bg-[#22C55E]/15 text-[#22C55E] border border-[#22C55E]/30 text-[10px]">
                До 100 заказов в 1 тикете
              </span>
            </div>
            <p className="text-zinc-400">
              По правилам FunPay продавец может запросить принудительное закрытие оплаченного заказа через поддержку спустя{" "}
              <b className="text-zinc-200">24 часа</b> после оплаты. Один тикет объединяет сразу пачку заказов, чтобы не создавать десятки обращений.
            </p>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3 space-y-1">
                <div className="text-white font-semibold">Переменные в тексте тикета</div>
                <div className="text-zinc-400">
                  <code className="text-emerald-300">{"{order_ids}"}</code> (через запятую с #),{" "}
                  <code className="text-emerald-300">{"{order_ids_plain}"}</code> (без #),{" "}
                  <code className="text-emerald-300">{"{count}"}</code> (кол-во заказов),{" "}
                  <code className="text-emerald-300">{"{username}"}</code> (ник аккаунта).
                </div>
              </div>
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3 space-y-1">
                <div className="text-white font-semibold">Выбор заказов кликом</div>
                <div className="text-zinc-400">
                  Во вкладке «Просроченные заказы» достаточно кликнуть на строку заказа — он выделится для ручной пакетной отправки.
                </div>
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="rounded-2xl border border-[#1F1F24] bg-[#111114] p-5 space-y-2.5 text-xs">
              <h3 className="text-sm font-semibold text-white">🛡️ Антидубль, прокси и защита от 429</h3>
              <ul className="space-y-1.5 text-zinc-400">
                <li>
                  • <b className="text-zinc-200">Кулдаун на заказы:</b> после отправки тикета заказы попадают в кулдаун (по умолч. 24 ч) и не уйдут повторно.
                </li>
                <li>
                  • <b className="text-zinc-200">Изолированная сессия поддержки:</b> вход в <code className="text-cyan-300">support.funpay.com</code> отделён от основного cookie FunPay и корректно работает через выбранный прокси.
                </li>
                <li>
                  • <b className="text-zinc-200">Защита от лимитов (429):</b> при ограничении запросов плагин автоматически ставит паузу и не спамит повторными запросами.
                </li>
              </ul>
            </div>

            <div className="rounded-2xl border border-[#1F1F24] bg-[#111114] p-5 space-y-2.5 text-xs">
              <h3 className="text-sm font-semibold text-white">⚙️ Дополнительные настройки и Telegram</h3>
              <ul className="space-y-1.5 text-zinc-400">
                <li>
                  • <b className="text-zinc-200">Исключения категорий и слов:</b> спрятаны в сворачиваемом блоке «Дополнительные настройки», чтобы не перегружать основной экран.
                </li>
                <li>
                  • <b className="text-zinc-200">Уведомления в Telegram:</b> можно отдельно включить отчёты об успешной отправке тикета (со ссылкой) и об ошибках.
                </li>
                <li>
                  • <b className="text-zinc-200">История тикетов:</b> все созданные обращения сохраняются со списком заказов и прямой ссылкой на тикет.
                </li>
              </ul>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

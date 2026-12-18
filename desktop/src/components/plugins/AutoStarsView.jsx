import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  clearAutoStarsOrders,
  clearAutoStarsSecret,
  fetchAutoStarsState,
  inspectAutoStarsLotsTags,
  installAutoStarsTonutils,
  manualDeliverAutoStars,
  preflightAutoStars,
  recheckAutoStarsOrder,
  refreshAutoStarsLots,
  resolveAutoStarsUsername,
  retryAutoStarsOrder,
  updateAutoStarsConfig,
} from "../../api/pluginsApi";
import { formatWorkerError } from "../../api/workerApi";
import { usePulse } from "../../context/PulseContext";
import NumberInput from "../NumberInput";
import FunPayLotDiscoveryBar, { mergeAvailableLots } from "./FunPayLotDiscoveryBar";

const TABS = [
  { id: "overview", label: "Обзор и выдача", icon: "🌟" },
  { id: "wallet", label: "Fragment и TON", icon: "💎" },
  { id: "settings", label: "Настройки и шаблоны", icon: "⚙️" },
  { id: "logs", label: "Логи", icon: "📜" },
  { id: "guide", label: "Инструкция", icon: "📖" },
];

const ALL_QTY_PRESETS = [10, 15, 25, 50, 75, 100, 150, 200, 250, 350, 500, 1000, 2500];

const STATUS_BADGE = {
  completed: { label: "Выдано", cls: "bg-[#22C55E]/15 text-[#22C55E] border-[#22C55E]/30" },
  processing: { label: "Выполняется", cls: "bg-sky-500/15 text-sky-300 border-sky-500/30" },
  await_username: { label: "Ждёт @ник", cls: "bg-cyan-500/15 text-cyan-300 border-cyan-500/30" },
  unknown: { label: "Неизвестно (TON)", cls: "bg-amber-500/15 text-amber-300 border-amber-500/30" },
  failed: { label: "Ошибка", cls: "bg-rose-500/15 text-rose-300 border-rose-500/30" },
  invalid: { label: "Неверный формат", cls: "bg-zinc-700/40 text-zinc-300 border-zinc-600" },
  pending: { label: "Ожидает", cls: "bg-zinc-700/40 text-zinc-300 border-zinc-600" },
};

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

function openExternal(url) {
  if (!url) return;
  if (window.electronAPI?.openExternal) window.electronAPI.openExternal(url);
  else window.open(url, "_blank", "noopener,noreferrer");
}

export default function AutoStarsView({ onBack, onPluginToggled } = {}) {
  const [tab, setTab] = useState("overview");
  const [state, setState] = useState(null);
  const [draft, setDraft] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState(null);

  // Secrets input state (never prefilled with raw values from server)
  const [newApiKey, setNewApiKey] = useState("");
  const [newMnemonic, setNewMnemonic] = useState("");
  const [newCookie, setNewCookie] = useState("");

  // Overview / manual delivery / filters
  const [manualUser, setManualUser] = useState("");
  const [manualQty, setManualQty] = useState(50);
  const [orderSearch, setOrderSearch] = useState("");
  const [orderFilter, setOrderFilter] = useState("all");
  const [resolveMap, setResolveMap] = useState({});
  const [customQtyInput, setCustomQtyInput] = useState("");
  const [lotSearch, setLotSearch] = useState("");
  const [loadingLots, setLoadingLots] = useState(false);
  const [showAdvancedFilter, setShowAdvancedFilter] = useState(false);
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
      const data = await fetchAutoStarsState();
      if (silent && gen !== stateGenRef.current) return;
      setState(data);
      setDraft((prev) => (silent && prev ? prev : JSON.parse(JSON.stringify(data.config || {}))));
    } catch (e) {
      if (!silent) setBanner(formatWorkerError(e, "Не удалось загрузить AutoStars"), "error");
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    load(false);
    const t = setInterval(() => load(true), 10000);
    return () => clearInterval(t);
  }, [load]);

  const { lotsData } = usePulse();
  const cfg = draft || state?.config || {};
  const enabled = Boolean(state?.config?.enabled ?? cfg.enabled);
  const stats = state?.stats || {};
  const runtime = state?.runtime || {};
  const orders = state?.orders || [];
  const logs = state?.logs || [];
  const availableLots = useMemo(
    () => mergeAvailableLots(state?.available_lots, lotsData?.lots),
    [state?.available_lots, lotsData?.lots]
  );
  const boundLots = Array.isArray(cfg.lot_ids) ? cfg.lot_ids : [];

  const filteredOrders = useMemo(() => {
    const q = orderSearch.trim().toLowerCase();
    return orders.filter((o) => {
      if (orderFilter === "attention" && !["unknown", "await_username", "failed", "invalid"].includes(o.status)) return false;
      if (orderFilter === "completed" && o.status !== "completed") return false;
      if (q) {
        const hay = `${o.order_id} ${o.login || ""} ${o.buyer_username || ""} ${o.description || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [orders, orderFilter, orderSearch]);

  const setField = (k, v) => setDraft((prev) => ({ ...(prev || cfg), [k]: v }));
  const setTpl = (k, v) =>
    setDraft((prev) => {
      const base = prev || cfg;
      return { ...base, templates: { ...(base.templates || {}), [k]: v } };
    });

  const saveConfig = async (patch = null, okMsg = "Настройки AutoStars сохранены") => {
    setBusy(true);
    try {
      let payload = patch;
      if (!payload) {
        const {
          enabled: _omit,
          has_api_key: _ha,
          api_key_masked: _am,
          has_mnemonic: _hm,
          mnemonic_words_count: _mc,
          has_cookie: _hc,
          cookie_valid: _cv,
          cookie_keys_present: _ckp,
          missing_cookie_keys: _mck,
          api_key: _ak,
          mnemonic: _mn,
          fragment_cookie: _fc,
          ...rest
        } = cfg;
        payload = rest;
      }
      const next = await updateAutoStarsConfig(payload);
      applyState(next, okMsg, "success");
    } catch (e) {
      setBanner(formatWorkerError(e, "Не удалось сохранить настройки AutoStars"), "error");
    } finally {
      setBusy(false);
    }
  };

  const handlePreflight = async () => {
    setBusy(true);
    try {
      const res = await preflightAutoStars(cfg.test_username || "");
      const pf = res.preflight || {};
      const msg =
        `✅ Подключено! TON: ${pf.balance_ton} TON (${pf.wallet_address?.slice(0, 8)}…${pf.wallet_address?.slice(-6)}) · Fragment hash: ${String(
          pf.fragment_hash || ""
        ).slice(0, 8)}…` + (pf.recipient_check ? ` · ${pf.recipient_check}` : "");
      applyState(res.state, msg, pf.low_balance ? "warn" : "success");
    } catch (e) {
      setBanner(formatWorkerError(e, "Проверка Fragment и TON не пройдена"), "error");
    } finally {
      setBusy(false);
    }
  };

  const handleManualDeliver = async () => {
    const clean = manualUser.trim().replace(/^@/, "");
    const qty = Number(manualQty || 0);
    if (!clean || qty < 50) {
      setBanner("Укажите корректный @username и минимум 50 Stars", "warn");
      return;
    }
    setBusy(true);
    try {
      const res = await manualDeliverAutoStars(clean, qty);
      applyState(
        res.state,
        res.ok
          ? `✅ Выдано ${qty} ⭐ пользователю @${clean}`
          : `⚠️ Статус выдачи: ${res.order?.status || "unknown"} — ${res.order?.error || ""}`,
        res.ok ? "success" : "warn"
      );
      if (res.ok) setManualUser("");
    } catch (e) {
      setBanner(formatWorkerError(e, "Ошибка ручной выдачи Stars"), "error");
    } finally {
      setBusy(false);
    }
  };

  const allowedQtyList = Array.isArray(cfg.allowed_quantities) ? cfg.allowed_quantities : ALL_QTY_PRESETS;
  const toggleQty = (q) => {
    const exists = allowedQtyList.includes(q);
    if (exists && allowedQtyList.length <= 1) return;
    const next = exists ? allowedQtyList.filter((x) => x !== q) : [...allowedQtyList, q].sort((a, b) => a - b);
    setField("allowed_quantities", next);
  };

  const toggleBoundLot = (lot) => {
    const lid = String(lot?.id || "");
    if (!lid) return;
    const exists = boundLots.some((x) => String(x.id) === lid);
    const next = exists
      ? boundLots.filter((x) => String(x.id) !== lid)
      : [
          ...boundLots,
          {
            id: lid,
            title: String(lot.title || ""),
            stars: lot.detected_stars ? Number(lot.detected_stars) : null,
          },
        ];
    setField("lot_ids", next);
  };

  const setBoundLotStars = (lotId, starsVal) => {
    const num = Number(starsVal || 0);
    setField(
      "lot_ids",
      boundLots.map((x) =>
        String(x.id) === String(lotId) ? { ...x, stars: num > 0 ? Math.floor(num) : null } : x
      )
    );
  };

  const handleRefreshLots = async () => {
    setLoadingLots(true);
    try {
      const res = await refreshAutoStarsLots();
      const count = res?.state?.available_lots?.length ?? 0;
      const upd = Number(res?.updated || 0);
      applyState(
        res.state,
        `✅ Загружено лотов FunPay: ${count}${upd > 0 ? ` · считано тегов #Stars: ${upd}` : ""}`,
        "success"
      );
    } catch (e) {
      setBanner(formatWorkerError(e, "Не удалось загрузить лоты FunPay"), "error");
    } finally {
      setLoadingLots(false);
    }
  };

  const handleInspectLotTags = async () => {
    setLoadingLots(true);
    try {
      const res = await inspectAutoStarsLotsTags();
      applyState(
        res.state,
        `🏷️ Проверено лотов: ${res?.checked ?? 0}, обновлено #Stars: ${res?.updated ?? 0}`,
        "info"
      );
    } catch (e) {
      setBanner(formatWorkerError(e, "Не удалось считать теги #Stars из лотов"), "error");
    } finally {
      setLoadingLots(false);
    }
  };

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={onBack}
            className="w-8 h-8 rounded-xl bg-[#111114] border border-[#1F1F24] text-zinc-300 hover:text-white flex items-center justify-center text-sm"
          >
            ←
          </button>
          <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-amber-500/20 to-sky-500/25 border border-amber-400/35 flex items-center justify-center text-lg">
            🌟
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-base font-bold text-white">AutoStars</h2>
              <span
                className={`text-[10px] px-2 py-0.5 rounded-full border ${
                  enabled
                    ? "bg-[#22C55E]/10 text-[#22C55E] border-[#22C55E]/30"
                    : "bg-zinc-800 text-zinc-400 border-zinc-700"
                }`}
              >
                {enabled ? "Активен" : "Остановлен"}
              </span>
              {cfg.is_testnet && (
                <span className="text-[10px] px-2 py-0.5 rounded-full border bg-amber-500/15 text-amber-300 border-amber-500/30">
                  Testnet
                </span>
              )}
            </div>
            <p className="text-[11px] text-zinc-400">
              Автовыдача Telegram Stars через Fragment и TON Wallet V4R2 с подтверждением TON Center
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={handlePreflight}
            className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-cyan-300 hover:border-cyan-400/50 disabled:opacity-45"
          >
            🔍 Проверить Fragment и TON
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => saveConfig({ enabled: !enabled }, !enabled ? "AutoStars запущен" : "AutoStars остановлен")}
            className={`px-3.5 py-1.5 rounded-xl text-xs font-semibold transition disabled:opacity-45 ${
              enabled
                ? "bg-rose-500/15 text-rose-300 border border-rose-500/40 hover:bg-rose-500/25"
                : "bg-[#22C55E] text-[#09090B] hover:bg-[#16A34A]"
            }`}
          >
            {enabled ? "⏸ Остановить" : "▶ Запустить"}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => saveConfig()}
            className="px-4 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 disabled:opacity-45"
          >
            💾 Сохранить
          </button>
        </div>
      </div>

      {!runtime.tonutils_installed && (
        <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-xs text-amber-200 flex flex-wrap items-center justify-between gap-3">
          <div>
            <b>Не установлен модуль `tonutils==0.5.8`</b> на сервере — он нужен для работы TON Wallet V4R2 и подписи транзакций.
          </div>
          <button
            type="button"
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              try {
                const res = await installAutoStarsTonutils();
                applyState(res.state, "✅ Модуль tonutils установлен и готов к работе", "success");
              } catch (e) {
                setBanner(formatWorkerError(e, "Не удалось установить tonutils"), "error");
              } finally {
                setBusy(false);
              }
            }}
            className="px-3.5 py-1.5 rounded-xl bg-amber-400 text-black font-semibold text-xs hover:bg-amber-300 disabled:opacity-45"
          >
            📦 Установить tonutils на Worker
          </button>
        </div>
      )}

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
          <button type="button" onClick={() => setNotice(null)} className="text-zinc-400 hover:text-white">
            ✕
          </button>
        </div>
      )}

      {/* KPIs */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <div className={cardCls}>
          <div className="text-[11px] text-zinc-400">Выдано Stars</div>
          <div className="text-2xl font-bold text-amber-300 mt-1 tabular-nums">{stats.stars_delivered ?? 0}</div>
          <div className="text-[10px] text-zinc-500 mt-0.5 tabular-nums">Успешных заказов: {stats.completed_orders ?? 0}</div>
        </div>
        <div className={cardCls}>
          <div className="text-[11px] text-zinc-400">TON-кошелёк (V4R2)</div>
          <div className="text-2xl font-bold text-cyan-300 mt-1 tabular-nums">
            {runtime.wallet_balance_ton !== null && runtime.wallet_balance_ton !== undefined
              ? `${runtime.wallet_balance_ton} TON`
              : cfg.has_mnemonic && cfg.has_api_key
              ? "Нажмите проверку"
              : "Не настроен"}
          </div>
          <div className="text-[10px] text-zinc-500 mt-0.5 truncate" title={runtime.wallet_address || ""}>
            {runtime.wallet_address ? `${runtime.wallet_address.slice(0, 10)}…${runtime.wallet_address.slice(-6)}` : `Потрачено всего: ${stats.ton_spent ?? 0} TON`}
          </div>
        </div>
        <div className={cardCls}>
          <div className="text-[11px] text-zinc-400">Fragment Cookie</div>
          <div className={`text-2xl font-bold mt-1 ${cfg.cookie_valid ? "text-[#22C55E]" : "text-amber-300"}`}>
            {cfg.cookie_valid ? "Готов" : cfg.has_cookie ? "Неполный" : "Не задан"}
          </div>
          <div className="text-[10px] text-zinc-500 mt-0.5">
            {cfg.cookie_valid
              ? "Все 4 ключа найдены"
              : cfg.missing_cookie_keys?.length
              ? `Нет: ${cfg.missing_cookie_keys.join(", ")}`
              : "Нужны 4 cookie с fragment.com"}
          </div>
        </div>
        <div className={cardCls}>
          <div className="text-[11px] text-zinc-400">Требуют внимания</div>
          <div className="text-2xl font-bold text-rose-300 mt-1 tabular-nums">
            {(stats.unknown_orders ?? 0) + (stats.failed_orders ?? 0) + (stats.await_orders ?? 0)}
          </div>
          <div className="text-[10px] text-zinc-500 mt-0.5">
            unknown: {stats.unknown_orders ?? 0} · ждут @ник: {stats.await_orders ?? 0} · ошибки: {stats.failed_orders ?? 0}
          </div>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex flex-wrap items-center gap-1.5 border-b border-[#1F1F24] pb-2">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setTab(t.id)}
            className={`px-3.5 py-1.5 rounded-xl text-xs font-medium border transition flex items-center gap-1.5 ${
              tab === t.id
                ? "bg-[#18181B] text-white border-[#22C55E]/50"
                : "bg-transparent text-zinc-400 border-transparent hover:text-zinc-200 hover:bg-[#111114]"
            }`}
          >
            <span>{t.icon}</span>
            <span>{t.label}</span>
          </button>
        ))}
      </div>

      {loading && !state ? (
        <div className={`${cardCls} py-10 text-center text-xs text-zinc-400`}>Загрузка AutoStars...</div>
      ) : tab === "overview" ? (
        <div className="space-y-4">
          {/* Manual delivery bar */}
          <div className={`${cardCls} space-y-3`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="text-sm font-semibold text-white">⚡ Ручная отправка Telegram Stars</div>
                <div className="text-[11px] text-zinc-400">
                  Прямая покупка через Fragment + оплата с TON Wallet V4R2 (без FunPay-заказа)
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                {[50, 100, 250, 500, 1000].map((preset) => (
                  <button
                    key={preset}
                    type="button"
                    onClick={() => setManualQty(preset)}
                    className={`px-2.5 py-1 rounded-lg text-[11px] border ${
                      Number(manualQty) === preset
                        ? "bg-amber-500/20 border-amber-400/40 text-amber-200"
                        : "bg-[#0C0C0E] border-[#23232A] text-zinc-400 hover:text-white"
                    }`}
                  >
                    {preset} ⭐
                  </button>
                ))}
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-[1fr_160px_auto] gap-2.5 items-center">
              <input
                value={manualUser}
                onChange={(e) => setManualUser(e.target.value)}
                placeholder="@username получателя в Telegram (напр.: @durov)"
                className={inputCls}
              />
              <NumberInput
                value={manualQty}
                min={50}
                fallback={50}
                onChange={(v) => setManualQty(v)}
                className={inputCls}
              />
              <button
                type="button"
                disabled={busy || !manualUser.trim()}
                onClick={handleManualDeliver}
                className="px-4 py-2 rounded-xl bg-gradient-to-r from-amber-400 to-yellow-300 text-black font-semibold text-xs hover:brightness-105 disabled:opacity-45 whitespace-nowrap"
              >
                🌟 Отправить {manualQty || 0} Stars
              </button>
            </div>
          </div>

          {/* Orders list */}
          <div className={`${cardCls} space-y-3`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-sm font-semibold text-white">📦 Заказы и транзакции ({filteredOrders.length})</div>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  value={orderSearch}
                  onChange={(e) => setOrderSearch(e.target.value)}
                  placeholder="🔍 #ID, @ник, покупатель..."
                  className="bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-1.5 text-xs text-white outline-none focus:border-[#22C55E] w-48"
                />
                {[
                  ["all", "Все"],
                  ["attention", "Внимание"],
                  ["completed", "Выдано"],
                ].map(([id, label]) => (
                  <button
                    key={id}
                    type="button"
                    onClick={() => setOrderFilter(id)}
                    className={`px-2.5 py-1.5 rounded-xl text-[11px] border ${
                      orderFilter === id
                        ? "bg-[#18181B] border-[#22C55E]/50 text-white"
                        : "bg-[#09090B] border-[#23232A] text-zinc-400 hover:text-white"
                    }`}
                  >
                    {label}
                  </button>
                ))}
                {orders.length > 0 && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={async () => {
                      setBusy(true);
                      try {
                        const res = await clearAutoStarsOrders("done");
                        applyState(res.state, `Очищено завершённых: ${res.removed}`, "info");
                      } finally {
                        setBusy(false);
                      }
                    }}
                    className="px-2.5 py-1.5 rounded-xl bg-[#09090B] border border-[#23232A] text-[11px] text-zinc-400 hover:text-rose-300"
                  >
                    Очистить завершённые
                  </button>
                )}
              </div>
            </div>

            {filteredOrders.length === 0 ? (
              <div className="py-10 text-center text-xs text-zinc-500">Заказов AutoStars пока нет.</div>
            ) : (
              <div className="space-y-2 max-h-[460px] overflow-y-auto pr-1">
                {filteredOrders.map((o) => {
                  const badge = STATUS_BADGE[o.status] || STATUS_BADGE.pending;
                  return (
                    <div key={o.order_id} className="rounded-xl bg-[#0C0C0E] border border-[#1F1F24] p-3 space-y-2 text-xs">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2 min-w-0">
                          <span className="font-mono font-semibold text-white">#{o.order_id}</span>
                          <span className={`px-2 py-0.5 rounded-full border text-[10px] ${badge.cls}`}>{badge.label}</span>
                          <span className="text-amber-300 font-semibold">{o.total_stars || o.stars || 0} ⭐</span>
                          {o.login && <span className="text-cyan-300">@{o.login}</span>}
                          {o.ton_amount ? <span className="text-zinc-400">({o.ton_amount} TON)</span> : null}
                        </div>
                        <div className="flex items-center gap-1.5">
                          {o.status === "unknown" && o.tx_hash && (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={async () => {
                                setBusy(true);
                                try {
                                  const res = await recheckAutoStarsOrder(o.order_id);
                                  applyState(res.state, `Проверка #${o.order_id}: ${res.order?.status}`, "info");
                                } catch (e) {
                                  setBanner(formatWorkerError(e, "Ошибка перепроверки TON"), "error");
                                } finally {
                                  setBusy(false);
                                }
                              }}
                              className="px-2.5 py-1 rounded-lg bg-amber-500/15 border border-amber-400/40 text-amber-200 text-[11px] hover:bg-amber-500/25"
                            >
                              🔄 Проверить TON
                            </button>
                          )}
                          {["failed", "invalid"].includes(o.status) && o.login && (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={async () => {
                                setBusy(true);
                                try {
                                  const res = await retryAutoStarsOrder(o.order_id);
                                  applyState(res.state, res.ok ? `Выдано #${o.order_id}` : `Ошибка: ${res.order?.error}`, res.ok ? "success" : "warn");
                                } catch (e) {
                                  setBanner(formatWorkerError(e, "Ошибка повтора"), "error");
                                } finally {
                                  setBusy(false);
                                }
                              }}
                              className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-white text-[11px] hover:border-[#22C55E]/50"
                            >
                              ▶ Повторить
                            </button>
                          )}
                          {o.tx_hash && o.tx_hash !== "N/A" && (
                            <button
                              type="button"
                              onClick={() =>
                                openExternal(`https://${cfg.is_testnet ? "testnet." : ""}tonviewer.com/transaction/${o.tx_hash}`)
                              }
                              className="px-2 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[10px] text-cyan-300 hover:border-cyan-400/50"
                            >
                              Tonviewer ↗
                            </button>
                          )}
                        </div>
                      </div>

                      <div className="text-[11px] text-zinc-400 flex flex-wrap items-center justify-between gap-2">
                        <span className="truncate">{o.description || "Без описания"}</span>
                        <span className="text-zinc-500 shrink-0">Покупатель: {o.buyer_username || "—"}</span>
                      </div>

                      {o.error && <div className="text-[11px] text-rose-300">Причина: {o.error}</div>}

                      {o.status === "await_username" && (
                        <div className="flex gap-2 pt-1">
                          <input
                            value={resolveMap[o.order_id] || ""}
                            onChange={(e) => setResolveMap((prev) => ({ ...prev, [o.order_id]: e.target.value }))}
                            placeholder="Укажите @username вручную и выдать"
                            className={inputCls}
                          />
                          <button
                            type="button"
                            disabled={busy || !(resolveMap[o.order_id] || "").trim()}
                            onClick={async () => {
                              setBusy(true);
                              try {
                                const res = await resolveAutoStarsUsername(o.order_id, resolveMap[o.order_id]);
                                applyState(res.state, res.ok ? `Выдано #${o.order_id}` : `Статус: ${res.order?.status}`, res.ok ? "success" : "warn");
                              } catch (e) {
                                setBanner(formatWorkerError(e, "Не удалось выдать"), "error");
                              } finally {
                                setBusy(false);
                              }
                            }}
                            className="px-3 py-1.5 rounded-xl bg-[#22C55E] text-black font-semibold text-xs shrink-0"
                          >
                            Выдать
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      ) : tab === "wallet" ? (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
          {/* Fragment Cookie & API */}
          <div className={`${cardCls} space-y-3`}>
            <div className="flex items-center justify-between">
              <div className="text-sm font-semibold text-white">⭐ Настройки Fragment</div>
              {cfg.has_cookie && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      const next = await clearAutoStarsSecret("fragment_cookie");
                      applyState(next, "Fragment cookie удалён", "info");
                    } finally {
                      setBusy(false);
                    }
                  }}
                  className="text-[11px] text-rose-300 hover:text-rose-200"
                >
                  Очистить cookie
                </button>
              )}
            </div>

            <div>
              <label className="text-[11px] text-zinc-400">
                Fragment Cookie (заголовок <code>stel_ssid=...; stel_token=...</code> или JSON / Cookie-Editor)
              </label>
              <textarea
                rows={3}
                value={newCookie}
                onChange={(e) => setNewCookie(e.target.value)}
                placeholder={
                  cfg.has_cookie
                    ? `Сохранён (${(cfg.cookie_keys_present || []).join(", ")}) — вставьте новый только для замены`
                    : "Вставьте cookie строку или JSON с fragment.com..."
                }
                className={`${inputCls} mt-1 font-mono`}
              />
              <button
                type="button"
                disabled={busy || !newCookie.trim()}
                onClick={async () => {
                  await saveConfig({ fragment_cookie: newCookie.trim() }, "Fragment cookie сохранён");
                  setNewCookie("");
                }}
                className="mt-2 px-3.5 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-white hover:border-[#22C55E]/50 disabled:opacity-45"
              >
                🔐 Обновить Cookie
              </button>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="text-[11px] text-zinc-400">Тестовый @username (для проверки)</label>
                <input
                  value={cfg.test_username || ""}
                  onChange={(e) => setField("test_username", e.target.value)}
                  placeholder="Напр.: durov"
                  className={`${inputCls} mt-1`}
                />
              </div>
              <div>
                <label className="text-[11px] text-zinc-400">Резервный API hash (необязательно)</label>
                <input
                  value={cfg.fragment_hash || ""}
                  onChange={(e) => setField("fragment_hash", e.target.value)}
                  placeholder="Определяется автоматически"
                  className={`${inputCls} mt-1 font-mono`}
                />
              </div>
            </div>

            <div className="grid grid-cols-3 gap-2">
              <div>
                <label className="text-[11px] text-zinc-400">Пауза запросов (сек)</label>
                <NumberInput
                  value={cfg.rate_limit_delay ?? 1}
                  min={0.2}
                  fallback={1}
                  allowFloat
                  onChange={(v) => setField("rate_limit_delay", v)}
                  className={`${inputCls} mt-1`}
                />
              </div>
              <div>
                <label className="text-[11px] text-zinc-400">Попыток Fragment</label>
                <NumberInput
                  value={cfg.retry_attempts ?? 3}
                  min={1}
                  fallback={3}
                  onChange={(v) => setField("retry_attempts", v)}
                  className={`${inputCls} mt-1`}
                />
              </div>
              <div>
                <label className="text-[11px] text-zinc-400">Кэш hash (сек)</label>
                <NumberInput
                  value={cfg.hash_cache_ttl ?? 300}
                  min={30}
                  fallback={300}
                  onChange={(v) => setField("hash_cache_ttl", v)}
                  className={`${inputCls} mt-1`}
                />
              </div>
            </div>
          </div>

          {/* TON Wallet V4R2 & Confirmation */}
          <div className={`${cardCls} space-y-3`}>
            <div className="text-sm font-semibold text-white">💎 TON Wallet V4R2 и TonConsole</div>

            <div>
              <div className="flex items-center justify-between">
                <label className="text-[11px] text-zinc-400">API-ключ TonAPI (TonConsole)</label>
                {cfg.has_api_key && (
                  <button
                    type="button"
                    onClick={() => clearAutoStarsSecret("api_key").then((s) => applyState(s, "TonAPI ключ удалён", "info"))}
                    className="text-[10px] text-rose-300"
                  >
                    Удалить ({cfg.api_key_masked})
                  </button>
                )}
              </div>
              <div className="flex gap-2 mt-1">
                <input
                  type="password"
                  value={newApiKey}
                  onChange={(e) => setNewApiKey(e.target.value)}
                  placeholder={cfg.has_api_key ? `Сохранён (${cfg.api_key_masked})` : "Вставьте ключ с tonconsole.com"}
                  className={inputCls}
                />
                <button
                  type="button"
                  disabled={busy || !newApiKey.trim()}
                  onClick={async () => {
                    await saveConfig({ api_key: newApiKey.trim() }, "TonAPI ключ сохранён");
                    setNewApiKey("");
                  }}
                  className="px-3 py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-white shrink-0 disabled:opacity-45"
                >
                  Сохранить
                </button>
              </div>
            </div>

            <div>
              <div className="flex items-center justify-between">
                <label className="text-[11px] text-zinc-400">Мнемоническая фраза (12 или 24 слова через пробел)</label>
                {cfg.has_mnemonic && (
                  <button
                    type="button"
                    onClick={() => clearAutoStarsSecret("mnemonic").then((s) => applyState(s, "Мнемоника удалена", "info"))}
                    className="text-[10px] text-rose-300"
                  >
                    Удалить ({cfg.mnemonic_words_count} слов)
                  </button>
                )}
              </div>
              <div className="flex gap-2 mt-1">
                <input
                  type="password"
                  value={newMnemonic}
                  onChange={(e) => setNewMnemonic(e.target.value)}
                  placeholder={cfg.has_mnemonic ? `Сохранена (${cfg.mnemonic_words_count} слов)` : "word1 word2 word3 ... (12 или 24 слова)"}
                  className={inputCls}
                />
                <button
                  type="button"
                  disabled={busy || !newMnemonic.trim()}
                  onClick={async () => {
                    await saveConfig({ mnemonic: newMnemonic.trim() }, "Мнемоническая фраза сохранена");
                    setNewMnemonic("");
                  }}
                  className="px-3 py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-white shrink-0 disabled:opacity-45"
                >
                  Сохранить
                </button>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="text-[11px] text-zinc-400">Ожидаемый адрес кошелька (необязат.)</label>
                <input
                  value={cfg.wallet_address || ""}
                  onChange={(e) => setField("wallet_address", e.target.value)}
                  placeholder="Проверка адреса из мнемоники"
                  className={`${inputCls} mt-1 font-mono`}
                />
              </div>
              <div>
                <label className="text-[11px] text-zinc-400">Мин. резерв TON на комиссию</label>
                <NumberInput
                  value={cfg.min_balance_reserve ?? 0.05}
                  min={0}
                  fallback={0.05}
                  allowFloat
                  onChange={(v) => setField("min_balance_reserve", v)}
                  className={`${inputCls} mt-1`}
                />
              </div>
            </div>

            <div className="flex items-center justify-between gap-3 rounded-xl bg-[#0C0C0E] border border-[#1F1F24] px-3.5 py-2.5">
              <div>
                <div className="text-xs font-medium text-white">Тестовая сеть TON (Testnet)</div>
                <div className="text-[10px] text-zinc-500">Автоматически переключит TON Center на testnet</div>
              </div>
              <Switch
                checked={Boolean(cfg.is_testnet)}
                onChange={(v) => {
                  setField("is_testnet", v);
                  setField(
                    "toncenter_url",
                    v ? "https://testnet.toncenter.com/api/v3/traces" : "https://toncenter.com/api/v3/traces"
                  );
                }}
              />
            </div>

            <div className="flex items-center justify-between gap-3 rounded-xl bg-[#0C0C0E] border border-[#1F1F24] px-3.5 py-2.5">
              <div>
                <div className="text-xs font-medium text-white">Показывать отправителя на Fragment</div>
                <div className="text-[10px] text-zinc-500">Выкл = скрывать отправителя (show_sender=0)</div>
              </div>
              <Switch checked={Boolean(cfg.show_sender)} onChange={(v) => setField("show_sender", v)} />
            </div>
          </div>
        </div>
      ) : tab === "settings" ? (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
          {/* Lot binding (RentSteam style), fallback keywords & protections */}
          <div className={`${cardCls} space-y-3`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="text-sm font-semibold text-white">🎯 Привязка лотов FunPay</div>
                <div className="text-[10px] text-zinc-400">
                  {boundLots.length > 0
                    ? `Активен точный режим (как RentSteam): выбрано лотов — ${boundLots.length}`
                    : "Лоты не выбраны — работает резервный фильтр по ключевым словам"}
                </div>
              </div>
              <div className="flex items-center gap-1.5">
                {boundLots.length > 0 && (
                  <button
                    type="button"
                    disabled={loadingLots || busy}
                    onClick={handleInspectLotTags}
                    className="px-2.5 py-1.5 rounded-xl bg-[#09090B] border border-[#23232A] text-[11px] text-amber-300 hover:border-amber-400/50 disabled:opacity-45"
                  >
                    🏷️ #Stars
                  </button>
                )}
                <button
                  type="button"
                  disabled={loadingLots || busy}
                  onClick={handleRefreshLots}
                  className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-[11px] text-cyan-300 hover:border-cyan-400/50 disabled:opacity-45"
                >
                  {loadingLots ? "Загрузка..." : "🔄 Загрузить лоты"}
                </button>
              </div>
            </div>

            <FunPayLotDiscoveryBar
              compact
              onLotsUpdated={() => load(true)}
              onNotify={(m, k) => setBanner(m, k)}
            />

            <input
              value={lotSearch}
              onChange={(e) => setLotSearch(e.target.value)}
              placeholder="🔍 Поиск по лотам и категориям FunPay..."
              className={inputCls}
            />

            <div className="max-h-48 overflow-y-auto bg-[#09090B] border border-[#23232A] rounded-xl p-2 space-y-1">
              {availableLots.length === 0 ? (
                <div className="text-[11px] text-zinc-500 py-3 text-center">
                  Нажмите «🔄 Загрузить лоты» или «🔍 Найти скрытые лоты» выше, чтобы привязать конкретные лоты Stars (не забудьте «💾 Сохранить»).
                </div>
              ) : (
                availableLots
                  .filter((l) => !lotSearch.trim() || `${l.title} ${l.subcategory || ""} ${l.id}`.toLowerCase().includes(lotSearch.toLowerCase()))
                  .map((l) => {
                    const checked = boundLots.some((x) => String(x.id) === String(l.id));
                    return (
                      <button
                        key={l.id}
                        type="button"
                        onClick={() => toggleBoundLot(l)}
                        className={`w-full flex items-center gap-2 text-[11px] py-1.5 px-2.5 rounded-lg border text-left transition ${
                          checked
                            ? "border-[#22C55E]/60 bg-[#121C15] text-white"
                            : "border-transparent bg-transparent text-zinc-300 hover:bg-[#18181B]"
                        }`}
                      >
                        <div className="min-w-0 flex-1">
                          <div className="truncate">{l.title}</div>
                          {l.subcategory && <div className="text-[10px] text-zinc-500 truncate">{l.subcategory}</div>}
                        </div>
                        {!l.active && (
                          <span className="px-1.5 py-0.5 rounded text-[9px] bg-zinc-800 text-zinc-400 shrink-0">Выкл</span>
                        )}
                        {l.detected_stars && (
                          <span className="px-1.5 py-0.5 rounded text-[10px] bg-amber-500/15 text-amber-300 shrink-0">
                            {l.detected_stars} ⭐
                          </span>
                        )}
                        {checked && (
                          <span className="px-1.5 py-0.5 rounded text-[9px] bg-[#22C55E]/20 text-[#22C55E] shrink-0">
                            ✓ Выбран
                          </span>
                        )}
                        <span className="text-zinc-500 shrink-0">#{l.id}</span>
                      </button>
                    );
                  })
              )}
            </div>

            {boundLots.length > 0 && (
              <div className="rounded-xl bg-[#0C0C0E] border border-[#22C55E]/25 p-2.5 space-y-2">
                <div className="text-[11px] text-[#22C55E] font-medium">
                  ✓ Привязанные лоты ({boundLots.length}) — номинал берётся из #Stars:N, названия или поля справа:
                </div>
                <div className="space-y-1.5 max-h-36 overflow-y-auto pr-1">
                  {boundLots.map((b) => (
                    <div
                      key={b.id}
                      className="flex items-center gap-2 bg-[#09090B] border border-[#1F1F24] rounded-lg px-2.5 py-1.5 text-[11px]"
                    >
                      <span className="text-zinc-500 shrink-0">#{b.id}</span>
                      <span className="text-zinc-200 truncate flex-1" title={b.title}>
                        {b.title || `Лот #${b.id}`}
                      </span>
                      <input
                        type="number"
                        min={1}
                        value={b.stars ?? ""}
                        onChange={(e) => setBoundLotStars(b.id, e.target.value)}
                        placeholder="авто ⭐"
                        title="Оставьте пустым для автоопределения из #Stars:N или названия"
                        className="w-20 bg-[#111114] border border-[#27272A] rounded-lg px-2 py-1 text-[11px] text-amber-300 text-center outline-none focus:border-[#22C55E]"
                      />
                      <button
                        type="button"
                        onClick={() => toggleBoundLot(b)}
                        className="text-zinc-500 hover:text-rose-400 px-1"
                        title="Отвязать лот"
                      >
                        ✕
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="flex items-center justify-between gap-3 rounded-xl bg-[#0C0C0E] border border-[#1F1F24] px-3.5 py-2.5">
              <div>
                <div className="text-xs font-medium text-white">Запрашивать @username в чате</div>
                <div className="text-[10px] text-zinc-500">Без спама и дублей, с проверкой ника через Fragment</div>
              </div>
              <Switch checked={cfg.ask_username_in_chat !== false} onChange={(v) => setField("ask_username_in_chat", v)} />
            </div>

            <div className="flex items-center justify-between gap-3 rounded-xl bg-[#0C0C0E] border border-[#1F1F24] px-3.5 py-2.5">
              <div>
                <div className="text-xs font-medium text-white">Автовозврат при ошибке (`failed`)</div>
                <div className="text-[10px] text-zinc-500">Не срабатывает при статусе `unknown` (защита от потерь)</div>
              </div>
              <Switch checked={Boolean(cfg.auto_refund)} onChange={(v) => setField("auto_refund", v)} />
            </div>

            <div className="flex items-center justify-between gap-3 rounded-xl bg-[#0C0C0E] border border-[#1F1F24] px-3.5 py-2.5">
              <div>
                <div className="text-xs font-medium text-white">Уведомления в Telegram</div>
                <div className="text-[10px] text-zinc-500">Только по реальным заказам Stars (без спама на чужих лотах)</div>
              </div>
              <Switch checked={cfg.notify_tg !== false} onChange={(v) => setField("notify_tg", v)} />
            </div>

            {/* Collapsible additional / legacy keyword & limit settings */}
            <div className="rounded-xl border border-[#1F1F24] bg-[#0C0C0E] overflow-hidden">
              <button
                type="button"
                onClick={() => setShowAdvancedFilter((v) => !v)}
                className="w-full px-3.5 py-2.5 flex items-center justify-between text-left hover:bg-[#141419] transition"
              >
                <div>
                  <div className="text-xs font-medium text-zinc-200">⚙️ Дополнительные настройки (ключевые слова, лимиты, TON)</div>
                  <div className="text-[10px] text-zinc-500">
                    {boundLots.length > 0
                      ? "Лимиты min/max Stars, список allowed_quantities и попытки TON Center"
                      : "Ключевые слова фильтрации, лимиты Stars и попытки TON Center"}
                  </div>
                </div>
                <span className="text-xs text-zinc-400">{showAdvancedFilter ? "▲" : "▼"}</span>
              </button>

              {showAdvancedFilter && (
                <div className="px-3.5 pb-3.5 pt-2 border-t border-[#1F1F24] space-y-3">
                  <div className="flex items-center justify-between gap-3 rounded-xl bg-[#09090B] border border-[#1F1F24] px-3 py-2">
                    <div>
                      <div className="text-xs font-medium text-white">Фильтр по ключевым словам (если лоты не привязаны)</div>
                      <div className="text-[10px] text-zinc-500">Игнорировать заказы без ключевых слов Stars</div>
                    </div>
                    <Switch checked={cfg.only_stars_lots !== false} onChange={(v) => setField("only_stars_lots", v)} />
                  </div>

                  <div>
                    <label className="text-[11px] text-zinc-400">Ключевые слова в названии лота (через запятую)</label>
                    <input
                      value={cfg.stars_keywords || ""}
                      onChange={(e) => setField("stars_keywords", e.target.value)}
                      className={`${inputCls} mt-1`}
                    />
                  </div>

                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="text-[11px] text-zinc-400">Мин. Stars (Fragment мин. 50)</label>
                      <NumberInput
                        value={cfg.min_stars ?? 50}
                        min={50}
                        fallback={50}
                        onChange={(v) => setField("min_stars", v)}
                        className={`${inputCls} mt-1`}
                      />
                    </div>
                    <div>
                      <label className="text-[11px] text-zinc-400">Попыток проверки TON Center</label>
                      <NumberInput
                        value={cfg.confirmation_attempts ?? 25}
                        min={1}
                        fallback={25}
                        onChange={(v) => setField("confirmation_attempts", v)}
                        className={`${inputCls} mt-1`}
                      />
                    </div>
                  </div>

                  <div className="flex items-center justify-between gap-3 rounded-xl bg-[#09090B] border border-[#1F1F24] px-3 py-2">
                    <div>
                      <div className="text-xs font-medium text-white">Строгий белый список номиналов (`allowed_quantities`)</div>
                      <div className="text-[10px] text-zinc-500">Если выкл — принимаются любые номиналы от Мин. Stars</div>
                    </div>
                    <Switch
                      checked={Boolean(cfg.enforce_allowed_quantities)}
                      onChange={(v) => setField("enforce_allowed_quantities", v)}
                    />
                  </div>

                  {Boolean(cfg.enforce_allowed_quantities) && (
                    <div className="space-y-2">
                      <div className="text-[11px] text-zinc-400">Разрешённые размеры лота за 1 шт.:</div>
                      <div className="flex flex-wrap gap-1.5">
                        {Array.from(new Set([...ALL_QTY_PRESETS, ...allowedQtyList]))
                          .sort((a, b) => a - b)
                          .map((q) => {
                            const active = allowedQtyList.includes(q);
                            return (
                              <button
                                key={q}
                                type="button"
                                onClick={() => toggleQty(q)}
                                className={`px-2.5 py-1 rounded-lg text-xs border transition ${
                                  active
                                    ? "bg-[#22C55E]/15 border-[#22C55E]/40 text-[#22C55E] font-semibold"
                                    : "bg-[#09090B] border-[#23232A] text-zinc-500 hover:text-zinc-300"
                                }`}
                              >
                                {q}
                              </button>
                            );
                          })}
                      </div>
                      <div className="flex gap-2">
                        <input
                          value={customQtyInput}
                          onChange={(e) => setCustomQtyInput(e.target.value)}
                          placeholder="Добавить номинал (напр.: 750)"
                          className={inputCls}
                        />
                        <button
                          type="button"
                          onClick={() => {
                            const val = parseInt(customQtyInput.trim(), 10);
                            if (val > 0 && !allowedQtyList.includes(val)) {
                              setField("allowed_quantities", [...allowedQtyList, val].sort((a, b) => a - b));
                            }
                            setCustomQtyInput("");
                          }}
                          className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-white shrink-0"
                        >
                          + Добавить
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>

          {/* Chat Templates */}
          <div className={`${cardCls} space-y-3`}>
            <div className="text-sm font-semibold text-white">💬 Шаблоны сообщений покупателю в FunPay</div>
            <div className="text-[11px] text-zinc-400">
              Переменные: <code className="text-emerald-300">{"{order_id}"}</code>,{" "}
              <code className="text-emerald-300">{"{login}"}</code>,{" "}
              <code className="text-emerald-300">{"{stars}"}</code>,{" "}
              <code className="text-emerald-300">{"{tx_hash}"}</code>,{" "}
              <code className="text-emerald-300">{"{ton_amount}"}</code>,{" "}
              <code className="text-emerald-300">{"{error}"}</code>
            </div>

            <div>
              <label className="text-[11px] text-zinc-400">После успешной выдачи Stars</label>
              <textarea
                rows={5}
                value={cfg.templates?.delivered || ""}
                onChange={(e) => setTpl("delivered", e.target.value)}
                className={`${inputCls} mt-1`}
              />
            </div>

            <div>
              <label className="text-[11px] text-zinc-400">Запрос @username в чате (если не указан в заказе)</label>
              <textarea
                rows={3}
                value={cfg.templates?.ask_username || ""}
                onChange={(e) => setTpl("ask_username", e.target.value)}
                className={`${inputCls} mt-1`}
              />
            </div>

            <div>
              <label className="text-[11px] text-zinc-400">Если указанный @username не найден на Fragment</label>
              <textarea
                rows={3}
                value={cfg.templates?.invalid_username || ""}
                onChange={(e) => setTpl("invalid_username", e.target.value)}
                className={`${inputCls} mt-1`}
              />
            </div>
          </div>
        </div>
      ) : tab === "logs" ? (
        <div className={`${cardCls} space-y-3`}>
          <h3 className="text-sm font-semibold text-white">🪵 Журнал работы AutoStars</h3>
          {logs.length === 0 ? (
            <div className="py-10 text-center text-xs text-zinc-500">Записей пока нет.</div>
          ) : (
            <div className="space-y-1.5 max-h-[460px] overflow-y-auto pr-1 font-mono text-[11px]">
              {logs.map((l, idx) => (
                <div key={idx} className="bg-[#09090B] border border-[#18181F] rounded-lg px-2.5 py-1.5 flex items-start gap-2">
                  <span className="text-zinc-500 shrink-0">{l.ts}</span>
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
                <div className="text-[#22C55E] font-semibold">Шаг 1 · Fragment Cookie</div>
                <div className="text-zinc-400">
                  Во вкладке «Fragment и TON» вставьте cookie с <code className="text-white">fragment.com</code> (нужны{" "}
                  <code className="text-cyan-300">stel_ssid, stel_dt, stel_token, stel_ton_token</code>). Hash страницы определяется автоматически.
                </div>
              </div>
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
                <div className="text-[#22C55E] font-semibold">Шаг 2 · TON Wallet V4R2</div>
                <div className="text-zinc-400">
                  Укажите API-ключ с <code className="text-white">tonconsole.com</code> и мнемоническую фразу (12 или 24 слова) кошелька V4R2 с балансом TON + резерв на газ.
                </div>
              </div>
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
                <div className="text-[#22C55E] font-semibold">Шаг 3 · Привязка лотов или #Stars</div>
                <div className="text-zinc-400">
                  В «Настройках» загрузите и выберите ваши лоты Stars — остальные товары будут игнорироваться. Скрытые/выключенные лоты легко найти через <span className="text-[#22C55E]">🔍 Найти скрытые лоты</span> или ссылку. При желании добавьте <code className="text-amber-300">#Stars:100</code>.
                </div>
              </div>
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
                <div className="text-[#22C55E] font-semibold">Шаг 4 · Проверка и запуск</div>
                <div className="text-zinc-400">
                  Нажмите <span className="text-zinc-200">🔍 Проверить Fragment и TON</span> и запустите плагин кнопкой{" "}
                  <span className="text-zinc-200">▶ Запустить</span> в шапке.
                </div>
              </div>
            </div>
          </div>

          <div className="rounded-2xl border border-[#22C55E]/30 bg-[#111114] p-5 space-y-3 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-white">🌟 Привязка лотов, тег #Stars и расчёт заказа</h3>
              <span className="px-2 py-0.5 rounded-full bg-[#22C55E]/15 text-[#22C55E] border border-[#22C55E]/30 text-[10px]">
                Как RentSteam · Без спама
              </span>
            </div>
            <p className="text-zinc-400">
              Если в настройках выбраны конкретные лоты FunPay, AutoStars обрабатывает <b className="text-zinc-200">только их</b> и молча пропускает все остальные заказы без ошибок и сообщений.
              Номинал берётся по приоритету: <code className="text-amber-300">#Stars:&lt;N&gt;</code> в описании → число в настройке лота → число из названия заказа, и умножается на{" "}
              <code className="text-white">шт.</code> Например: лот с тегом <code className="text-amber-300">#Stars:100</code> × <b className="text-zinc-200">3 шт.</b> = <b className="text-amber-300">300 Stars</b>.
            </p>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3 space-y-1">
                <div className="text-white font-semibold">Цепочка Fragment → TON Center</div>
                <div className="text-zinc-400">
                  Поиск получателя (<code className="text-white">searchStarsRecipient</code>) → инициализация платежа → извлечение точного payload + суммы в нано-TON → перевод с Wallet V4R2 → проверка trace через <code className="text-cyan-300">toncenter.com/api/v3/traces</code>.
                </div>
              </div>
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3 space-y-1">
                <div className="text-white font-semibold">Умный запрос @username (без флуда)</div>
                <div className="text-zinc-400">
                  Если клиент не указал ник при оплате, заказ ждёт ответ в чате (<code className="text-cyan-300">Ждёт @ник</code>). Бот игнорирует системные уведомления FunPay, повторные дубли сообщений и ставит кулдаун 60 сек. на подсказки об ошибке ника.
                </div>
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="rounded-2xl border border-[#1F1F24] bg-[#111114] p-5 space-y-2.5 text-xs">
              <h3 className="text-sm font-semibold text-white">🛡️ Защита от дублей и двойной оплаты</h3>
              <ul className="space-y-1.5 text-zinc-400">
                <li>
                  • <b className="text-zinc-200">Память заказов (`processed_orders`):</b> ID заказа запоминается на сервере — даже после очистки истории или рестарта заказ не выполнится второй раз.
                </li>
                <li>
                  • <b className="text-zinc-200">Статус `unknown`:</b> если результат отправки TON или trace индексатора не подтверждён однозначно, заказ помечается <code className="text-amber-300">unknown</code> и <b>никогда</b> не оплачивается повторно (фоновая проверка каждые 30 сек.).
                </li>
                <li>
                  • <b className="text-zinc-200">Автоотмена при возврате:</b> если заказ был возвращён на FunPay до ввода @ника, ожидание сразу снимается.
                </li>
              </ul>
            </div>

            <div className="rounded-2xl border border-[#1F1F24] bg-[#111114] p-5 space-y-2.5 text-xs">
              <h3 className="text-sm font-semibold text-white">🔐 Безопасность ключей и баланс</h3>
              <ul className="space-y-1.5 text-zinc-400">
                <li>
                  • <b className="text-zinc-200">Изолированное хранение:</b> мнемоника, TonAPI ключ и Fragment cookie хранятся только на вашем сервере и не отдаются в API после сохранения.
                </li>
                <li>
                  • <b className="text-zinc-200">Резерв газа (0.05 TON):</b> перевод не отправится, если остаток кошелька после оплаты упадёт ниже заданного резерва.
                </li>
                <li>
                  • <b className="text-zinc-200">Рекомендация:</b> заведите отдельный операционный кошелёк Wallet V4R2 специально для автовыдачи Stars и держите на нём рабочий баланс, а для первого теста используйте <code>Testnet</code>.
                </li>
              </ul>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  cancelAutoSmmOrder,
  checkAutoSmmBalances,
  checkAutoSmmOrder,
  clearAutoSmmOrders,
  clearAutoSmmSecret,
  fetchAutoSmmServices,
  fetchAutoSmmState,
  inspectAutoSmmLotsTags,
  manualCreateAutoSmmOrder,
  refillAutoSmmOrder,
  refreshAutoSmmLots,
  retryAutoSmmOrder,
  submitAutoSmmOrderLink,
  updateAutoSmmConfig,
} from "../../api/pluginsApi";
import { formatWorkerError, importLotSource } from "../../api/workerApi";
import { usePulse } from "../../context/PulseContext";
import NumberInput from "../NumberInput";
import FunPayLotDiscoveryBar, { mergeAvailableLots } from "./FunPayLotDiscoveryBar";

const TABS = [
  { id: "overview", label: "Обзор и заказы", icon: "📈" },
  { id: "apis", label: "API и услуги", icon: "🔌" },
  { id: "settings", label: "Настройки и лоты", icon: "⚙️" },
  { id: "logs", label: "Логи", icon: "📜" },
  { id: "guide", label: "Инструкция", icon: "📖" },
];

const STATUS_BADGE = {
  completed: { label: "Выполнен", cls: "bg-[#22C55E]/15 text-[#22C55E] border-[#22C55E]/30" },
  in_progress: { label: "В работе", cls: "bg-sky-500/15 text-sky-300 border-sky-500/30" },
  processing: { label: "Отправка", cls: "bg-sky-500/15 text-sky-300 border-sky-500/30" },
  await_link: { label: "Ждёт ссылку", cls: "bg-cyan-500/15 text-cyan-300 border-cyan-500/30" },
  await_confirm: { label: "Ждёт +/-", cls: "bg-amber-500/15 text-amber-300 border-amber-500/30" },
  partial: { label: "Partial", cls: "bg-amber-500/15 text-amber-300 border-amber-500/30" },
  failed: { label: "Ошибка", cls: "bg-rose-500/15 text-rose-300 border-rose-500/30" },
  canceled: { label: "Отменён", cls: "bg-rose-500/15 text-rose-300 border-rose-500/30" },
  refunded: { label: "Возврат", cls: "bg-zinc-700/40 text-zinc-300 border-zinc-600" },
  pending: { label: "Ожидает", cls: "bg-zinc-700/40 text-zinc-300 border-zinc-600" },
};

const inputCls =
  "w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white outline-none focus:border-[#22C55E]";
const cardCls = "bg-[#111114] border border-[#1F1F24] rounded-2xl p-4";

const TWIBOOST_REF_URL = "https://twiboost.com/ref3843218";

function openExternal(url) {
  if (!url) return;
  if (window.electronAPI?.openExternal) window.electronAPI.openExternal(url);
  else window.open(url, "_blank", "noopener,noreferrer");
}

function Modal({ onClose, maxWidth = "max-w-2xl", children }) {
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === "Escape") onClose?.();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return createPortal(
    <div
      className="fixed inset-0 z-[9999] bg-black/75 backdrop-blur-sm flex items-center justify-center p-4 sm:p-6 overflow-y-auto"
      onClick={onClose}
    >
      <div
        className={`w-full ${maxWidth} bg-[#111114] border border-[#27272A] rounded-2xl p-5 space-y-4 max-h-[88vh] overflow-y-auto my-auto shadow-2xl shadow-black/80`}
        onClick={(e) => e.stopPropagation()}
      >
        {children}
      </div>
    </div>,
    document.body
  );
}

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

export default function AutoSmmView({ onBack, onPluginToggled } = {}) {
  const [tab, setTab] = useState("overview");
  const [state, setState] = useState(null);
  const [draft, setDraft] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState(null);

  // API keys input (never prefilled with saved values)
  const [newApiKey1, setNewApiKey1] = useState("");
  const [newApiKey2, setNewApiKey2] = useState("");

  // Services catalog viewer (cached per slot api1/api2)
  const [serviceSlot, setServiceSlot] = useState("api1");
  const [servicesBySlot, setServicesBySlot] = useState({ api1: [], api2: [] });
  const [loadingServices, setLoadingServices] = useState(false);
  const [serviceSearch, setServiceSearch] = useState("");
  const [bindModalService, setBindModalService] = useState(null); // { slot, service }
  const [bindModalSearch, setBindModalSearch] = useState("");
  const [bindModalMult, setBindModalMult] = useState(1);
  const [lotModal, setLotModal] = useState(null);
  const [lotModalSvcSearch, setLotModalSvcSearch] = useState("");
  const [lotModalFilter, setLotModalFilter] = useState("all"); // all | active | inactive

  // Manual order & filters
  const [manualSlot, setManualSlot] = useState("api1");
  const [manualServiceId, setManualServiceId] = useState("");
  const [manualLink, setManualLink] = useState("");
  const [manualQty, setManualQty] = useState(100);
  const [orderSearch, setOrderSearch] = useState("");
  const [orderFilter, setOrderFilter] = useState("all");
  const [linkMap, setLinkMap] = useState({});
  const [lotSearch, setLotSearch] = useState("");
  const [loadingLots, setLoadingLots] = useState(false);
  const [showTplAdvanced, setShowTplAdvanced] = useState(false);
  const [showSecondaryApi, setShowSecondaryApi] = useState(false);
  const [showSettingsAdvanced, setShowSettingsAdvanced] = useState(false);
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
      const data = await fetchAutoSmmState();
      if (silent && gen !== stateGenRef.current) return;
      setState(data);
      setDraft((prev) => (silent && prev ? prev : JSON.parse(JSON.stringify(data.config || {}))));
    } catch (e) {
      if (!silent) setBanner(formatWorkerError(e, "Не удалось загрузить AutoSMM"), "error");
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    load(false);
    const t = setInterval(() => load(true), 10000);
    return () => clearInterval(t);
  }, [load]);

  const { setLotsData, lotsData } = usePulse();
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
  const hasApi1 = Boolean(runtime.api1_configured);
  const hasApi2 = Boolean(runtime.api2_configured);
  const hasBothApis = hasApi1 && hasApi2;
  const defaultSlot = !hasApi1 && hasApi2 ? "api2" : "api1";

  useEffect(() => {
    if (!hasBothApis) {
      setManualSlot(defaultSlot);
      setServiceSlot(defaultSlot);
    }
  }, [hasBothApis, defaultSlot]);

  const filteredOrders = useMemo(() => {
    const q = orderSearch.trim().toLowerCase();
    return orders.filter((o) => {
      if (orderFilter === "attention" && !["await_link", "await_confirm", "failed", "canceled", "partial"].includes(o.status)) return false;
      if (orderFilter === "active" && o.status !== "in_progress") return false;
      if (orderFilter === "completed" && o.status !== "completed") return false;
      if (q) {
        const hay = `${o.order_id} ${o.smm_order_id || ""} ${o.buyer_username || ""} ${o.description || ""} ${o.link || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [orders, orderFilter, orderSearch]);

  const services = useMemo(() => servicesBySlot[serviceSlot] || [], [servicesBySlot, serviceSlot]);

  const filteredServices = useMemo(() => {
    const q = serviceSearch.trim().toLowerCase();
    const list = q
      ? services.filter((s) => `${s.service} ${s.name} ${s.category}`.toLowerCase().includes(q))
      : services;
    return list.slice(0, 120);
  }, [services, serviceSearch]);

  const findServiceName = useCallback(
    (slot, sid) => {
      if (!sid) return "";
      const list = servicesBySlot[slot === "api2" ? "api2" : "api1"] || [];
      const found = list.find((s) => String(s.service) === String(sid));
      return found?.name || "";
    },
    [servicesBySlot]
  );

  const setField = (k, v) => setDraft((prev) => ({ ...(prev || cfg), [k]: v }));
  const setTpl = (k, v) =>
    setDraft((prev) => {
      const base = prev || cfg;
      return { ...base, templates: { ...(base.templates || {}), [k]: v } };
    });

  const saveConfig = async (patch = null, okMsg = "Настройки AutoSMM сохранены") => {
    setBusy(true);
    try {
      let payload = patch;
      if (!payload) {
        const {
          enabled: _omit,
          has_api_key: _h1,
          api_key_masked: _m1,
          has_api_key_2: _h2,
          api_key_2_masked: _m2,
          api_key: _k1,
          api_key_2: _k2,
          ...rest
        } = cfg;
        payload = rest;
      }
      const next = await updateAutoSmmConfig(payload);
      applyState(next, okMsg, "success");
    } catch (e) {
      setBanner(formatWorkerError(e, "Не удалось сохранить настройки AutoSMM"), "error");
    } finally {
      setBusy(false);
    }
  };

  const handleCheckBalances = async () => {
    setBusy(true);
    try {
      const res = await checkAutoSmmBalances();
      const b1 = res?.balances?.api1;
      const b2 = res?.balances?.api2;
      const parts = [];
      if (b1) parts.push(b1.error ? `API 1: ошибка (${b1.error})` : `API 1: ${b1.balance} ${b1.currency}`);
      if (b2) parts.push(b2.error ? `API 2: ошибка (${b2.error})` : `API 2: ${b2.balance} ${b2.currency}`);
      applyState(res.state, `💰 ${parts.join(" · ")}`, parts.some((x) => x.includes("ошибка")) ? "warn" : "success");
    } catch (e) {
      setBanner(formatWorkerError(e, "Не удалось проверить баланс SMM API"), "error");
    } finally {
      setBusy(false);
    }
  };

  const handleLoadServices = async (slot, switchTab = true) => {
    if (switchTab) setServiceSlot(slot);
    setLoadingServices(true);
    try {
      const res = await fetchAutoSmmServices(slot);
      const list = res.services || [];
      setServicesBySlot((prev) => ({ ...prev, [slot]: list }));
      setBanner(`📋 Загружено услуг (${slot === "api2" ? "API 2" : "API 1"}): ${list.length}`, "info");
      return list;
    } catch (e) {
      setBanner(formatWorkerError(e, "Не удалось загрузить каталог услуг"), "error");
      return [];
    } finally {
      setLoadingServices(false);
    }
  };

  const openBindServiceToLot = async (svc, slot) => {
    setBindModalService({ slot, service: svc });
    setBindModalSearch("");
    setBindModalMult(1);
    if (availableLots.length === 0) {
      await handleRefreshLots();
    }
  };

  const handleConfirmBindServiceToLot = async (lot) => {
    if (!bindModalService || !lot?.id) return;
    const { slot, service } = bindModalService;
    const lid = String(lot.id);
    const mult = Math.max(1, Number(bindModalMult || 1));
    const entry = {
      id: lid,
      title: String(lot.title || ""),
      api_slot: hasBothApis ? slot : defaultSlot,
      service_id: Number(service.service),
      service_name: String(service.name || ""),
      refill_supported: Boolean(service.refill),
      multiplier: mult,
    };
    const exists = boundLots.some((x) => String(x.id) === lid);
    const nextLots = exists
      ? boundLots.map((x) => (String(x.id) === lid ? entry : x))
      : [...boundLots, entry];
    setBindModalService(null);
    await saveConfig(
      { lot_ids: nextLots },
      `✅ Услуга #${service.service} привязана к лоту #${lid} (×${mult}) и сохранена`
    );
  };

  const handleManualCreate = async () => {
    const sid = Number(manualServiceId || 0);
    const qty = Number(manualQty || 0);
    if (sid <= 0 || qty <= 0 || !manualLink.trim()) {
      setBanner("Укажите Service ID, ссылку и количество", "warn");
      return;
    }
    setBusy(true);
    try {
      const res = await manualCreateAutoSmmOrder(sid, manualLink.trim(), qty, manualSlot);
      applyState(
        res.state,
        res.ok
          ? `✅ Заказ запущен в ${manualSlot.toUpperCase()} (SMM ID: ${res.order?.smm_order_id})`
          : `⚠️ Ошибка: ${res.order?.error || "не удалось создать"}`,
        res.ok ? "success" : "warn"
      );
      if (res.ok) setManualLink("");
    } catch (e) {
      setBanner(formatWorkerError(e, "Ошибка создания SMM-заказа"), "error");
    } finally {
      setBusy(false);
    }
  };

  const openCreateLotModal = async () => {
    const slot = defaultSlot;
    setLotSearch("");
    setLotModalSvcSearch("");
    setLotModalFilter("all");
    setLotModal({
      mode: "create",
      step: 1,
      sourceMode: "list", // list | link
      selectedLots: [],
      linkInput: "",
      linkLots: [],
      linkLoading: false,
      linkError: "",
      api_slot: slot,
      service_id: "",
      service_name: "",
      refill_supported: null,
      multiplier: 1,
    });
    if (availableLots.length === 0) {
      handleRefreshLots();
    }
    if ((hasApi1 || hasApi2) && (servicesBySlot[slot] || []).length === 0) {
      handleLoadServices(slot, false);
    }
  };

  const openEditLotModal = async (bound) => {
    const slot = hasBothApis ? (bound.api_slot === "api2" ? "api2" : "api1") : defaultSlot;
    setLotSearch("");
    setLotModalSvcSearch("");
    setLotModal({
      mode: "edit",
      step: 2,
      sourceMode: "list",
      lotId: String(bound.id),
      lotTitle: String(bound.title || `Лот #${bound.id}`),
      selectedLots: [{ id: String(bound.id), title: String(bound.title || "") }],
      linkInput: "",
      linkLots: [],
      linkLoading: false,
      linkError: "",
      api_slot: slot,
      service_id: bound.service_id ? Number(bound.service_id) : "",
      service_name: bound.service_name || findServiceName(slot, bound.service_id),
      refill_supported: bound.refill_supported ?? null,
      multiplier: Math.max(1, Number(bound.multiplier || 1)),
    });
    if ((hasApi1 || hasApi2) && (servicesBySlot[slot] || []).length === 0) {
      handleLoadServices(slot, false);
    }
  };

  const handleLotModalNext = async () => {
    if (!lotModal) return;
    if (lotModal.sourceMode === "list") {
      if ((lotModal.selectedLots || []).length === 0) {
        setLotModal((m) => ({ ...m, linkError: "Выберите хотя бы один лот из списка" }));
        return;
      }
      setLotModal((m) => ({ ...m, step: 2, linkError: "" }));
      return;
    }

    // Режим «По ссылке FunPay»
    if ((lotModal.linkLots || []).length > 0 && (lotModal.selectedLots || []).length > 0) {
      setLotModal((m) => ({ ...m, step: 2, linkError: "" }));
      return;
    }

    const rawUrl = String(lotModal.linkInput || "").trim();
    if (!rawUrl) {
      setLotModal((m) => ({ ...m, linkError: "Вставьте ссылку на лот или раздел FunPay (напр. funpay.com/lots/offer?id=...)" }));
      return;
    }

    // Быстрая локальная проверка: если это конкретный лот #ID и он уже в загруженных лотах — ноль запросов к FunPay
    const mOffer = rawUrl.match(/(?:[?&](?:offer|id)=|offerEdit\?.*?offer=|offer\?.*?id=)(\d+)|^#?(\d{6,})$/i);
    const localOfferId = mOffer ? (mOffer[1] || mOffer[2]) : null;
    if (localOfferId) {
      const cachedHit = availableLots.find((l) => String(l.id) === String(localOfferId));
      if (cachedHit) {
        setLotModal((m) => ({
          ...m,
          step: 2,
          linkError: "",
          linkLots: [cachedHit],
          selectedLots: [{ id: String(cachedHit.id), title: String(cachedHit.title || "") }],
          service_id: !m.service_id && cachedHit.detected_service_id ? Number(cachedHit.detected_service_id) : m.service_id,
          multiplier: m.multiplier === 1 && cachedHit.detected_multiplier > 1 ? cachedHit.detected_multiplier : m.multiplier,
        }));
        return;
      }
    }

    setLotModal((m) => ({ ...m, linkLoading: true, linkError: "" }));
    try {
      const res = await importLotSource(rawUrl);
      if (Array.isArray(res?.lots)) {
        setLotsData?.((prev) => ({
          ...(prev || {}),
          total_lots_count: res.total_lots_count ?? res.lots.length,
          active_lots_count: res.lots.filter((l) => l.active).length,
          lots: res.lots,
        }));
      }
      const matched = Array.isArray(res?.matched_lots) ? res.matched_lots : [];
      if (matched.length === 0) {
        setLotModal((m) => ({
          ...m,
          linkLoading: false,
          linkError: res?.message || "По этой ссылке не найдено лотов на вашем аккаунте.",
        }));
        return;
      }
      if (matched.length === 1) {
        const one = matched[0];
        setLotModal((m) => ({
          ...m,
          linkLoading: false,
          linkError: "",
          linkLots: matched,
          selectedLots: [{ id: String(one.id), title: String(one.title || one.description || "") }],
          step: 2,
        }));
      } else {
        setLotModal((m) => ({
          ...m,
          linkLoading: false,
          linkError: "",
          linkLots: matched,
          selectedLots: [],
        }));
      }
    } catch (e) {
      setLotModal((m) => ({
        ...m,
        linkLoading: false,
        linkError: formatWorkerError(e, "Не удалось загрузить лоты по ссылке"),
      }));
    }
  };

  const saveLotModal = async () => {
    if (!lotModal) return;
    const picked = lotModal.selectedLots || [];
    if (picked.length === 0) {
      setBanner("Выберите хотя бы один лот FunPay", "warn");
      return;
    }
    const slot = hasBothApis ? (lotModal.api_slot === "api2" ? "api2" : "api1") : defaultSlot;
    const sidNum = lotModal.service_id ? Number(lotModal.service_id) : null;
    const multNum = Math.max(1, Number(lotModal.multiplier || 1));
    const svcName = sidNum ? (lotModal.service_name || findServiceName(slot, sidNum) || "") : "";

    let nextLots = [...boundLots];
    for (const lot of picked) {
      const lid = String(lot.id);
      const entry = {
        id: lid,
        title: String(lot.title || `Лот #${lid}`),
        api_slot: slot,
        service_id: sidNum,
        service_name: svcName,
        refill_supported: lotModal.refill_supported ?? null,
        multiplier: multNum,
      };
      const idx = nextLots.findIndex((x) => String(x.id) === lid);
      if (idx >= 0) nextLots[idx] = entry;
      else nextLots.push(entry);
    }
    setLotModal(null);
    await saveConfig(
      { lot_ids: nextLots },
      picked.length === 1
        ? `✅ Лот #${picked[0].id} привязан${sidNum ? ` к услуге #${sidNum} (×${multNum})` : ""} и сохранён`
        : `✅ Привязано лотов: ${picked.length} и сохранено`
    );
  };

  const unbindBoundLot = async (lotId) => {
    const lid = String(lotId || "");
    const nextLots = boundLots.filter((x) => String(x.id) !== lid);
    await saveConfig({ lot_ids: nextLots }, `Лот #${lid} отвязан`);
  };

  const handleRefreshLots = async () => {
    setLoadingLots(true);
    try {
      const res = await refreshAutoSmmLots();
      const count = res?.state?.available_lots?.length ?? 0;
      const upd = Number(res?.updated || 0);
      applyState(
        res.state,
        `✅ Загружено лотов FunPay: ${count}${upd > 0 ? ` · считано тегов ID:/#Quan: ${upd}` : ""}`,
        "success"
      );
    } catch (e) {
      setBanner(formatWorkerError(e, "Не удалось загрузить лоты FunPay"), "error");
    } finally {
      setLoadingLots(false);
    }
  };

  const handleInspectTags = async () => {
    setLoadingLots(true);
    try {
      const res = await inspectAutoSmmLotsTags();
      applyState(res.state, `🏷️ Проверено лотов: ${res?.checked ?? 0}, обновлено тегов: ${res?.updated ?? 0}`, "info");
    } catch (e) {
      setBanner(formatWorkerError(e, "Не удалось считать теги лотов"), "error");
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
          <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-emerald-500/20 to-cyan-500/25 border border-emerald-400/35 flex items-center justify-center text-lg">
            📈
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-base font-bold text-white">AutoSMM</h2>
              <span
                className={`text-[10px] px-2 py-0.5 rounded-full border ${
                  enabled
                    ? "bg-[#22C55E]/10 text-[#22C55E] border-[#22C55E]/30"
                    : "bg-zinc-800 text-zinc-400 border-zinc-700"
                }`}
              >
                {enabled ? "Активен" : "Остановлен"}
              </span>
            </div>
            <p className="text-[11px] text-zinc-400">
              Автонакрутка через SMM Panel API v2{hasBothApis ? " (API 1 + API 2)" : ""} с подтверждением ссылки и контролем статусов
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={handleCheckBalances}
            className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-cyan-300 hover:border-cyan-400/50 disabled:opacity-45"
          >
            💰 Проверить баланс API
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => saveConfig({ enabled: !enabled }, !enabled ? "AutoSMM запущен" : "AutoSMM остановлен")}
            className={`px-3 py-1.5 rounded-xl text-xs font-semibold border transition ${
              enabled
                ? "bg-rose-500/15 border-rose-500/35 text-rose-300 hover:bg-rose-500/25"
                : "bg-[#22C55E]/15 border-[#22C55E]/40 text-[#22C55E] hover:bg-[#22C55E]/25"
            }`}
          >
            {enabled ? "⏸ Остановить" : "▶ Запустить"}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => saveConfig()}
            className="px-3.5 py-1.5 rounded-xl bg-gradient-to-r from-[#22C55E] to-emerald-400 text-black font-semibold text-xs hover:brightness-105 disabled:opacity-45"
          >
            💾 Сохранить
          </button>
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
          <button type="button" onClick={() => setNotice(null)} className="text-zinc-400 hover:text-white">
            ✕
          </button>
        </div>
      )}

      {/* KPIs */}
      <div className={`grid grid-cols-1 gap-3 ${hasBothApis || hasApi2 ? "sm:grid-cols-2 lg:grid-cols-4" : "sm:grid-cols-3"}`}>
        <div className={cardCls}>
          <div className="text-[11px] text-zinc-400">Выполнено и в работе</div>
          <div className="text-2xl font-bold text-[#22C55E] mt-1 tabular-nums">
            {(stats.completed_orders ?? 0) + (stats.active_orders ?? 0)}
          </div>
          <div className="text-[10px] text-zinc-500 mt-0.5 tabular-nums">
            Всего накручено: {stats.total_units ?? 0} шт. · Прибыль: {stats.total_profit_rub ?? 0} ₽
          </div>
        </div>
        {(!hasApi2 || hasApi1) && (
          <div className={cardCls}>
            <div className="text-[11px] text-zinc-400">{hasBothApis ? "Баланс API 1" : "Баланс SMM API"}</div>
            <div className="text-2xl font-bold text-cyan-300 mt-1 tabular-nums">
              {runtime.api1_balance?.balance !== undefined
                ? `${runtime.api1_balance.balance} ${runtime.api1_balance.currency}`
                : runtime.api1_configured
                ? "Настроен"
                : "Не настроен"}
            </div>
            <div className="text-[10px] text-zinc-500 mt-0.5 truncate">
              {runtime.api1_balance?.error || cfg.api_url || "Укажите URL и API KEY во вкладке API"}
            </div>
          </div>
        )}
        {hasApi2 && (
          <div className={cardCls}>
            <div className="text-[11px] text-zinc-400">{hasBothApis ? "Баланс API 2" : "Баланс SMM API"}</div>
            <div className="text-2xl font-bold text-indigo-300 mt-1 tabular-nums">
              {runtime.api2_balance?.balance !== undefined
                ? `${runtime.api2_balance.balance} ${runtime.api2_balance.currency}`
                : runtime.api2_configured
                ? "Настроен"
                : "Не задан"}
            </div>
            <div className="text-[10px] text-zinc-500 mt-0.5 truncate">
              {runtime.api2_balance?.error || cfg.api_url_2 || "Дополнительная SMM-панель"}
            </div>
          </div>
        )}
        <div className={cardCls}>
          <div className="text-[11px] text-zinc-400">Ожидают / Внимание</div>
          <div className="text-2xl font-bold text-amber-300 mt-1 tabular-nums">
            {(stats.await_orders ?? 0) + (stats.failed_orders ?? 0)}
          </div>
          <div className="text-[10px] text-zinc-500 mt-0.5">
            ждут клиента: {stats.await_orders ?? 0} · в работе: {stats.active_orders ?? 0} · ошибки/отмены: {stats.failed_orders ?? 0}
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
        <div className={`${cardCls} py-10 text-center text-xs text-zinc-400`}>Загрузка AutoSMM...</div>
      ) : tab === "overview" ? (
        <div className="space-y-4">
          {/* Manual launch */}
          <div className={`${cardCls} space-y-3`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="text-sm font-semibold text-white">⚡ Ручной запуск накрутки</div>
                <div className="text-[11px] text-zinc-400">Прямая отправка заказа в подключённую SMM-панель (без FunPay-заказа)</div>
              </div>
              {hasBothApis && (
                <div className="flex items-center gap-1.5">
                  {["api1", "api2"].map((slot) => (
                    <button
                      key={slot}
                      type="button"
                      onClick={() => setManualSlot(slot)}
                      className={`px-2.5 py-1 rounded-lg text-[11px] border ${
                        manualSlot === slot
                          ? "bg-[#22C55E]/15 border-[#22C55E]/40 text-[#22C55E]"
                          : "bg-[#09090B] border-[#23232A] text-zinc-400"
                      }`}
                    >
                      {slot === "api1" ? "API 1" : "API 2"}
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="grid grid-cols-1 md:grid-cols-[120px_1fr_120px_auto] gap-2.5 items-center">
              <input
                value={manualServiceId}
                onChange={(e) => setManualServiceId(e.target.value)}
                placeholder="Service ID"
                className={inputCls}
              />
              <input
                value={manualLink}
                onChange={(e) => setManualLink(e.target.value)}
                placeholder="https://t.me/... или ссылка на пост"
                className={inputCls}
              />
              <NumberInput value={manualQty} min={1} fallback={100} onChange={(v) => setManualQty(v)} className={inputCls} />
              <button
                type="button"
                disabled={busy || !manualServiceId || !manualLink.trim()}
                onClick={handleManualCreate}
                className="px-4 py-2 rounded-xl bg-gradient-to-r from-[#22C55E] to-emerald-400 text-black font-semibold text-xs hover:brightness-105 disabled:opacity-45 whitespace-nowrap"
              >
                🚀 Запустить
              </button>
            </div>
          </div>

          {/* Orders list */}
          <div className={`${cardCls} space-y-3`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-sm font-semibold text-white">📦 Заказы AutoSMM ({filteredOrders.length})</div>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  value={orderSearch}
                  onChange={(e) => setOrderSearch(e.target.value)}
                  placeholder="🔍 #ID, покупатель, ссылка..."
                  className="bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-1.5 text-xs text-white outline-none focus:border-[#22C55E] w-48"
                />
                {[
                  ["all", "Все"],
                  ["active", "В работе"],
                  ["attention", "Внимание"],
                  ["completed", "Выполнено"],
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
                        const res = await clearAutoSmmOrders("done");
                        applyState(res.state, `Очищено завершённых: ${res.removed}`, "info");
                      } finally {
                        setBusy(false);
                      }
                    }}
                    className="px-2.5 py-1.5 rounded-xl text-[11px] bg-[#09090B] border border-[#23232A] text-zinc-400 hover:text-white"
                  >
                    🧹 Очистить
                  </button>
                )}
              </div>
            </div>

            {filteredOrders.length === 0 ? (
              <div className="py-10 text-center text-xs text-zinc-500">Заказов AutoSMM пока нет.</div>
            ) : (
              <div className="space-y-2 max-h-[520px] overflow-y-auto pr-1">
                {filteredOrders.map((o) => {
                  const badge = STATUS_BADGE[o.status] || STATUS_BADGE.pending;
                  return (
                    <div key={o.order_id} className="rounded-xl border border-[#1F1F24] bg-[#0C0C0E] p-3 space-y-2">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2 min-w-0">
                          <span className={`px-2 py-0.5 rounded-full text-[10px] border ${badge.cls}`}>{badge.label}</span>
                          <span className="text-xs font-semibold text-white">#{o.order_id}</span>
                          <span className="text-[11px] px-1.5 py-0.5 rounded bg-[#18181B] border border-[#27272A] text-cyan-300">
                            {hasBothApis ? `${(o.api_slot || "api1").toUpperCase()} · #${o.service_id}` : `Услуга #${o.service_id}`}
                          </span>
                          <span className="text-xs text-amber-300 font-semibold">{o.amount} шт.</span>
                          {o.smm_order_id && (
                            <span className="text-[11px] text-zinc-400 font-mono">SMM #{o.smm_order_id} ({o.smm_status || "Pending"})</span>
                          )}
                          {o.buyer_username && <span className="text-[11px] text-zinc-500">· {o.buyer_username}</span>}
                        </div>

                        <div className="flex flex-wrap items-center gap-1.5">
                          {o.smm_order_id && (
                            <>
                              <button
                                type="button"
                                disabled={busy}
                                onClick={async () => {
                                  setBusy(true);
                                  try {
                                    const res = await checkAutoSmmOrder(o.order_id);
                                    applyState(res.state, `Статус #${o.order_id}: ${res.order?.smm_status || res.order?.status}`, "info");
                                  } catch (e) {
                                    setBanner(formatWorkerError(e, "Ошибка проверки статуса"), "error");
                                  } finally {
                                    setBusy(false);
                                  }
                                }}
                                className="px-2 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[10px] text-zinc-200 hover:border-cyan-400/50"
                              >
                                🔄 Статус
                              </button>
                              <button
                                type="button"
                                disabled={busy}
                                onClick={async () => {
                                  setBusy(true);
                                  try {
                                    const res = await refillAutoSmmOrder(o.order_id);
                                    applyState(res.state, `♻️ Запрос рефилла для #${o.order_id} отправлен`, "success");
                                  } catch (e) {
                                    setBanner(formatWorkerError(e, "Ошибка рефилла"), "error");
                                  } finally {
                                    setBusy(false);
                                  }
                                }}
                                className="px-2 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[10px] text-emerald-300 hover:border-emerald-400/50"
                              >
                                ♻️ Рефилл
                              </button>
                              {o.status === "in_progress" && (
                                <button
                                  type="button"
                                  disabled={busy}
                                  onClick={async () => {
                                    setBusy(true);
                                    try {
                                      const res = await cancelAutoSmmOrder(o.order_id);
                                      applyState(res.state, `Запрос на отмену #${o.order_id} отправлен`, "warn");
                                    } catch (e) {
                                      setBanner(formatWorkerError(e, "Ошибка отмены в SMM"), "error");
                                    } finally {
                                      setBusy(false);
                                    }
                                  }}
                                  className="px-2 py-1 rounded-lg bg-rose-500/10 border border-rose-500/30 text-[10px] text-rose-300"
                                >
                                  🚫 Отменить
                                </button>
                              )}
                            </>
                          )}
                          {(o.status === "failed" || o.status === "await_confirm" || o.status === "pending") && o.link && (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={async () => {
                                setBusy(true);
                                try {
                                  const res = await retryAutoSmmOrder(o.order_id);
                                  applyState(
                                    res.state,
                                    res.ok ? `✅ Заказ #${o.order_id} запущен в SMM` : `⚠️ ${res.order?.error || "Ошибка"}`,
                                    res.ok ? "success" : "warn"
                                  );
                                } catch (e) {
                                  setBanner(formatWorkerError(e, "Ошибка отправки"), "error");
                                } finally {
                                  setBusy(false);
                                }
                              }}
                              className="px-2.5 py-1 rounded-lg bg-[#22C55E]/15 border border-[#22C55E]/35 text-[10px] text-[#22C55E]"
                            >
                              ⚡ Запустить сейчас
                            </button>
                          )}
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-zinc-400">
                        <div className="truncate max-w-full">
                          {o.link ? (
                            <span className="text-cyan-300 font-mono">{o.link}</span>
                          ) : (
                            <span className="text-zinc-500">{o.description}</span>
                          )}
                        </div>
                        <div className="flex items-center gap-3 text-[10px] shrink-0">
                          {o.smm_order_id && <span>Остаток: {o.remains ?? 0}</span>}
                          {Number(o.charge || 0) > 0 && (
                            <span>Расход: {o.charge} {o.smm_currency} · Прибыль: {o.profit_rub} ₽</span>
                          )}
                        </div>
                      </div>

                      {o.error && <div className="text-[11px] text-rose-300 bg-rose-500/10 border border-rose-500/25 rounded-lg px-2.5 py-1.5">{o.error}</div>}

                      {o.status === "await_link" && (
                        <div className="flex gap-2 pt-1">
                          <input
                            value={linkMap[o.order_id] || ""}
                            onChange={(e) => setLinkMap((p) => ({ ...p, [o.order_id]: e.target.value }))}
                            placeholder="Вставьте ссылку вручную и нажмите Запустить"
                            className={inputCls}
                          />
                          <button
                            type="button"
                            disabled={busy || !(linkMap[o.order_id] || "").trim()}
                            onClick={async () => {
                              setBusy(true);
                              try {
                                const res = await submitAutoSmmOrderLink(o.order_id, linkMap[o.order_id], true);
                                applyState(res.state, res.ok ? `✅ Ссылка принята, заказ #${o.order_id} отправлен` : `⚠️ ${res.order?.error || ""}`, res.ok ? "success" : "warn");
                              } catch (e) {
                                setBanner(formatWorkerError(e, "Ошибка отправки ссылки"), "error");
                              } finally {
                                setBusy(false);
                              }
                            }}
                            className="px-3 py-1.5 rounded-xl bg-cyan-500/20 border border-cyan-400/40 text-cyan-200 text-xs shrink-0"
                          >
                            Отправить в SMM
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
      ) : tab === "apis" ? (
        <div className="space-y-4">
          <div className="rounded-2xl border border-[#22C55E]/25 bg-gradient-to-r from-[#111114] to-[#0E1612] p-4 flex flex-wrap items-center justify-between gap-3">
            <div className="space-y-0.5 min-w-0">
              <div className="text-xs font-semibold text-white">
                🌟 Поддерживаемый SMM-сервис для подключения — <span className="text-[#22C55E]">TwiBoost</span>
              </div>
              <div className="text-[11px] text-zinc-400">
                Один из популярных сервисов с поддержкой стандартного API v2 (`https://twiboost.com/api/v2`). Зарегистрируйтесь, возьмите API-ключ в личном кабинете и вставьте ниже.
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2 shrink-0">
              <button
                type="button"
                onClick={() => openExternal(TWIBOOST_REF_URL)}
                className="px-3.5 py-1.5 rounded-xl bg-gradient-to-r from-[#22C55E] to-emerald-400 text-black font-semibold text-xs hover:brightness-105 whitespace-nowrap"
              >
                🌐 Открыть TwiBoost ↗
              </button>
              <button
                type="button"
                onClick={() => {
                  setField("api_url", "https://twiboost.com/api/v2");
                  setBanner("URL https://twiboost.com/api/v2 подставлен — вставьте свой API KEY и нажмите Сохранить", "info");
                }}
                className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-cyan-300 hover:border-cyan-400/50 whitespace-nowrap"
              >
                ⚡ Подставить URL
              </button>
            </div>
          </div>

          {/* Primary API */}
          <div className={`${cardCls} space-y-3`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-semibold text-white">🔌 Основная SMM-панель</h3>
                <div className="text-[11px] text-zinc-400">
                  Используется по умолчанию для всех привязанных лотов и тега <code className="text-cyan-300">ID:</code>
                </div>
              </div>
              <button
                type="button"
                disabled={loadingServices || busy}
                onClick={() => handleLoadServices("api1")}
                className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-[11px] text-cyan-300 hover:border-cyan-400/50"
              >
                {hasBothApis ? "📋 Услуги API 1" : "📋 Загрузить услуги"}
              </button>
            </div>
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
              <div>
                <label className="text-[11px] text-zinc-400">API URL (обычно заканчивается на `/api/v2`)</label>
                <input
                  value={cfg.api_url || ""}
                  onChange={(e) => setField("api_url", e.target.value)}
                  placeholder="https://example.com/api/v2"
                  className={`${inputCls} mt-1 font-mono`}
                />
              </div>
              <div>
                <div className="flex items-center justify-between">
                  <label className="text-[11px] text-zinc-400">
                    API KEY {cfg.has_api_key ? `(${cfg.api_key_masked})` : "(не задан)"}
                  </label>
                  {cfg.has_api_key && (
                    <button
                      type="button"
                      onClick={() => clearAutoSmmSecret("api_key").then((s) => applyState(s, "API KEY удалён", "info"))}
                      className="text-[10px] text-rose-400 hover:underline"
                    >
                      Очистить ключ
                    </button>
                  )}
                </div>
                <div className="flex gap-2 mt-1">
                  <input
                    type="password"
                    value={newApiKey1}
                    onChange={(e) => setNewApiKey1(e.target.value)}
                    placeholder={cfg.has_api_key ? "Вставьте новый ключ для замены" : "Вставьте API KEY панели"}
                    className={inputCls}
                  />
                  <button
                    type="button"
                    disabled={busy || !newApiKey1.trim()}
                    onClick={async () => {
                      await saveConfig({ api_url: cfg.api_url || "", api_key: newApiKey1.trim() }, "✅ SMM API сохранён");
                      setNewApiKey1("");
                    }}
                    className="px-3 py-1.5 rounded-xl bg-[#22C55E]/15 border border-[#22C55E]/40 text-xs text-[#22C55E] shrink-0"
                  >
                    Сохранить
                  </button>
                </div>
              </div>
            </div>
          </div>

          {/* Collapsible Secondary API 2 & FX */}
          <div className="rounded-2xl border border-[#1F1F24] bg-[#111114] overflow-hidden">
            <button
              type="button"
              onClick={() => setShowSecondaryApi((v) => !v)}
              className="w-full px-4 py-3 flex items-center justify-between text-left hover:bg-[#16161B] transition"
            >
              <div>
                <div className="text-xs font-semibold text-zinc-200 flex items-center gap-2">
                  <span>⚙️ Дополнительные настройки (вторая панель API 2 и курс USD)</span>
                  {hasApi2 && (
                    <span className="px-2 py-0.5 rounded-full text-[10px] bg-indigo-500/15 text-indigo-300 border border-indigo-400/30">
                      API 2 подключён
                    </span>
                  )}
                </div>
                <div className="text-[10px] text-zinc-500 mt-0.5">
                  Нужно только если подключаете второй резервный сайт (`ID2:`) или хотите задать ручной курс USD → RUB
                </div>
              </div>
              <span className="text-xs text-zinc-400 shrink-0">{showSecondaryApi ? "▲ Скрыть" : "▼ Развернуть"}</span>
            </button>

            {showSecondaryApi && (
              <div className="p-4 pt-3 border-t border-[#1F1F24] space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h4 className="text-xs font-semibold text-white">🔗 Дополнительная панель (API 2, опц.)</h4>
                    <div className="text-[10px] text-zinc-400">
                      Используется для лотов с тегом <code className="text-indigo-300">ID2:</code> или явного выбора API 2
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={loadingServices || busy}
                    onClick={() => handleLoadServices("api2")}
                    className="px-2.5 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-[11px] text-indigo-300 hover:border-indigo-400/50"
                  >
                    📋 Услуги API 2
                  </button>
                </div>

                <div className="grid grid-cols-1 lg:grid-cols-3 gap-3 items-end">
                  <div>
                    <label className="text-[11px] text-zinc-400">API URL 2</label>
                    <input
                      value={cfg.api_url_2 || ""}
                      onChange={(e) => setField("api_url_2", e.target.value)}
                      placeholder="https://second-panel.com/api/v2"
                      className={`${inputCls} mt-1 font-mono`}
                    />
                  </div>
                  <div>
                    <div className="flex items-center justify-between">
                      <label className="text-[11px] text-zinc-400">
                        API KEY 2 {cfg.has_api_key_2 ? `(${cfg.api_key_2_masked})` : "(не задан)"}
                      </label>
                      {cfg.has_api_key_2 && (
                        <button
                          type="button"
                          onClick={() => clearAutoSmmSecret("api_key_2").then((s) => applyState(s, "API KEY 2 удалён", "info"))}
                          className="text-[10px] text-rose-400 hover:underline"
                        >
                          Очистить
                        </button>
                      )}
                    </div>
                    <div className="flex gap-2 mt-1">
                      <input
                        type="password"
                        value={newApiKey2}
                        onChange={(e) => setNewApiKey2(e.target.value)}
                        placeholder={cfg.has_api_key_2 ? "Заменить API KEY 2" : "Вставьте API KEY панели 2"}
                        className={inputCls}
                      />
                      <button
                        type="button"
                        disabled={busy || !newApiKey2.trim()}
                        onClick={async () => {
                          await saveConfig({ api_url_2: cfg.api_url_2 || "", api_key_2: newApiKey2.trim() }, "✅ API 2 сохранён");
                          setNewApiKey2("");
                        }}
                        className="px-3 py-1.5 rounded-xl bg-indigo-500/20 border border-indigo-400/40 text-xs text-indigo-200 shrink-0"
                      >
                        Сохранить
                      </button>
                    </div>
                  </div>
                  <div>
                    <label className="text-[11px] text-zinc-400">Резервный курс USD → RUB</label>
                    <NumberInput
                      value={cfg.usd_rub_rate ?? 95}
                      min={1}
                      fallback={95}
                      allowFloat
                      onChange={(v) => setField("usd_rub_rate", v)}
                      className={`${inputCls} mt-1`}
                    />
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* Services Browser */}
          <div className={`${cardCls} space-y-3`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="text-sm font-semibold text-white">
                  📋 Каталог услуг панели{hasBothApis ? ` (${serviceSlot === "api2" ? "API 2" : "API 1"})` : ""}
                </div>
                <div className="text-[11px] text-zinc-400">
                  Загрузите список услуг прямо из API панели, чтобы найти Service ID, цены и привязать к лоту в 1 клик
                </div>
              </div>
              <input
                value={serviceSearch}
                onChange={(e) => setServiceSearch(e.target.value)}
                placeholder="🔍 Поиск по ID, названию, категории..."
                className="bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-1.5 text-xs text-white outline-none focus:border-[#22C55E] w-64"
              />
            </div>

            {loadingServices ? (
              <div className="py-8 text-center text-xs text-zinc-400">Загрузка услуг с SMM-панели...</div>
            ) : services.length === 0 ? (
              <div className="py-8 text-center text-xs text-zinc-500">
                Нажмите «📋 {hasBothApis ? "Услуги API 1" : "Загрузить услуги"}» выше после сохранения URL и ключа.
              </div>
            ) : (
              <div className="space-y-1.5 max-h-96 overflow-y-auto pr-1">
                {filteredServices.map((s) => (
                  <div
                    key={`${serviceSlot}-${s.service}`}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#1F1F24] bg-[#0C0C0E] px-3 py-2 text-xs"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <span className="px-1.5 py-0.5 rounded bg-cyan-500/15 text-cyan-300 font-mono text-[11px] shrink-0">
                          ID: {s.service}
                        </span>
                        <span className="text-white font-medium truncate">{s.name}</span>
                      </div>
                      <div className="text-[10px] text-zinc-500 mt-0.5">
                        {s.category} · мин/макс: {s.min}–{s.max} · цена/1k: {s.rate}
                        {s.refill ? " · ♻️ Рефилл" : ""}
                        {s.cancel ? " · 🚫 Отмена" : ""}
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      <button
                        type="button"
                        disabled={busy || loadingLots}
                        onClick={() => openBindServiceToLot(s, serviceSlot)}
                        className="px-2.5 py-1 rounded-lg bg-[#22C55E]/15 border border-[#22C55E]/35 text-[10px] text-[#22C55E] hover:bg-[#22C55E]/25 font-medium"
                      >
                        🔗 Привязать к лоту
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setManualSlot(serviceSlot);
                          setManualServiceId(String(s.service));
                          setTab("overview");
                          setBanner(`Выбран Service ID ${s.service} (${serviceSlot.toUpperCase()}) для ручного запуска`, "info");
                        }}
                        className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[10px] text-zinc-200 hover:border-cyan-400/50"
                      >
                        ⚡ Ручной
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      ) : tab === "settings" ? (
        <div className="space-y-4">
          {/* 1. Привязанные лоты FunPay (RentSteam style cards + centered modal) */}
          <div className={`${cardCls} space-y-3`}>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <div className="flex items-center gap-2">
                  <h3 className="text-sm font-semibold text-white">🔗 Привязанные лоты FunPay</h3>
                  <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-[#18181B] border border-[#27272A] text-zinc-300">
                    {boundLots.length} шт.
                  </span>
                </div>
                <p className="text-[11px] text-zinc-400 mt-0.5">
                  Бот отвечает только на привязанные здесь лоты и лоты с тегом <code className="text-cyan-300">ID:</code> / <code className="text-amber-300">#Quan:</code> в описании
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {boundLots.length > 0 && (
                  <button
                    type="button"
                    disabled={loadingLots || busy}
                    onClick={handleInspectTags}
                    title="Считать теги ID:/#Quan из описаний привязанных лотов на FunPay"
                    className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-amber-300 hover:border-amber-400/50 transition disabled:opacity-50"
                  >
                    🏷️ Теги
                  </button>
                )}
                <button
                  type="button"
                  disabled={loadingLots || busy}
                  onClick={handleRefreshLots}
                  className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-cyan-300 hover:border-cyan-400/50 transition disabled:opacity-50"
                >
                  {loadingLots ? "Загрузка..." : `🔄 Лоты (${availableLots.length})`}
                </button>
                <button
                  type="button"
                  onClick={openCreateLotModal}
                  className="px-3.5 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 transition"
                >
                  + Привязать лот
                </button>
              </div>
            </div>

            {boundLots.length === 0 ? (
              <div className="py-10 px-4 text-center border border-dashed border-[#23232A] rounded-xl bg-[#09090B]/60 space-y-2.5">
                <div className="text-xs text-zinc-400">
                  Привязанных лотов пока нет. Нажмите кнопку ниже, чтобы выбрать лот FunPay, SMM-услугу и множитель.
                </div>
                <button
                  type="button"
                  onClick={openCreateLotModal}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#13251B] border border-[#22C55E]/40 text-xs font-medium text-[#22C55E] hover:bg-[#193525] transition"
                >
                  + Выбрать и привязать лот
                </button>
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {boundLots.map((b) => {
                  const slot = hasBothApis ? (b.api_slot === "api2" ? "api2" : "api1") : defaultSlot;
                  const svcLabel = b.service_name || findServiceName(slot, b.service_id);
                  const liveMeta = availableLots.find((l) => String(l.id) === String(b.id));
                  const mult = Math.max(1, Number(b.multiplier || 1));
                  return (
                    <div
                      key={b.id}
                      className="bg-[#0C0C0E] border border-[#1F1F24] hover:border-[#22C55E]/40 rounded-xl p-3.5 space-y-2.5 transition"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <span className="px-1.5 py-0.5 rounded bg-[#18181B] border border-[#27272A] text-[10px] font-mono text-zinc-400 shrink-0">
                              #{b.id}
                            </span>
                            {liveMeta && !liveMeta.active && (
                              <span className="px-1.5 py-0.5 rounded bg-zinc-800 text-[9px] text-zinc-400 shrink-0">
                                Выкл на FunPay
                              </span>
                            )}
                            {liveMeta?.subcategory && (
                              <span className="text-[10px] text-zinc-500 truncate">{liveMeta.subcategory}</span>
                            )}
                          </div>
                          <div className="text-xs font-semibold text-white truncate mt-1" title={b.title}>
                            {b.title || `Лот #${b.id}`}
                          </div>
                        </div>
                        <div className="flex items-center gap-1.5 shrink-0">
                          <button
                            type="button"
                            onClick={() => openEditLotModal(b)}
                            className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-zinc-200 hover:border-[#22C55E]/50 transition"
                          >
                            Изменить
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => unbindBoundLot(b.id)}
                            className="px-2 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-zinc-400 hover:text-rose-400 hover:border-rose-500/40 transition"
                            title="Отвязать лот"
                          >
                            ✕
                          </button>
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                        {hasBothApis && (
                          <span className="px-2 py-0.5 rounded-md bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 font-medium">
                            {slot === "api2" ? "API 2" : "API 1"}
                          </span>
                        )}
                        <span
                          className={`px-2 py-0.5 rounded-md border truncate max-w-full ${
                            b.service_id
                              ? "bg-[#121C15] border-[#22C55E]/35 text-emerald-200"
                              : "bg-amber-500/10 border-amber-500/35 text-amber-300"
                          }`}
                          title={svcLabel || ""}
                        >
                          {b.service_id ? `🎯 #${b.service_id}${svcLabel ? ` · ${svcLabel}` : ""}` : "⚠️ Услуга не выбрана"}
                        </span>
                        <span className="px-2 py-0.5 rounded-md bg-[#18181B] border border-[#27272A] text-amber-300 font-medium">
                          1 шт. → ×{mult} ед.
                        </span>
                        {b.refill_supported === true && (
                          <span className="px-2 py-0.5 rounded-md bg-emerald-500/10 border border-emerald-500/25 text-emerald-300 text-[10px]">
                            ♻️ Рефилл
                          </span>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* 2. Поведение бота и шаблоны сообщений */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
            {/* Left column: behavior & commands */}
            <div className={`${cardCls} space-y-2.5`}>
              <div className="text-sm font-semibold text-white">⚙️ Поведение, команды и защиты</div>

              <div className="space-y-2">
                {[
                  ["require_confirmation", "Запрашивать подтверждение ссылки (+/-)", "После ссылки клиент подтверждает заказ знаком + или отменяет знаком -"],
                  ["auto_refund_on_error", "Автовозврат при отмене/ошибке в SMM", "По умолчанию выключен. Вкл = автоматически вернёт деньги на FunPay"],
                  ["notify_tg", "Уведомления в Telegram", "Отчёты с чистой прибылью, балансами, рефиллами и ошибками"],
                ].map(([key, title, desc]) => (
                  <div key={key} className="flex items-center justify-between gap-3 rounded-xl bg-[#0C0C0E] border border-[#1F1F24] px-3.5 py-2.5">
                    <div>
                      <div className="text-xs font-medium text-white">{title}</div>
                      <div className="text-[10px] text-zinc-500">{desc}</div>
                    </div>
                    <Switch checked={Boolean(cfg[key])} onChange={(v) => setField(key, v)} />
                  </div>
                ))}
              </div>

              <div className="rounded-xl bg-[#0C0C0E] border border-[#1F1F24] px-3.5 py-2.5 space-y-2.5">
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <div className="text-xs font-medium text-white">♻️ Рефилл и статус по команде в чате</div>
                    <div className="text-[10px] text-zinc-500">
                      Бот подсказывает команды с ID заказа (!рефилл ЗАКАЗ / !статус ЗАКАЗ), а при 2+ заказах даёт список выбора
                    </div>
                  </div>
                  <Switch checked={cfg.refill_command_enabled !== false} onChange={(v) => setField("refill_command_enabled", v)} />
                </div>
                {cfg.refill_command_enabled !== false && (
                  <div className="flex items-center gap-2">
                    <span className="text-[11px] text-zinc-400 shrink-0">Команда рефилла:</span>
                    <input
                      value={cfg.refill_command ?? "!рефилл"}
                      onChange={(e) => setField("refill_command", e.target.value)}
                      placeholder="!рефилл"
                      className={inputCls}
                    />
                  </div>
                )}
                <div className="flex items-center justify-between gap-3 rounded-lg bg-[#09090B] border border-[#1F1F24] px-3 py-2">
                  <div>
                    <div className="text-[11px] font-medium text-zinc-200">Всегда требовать ID заказа в команде</div>
                    <div className="text-[10px] text-zinc-500">
                      Вкл = даже при 1 покупке нужно писать «!рефилл ЗАКАЗ»; Выкл = при 1 заказе срабатывает сразу, при 2+ просит выбрать
                    </div>
                  </div>
                  <Switch checked={Boolean(cfg.require_order_id_in_cmd)} onChange={(v) => setField("require_order_id_in_cmd", v)} />
                </div>
              </div>

              <div className="rounded-xl border border-[#1F1F24] bg-[#0C0C0E] overflow-hidden">
                <button
                  type="button"
                  onClick={() => setShowSettingsAdvanced((v) => !v)}
                  className="w-full px-3.5 py-2.5 flex items-center justify-between text-left hover:bg-[#141419] transition"
                >
                  <div>
                    <div className="text-xs font-medium text-zinc-200">⚙️ Дополнительные настройки (Partial, авто-рефилл, интервалы)</div>
                    <div className="text-[10px] text-zinc-500">Пересоздание остатка, фоновый авто-рефилл и частота проверки статусов</div>
                  </div>
                  <span className="text-xs text-zinc-400 shrink-0">{showSettingsAdvanced ? "▲" : "▼"}</span>
                </button>
                {showSettingsAdvanced && (
                  <div className="p-3 border-t border-[#1F1F24] space-y-2.5">
                    {[
                      ["auto_recreate_partial", "Пересоздавать остаток при Partial", "При частичном выполнении автоматически дозаказывает remains (до лимита попыток)"],
                      ["auto_refill", "Авто-рефилл завершённых заказов", "Периодически отправляет refill для выполненных заказов за последние 48 часов"],
                    ].map(([key, title, desc]) => (
                      <div key={key} className="flex items-center justify-between gap-3 rounded-xl bg-[#09090B] border border-[#1F1F24] px-3 py-2">
                        <div>
                          <div className="text-xs font-medium text-white">{title}</div>
                          <div className="text-[10px] text-zinc-500">{desc}</div>
                        </div>
                        <Switch checked={Boolean(cfg[key])} onChange={(v) => setField(key, v)} />
                      </div>
                    ))}
                    <div className="grid grid-cols-2 gap-3 pt-1">
                      <div>
                        <label className="text-[11px] text-zinc-400">Интервал опроса статусов (сек.)</label>
                        <NumberInput
                          value={cfg.poll_interval_sec ?? 60}
                          min={20}
                          fallback={60}
                          onChange={(v) => setField("poll_interval_sec", v)}
                          className={`${inputCls} mt-1`}
                        />
                      </div>
                      <div>
                        <label className="text-[11px] text-zinc-400">Макс. пересозданий Partial</label>
                        <NumberInput
                          value={cfg.max_recreate_attempts ?? 3}
                          min={1}
                          fallback={3}
                          onChange={(v) => setField("max_recreate_attempts", v)}
                          className={`${inputCls} mt-1`}
                        />
                      </div>
                    </div>
                  </div>
                )}
              </div>
            </div>

            {/* Right column: Templates */}
            <div className={`${cardCls} space-y-3`}>
              <div className="text-sm font-semibold text-white">💬 Шаблоны сообщений покупателю</div>
              <div className="text-[11px] text-zinc-400">
                Переменные: <code className="text-emerald-300">{"{order_id}"}</code>,{" "}
                <code className="text-emerald-300">{"{order_title}"}</code>,{" "}
                <code className="text-emerald-300">{"{amount}"}</code>,{" "}
                <code className="text-emerald-300">{"{link}"}</code>,{" "}
                <code className="text-emerald-300">{"{smm_order_id}"}</code>,{" "}
                <code className="text-emerald-300">{"{refill_cmd}"}</code>,{" "}
                <code className="text-emerald-300">{"{refill_hint_block}"}</code>,{" "}
                <code className="text-emerald-300">{"{status_cmd}"}</code>
              </div>

              <div>
                <label className="text-[11px] text-zinc-400">Приветствие и запрос ссылки (`welcome`)</label>
                <textarea rows={4} value={cfg.templates?.welcome || ""} onChange={(e) => setTpl("welcome", e.target.value)} className={`${inputCls} mt-1`} />
              </div>

              <div>
                <label className="text-[11px] text-zinc-400">Подтверждение ссылки `+` / `-` (`confirm`)</label>
                <textarea rows={4} value={cfg.templates?.confirm || ""} onChange={(e) => setTpl("confirm", e.target.value)} className={`${inputCls} mt-1`} />
              </div>

              <div>
                <label className="text-[11px] text-zinc-400">Заказ отправлен в SMM (`created`)</label>
                <textarea rows={4} value={cfg.templates?.created || ""} onChange={(e) => setTpl("created", e.target.value)} className={`${inputCls} mt-1`} />
              </div>

              <div className="rounded-xl border border-[#1F1F24] bg-[#0C0C0E] overflow-hidden">
                <button
                  type="button"
                  onClick={() => setShowTplAdvanced((v) => !v)}
                  className="w-full px-3.5 py-2 flex items-center justify-between text-xs text-zinc-300 hover:bg-[#141419]"
                >
                  <span>⚙️ Остальные шаблоны (Completed / Canceled / Partial) и детальные алерты TG</span>
                  <span>{showTplAdvanced ? "▲" : "▼"}</span>
                </button>
                {showTplAdvanced && (
                  <div className="p-3 border-t border-[#1F1F24] space-y-3">
                    <div>
                      <label className="text-[11px] text-zinc-400">Заказ выполнен (`completed`)</label>
                      <textarea rows={3} value={cfg.templates?.completed || ""} onChange={(e) => setTpl("completed", e.target.value)} className={`${inputCls} mt-1`} />
                    </div>
                    <div>
                      <label className="text-[11px] text-zinc-400">Отменён SMM-панелью (`canceled`)</label>
                      <textarea rows={2} value={cfg.templates?.canceled || ""} onChange={(e) => setTpl("canceled", e.target.value)} className={`${inputCls} mt-1`} />
                    </div>
                    <div>
                      <label className="text-[11px] text-zinc-400">Частичный заказ пересоздан (`partial`)</label>
                      <textarea rows={2} value={cfg.templates?.partial || ""} onChange={(e) => setTpl("partial", e.target.value)} className={`${inputCls} mt-1`} />
                    </div>
                    {[
                      ["notify_new_order", "TG: отчёт о новом заказе с прибылью"],
                      ["notify_error_order", "TG: уведомление об ошибке SMM"],
                      ["notify_balance_before", "TG: баланс панели до заказа"],
                      ["notify_balance_after", "Показывать остаток баланса в отчёте"],
                    ].map(([k, lbl]) => (
                      <div key={k} className="flex items-center justify-between text-xs text-zinc-300">
                        <span>{lbl}</span>
                        <Switch checked={Boolean(cfg[k])} onChange={(v) => setField(k, v)} />
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="pt-1 flex justify-end">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => saveConfig()}
                  className="px-4 py-2 rounded-xl bg-[#22C55E] text-[#09090B] text-xs font-semibold hover:bg-[#16A34A] transition disabled:opacity-50"
                >
                  💾 Сохранить настройки и шаблоны
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : tab === "logs" ? (
        <div className={`${cardCls} space-y-3`}>
          <h3 className="text-sm font-semibold text-white">🪵 Журнал работы AutoSMM</h3>
          {logs.length === 0 ? (
            <div className="py-10 text-center text-xs text-zinc-500">Записей пока нет.</div>
          ) : (
            <div className="space-y-1.5 max-h-[460px] overflow-y-auto pr-1 font-mono text-[11px]">
              {logs.map((l, idx) => (
                <div key={idx} className="bg-[#09090B] border border-[#18181F] rounded-lg px-2.5 py-1.5 flex items-start gap-2">
                  <span className="text-zinc-500 shrink-0">{l.ts}</span>
                  <span className={l.level === "ERROR" ? "text-rose-300" : l.level === "WARN" ? "text-amber-300" : "text-zinc-200"}>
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
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1.5">
                <div className="text-[#22C55E] font-semibold">Шаг 1 · Подключение SMM API</div>
                <div className="text-zinc-400">
                  Во вкладке «API и услуги» укажите <code className="text-white">API URL</code> (например{" "}
                  <code className="text-cyan-300">.../api/v2</code>) и <code className="text-white">API KEY</code> основной панели. Один из готовых сервисов — TwiBoost.
                </div>
                <button
                  type="button"
                  onClick={() => openExternal(TWIBOOST_REF_URL)}
                  className="text-[11px] text-[#22C55E] hover:underline font-medium"
                >
                  🌐 Перейти на TwiBoost ↗
                </button>
              </div>
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
                <div className="text-[#22C55E] font-semibold">Шаг 2 · Выбор услуги на сайте</div>
                <div className="text-zinc-400">
                  Нажмите <span className="text-zinc-200">📋 Услуги API 1</span> и прямо напротив нужной услуги нажмите{" "}
                  <span className="text-emerald-300">🔗 Привязать к лоту</span>. Если выключенный лот не появился — нажмите <span className="text-[#22C55E]">🔍 Найти скрытые лоты</span> или добавьте по ссылке.
                </div>
              </div>
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
                <div className="text-[#22C55E] font-semibold">Шаг 3 · Привязка лота или `ID:`</div>
                <div className="text-zinc-400">
                  В «Настройках и лотах» нажмите <span className="text-white">+ Привязать лот</span>, выберите лоты, услугу и множитель <code className="text-amber-300">×100</code>, ИЛИ добавьте в описание на FunPay{" "}
                  <code className="text-amber-300">ID: 365</code> и <code className="text-amber-300">#Quan: 100</code>.
                </div>
              </div>
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
                <div className="text-[#22C55E] font-semibold">Шаг 4 · Проверка и запуск</div>
                <div className="text-zinc-400">
                  Нажмите <span className="text-zinc-200">💰 Проверить баланс API</span> и запустите плагин кнопкой <span className="text-zinc-200">▶ Запустить</span> в шапке.
                </div>
              </div>
            </div>
          </div>

          <div className="rounded-2xl border border-[#22C55E]/30 bg-[#111114] p-5 space-y-3 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-white">🏷️ Теги описания лотов, множитель `#Quan` и команды в чате</h3>
              <span className="px-2 py-0.5 rounded-full bg-[#22C55E]/15 text-[#22C55E] border border-[#22C55E]/30 text-[10px]">
                API 1 + API 2 • Количество × #Quan
              </span>
            </div>
            <p className="text-zinc-400">
              Вы можете привязать лоты в интерфейсе ИЛИ прописать теги в конце описания на FunPay: <code className="text-cyan-300">ID: 365</code> (для API 1) или{" "}
              <code className="text-indigo-300">ID2: 120</code> (для API 2), а также <code className="text-amber-300">#Quan: 100</code>.
              Если покупатель оплатил <b className="text-zinc-200">2 шт.</b> лота с <code className="text-amber-300">#Quan: 100</code>, плагин закажет в панели <b className="text-amber-300">200 ед.</b>
              Посторонние лоты без привязки и тегов полностью игнорируются.
            </p>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3 space-y-1">
                <div className="text-white font-semibold">Диалог с покупателем</div>
                <div className="text-zinc-400">
                  Если ссылки нет в самом заказе — бот отправляет инструкцию и ждёт URL. При включённом подтверждении просит <code className="text-white">+</code> (старт) или <code className="text-white">-</code> (автовозврат); при выключенном запускает накрутку сразу.
                </div>
              </div>
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3 space-y-1">
                <div className="text-white font-semibold">Умный рефилл, статус и несколько заказов</div>
                <div className="text-zinc-400">
                  В сообщениях покупателю бот сразу даёт готовые команды с номером его заказа:{" "}
                  <code className="text-emerald-300">!рефилл ЗАКАЗ</code>,{" "}
                  <code className="text-cyan-300">!статус ЗАКАЗ</code> и <code className="text-amber-300">!заказы</code> (полный список покупок в чате).
                  Если у клиента 2+ заказов (или включён строгий режим), бот присылает пронумерованный список и понимает ID FunPay (<code className="text-white">#TWYXFXJQ</code>), номер из списка (<code className="text-white">1</code>), SMM ID, услугу или ссылку.
                </div>
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="rounded-2xl border border-[#1F1F24] bg-[#111114] p-5 space-y-2.5 text-xs">
              <h3 className="text-sm font-semibold text-white">🛡️ Контроль статусов, Partial и защита от потерь</h3>
              <ul className="space-y-1.5 text-zinc-400">
                <li>
                  • <b className="text-zinc-200">Фоновый трекер:</b> проверяет активные заказы строго в их родной панели (`API 1` или `API 2`) и уведомляет покупателя при `Completed`.
                </li>
                <li>
                  • <b className="text-zinc-200">Безопасный Partial:</b> остаток пересоздаётся <b>только</b> если опция явно включена, с жёстким лимитом попыток (`max_recreate_attempts`).
                </li>
                <li>
                  • <b className="text-zinc-200">Отмена и возвраты:</b> при `Canceled` в панели или отмене `-` срабатывает опциональный автовозврат; возврат на FunPay автоматически снимает ожидание ссылки.
                </li>
              </ul>
            </div>

            <div className="rounded-2xl border border-[#1F1F24] bg-[#111114] p-5 space-y-2.5 text-xs">
              <h3 className="text-sm font-semibold text-white">🔐 Безопасность ключей, антиспам и прибыль</h3>
              <ul className="space-y-1.5 text-zinc-400">
                <li>
                  • <b className="text-zinc-200">Защита секретов:</b> API KEY хранятся на сервере, передаются в панель через `POST` и маскируются в интерфейсе.
                </li>
                <li>
                  • <b className="text-zinc-200">Антидубль и антиспам:</b> память `processed_orders` исключает двойной заказ, а системные уведомления FunPay и повторные сообщения игнорируются.
                </li>
                <li>
                  • <b className="text-zinc-200">Расчёт прибыли:</b> списание с SMM-панели автоматически конвертируется по курсу USD/RUB (или по вашему резервному курсу) прямо в карточку заказа и Telegram-отчёт.
                </li>
              </ul>
            </div>
          </div>
        </div>
      )}

      {/* Centered 2-Step Lot Bind / Edit Modal (RentSteam style portal with blurred backdrop) */}
      {lotModal && (() => {
        const activeSlot = hasBothApis ? (lotModal.api_slot === "api2" ? "api2" : "api1") : defaultSlot;
        const slotServices = servicesBySlot[activeSlot] || [];
        const pickedSvcName = lotModal.service_name || (lotModal.service_id ? findServiceName(activeSlot, lotModal.service_id) : "");
        const filteredSvc = (lotModalSvcSearch.trim()
          ? slotServices.filter((s) =>
              `${s.service} ${s.name} ${s.category}`.toLowerCase().includes(lotModalSvcSearch.toLowerCase())
            )
          : slotServices
        ).slice(0, 80);

        const filteredModalLots = availableLots.filter((l) => {
          if (lotModalFilter === "active" && !l.active) return false;
          if (lotModalFilter === "inactive" && l.active) return false;
          if (lotSearch.trim()) {
            return `${l.title} ${l.subcategory || ""} ${l.id}`.toLowerCase().includes(lotSearch.toLowerCase());
          }
          return true;
        });

        const selectedList = lotModal.selectedLots || [];
        const togglePick = (l) => {
          const id = String(l.id);
          const exists = selectedList.some((x) => String(x.id) === id);
          const next = exists
            ? selectedList.filter((x) => String(x.id) !== id)
            : [...selectedList, { id, title: String(l.title || l.description || "") }];
          setLotModal((m) => ({
            ...m,
            linkError: "",
            selectedLots: next,
            service_id: !m.service_id && l.detected_service_id ? Number(l.detected_service_id) : m.service_id,
            multiplier: m.multiplier === 1 && l.detected_multiplier > 1 ? l.detected_multiplier : m.multiplier,
          }));
        };

        return (
          <Modal onClose={() => setLotModal(null)} maxWidth="max-w-2xl">
            <div className="flex items-center justify-between gap-3">
              <div className="flex items-center gap-2.5 min-w-0">
                <div className="w-8 h-8 rounded-xl bg-gradient-to-br from-emerald-500/20 to-cyan-500/20 border border-emerald-400/35 flex items-center justify-center text-sm shrink-0">
                  🔗
                </div>
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <h3 className="text-sm font-bold text-white truncate">
                      {lotModal.mode === "edit" ? `Настройка лота #${lotModal.lotId}` : "Привязать лот FunPay"}
                    </h3>
                    {lotModal.mode === "create" && (
                      <span className="px-2 py-0.5 rounded-full bg-[#18181B] border border-[#27272A] text-[10px] text-zinc-300 shrink-0">
                        Шаг {lotModal.step} из 2
                      </span>
                    )}
                  </div>
                  <div className="text-[11px] text-zinc-400 truncate">
                    {lotModal.mode === "edit"
                      ? lotModal.lotTitle
                      : lotModal.step === 1
                      ? "Выберите лот(ы) из списка или вставьте ссылку на FunPay"
                      : `Выбрано лотов: ${selectedList.length} · укажите услугу и множитель`}
                  </div>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setLotModal(null)}
                className="w-7 h-7 rounded-lg bg-[#18181B] border border-[#27272A] text-zinc-400 hover:text-white flex items-center justify-center text-xs shrink-0"
              >
                ✕
              </button>
            </div>

            {lotModal.step === 1 ? (
              <div className="space-y-3">
                {/* Переключатель 2 способов выбора лота */}
                <div className="grid grid-cols-2 gap-1.5 rounded-xl bg-[#09090B] border border-[#23232A] p-1">
                  <button
                    type="button"
                    onClick={() => setLotModal((m) => ({ ...m, sourceMode: "list", linkError: "" }))}
                    className={`py-2 px-3 rounded-lg text-xs font-medium transition ${
                      lotModal.sourceMode === "list"
                        ? "bg-[#18181B] border border-[#27272A] text-white shadow"
                        : "text-zinc-400 hover:text-white"
                    }`}
                  >
                    📋 Из всех лотов ({availableLots.length})
                  </button>
                  <button
                    type="button"
                    onClick={() => setLotModal((m) => ({ ...m, sourceMode: "link", linkError: "" }))}
                    className={`py-2 px-3 rounded-lg text-xs font-medium transition ${
                      lotModal.sourceMode === "link"
                        ? "bg-[#13251B] border border-[#22C55E]/40 text-[#22C55E] shadow"
                        : "text-zinc-400 hover:text-white"
                    }`}
                  >
                    🔗 По ссылке FunPay
                  </button>
                </div>

                {lotModal.sourceMode === "list" ? (
                  <div className="space-y-2 rounded-xl bg-[#0C0C0E] border border-[#1F1F24] p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-1">
                        {[
                          ["all", `Все (${availableLots.length})`],
                          ["active", "В продаже"],
                          ["inactive", "Выкл"],
                        ].map(([id, lbl]) => (
                          <button
                            key={id}
                            type="button"
                            onClick={() => setLotModalFilter(id)}
                            className={`px-2 py-1 rounded-lg text-[10px] border transition ${
                              lotModalFilter === id
                                ? "bg-[#13251B] border-[#22C55E]/50 text-[#22C55E] font-medium"
                                : "bg-[#09090B] border-[#23232A] text-zinc-400 hover:text-white"
                            }`}
                          >
                            {lbl}
                          </button>
                        ))}
                      </div>
                      <button
                        type="button"
                        disabled={loadingLots}
                        onClick={handleRefreshLots}
                        className="text-[11px] text-cyan-300 hover:underline disabled:opacity-50"
                      >
                        {loadingLots ? "Загрузка..." : "🔄 Обновить с FunPay"}
                      </button>
                    </div>

                    <FunPayLotDiscoveryBar
                      compact
                      onLotsUpdated={() => load(true)}
                      onNotify={(m, k) => setBanner(m, k)}
                    />

                    <input
                      value={lotSearch}
                      onChange={(e) => setLotSearch(e.target.value)}
                      placeholder="🔍 Поиск по названию, категории (Telegram) или #ID..."
                      className={inputCls}
                    />

                    <div className="max-h-56 overflow-y-auto bg-[#09090B] border border-[#23232A] rounded-xl p-2 space-y-1">
                      {filteredModalLots.length === 0 ? (
                        <div className="text-[11px] text-zinc-500 py-5 text-center">
                          {loadingLots
                            ? "Загружаем лоты FunPay..."
                            : "Лоты не найдены. Нажмите «🔍 Найти скрытые лоты» или перейдите во вкладку «🔗 По ссылке FunPay»."}
                        </div>
                      ) : (
                        filteredModalLots.map((l) => {
                          const selected = selectedList.some((x) => String(x.id) === String(l.id));
                          const existingBind = boundLots.find((x) => String(x.id) === String(l.id));
                          return (
                            <button
                              key={l.id}
                              type="button"
                              onClick={() => togglePick(l)}
                              className={`w-full flex items-center gap-2 text-[11px] py-1.5 px-2.5 rounded-lg border text-left transition ${
                                selected
                                  ? "border-[#22C55E]/60 bg-[#121C15] text-white"
                                  : "border-transparent bg-transparent text-zinc-200 hover:bg-[#18181B]"
                              }`}
                            >
                              <div className="min-w-0 flex-1">
                                <div className="truncate font-medium">{l.title}</div>
                                {l.subcategory && <div className="text-[10px] text-zinc-500 truncate">{l.subcategory}</div>}
                              </div>
                              {!l.active && (
                                <span className="px-1.5 py-0.5 rounded text-[9px] bg-zinc-800 text-zinc-400 shrink-0">Выкл</span>
                              )}
                              {existingBind?.service_id && (
                                <span className="px-1.5 py-0.5 rounded text-[9px] bg-amber-500/15 text-amber-300 shrink-0">
                                  усл. #{existingBind.service_id}
                                </span>
                              )}
                              {selected && (
                                <span className="px-1.5 py-0.5 rounded text-[9px] bg-[#22C55E]/20 text-[#22C55E] shrink-0">✓ Выбран</span>
                              )}
                              <span className="text-zinc-500 shrink-0">#{l.id}</span>
                            </button>
                          );
                        })
                      )}
                    </div>
                  </div>
                ) : (
                  <div className="space-y-3 rounded-xl bg-[#0C0C0E] border border-[#1F1F24] p-3.5">
                    <div className="space-y-1.5">
                      <label className="text-xs font-medium text-white block">Ссылка на лот или категорию FunPay</label>
                      <input
                        value={lotModal.linkInput}
                        onChange={(e) =>
                          setLotModal((m) => ({
                            ...m,
                            linkInput: e.target.value,
                            linkLots: [],
                            linkError: "",
                          }))
                        }
                        onKeyDown={(e) => {
                          if (e.key === "Enter") {
                            e.preventDefault();
                            handleLotModalNext();
                          }
                        }}
                        placeholder="https://funpay.com/lots/offer?id=123456 или https://funpay.com/lots/2216/trade"
                        className={inputCls}
                      />
                      <div className="text-[11px] text-zinc-400 space-y-0.5 pt-0.5">
                        <div>• Ссылка на <b className="text-zinc-200">один лот</b> (<code className="text-cyan-300">offer?id=...</code> / <code className="text-cyan-300">offerEdit?offer=...</code>) — сразу выберет его и перейдёт дальше.</div>
                        <div>• Ссылка на <b className="text-zinc-200">раздел</b> (<code className="text-cyan-300">/lots/2216/trade</code>) — загрузит все лоты этого раздела (включая выключенные) для выбора.</div>
                      </div>
                    </div>

                    {(lotModal.linkLots || []).length > 1 && (
                      <div className="space-y-1.5 pt-1 border-t border-[#1F1F24]">
                        <div className="flex items-center justify-between text-[11px]">
                          <span className="text-emerald-300 font-medium">
                            Найдено в разделе: {lotModal.linkLots.length} (отметьте нужные)
                          </span>
                          <button
                            type="button"
                            onClick={() =>
                              setLotModal((m) => ({
                                ...m,
                                selectedLots:
                                  (m.selectedLots || []).length === (m.linkLots || []).length
                                    ? []
                                    : (m.linkLots || []).map((x) => ({
                                        id: String(x.id),
                                        title: String(x.title || x.description || ""),
                                      })),
                              }))
                            }
                            className="text-cyan-300 hover:underline"
                          >
                            {selectedList.length === lotModal.linkLots.length ? "Снять все" : "Выбрать все"}
                          </button>
                        </div>
                        <div className="max-h-48 overflow-y-auto bg-[#09090B] border border-[#23232A] rounded-xl p-2 space-y-1">
                          {lotModal.linkLots.map((l) => {
                            const selected = selectedList.some((x) => String(x.id) === String(l.id));
                            return (
                              <button
                                key={`link-lot-${l.id}`}
                                type="button"
                                onClick={() => togglePick(l)}
                                className={`w-full flex items-center gap-2 text-[11px] py-1.5 px-2.5 rounded-lg border text-left transition ${
                                  selected
                                    ? "border-[#22C55E]/60 bg-[#121C15] text-white"
                                    : "border-transparent bg-transparent text-zinc-200 hover:bg-[#18181B]"
                                }`}
                              >
                                <span className="truncate flex-1">{l.title || l.description}</span>
                                {!l.active && (
                                  <span className="px-1.5 py-0.5 rounded text-[9px] bg-zinc-800 text-zinc-400 shrink-0">Выкл</span>
                                )}
                                {selected && (
                                  <span className="px-1.5 py-0.5 rounded text-[9px] bg-[#22C55E]/20 text-[#22C55E] shrink-0">✓ Выбран</span>
                                )}
                                <span className="text-zinc-500 shrink-0">#{l.id}</span>
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {lotModal.linkError && (() => {
                  const rawUrl = String(lotModal.linkInput || "").trim();
                  const mErrOffer = rawUrl.match(/(?:[?&](?:offer|id)=|offerEdit\?.*?offer=|offer\?.*?id=)(\d+)|^#?(\d{6,})$/i);
                  const fallbackOfferId = mErrOffer ? (mErrOffer[1] || mErrOffer[2]) : null;
                  return (
                    <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-[11px] text-rose-200 flex flex-wrap items-center justify-between gap-2">
                      <span>{lotModal.linkError}</span>
                      {fallbackOfferId && (
                        <button
                          type="button"
                          onClick={() =>
                            setLotModal((m) => ({
                              ...m,
                              step: 2,
                              linkError: "",
                              linkLots: [{ id: String(fallbackOfferId), title: `Лот #${fallbackOfferId}` }],
                              selectedLots: [{ id: String(fallbackOfferId), title: `Лот #${fallbackOfferId}` }],
                            }))
                          }
                          className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-cyan-500/40 text-[10px] font-medium text-cyan-300 hover:bg-cyan-500/15 shrink-0"
                        >
                          ⚡ Привязать #{fallbackOfferId} без запроса к FunPay →
                        </button>
                      )}
                    </div>
                  );
                })()}

                <div className="flex items-center justify-between gap-2 pt-1">
                  <span className="text-[11px] text-zinc-400">
                    {selectedList.length > 0 ? (
                      <>Выбрано лотов: <b className="text-[#22C55E]">{selectedList.length}</b></>
                    ) : lotModal.sourceMode === "link" ? (
                      "Вставьте ссылку и нажмите «Далее»"
                    ) : (
                      "Выберите один или несколько лотов"
                    )}
                  </span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setLotModal(null)}
                      className="px-4 py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-zinc-300 hover:text-white transition"
                    >
                      Отмена
                    </button>
                    <button
                      type="button"
                      disabled={
                        lotModal.linkLoading ||
                        (lotModal.sourceMode === "list"
                          ? selectedList.length === 0
                          : (lotModal.linkLots || []).length > 1
                          ? selectedList.length === 0
                          : !String(lotModal.linkInput || "").trim())
                      }
                      onClick={handleLotModalNext}
                      className="px-4 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 transition disabled:opacity-45"
                    >
                      {lotModal.linkLoading
                        ? "Загрузка..."
                        : selectedList.length > 0
                        ? `Далее (${selectedList.length}) →`
                        : "Далее →"}
                    </button>
                  </div>
                </div>
              </div>
            ) : (
              <>
                <div className="rounded-xl bg-[#0C0C0E] border border-[#22C55E]/30 px-3.5 py-2.5 flex items-center justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    <div className="text-[10px] text-[#22C55E] font-medium">
                      {selectedList.length === 1 ? "Выбранный лот FunPay" : `Выбрано лотов: ${selectedList.length}`}
                    </div>
                    <div className="text-xs text-zinc-200 font-medium truncate">
                      {selectedList.length === 1
                        ? `#${selectedList[0].id} · ${selectedList[0].title || lotModal.lotTitle}`
                        : selectedList.map((x) => `#${x.id}`).join(", ")}
                    </div>
                  </div>
                  {lotModal.mode === "create" && (
                    <button
                      type="button"
                      onClick={() => setLotModal((m) => ({ ...m, step: 1, linkError: "" }))}
                      className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-zinc-300 hover:text-white shrink-0"
                    >
                      ← Изменить лоты
                    </button>
                  )}
                </div>

                <div className="space-y-2.5 rounded-xl bg-[#0C0C0E] border border-[#1F1F24] p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-[11px] font-medium text-zinc-300">Услуга SMM-панели и множитель</span>
                    <div className="flex items-center gap-2">
                      {hasBothApis && (
                        <div className="inline-flex rounded-lg bg-[#09090B] border border-[#23232A] p-0.5">
                          {["api1", "api2"].map((sl) => (
                            <button
                              key={sl}
                              type="button"
                              onClick={async () => {
                                setLotModal((m) => ({ ...m, api_slot: sl }));
                                if ((servicesBySlot[sl] || []).length === 0) {
                                  await handleLoadServices(sl, false);
                                }
                              }}
                              className={`px-2 py-0.5 rounded-md text-[10px] font-medium transition ${
                                activeSlot === sl ? "bg-cyan-500/20 text-cyan-300" : "text-zinc-400 hover:text-white"
                              }`}
                            >
                              {sl === "api2" ? "API 2" : "API 1"}
                            </button>
                          ))}
                        </div>
                      )}
                      {(hasApi1 || hasApi2) && (
                        <button
                          type="button"
                          disabled={loadingServices}
                          onClick={() => handleLoadServices(activeSlot, false)}
                          className="text-[11px] text-emerald-300 hover:underline disabled:opacity-50"
                        >
                          {loadingServices ? "Загрузка..." : `🔄 Каталог (${slotServices.length})`}
                        </button>
                      )}
                    </div>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                    <div className="sm:col-span-2">
                      <div
                        className={`rounded-xl border px-3 py-2 text-xs truncate ${
                          lotModal.service_id
                            ? "bg-[#121C15] border-[#22C55E]/40 text-emerald-200"
                            : "bg-[#09090B] border-amber-500/35 text-amber-300"
                        }`}
                        title={pickedSvcName}
                      >
                        {lotModal.service_id
                          ? `🎯 #${lotModal.service_id}${pickedSvcName ? ` · ${pickedSvcName}` : ""}`
                          : "Выберите услугу из каталога ниже или введите ID →"}
                      </div>
                    </div>
                    <input
                      type="number"
                      min={1}
                      value={lotModal.service_id ?? ""}
                      onChange={(e) => {
                        const val = e.target.value ? Number(e.target.value) : "";
                        setLotModal((m) => ({
                          ...m,
                          service_id: val,
                          service_name: val ? findServiceName(activeSlot, val) : "",
                        }));
                      }}
                      placeholder="Service ID (напр. 365)"
                      className={inputCls}
                    />
                  </div>

                  <input
                    value={lotModalSvcSearch}
                    onChange={(e) => setLotModalSvcSearch(e.target.value)}
                    placeholder={`🔍 Поиск услуги в ${activeSlot === "api2" ? "API 2" : "API 1"} по названию, категории или #ID...`}
                    className={inputCls}
                  />

                  <div className="max-h-52 overflow-y-auto bg-[#09090B] border border-[#23232A] rounded-xl p-1.5 space-y-1">
                    {loadingServices && slotServices.length === 0 ? (
                      <div className="py-5 text-center text-[11px] text-zinc-400">Загружаем каталог услуг панели...</div>
                    ) : filteredSvc.length === 0 ? (
                      <div className="py-5 text-center text-[11px] text-zinc-500">
                        {slotServices.length === 0
                          ? "Нажмите «🔄 Каталог» выше (или проверьте API URL / KEY в «API и услуги»)."
                          : "Ничего не найдено по фильтру."}
                      </div>
                    ) : (
                      filteredSvc.map((s) => {
                        const chosen = Number(lotModal.service_id) === Number(s.service);
                        return (
                          <button
                            key={`lm-${activeSlot}-${s.service}`}
                            type="button"
                            onClick={() =>
                              setLotModal((m) => ({
                                ...m,
                                service_id: Number(s.service),
                                service_name: String(s.name || ""),
                                refill_supported: Boolean(s.refill),
                              }))
                            }
                            className={`w-full text-left px-2.5 py-1.5 rounded-lg border text-[11px] flex items-center justify-between gap-2 transition ${
                              chosen
                                ? "border-[#22C55E]/60 bg-[#121C15] text-white"
                                : "border-transparent bg-transparent text-zinc-200 hover:bg-[#18181B]"
                            }`}
                          >
                            <span className="truncate flex-1">
                              <span className="text-cyan-300 font-mono mr-1.5">#{s.service}</span>
                              {s.name}
                            </span>
                            <div className="flex items-center gap-1.5 shrink-0">
                              {s.refill && <span className="text-[10px] text-emerald-300">♻️</span>}
                              <span className="text-[10px] text-zinc-500">{s.rate}/1k</span>
                            </div>
                          </button>
                        );
                      })
                    )}
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                    <div className="flex flex-wrap items-center gap-1">
                      <span className="text-[11px] text-zinc-400 mr-1">Множитель (`#Quan`):</span>
                      {[1, 10, 50, 100, 500, 1000].map((m) => (
                        <button
                          key={m}
                          type="button"
                          onClick={() => setLotModal((prev) => ({ ...prev, multiplier: m }))}
                          className={`px-2 py-0.5 rounded-lg text-[11px] border transition ${
                            Number(lotModal.multiplier || 1) === m
                              ? "bg-[#22C55E]/20 border-[#22C55E]/50 text-[#22C55E] font-semibold"
                              : "bg-[#09090B] border-[#23232A] text-zinc-400 hover:text-white"
                          }`}
                        >
                          ×{m}
                        </button>
                      ))}
                      <NumberInput
                        value={lotModal.multiplier ?? 1}
                        min={1}
                        fallback={1}
                        onChange={(v) => setLotModal((prev) => ({ ...prev, multiplier: Math.max(1, Number(v || 1)) }))}
                        className="w-20 bg-[#09090B] border border-[#23232A] rounded-lg px-2 py-0.5 text-[11px] text-white text-center"
                      />
                    </div>
                    <span className="text-[11px] text-zinc-400">
                      1 шт. → <b className="text-amber-300">{Math.max(1, Number(lotModal.multiplier || 1))}</b> ед.
                    </span>
                  </div>
                </div>

                <div className="flex items-center justify-between gap-2 pt-1">
                  <div>
                    {lotModal.mode === "create" && (
                      <button
                        type="button"
                        onClick={() => setLotModal((m) => ({ ...m, step: 1, linkError: "" }))}
                        className="px-3.5 py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-zinc-300 hover:text-white transition"
                      >
                        ← Назад
                      </button>
                    )}
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setLotModal(null)}
                      className="px-4 py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-zinc-300 hover:text-white transition"
                    >
                      Отмена
                    </button>
                    <button
                      type="button"
                      disabled={busy || selectedList.length === 0}
                      onClick={saveLotModal}
                      className="px-4 py-2 rounded-xl bg-[#22C55E] text-[#09090B] text-xs font-semibold hover:bg-[#16A34A] transition disabled:opacity-45"
                    >
                      {lotModal.mode === "edit"
                        ? "💾 Сохранить изменения"
                        : `✓ Привязать (${selectedList.length}) и сохранить`}
                    </button>
                  </div>
                </div>
              </>
            )}
          </Modal>
        );
      })()}

      {/* Quick Bind Service -> FunPay Lot Modal (portal centered with blur) */}
      {bindModalService && (
        <Modal onClose={() => setBindModalService(null)} maxWidth="max-w-lg">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="text-sm font-bold text-white">🔗 Привязка услуги к лоту FunPay</div>
              <div className="text-xs text-cyan-300 mt-0.5 truncate">
                {hasBothApis ? `${bindModalService.slot === "api2" ? "API 2" : "API 1"} · ` : ""}ID {bindModalService.service.service} — {bindModalService.service.name}
              </div>
            </div>
            <button
              type="button"
              onClick={() => setBindModalService(null)}
              className="w-7 h-7 rounded-lg bg-[#18181B] border border-[#27272A] text-zinc-400 hover:text-white flex items-center justify-center text-xs shrink-0"
            >
              ✕
            </button>
          </div>

          <div className="space-y-1.5">
            <div className="text-[11px] text-zinc-400">Множитель количества (`#Quan`) за 1 шт. лота на FunPay:</div>
            <div className="flex flex-wrap items-center gap-1.5">
              {[1, 10, 50, 100, 500, 1000].map((m) => (
                <button
                  key={m}
                  type="button"
                  onClick={() => setBindModalMult(m)}
                  className={`px-2.5 py-1 rounded-lg text-xs border ${
                    Number(bindModalMult) === m
                      ? "bg-[#22C55E]/20 border-[#22C55E]/40 text-[#22C55E] font-semibold"
                      : "bg-[#09090B] border-[#23232A] text-zinc-400 hover:text-white"
                  }`}
                >
                  ×{m}
                </button>
              ))}
              <NumberInput value={bindModalMult} min={1} fallback={1} onChange={(v) => setBindModalMult(v)} className="w-24 bg-[#09090B] border border-[#23232A] rounded-lg px-2.5 py-1 text-xs text-white" />
            </div>
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] text-zinc-400">Кликните по лоту FunPay для мгновенной привязки и сохранения:</span>
              <button
                type="button"
                disabled={loadingLots}
                onClick={handleRefreshLots}
                className="text-[11px] text-cyan-300 hover:underline"
              >
                {loadingLots ? "Загрузка..." : "🔄 Обновить лоты"}
              </button>
            </div>
            <FunPayLotDiscoveryBar
              compact
              onLotsUpdated={() => load(true)}
              onNotify={(m, k) => setBanner(m, k)}
            />
            <input
              value={bindModalSearch}
              onChange={(e) => setBindModalSearch(e.target.value)}
              placeholder="🔍 Поиск лота по названию, категории (Telegram) или #ID..."
              className={inputCls}
            />
            <div className="max-h-60 overflow-y-auto bg-[#09090B] border border-[#23232A] rounded-xl p-2 space-y-1">
              {availableLots.length === 0 ? (
                <div className="py-6 text-center text-xs text-zinc-500">
                  {loadingLots ? "Загружаем ваши лоты FunPay..." : "Лоты не найдены. Нажмите «🔍 Найти скрытые лоты» или вставьте ссылку на категорию выше."}
                </div>
              ) : (
                availableLots
                  .filter((l) => !bindModalSearch.trim() || `${l.title} ${l.subcategory || ""} ${l.id}`.toLowerCase().includes(bindModalSearch.toLowerCase()))
                  .map((l) => {
                    const cur = boundLots.find((x) => String(x.id) === String(l.id));
                    return (
                      <button
                        key={`modal-lot-${l.id}`}
                        type="button"
                        disabled={busy}
                        onClick={() => handleConfirmBindServiceToLot(l)}
                        className={`w-full text-left px-3 py-2 rounded-lg border text-xs flex items-center justify-between gap-2 transition ${
                          cur
                            ? "border-[#22C55E]/40 bg-[#121C15] text-white hover:border-[#22C55E]"
                            : "border-transparent bg-transparent text-zinc-200 hover:bg-[#18181B] hover:border-[#27272A]"
                        }`}
                      >
                        <div className="min-w-0 flex-1">
                          <div className="truncate font-medium">{l.title}</div>
                          {l.subcategory && (
                            <div className="text-[10px] text-zinc-500 truncate">{l.subcategory}</div>
                          )}
                          {cur?.service_id && (
                            <div className="text-[10px] text-amber-300">
                              Сейчас: {(cur.api_slot || "api1").toUpperCase()} #{cur.service_id} (×{cur.multiplier || 1}) → будет заменено
                            </div>
                          )}
                        </div>
                        {!l.active && (
                          <span className="px-1.5 py-0.5 rounded text-[9px] bg-zinc-800 text-zinc-400 shrink-0">Выкл</span>
                        )}
                        <span className="px-2 py-1 rounded-lg bg-[#22C55E]/15 text-[#22C55E] text-[10px] shrink-0 font-semibold">
                          ✓ Выбрать #{l.id}
                        </span>
                      </button>
                    );
                  })
              )}
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}

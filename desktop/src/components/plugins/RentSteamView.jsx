import { Component, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  addRentSteamBlacklist,
  applyRentSteamPendingExtension,
  bulkImportRentSteamAccounts,
  changeRentSteamPassword,
  clearRentSteamRentals,
  createRentSteamAccount,
  createRentSteamGroup,
  deleteRentSteamAccount,
  deleteRentSteamGroup,
  editRentSteamRental,
  extendRentSteamRental,
  fetchRentSteamState,
  finishRentSteamRental,
  fulfillWaitingRentSteam,
  grantRentSteamReviewBonus,
  inspectRentSteamGroupLots,
  issueManualRentSteam,
  parseRentSteamMaFile,
  pauseRentSteamRental,
  releaseRentSteamAccount,
  removeRentSteamBlacklist,
  resendRentSteamCredentials,
  resetRentSteamRental,
  resetRentSteamTemplates,
  sendCustomRentSteamMessage,
  sendRentSteamRentalCode,
  simulateRentSteamCommand,
  syncRentSteamLots,
  syncRentSteamOrders,
  updateRentSteamAccount,
  updateRentSteamConfig,
  updateRentSteamGroup,
} from "../../api/pluginsApi";
import { createClient, formatWorkerError } from "../../api/workerApi";
import { usePulse } from "../../context/PulseContext";
import FunPayLotDiscoveryBar, { mergeAvailableLots } from "./FunPayLotDiscoveryBar";

function Modal({ onClose, maxWidth = "max-w-xl", children }) {
  return createPortal(
    <div
      className="fixed inset-0 z-[9999] bg-black/75 backdrop-blur-sm flex items-center justify-center p-4 sm:p-6 overflow-y-auto"
      onClick={onClose}
    >
      <div
        className={`w-full ${maxWidth} bg-[#111114] border border-[#27272A] rounded-2xl p-5 space-y-3 max-h-[85vh] overflow-y-auto my-auto shadow-2xl`}
        onClick={(e) => e.stopPropagation()}
      >
        {children}
      </div>
    </div>,
    document.body
  );
}

const TABS = [
  { id: "rentals", label: "⏱ Аренды" },
  { id: "groups", label: "📦 Подгруппы лотов" },
  { id: "accounts", label: "🎮 Аккаунты" },
  { id: "autopilot", label: "⚙️ Настройки и ЧС" },
  { id: "templates", label: "💬 Шаблоны" },
  { id: "logs", label: "Логи" },
  { id: "guide", label: "📖 Инструкция" },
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
      onClick={() => {
        if (!disabled) onChange(!checked);
      }}
      className={`w-10 h-5 rounded-full transition-colors duration-300 relative shrink-0 ${
        checked ? "bg-[#22C55E]" : "bg-zinc-700"
      } ${disabled ? "opacity-40 cursor-not-allowed" : "cursor-pointer"}`}
    >
      <span
        className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition-all duration-300 ${
          checked ? "left-5" : "left-0.5"
        }`}
      />
    </button>
  );
}

function formatLeft(sec) {
  const s = Math.max(0, Math.floor(sec));
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  if (d > 0) return `${d}д ${h}ч ${m}м`;
  if (h > 0) return `${h}ч ${String(m).padStart(2, "0")}м ${String(rem).padStart(2, "0")}с`;
  return `${m}м ${String(rem).padStart(2, "0")}с`;
}

function formatTs(ts) {
  if (!ts) return "—";
  try {
    return new Date(ts * 1000).toLocaleString("ru-RU", {
      day: "2-digit",
      month: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return "—";
  }
}

const TEMPLATE_META = [
  {
    key: "delivered",
    title: "Выдача аккаунта после оплаты",
    rows: 7,
    vars: ["{order_id}", "{group_name}", "{login}", "{password}", "{expires_at}", "{remaining}", "{review_bonus_block}", "{group_notes_block}"],
  },
  {
    key: "extended",
    title: "Продление аренды",
    rows: 3,
    vars: ["{order_id}", "{login}", "{added_time}", "{expires_at}", "{remaining}"],
  },
  {
    key: "multi_extend_prompt",
    title: "Выбор аккаунта для продления (если 2+ аренды)",
    rows: 4,
    vars: ["{order_id}", "{added_time}", "{even_added_time}", "{group_name}", "{active_count}", "{accounts_numbered}"],
  },
  {
    key: "review_bonus",
    title: "Начисление бонуса за отзыв (+время)",
    rows: 3,
    vars: ["{rating}", "{order_id}", "{added_time}", "{login}", "{expires_at}", "{remaining}"],
  },
  {
    key: "guard_code",
    title: "Выдача кода Steam Guard (!код)",
    rows: 3,
    vars: ["{login}", "{guard_code}", "{code_ttl}", "{remaining}"],
  },
  {
    key: "multi_guard_prompt",
    title: "Выбор аккаунта при нескольких арендах",
    rows: 3,
    vars: ["{active_count}", "{accounts_numbered}", "{example_login}"],
  },
  {
    key: "status_info",
    title: "Ответ на !время / !статус",
    rows: 3,
    vars: ["{active_count}", "{accounts_numbered}"],
  },
  {
    key: "catalog_info",
    title: "Ответ на !аккаунты (наличие игр и свободных мест)",
    rows: 3,
    vars: ["{games_availability}"],
  },
  {
    key: "account_info",
    title: "Ответ на !данные / !логин (текущие логины и пароли)",
    rows: 3,
    vars: ["{active_count}", "{accounts_credentials}"],
  },
  {
    key: "expiring_soon",
    title: "Напоминания до конца аренды (15 / 10 / 5 мин., с !продлить)",
    rows: 2,
    vars: ["{login}", "{remaining}", "{expires_at}"],
  },
  {
    key: "expired",
    title: "После окончания аренды (просьба подтвердить заказ)",
    rows: 3,
    vars: ["{login}", "{order_id}", "{group_name}"],
  },
  {
    key: "no_free_accounts",
    title: "Когда нет свободных аккаунтов",
    rows: 2,
    vars: ["{order_id}", "{group_name}"],
  },
  {
    key: "blacklisted",
    title: "Отказ покупателю из ЧС",
    rows: 2,
    vars: ["{order_id}", "{username}"],
  },
];

function RentSteamViewInner({ onBack, onPluginToggled } = {}) {
  const [tab, setTab] = useState("rentals");
  const [state, setState] = useState(null);
  const [draftCfg, setDraftCfg] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState(null);
  const [rentalFeedback, setRentalFeedback] = useState(null);
  const [resetModal, setResetModal] = useState(null);
  const [resetError, setResetError] = useState("");
  const serverOffsetRef = useRef(0);
  const stateGenRef = useRef(0);
  const [nowSec, setNowSec] = useState(() => Math.floor(Date.now() / 1000));

  // Группы
  const [grpModal, setGrpModal] = useState(null);
  const [linkAccModal, setLinkAccModal] = useState(null);
  const [lotSearch, setLotSearch] = useState("");
  const [accPickSearch, setAccPickSearch] = useState("");

  // Аккаунты + массовый импорт
  const [accFilterGroup, setAccFilterGroup] = useState("all");
  const [accFilterStatus, setAccFilterStatus] = useState("all");
  const [accSearch, setAccSearch] = useState("");
  const [accInfoModalId, setAccInfoModalId] = useState("");
  const guardRefreshAtRef = useRef(0);
  const [accModal, setAccModal] = useState(null);
  const [bulkModal, setBulkModal] = useState(null); // {group_id, lines_text, mafiles: [{name,raw,password,login}]}
  const [showPwdMap, setShowPwdMap] = useState({});
  const [releaseModal, setReleaseModal] = useState(null);
  const maFileInputRef = useRef(null);
  const bulkMaInputRef = useRef(null);

  // ЧС форма
  const [blForm, setBlForm] = useState({ buyer: "", chat_id: "", reason: "" });

  // Ручная выдача и полное ручное редактирование аренды
  const [rentalSearch, setRentalSearch] = useState("");
  const [rentalFilter, setRentalFilter] = useState("all"); // all | waiting | active | history
  const [selectedRentalId, setSelectedRentalId] = useState("");
  const [timeBoxOpen, setTimeBoxOpen] = useState(false);
  const [timeVal, setTimeVal] = useState("3");
  const [timeUnit, setTimeUnit] = useState("h"); // h | m
  const [timeNotify, setTimeNotify] = useState(true);
  const [editModal, setEditModal] = useState(null); // {rental, remaining_minutes, add_minutes, max_codes, buyer, chat_id, account_id, custom_msg, notify_chat}
  const [fulfillPickMap, setFulfillPickMap] = useState({});
  const [manualModal, setManualModal] = useState(false);
  const [manualForm, setManualForm] = useState({
    group_id: "",
    account_id: "",
    buyer: "",
    chat_id: "",
    order_id: "",
    minutes: 60,
    notify_chat: true,
  });

  // Симулятор
  const [simText, setSimText] = useState("!код");
  const [simBuyer, setSimBuyer] = useState("");
  const [simChatId, setSimChatId] = useState("");
  const [simResult, setSimResult] = useState(null);
  const [warnText, setWarnText] = useState("15, 10, 5");

  const setBanner = (msg, type = "success") => {
    if (!msg) {
      setNotice(null);
      return;
    }
    setNotice(typeof msg === "string" ? { type, text: msg } : msg);
  };

  const syncServerClock = (data) => {
    if (typeof data?.server_now === "number" && data.server_now > 0) {
      serverOffsetRef.current = data.server_now - Date.now() / 1000;
      setNowSec(Math.floor(data.server_now));
    }
  };

  const load = async (silent = false) => {
    if (!silent) setLoading(true);
    const reqGen = stateGenRef.current;
    try {
      const data = await fetchRentSteamState();
      if (silent && reqGen !== stateGenRef.current) return;
      syncServerClock(data);
      setState(data);
      setDraftCfg((prev) => (silent && prev ? prev : JSON.parse(JSON.stringify(data.config || {}))));
    } catch (e) {
      if (!silent) setBanner(formatWorkerError(e, "Не удалось загрузить RentSteam"), "error");
    } finally {
      if (!silent) setLoading(false);
    }
  };

  useEffect(() => {
    load(false);
    const id = setInterval(() => load(true), 8000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    const t = setInterval(() => setNowSec(Math.floor(Date.now() / 1000 + serverOffsetRef.current)), 1000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    if (tab === "accounts" || accInfoModalId) {
      load(true);
    }
  }, [tab, accInfoModalId]);

  const { lotsData, setLotsData } = usePulse();
  const [loadingLots, setLoadingLots] = useState(false);

  const cfg = draftCfg || state?.config || {};
  const enabled = Boolean(state?.config?.enabled ?? cfg.enabled);
  const groups = state?.groups || [];
  const accounts = state?.accounts || [];
  const rentals = state?.rentals || [];
  const blacklist = Array.isArray(state?.blacklist) ? state.blacklist : [];

  useEffect(() => {
    if (tab !== "accounts" && !accInfoModalId) return;
    if (!state?.server_now || !accounts?.length) return;
    const elapsed = Math.max(0, nowSec - Math.floor(state.server_now));
    const hasExpiredCode = accounts.some(
      (a) => a.guard_code && Number(a.guard_ttl || 0) > 0 && Number(a.guard_ttl || 0) - elapsed <= 0
    );
    if (hasExpiredCode && Date.now() - guardRefreshAtRef.current > 2500) {
      guardRefreshAtRef.current = Date.now();
      load(true);
    }
  }, [nowSec, tab, accInfoModalId, state?.server_now, accounts]);
  const availableLots = useMemo(
    () => mergeAvailableLots(state?.available_lots, lotsData?.lots),
    [state?.available_lots, lotsData?.lots]
  );
  const stats = state?.stats || {};

  const refreshFunPayLots = async () => {
    setLoadingLots(true);
    try {
      const { data } = await createClient().get("/api/lots", { params: { refresh: true }, timeout: 45000 });
      if (data?.lots) setLotsData?.(data);
      await load(true);
    } catch (e) {
      setNotice(formatWorkerError(e, "Не удалось загрузить лоты FunPay"));
    } finally {
      setLoadingLots(false);
    }
  };

  const applyNewState = (next, msg = "", type = "success", rentalId = "") => {
    if (next) {
      stateGenRef.current += 1;
      syncServerClock(next);
      setState(next);
      setDraftCfg(JSON.parse(JSON.stringify(next.config || {})));
      const wl = Array.isArray(next?.config?.warn_minutes_list) && next.config.warn_minutes_list.length > 0
        ? next.config.warn_minutes_list
        : [15, 10, 5];
      setWarnText(wl.join(", "));
      if (typeof next?.config?.enabled === "boolean") {
        onPluginToggled?.(next.config.enabled);
      }
    }
    if (msg) {
      setBanner(msg, type);
      if (rentalId) {
        setRentalFeedback({ rentalId, type, text: msg, ts: Date.now() });
      }
    }
  };

  const handleResetResultFeedback = (next, rental, notifyChat) => {
    const rr = next?.reset_result;
    if (rentalFilter === "history") {
      setRentalFilter("all");
    }
    setSelectedRentalId(rental.id);
    if (!rr) {
      applyNewState(next, `Выдача #${rental.order_id} перезапущена`, "success", rental.id);
      return;
    }
    const durTxt = rr.duration_minutes ? `${rr.duration_minutes} мин.` : "";
    const accTxt = rr.account_login ? `, акк: ${rr.account_login}` : "";
    if (!notifyChat) {
      applyNewState(
        next,
        `Выдача #${rental.order_id} начата заново (${durTxt}${accTxt}, без отправки в чат)`,
        "success",
        rental.id
      );
    } else if (rr.chat_sent) {
      applyNewState(
        next,
        `Выдача #${rental.order_id} начата заново (${durTxt}${accTxt}), данные отправлены в чат #${rr.chat_id}`,
        "success",
        rental.id
      );
    } else {
      applyNewState(
        next,
        `Выдача #${rental.order_id} сброшена (${durTxt}${accTxt}), но сообщение в чат не отправлено: ${rr.chat_error || "проверьте chat_id и авторизацию FunPay"}`,
        "warn",
        rental.id
      );
    }
  };

  const handleFinishResultFeedback = (next, rental) => {
    const fr = next?.finish_result;
    if (!fr) {
      applyNewState(next, `Аренда ${rental.login} завершена`, "success", rental.id);
      return;
    }
    const loginTxt = fr.account_login || rental.login || "аккаунт";
    if (fr.password_rotated) {
      applyNewState(
        next,
        `Аренда ${loginTxt} завершена, пароль Steam автоматически изменён` +
          (fr.account_status === "free" ? " и аккаунт возвращён в продажу" : ""),
        "success",
        rental.id
      );
    } else if (fr.password_attempted && fr.password_error) {
      applyNewState(
        next,
        `Аренда ${loginTxt} завершена, но пароль Steam НЕ сменился: ${fr.password_error}`,
        "error",
        rental.id
      );
    } else if (!fr.auto_change_enabled) {
      applyNewState(
        next,
        `Аренда ${loginTxt} завершена без смены пароля (автосмена отключена в настройках)`,
        "warn",
        rental.id
      );
    } else if (fr.skipped_reason) {
      applyNewState(
        next,
        `Аренда ${loginTxt} завершена (${fr.skipped_reason})`,
        "warn",
        rental.id
      );
    } else {
      applyNewState(next, `Аренда ${loginTxt} завершена`, "success", rental.id);
    }
  };

  const reportRentalError = (rentalId, err, fallback) => {
    const text = formatWorkerError(err, fallback);
    setBanner(text, "error");
    if (rentalId) {
      setRentalFeedback({ rentalId, type: "error", text, ts: Date.now() });
    }
    return text;
  };

  const saveConfig = async (patch, okMsg = "Настройки сохранены") => {
    setBusy(true);
    setNotice("");
    try {
      const payload = { ...(patch || cfg) };
      const isToggleOnly = Boolean(patch && Object.keys(patch).length === 1 && "enabled" in patch);
      if (!isToggleOnly) {
        delete payload.enabled;
      }
      if (payload.review_bonus_minutes === "" || payload.review_bonus_minutes === undefined) {
        payload.review_bonus_minutes = 60;
      }
      if (payload.guard_cooldown_sec === "" || payload.guard_cooldown_sec === undefined) {
        payload.guard_cooldown_sec = 180;
      }
      const parsedWarn = String(warnText || "")
        .split(/[^0-9]+/)
        .map((x) => Number(x))
        .filter((x) => x > 0);
      if (parsedWarn.length > 0) {
        payload.warn_minutes_list = parsedWarn;
      } else if (!Array.isArray(payload.warn_minutes_list) || payload.warn_minutes_list.length === 0) {
        payload.warn_minutes_list = [15, 10, 5];
      }
      const next = await updateRentSteamConfig(payload);
      applyNewState(next, okMsg);
    } catch (e) {
      setNotice(formatWorkerError(e, "Не удалось сохранить настройки"));
    } finally {
      setBusy(false);
    }
  };

  const handleSingleMaFile = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !accModal) return;
    try {
      const raw = await file.text();
      const parsed = await parseRentSteamMaFile(raw);
      setAccModal((prev) => ({
        ...prev,
        mafile_json: raw,
        login: prev.login || parsed.login || "",
        label: prev.label || parsed.login || "",
        shared_secret: parsed.shared_secret || prev.shared_secret || "",
        identity_secret: parsed.identity_secret || prev.identity_secret || "",
        steam_id: parsed.steam_id || prev.steam_id || "",
        device_id: parsed.device_id || prev.device_id || "",
      }));
      setNotice(
        `Файл .maFile распознан (${parsed.login || "shared_secret загружен"}` +
          (parsed.identity_secret ? ", автосмена пароля доступна)" : ", ⚠️ без identity_secret)")
      );
    } catch (err) {
      setNotice(formatWorkerError(err, "Не удалось прочитать .maFile"));
    }
  };

  const handleBulkMaFiles = async (e) => {
    const files = Array.from(e.target.files || []);
    e.target.value = "";
    if (!files.length || !bulkModal) return;
    const loaded = [];
    for (const f of files) {
      try {
        const raw = await f.text();
        const parsed = await parseRentSteamMaFile(raw);
        loaded.push({ name: f.name, raw, login: parsed.login || f.name, password: "" });
      } catch {
        // skip bad file
      }
    }
    setBulkModal((prev) => ({ ...prev, mafiles: [...(prev.mafiles || []), ...loaded] }));
    setNotice(`Распознано ${loaded.length} .maFile файлов`);
  };

  const activeRentals = useMemo(
    () => rentals.filter((r) => r.status === "active" && (r.paused || Number(r.expires_at || 0) > nowSec)),
    [rentals, nowSec]
  );
  const waitingRentals = useMemo(
    () => rentals.filter((r) => r.status === "waiting"),
    [rentals]
  );
  const historyRentals = useMemo(
    () => rentals.filter((r) => r.status !== "waiting" && (r.status !== "active" || (!r.paused && Number(r.expires_at || 0) <= nowSec))),
    [rentals, nowSec]
  );
  const queueRentals = useMemo(
    () => [...waitingRentals, ...activeRentals, ...historyRentals],
    [waitingRentals, activeRentals, historyRentals]
  );
  const filteredQueueRentals = useMemo(() => {
    let base = queueRentals;
    if (rentalFilter === "waiting") base = waitingRentals;
    else if (rentalFilter === "active") base = activeRentals;
    else if (rentalFilter === "history") base = historyRentals;
    const q = rentalSearch.trim().toLowerCase();
    if (!q) return base;
    return base.filter((r) =>
      `${r.order_id} ${r.buyer} ${r.login} ${r.group_name} ${r.status}`.toLowerCase().includes(q)
    );
  }, [queueRentals, waitingRentals, activeRentals, historyRentals, rentalFilter, rentalSearch]);
  const selectedRental = useMemo(() => {
    if (selectedRentalId) {
      const hit = filteredQueueRentals.find((r) => r.id === selectedRentalId) || queueRentals.find((r) => r.id === selectedRentalId);
      if (hit) return hit;
    }
    return filteredQueueRentals[0] || null;
  }, [selectedRentalId, filteredQueueRentals, queueRentals]);
  const filteredAccounts = useMemo(() => {
    const q = accSearch.trim().toLowerCase();
    return accounts.filter((a) => {
      if (accFilterGroup !== "all" && a.group_id !== accFilterGroup) return false;
      if (accFilterStatus !== "all" && a.status !== accFilterStatus) return false;
      if (q) {
        const gName = groups.find((g) => g.id === a.group_id)?.name || "";
        const hay = `${a.login || ""} ${a.label || ""} ${a.steam_id || ""} ${a.active_buyer || ""} ${a.last_buyer || ""} ${gName}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [accounts, accFilterGroup, accFilterStatus, accSearch, groups]);

  const getLiveGuard = (acc) => {
    if (!acc?.guard_code) return { code: "", ttl: 0, pct: 0 };
    const snap = Math.floor(state?.server_now || nowSec);
    const elapsed = Math.max(0, nowSec - snap);
    const ttl = Math.max(0, Number(acc.guard_ttl || 0) - elapsed);
    return { code: acc.guard_code, ttl, pct: Math.round((ttl / 30) * 100) };
  };

  const groupMap = useMemo(() => Object.fromEntries(groups.map((g) => [g.id, g])), [groups]);
  const lotInfoMap = useMemo(
    () => Object.fromEntries(availableLots.map((l) => [String(l.id), l])),
    [availableLots]
  );
  const setCfgField = (k, v) => setDraftCfg((prev) => ({ ...(prev || cfg), [k]: v }));
  const setTplField = (k, v) =>
    setDraftCfg((prev) => ({
      ...(prev || cfg),
      templates: { ...((prev || cfg).templates || {}), [k]: v },
    }));

  const renderTab = () => {
    if (tab === "rentals") {
      const pendingExts = state?.pending_extensions || [];
      return (
        <div className="space-y-4">
          {pendingExts.length > 0 && (
            <div className="bg-amber-500/10 border border-amber-500/35 rounded-2xl p-4 space-y-2.5">
              <div className="text-xs font-bold text-amber-300">
                ⏳ Ожидают выбора продления ({pendingExts.length})
              </div>
              {pendingExts.map((pe) => {
                const buyerRentals = activeRentals.filter(
                  (r) =>
                    r.group_id === pe.group_id &&
                    ((pe.chat_id && String(r.chat_id) === String(pe.chat_id)) ||
                      (pe.buyer && String(r.buyer || "").toLowerCase() === String(pe.buyer || "").toLowerCase()))
                );
                const shareMin = buyerRentals.length ? Math.floor(Number(pe.add_minutes || 60) / buyerRentals.length) : 0;
                return (
                  <div key={pe.id} className="bg-[#09090B] border border-[#27272A] rounded-xl p-3 flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div>
                      <b className="text-white">{pe.buyer}</b> • заказ #{pe.order_id} ({pe.group_name}) •{" "}
                      <span className="text-[#22C55E] font-semibold">+{pe.add_minutes} мин.</span>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {buyerRentals.map((br) => (
                        <button
                          key={br.id}
                          type="button"
                          disabled={busy}
                          onClick={async () => {
                            setBusy(true);
                            try {
                              const res = await applyRentSteamPendingExtension(pe.id, br.id, true);
                              applyNewState(res.state, `Продлён ${br.login} (+${pe.add_minutes} мин.)`);
                            } catch (e) {
                              setNotice(formatWorkerError(e, "Ошибка продления"));
                            } finally {
                              setBusy(false);
                            }
                          }}
                          className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-cyan-300 hover:border-cyan-400/50"
                        >
                          +{pe.add_minutes}м → {br.login}
                        </button>
                      ))}
                      {buyerRentals.length > 1 && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={async () => {
                            setBusy(true);
                            try {
                              const res = await applyRentSteamPendingExtension(pe.id, "all", true);
                              applyNewState(res.state, `Распределено поровну (+${shareMin} мин. каждому)`);
                            } catch (e) {
                              setNotice(formatWorkerError(e, "Ошибка распределения"));
                            } finally {
                              setBusy(false);
                            }
                          }}
                          className="px-2.5 py-1 rounded-lg bg-[#22C55E]/15 border border-[#22C55E]/40 text-[11px] text-[#22C55E]"
                        >
                          Поровну всем (+{shareMin}м)
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
          {waitingRentals.length > 0 && (
            <div className="bg-sky-500/10 border border-sky-500/35 rounded-2xl p-4 space-y-2.5">
              <div className="text-xs font-bold text-sky-300">
                ⏳ Заказы в очереди без свободного аккаунта ({waitingRentals.length})
              </div>
              {waitingRentals.map((wr) => {
                const freeAccs = accounts.filter((a) => a.status === "free");
                const pickedAcc = fulfillPickMap[wr.id] || "";
                return (
                  <div key={wr.id} className="bg-[#09090B] border border-[#27272A] rounded-xl p-3 flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div>
                      <b className="text-white">#{wr.order_id}</b> • {wr.buyer} • <span className="text-cyan-300">{wr.group_name}</span> •{" "}
                      <span className="text-zinc-400">{wr.planned_minutes || 60} мин.</span>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <select
                        value={pickedAcc}
                        onChange={(e) => setFulfillPickMap((m) => ({ ...m, [wr.id]: e.target.value }))}
                        className="bg-[#111114] border border-[#27272A] rounded-lg px-2 py-1 text-[11px] text-white [color-scheme:dark]"
                      >
                        <option value="">Авто (свободный из подгруппы)</option>
                        {freeAccs.map((a) => (
                          <option key={a.id} value={a.id}>{a.login} ({groupMap[a.group_id]?.name || "без группы"})</option>
                        ))}
                      </select>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={async () => {
                          setBusy(true);
                          try {
                            const next = await fulfillWaitingRentSteam(wr.id, pickedAcc, null, true);
                            applyNewState(next, `Заказ #${wr.order_id} выдан покупателю!`);
                          } catch (e) {
                            setNotice(formatWorkerError(e, "Не удалось выдать заказ"));
                          } finally {
                            setBusy(false);
                          }
                        }}
                        className="px-2.5 py-1 rounded-lg bg-[#22C55E] text-[#09090B] text-[11px] font-semibold"
                      >
                        🚀 Выдать сейчас
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={async () => {
                          setBusy(true);
                          try {
                            applyNewState(await finishRentSteamRental(wr.id, false), `Ожидание #${wr.order_id} отменено`);
                          } finally {
                            setBusy(false);
                          }
                        }}
                        className="px-2 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-rose-400"
                      >
                        ✕
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          <div className={`${cardCls} space-y-3`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-semibold text-white">Очередь заказов и аренд</h3>
                <p className="text-[11px] text-zinc-400">Откройте заказ слева, чтобы увидеть этапы и управлять выдачей вручную.</p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    const g0 = groups[0];
                    setManualForm({
                      group_id: g0?.id || "",
                      account_id: "",
                      buyer: "",
                      chat_id: "",
                      order_id: "",
                      minutes: g0?.rent_minutes || 60,
                      notify_chat: true,
                    });
                    setManualModal(true);
                  }}
                  className="text-xs px-2.5 py-1 rounded-lg bg-[#121C15] border border-[#22C55E]/40 text-[#22C55E] hover:border-[#22C55E] font-medium"
                >
                  📝 + Выдать вручную
                </button>
                {historyRentals.length > 0 && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={async () => {
                      if (!window.confirm("Очистить завершённые и истёкшие заказы из истории очереди? Активные аренды сохранятся.")) return;
                      setBusy(true);
                      try {
                        const res = await clearRentSteamRentals("all_non_active");
                        applyNewState(res.state, `Очищено записей: ${res.removed || 0}`);
                      } finally {
                        setBusy(false);
                      }
                    }}
                    className="text-xs px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-zinc-300 hover:border-red-400/60 hover:text-red-300"
                  >
                    🧹 Очистить историю
                  </button>
                )}
                <button
                  type="button"
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      const res = await syncRentSteamOrders();
                      applyNewState(res.state, `Проверено оплаченных заказов FunPay: ${res.checked || 0}`);
                    } catch (e) {
                      setNotice(formatWorkerError(e, "Не удалось синхронизировать заказы"));
                    } finally {
                      setBusy(false);
                    }
                  }}
                  className="text-xs text-zinc-300 hover:text-[#22C55E] ml-1"
                >
                  {busy ? "Сверка..." : "Сверка заказов →"}
                </button>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2">
              <input
                type="text"
                value={rentalSearch}
                onChange={(e) => setRentalSearch(e.target.value)}
                placeholder="🔍 Заказ #ID, ник, логин..."
                className="w-full sm:w-64 bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3 py-1.5 text-xs text-white outline-none focus:border-[#22C55E]/60"
              />
              <div className="flex flex-wrap items-center gap-1.5 text-xs">
                {[
                  { id: "all", label: `Все ${queueRentals.length}` },
                  { id: "waiting", label: `Ожидают (${waitingRentals.length})` },
                  { id: "active", label: `Активные (${activeRentals.length})` },
                  { id: "history", label: `История (${historyRentals.length})` },
                ].map((f) => (
                  <button
                    key={f.id}
                    type="button"
                    onClick={() => setRentalFilter(f.id)}
                    className={`px-2.5 py-1 rounded-lg transition ${
                      rentalFilter === f.id ? "bg-[#18181B] text-white border border-[#27272A]" : "text-zinc-400 hover:text-white"
                    }`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-12 gap-3">
              {/* Левая колонка: список заказов/аренд */}
              <div className="lg:col-span-5 space-y-2 max-h-[430px] overflow-y-auto pr-1">
                {filteredQueueRentals.length === 0 ? (
                  <div className="py-12 text-center text-xs text-zinc-500 border border-[#1F1F24] rounded-xl">
                    {queueRentals.length === 0
                      ? "Заказов пока нет. Нажмите «Сверка заказов →» или «+ Выдать вручную»."
                      : "По фильтру ничего не найдено."}
                  </div>
                ) : (
                  filteredQueueRentals.map((r) => {
                    const isSel = selectedRental?.id === r.id;
                    const isAct = r.status === "active" && (r.paused || Number(r.expires_at || 0) > nowSec);
                    const isOverdueAct = r.status === "active" && !isAct;
                    const isWait = r.status === "waiting";
                    const leftSec = r.paused ? Number(r.paused_remaining_sec || 0) : Math.max(0, Number(r.expires_at || nowSec) - nowSec);
                    const badgeTxt = isWait
                      ? "Ожидает акк"
                      : isAct
                      ? r.paused
                        ? "Пауза"
                        : formatLeft(leftSec)
                      : isOverdueAct
                      ? enabled
                        ? "Завершается..."
                        : "Вышло время"
                      : r.status === "cancelled"
                      ? "Возврат"
                      : r.status === "finished"
                      ? "Завершён"
                      : "Истекла";
                    const badgeCls = isWait
                      ? "text-sky-400"
                      : isAct
                      ? r.paused
                        ? "text-amber-400"
                        : "text-[#22C55E]"
                      : isOverdueAct
                      ? "text-amber-400"
                      : r.status === "cancelled"
                      ? "text-rose-400"
                      : "text-zinc-400";
                    return (
                      <div
                        key={r.id}
                        onClick={() => setSelectedRentalId(r.id)}
                        className={`cursor-pointer rounded-xl border p-3 flex items-center justify-between gap-2 transition ${
                          isSel ? "border-[#22C55E]/60 bg-[#121C15]" : "border-[#1F1F24] bg-[#0D0D10] hover:border-[#2E2E38]"
                        }`}
                      >
                        <div className="min-w-0">
                          <div className="text-xs font-semibold text-white truncate">
                            #{r.order_id || "MANUAL"} · {r.login || "Ожидает"}
                          </div>
                          <div className="text-[11px] text-zinc-400 truncate">
                            {r.buyer || "Покупатель"} · {r.group_name || "Без группы"}
                          </div>
                        </div>
                        <span className={`text-[11px] shrink-0 font-medium ${badgeCls}`}>• {badgeTxt} &gt;</span>
                      </div>
                    );
                  })
                )}
              </div>

              {/* Правая колонка: детали выбранного заказа + кнопки ручного управления */}
              <div className="lg:col-span-7 bg-[#0D0D10] border border-[#1F1F24] rounded-xl p-4">
                {!selectedRental ? (
                  <div className="py-16 text-center text-xs text-zinc-500">Выберите заказ или аренду слева</div>
                ) : (() => {
                  const r = selectedRental;
                  const isAct = r.status === "active" && (r.paused || Number(r.expires_at || 0) > nowSec);
                  const isOverdueActive = r.status === "active" && !isAct;
                  const isWait = r.status === "waiting";
                  const rentAcc = accounts.find((a) => a.id === r.account_id);
                  const startTs = Number(r.started_at || nowSec);
                  const expTs = Number(r.expires_at || nowSec);
                  const totalSpan = Math.max(60, expTs - startTs);
                  const leftSec = r.paused ? Number(r.paused_remaining_sec || 0) : Math.max(0, expTs - nowSec);
                  const pct = Math.max(2, Math.min(100, Math.round((leftSec / totalSpan) * 100)));
                  const barColor = r.paused
                    ? "bg-amber-400"
                    : leftSec < 300
                    ? "bg-rose-500"
                    : leftSec < 900
                    ? "bg-amber-400"
                    : "bg-[#22C55E]";
                  const hasAccount = Boolean(r.account_id);
                  const stepIdx = isWait ? 1 : isAct ? (r.delivered_sent ? 3 : 2) : 4;
                  const freeAccs = accounts.filter((a) => a.status === "free");
                  const pickedAcc = fulfillPickMap[r.id] || "";
                  return (
                    <div className="space-y-4">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div>
                          <div className="text-sm font-bold text-white flex flex-wrap items-center gap-2">
                            <span>Заказ #{r.order_id || "MANUAL"}</span>
                            <span className="px-2 py-0.5 rounded-full text-[10px] bg-cyan-500/15 text-cyan-300 border border-cyan-500/30 font-medium">
                              {r.group_name || "Без группы"}
                            </span>
                            {r.paused && (
                              <span className="px-2 py-0.5 rounded-full text-[10px] bg-amber-500/20 text-amber-300 border border-amber-500/40">
                                ⏸ На паузе
                              </span>
                            )}
                            {r.review_bonus_granted && (
                              <span className="px-2 py-0.5 rounded-full text-[10px] bg-amber-500/15 text-amber-300 border border-amber-500/30">
                                ⭐ +{r.review_bonus_minutes}м за отзыв
                              </span>
                            )}
                            {r.last_reset_at && (
                              <span className="px-2 py-0.5 rounded-full text-[10px] bg-sky-500/15 text-sky-300 border border-sky-500/30">
                                🔄 Сброшен {formatTs(r.last_reset_at)}
                              </span>
                            )}
                          </div>
                          <div className="text-[11px] text-zinc-400 mt-0.5">
                            {r.buyer || "Покупатель"}{r.chat_id ? ` · Чат #${r.chat_id}` : ""}
                          </div>
                        </div>
                        <span className="text-[11px] text-zinc-500">
                          {r.started_at ? formatTs(r.started_at) : ""}
                        </span>
                      </div>

                      {/* Чеклист этапов (как в AutoRobux API) */}
                      <div className="space-y-2 text-xs">
                        {[
                          { t: "Оплата получена", s: `Подгруппа «${r.group_name || "—"}»` },
                          { t: "Выбор Steam-аккаунта", s: hasAccount ? `Аккаунт: ${r.login}` : "Ожидает свободный аккаунт (или выберите вручную ниже)" },
                          { t: "Отправка данных в чат", s: r.delivered_sent ? "Логин, пароль и команды отправлены" : "Ожидает отправки данных покупателю" },
                          {
                            t: isAct ? "Аренда активна" : isWait ? "Выдача" : "Итог",
                            s: isAct
                              ? `Осталось ${formatLeft(leftSec)} (до ${formatTs(r.expires_at)})`
                              : isWait
                              ? "Нажмите «Выдать аккаунт» после выбора"
                              : r.status === "cancelled"
                              ? "Возврат по заказу"
                              : isOverdueActive
                              ? enabled
                                ? "Время вышло — ожидается фоновая обработка завершения..."
                                : "Время вышло, но автоаренда остановлена — нажмите «⏹ Завершить и вернуть»"
                              : rentAcc?.password_changing
                              ? "Идёт автоматическая смена пароля Steam..."
                              : rentAcc?.last_password_error
                              ? `Пароль Steam НЕ изменён: ${rentAcc.last_password_error}`
                              : rentAcc?.status === "check_needed"
                              ? "Аренда завершена, аккаунт в «Нужна проверка»"
                              : "Аренда завершена, аккаунт возвращён",
                          },
                        ].map((st, idx) => {
                          const done = idx < stepIdx || (!isAct && !isWait && !isOverdueActive && !rentAcc?.password_changing && !rentAcc?.last_password_error);
                          const activeStep = (idx === stepIdx && (isAct || isWait)) || (idx === 3 && (isOverdueActive || rentAcc?.password_changing));
                          return (
                            <div key={st.t} className="flex items-start gap-2.5">
                              <span
                                className={`w-3.5 h-3.5 rounded-full mt-0.5 shrink-0 border flex items-center justify-center text-[9px] ${
                                  done
                                    ? "bg-[#22C55E] border-[#22C55E] text-black"
                                    : activeStep
                                    ? "border-[#22C55E] bg-[#22C55E]/20"
                                    : "border-zinc-700"
                                }`}
                              >
                                {done ? "✓" : ""}
                              </span>
                              <div>
                                <div className={done || activeStep ? "text-white font-medium" : "text-zinc-500"}>{st.t}</div>
                                <div className="text-[11px] text-zinc-400">{st.s}</div>
                              </div>
                            </div>
                          );
                        })}
                      </div>

                      {/* Инфо-блок в 3 колонки */}
                      <div className="grid grid-cols-3 gap-2 pt-3 border-t border-[#1F1F24] text-[11px]">
                        <div>
                          <div className="text-zinc-500">Аккаунт Steam</div>
                          <div className="text-white font-medium truncate">{r.login || "Ожидает"}</div>
                        </div>
                        <div>
                          <div className="text-zinc-500">{isAct ? "Осталось" : isWait ? "Срок" : "Завершена"}</div>
                          <div className="text-white font-medium font-mono">
                            {isAct ? formatLeft(leftSec) : isWait ? `${r.planned_minutes || 60}м` : formatTs(r.expires_at)}
                          </div>
                        </div>
                        <div>
                          <div className="text-zinc-500">Коды / Продл.</div>
                          <div className="text-white font-medium">
                            {r.codes_issued || 0} код. / {r.extended_count || 0} продл.
                          </div>
                        </div>
                      </div>

                      {isAct && (
                        <div className="h-1.5 w-full bg-[#18181D] rounded-full overflow-hidden">
                          <div className={`h-full ${barColor} transition-all duration-500`} style={{ width: `${pct}%` }} />
                        </div>
                      )}

                      {!isWait && rentAcc?.password_changing && (
                        <div className="rounded-xl border border-amber-500/35 bg-amber-500/10 px-3 py-2 text-xs text-amber-300">
                          🔐 Выполняется автоматическая смена пароля Steam для <b>{rentAcc.login}</b>...
                        </div>
                      )}

                      {!isWait && rentAcc && !rentAcc.password_changing && rentAcc.last_password_error && (
                        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300 flex flex-wrap items-center justify-between gap-2">
                          <span>
                            ⚠️ Пароль Steam для <b>{rentAcc.login}</b> не изменён: {rentAcc.last_password_error}
                          </span>
                          {rentAcc.status !== "rented" && rentAcc.has_mafile_secrets && (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={async () => {
                                setBusy(true);
                                setBanner(`Повторно меняем пароль Steam для ${rentAcc.login}...`, "info");
                                try {
                                  const next = await changeRentSteamPassword(rentAcc.id, {
                                    generate_password: true,
                                    return_to_sale: rentAcc.status === "check_needed" ? true : null,
                                  });
                                  applyNewState(next, `🔐 Пароль Steam для ${rentAcc.login} обновлён!`, "success", r.id);
                                } catch (e) {
                                  reportRentalError(r.id, e, "Не удалось сменить пароль Steam");
                                } finally {
                                  setBusy(false);
                                }
                              }}
                              className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-cyan-500/40 text-[11px] text-cyan-300 hover:border-cyan-400 shrink-0"
                            >
                              🔐 Повторить смену пароля
                            </button>
                          )}
                        </div>
                      )}

                      {!isWait && rentAcc && !rentAcc.password_changing && !rentAcc.last_password_error && cfg.auto_change_password !== false && !rentAcc.has_mafile_secrets && (
                        <div className="rounded-xl border border-amber-500/35 bg-amber-500/10 px-3 py-2 text-xs text-amber-300">
                          ⚠️ У аккаунта <b>{rentAcc.login}</b> не заполнены <code>shared_secret</code> / <code>identity_secret</code> из <code>.maFile</code> — автосмена пароля не сможет запуститься.
                        </div>
                      )}

                      {isOverdueActive && !enabled && (
                        <div className="rounded-xl border border-amber-500/35 bg-amber-500/10 px-3 py-2 text-xs text-amber-300">
                          ⏸ Время аренды вышло, но автоаренда остановлена — нажмите «⏹ Завершить и вернуть», чтобы завершить заказ и сменить пароль Steam.
                        </div>
                      )}

                      {/* Ручная выдача для заказа в ожидании (waiting) */}
                      {isWait && (
                        <div className="bg-sky-500/10 border border-sky-500/30 rounded-xl p-3 space-y-2">
                          <div className="text-[11px] font-semibold text-sky-300">Выберите аккаунт для ручной выдачи:</div>
                          <div className="flex flex-wrap items-center gap-2">
                            <select
                              value={pickedAcc}
                              onChange={(e) => setFulfillPickMap((m) => ({ ...m, [r.id]: e.target.value }))}
                              className="flex-1 min-w-[180px] bg-[#111114] border border-[#27272A] rounded-lg px-2.5 py-1.5 text-xs text-white [color-scheme:dark]"
                            >
                              <option value="">Авто (свободный из «{r.group_name}»)</option>
                              {freeAccs.map((a) => (
                                <option key={a.id} value={a.id}>
                                  {a.login} ({groupMap[a.group_id]?.name || "без группы"})
                                </option>
                              ))}
                            </select>
                            <button
                              type="button"
                              disabled={busy}
                              onClick={async () => {
                                setBusy(true);
                                try {
                                  const next = await fulfillWaitingRentSteam(r.id, pickedAcc, null, true);
                                  applyNewState(next, `Заказ #${r.order_id} выдан покупателю!`, "success", r.id);
                                } catch (e) {
                                  reportRentalError(r.id, e, "Не удалось выдать заказ");
                                } finally {
                                  setBusy(false);
                                }
                              }}
                              className="px-3 py-1.5 rounded-lg bg-[#22C55E] text-[#09090B] text-xs font-semibold hover:brightness-110"
                            >
                              🚀 Выдать сейчас
                            </button>
                            <button
                              type="button"
                              disabled={busy}
                              onClick={async () => {
                                setBusy(true);
                                try {
                                  applyNewState(await finishRentSteamRental(r.id, false), `Ожидание #${r.order_id} отменено`);
                                } finally {
                                  setBusy(false);
                                }
                              }}
                              className="px-2.5 py-1.5 rounded-lg bg-[#18181B] border border-[#27272A] text-xs text-rose-400 hover:border-rose-500/50"
                            >
                              ✕ Отменить
                            </button>
                          </div>
                        </div>
                      )}

                      {/* Кнопки ручного управления в стиле AutoRobux API */}
                      <div className="flex flex-wrap gap-2 pt-1">
                        {r.order_id && !String(r.order_id).startsWith("MANUAL") && (
                          <button
                            type="button"
                            onClick={() => {
                              const u = `https://funpay.com/orders/${r.order_id}/`;
                              if (window.electronAPI?.openExternal) window.electronAPI.openExternal(u);
                              else window.open(u, "_blank", "noopener,noreferrer");
                            }}
                            className="px-3 py-1.5 rounded-lg bg-[#18181B] border border-[#27272A] text-xs text-white hover:border-[#22C55E]/50"
                          >
                            Открыть на FunPay ↗
                          </button>
                        )}
                        {!isWait && (
                          <button
                            type="button"
                            disabled={busy || (!r.chat_id && !r.buyer)}
                            onClick={async () => {
                              setBusy(true);
                              try {
                                const res = await resendRentSteamCredentials(r.id);
                                const targetCid = res.chat_id || r.chat_id;
                                if (res.ok) {
                                  applyNewState(res.state, `Данные повторно отправлены в чат #${targetCid}`, "success", r.id);
                                } else {
                                  applyNewState(
                                    res.state,
                                    `Не удалось отправить данные: ${res.error || "проверьте авторизацию FunPay"}`,
                                    "warn",
                                    r.id
                                  );
                                }
                              } catch (e) {
                                reportRentalError(r.id, e, "Ошибка отправки данных");
                              } finally {
                                setBusy(false);
                              }
                            }}
                            className="px-3 py-1.5 rounded-lg bg-[#18181B] border border-[#27272A] text-xs text-white hover:border-[#22C55E]/50 disabled:opacity-40"
                          >
                            💬 Написать данные заново
                          </button>
                        )}
                        {isAct && (
                          <>
                            <button
                              type="button"
                              disabled={busy || !r.chat_id}
                              onClick={async () => {
                                setBusy(true);
                                try {
                                  const res = await sendRentSteamRentalCode(r.id);
                                  applyNewState(res.state, `Код ${res.code} отправлен в чат #${r.chat_id}`, "success", r.id);
                                } catch (e) {
                                  reportRentalError(r.id, e, "Ошибка отправки кода");
                                } finally {
                                  setBusy(false);
                                }
                              }}
                              className="px-3 py-1.5 rounded-lg bg-[#18181B] border border-[#27272A] text-xs text-cyan-300 hover:border-cyan-400/50 disabled:opacity-40"
                            >
                              🔐 Выдать код Guard
                            </button>
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => setTimeBoxOpen((v) => !v)}
                              className={`px-3 py-1.5 rounded-lg border text-xs transition ${
                                timeBoxOpen
                                  ? "bg-[#22C55E] border-[#22C55E] text-black font-semibold"
                                  : "bg-[#18181B] border-[#22C55E]/40 text-[#22C55E] hover:border-[#22C55E]"
                              }`}
                            >
                              ⏱ Изменить время
                            </button>
                            <button
                              type="button"
                              disabled={busy}
                              onClick={async () => {
                                setBusy(true);
                                try {
                                  const next = await pauseRentSteamRental(r.id, !r.paused);
                                  applyNewState(
                                    next,
                                    r.paused ? `Аренда ${r.login} возобновлена` : `Аренда ${r.login} на паузе`,
                                    "success",
                                    r.id
                                  );
                                } catch (e) {
                                  reportRentalError(r.id, e, "Ошибка паузы");
                                } finally {
                                  setBusy(false);
                                }
                              }}
                              className={`px-3 py-1.5 rounded-lg bg-[#18181B] border text-xs ${
                                r.paused
                                  ? "border-[#22C55E]/50 text-[#22C55E]"
                                  : "border-amber-500/40 text-amber-400 hover:border-amber-400"
                              }`}
                            >
                              {r.paused ? "▶ Продолжить" : "⏸ Пауза"}
                            </button>
                          </>
                        )}
                        {!isWait && (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => {
                              setResetError("");
                              setResetModal({
                                rental: r,
                                accountMode: "keep",
                                accountId: "",
                                notifyChat: true,
                              });
                            }}
                            className="px-3 py-1.5 rounded-lg bg-[#18181B] border border-[#27272A] text-xs text-sky-400 hover:border-sky-400"
                          >
                            🔄 Начать выдачу заново
                          </button>
                        )}
                        {r.status === "active" && (
                          <>
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() =>
                                setEditModal({
                                  rental: r,
                                  remaining_minutes: Math.max(1, Math.round(leftSec / 60)),
                                  add_minutes: 0,
                                  buyer: r.buyer || "",
                                  chat_id: r.chat_id || "",
                                  account_id: r.account_id || "",
                                  custom_msg: "",
                                  notify_chat: true,
                                })
                              }
                              className="px-3 py-1.5 rounded-lg bg-[#18181B] border border-purple-500/40 text-xs text-purple-300 hover:border-purple-400"
                            >
                              ✏️ Изменить / Выдать другой
                            </button>
                            <button
                              type="button"
                              disabled={busy}
                              onClick={async () => {
                                setBusy(true);
                                try {
                                  const next = await finishRentSteamRental(r.id, true);
                                  handleFinishResultFeedback(next, r);
                                } catch (e) {
                                  reportRentalError(r.id, e, "Ошибка завершения");
                                } finally {
                                  setBusy(false);
                                }
                              }}
                              className="px-3 py-1.5 rounded-lg bg-[#18181B] border border-rose-500/40 text-xs text-rose-400 hover:border-rose-400"
                            >
                              ⏹ Завершить и вернуть
                            </button>
                          </>
                        )}
                        {r.buyer && (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={async () => {
                              setBusy(true);
                              try {
                                const next = await addRentSteamBlacklist({
                                  buyer: r.buyer,
                                  chat_id: String(r.chat_id || ""),
                                  reason: `Добавлен из аренды #${r.order_id}`,
                                });
                                applyNewState(next, `${r.buyer} добавлен в чёрный список`, "success", r.id);
                              } catch (e) {
                                reportRentalError(r.id, e, "Ошибка ЧС");
                              } finally {
                                setBusy(false);
                              }
                            }}
                            className="px-3 py-1.5 rounded-lg bg-[#18181B] border border-[#27272A] text-xs text-zinc-400 hover:text-rose-400 hover:border-rose-400/50"
                          >
                            🚫 В ЧС
                          </button>
                        )}
                      </div>

                      {rentalFeedback && rentalFeedback.rentalId === r.id && (
                        <div
                          className={`rounded-xl border px-3 py-2 text-xs flex items-center justify-between gap-2 ${
                            rentalFeedback.type === "error"
                              ? "border-rose-500/40 bg-rose-500/10 text-rose-300"
                              : rentalFeedback.type === "warn"
                              ? "border-amber-500/40 bg-amber-500/10 text-amber-300"
                              : "border-[#22C55E]/35 bg-[#22C55E]/10 text-[#22C55E]"
                          }`}
                        >
                          <span>{rentalFeedback.text}</span>
                          <button
                            type="button"
                            onClick={() => setRentalFeedback(null)}
                            className="text-current opacity-70 hover:opacity-100 shrink-0"
                          >
                            ✕
                          </button>
                        </div>
                      )}

                      {timeBoxOpen && !isWait && (
                        <div className="bg-[#09090B] border border-[#23232A] rounded-xl p-3 space-y-2.5 text-xs">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="font-semibold text-white">⏱ Управление временем аренды ({r.login})</span>
                            <div
                              onClick={() => setTimeNotify(!timeNotify)}
                              className="flex items-center gap-2 text-[11px] text-zinc-300 cursor-pointer select-none"
                            >
                              <span>Уведомить в чат</span>
                              <Switch checked={timeNotify} onChange={setTimeNotify} />
                            </div>
                          </div>

                          <div className="space-y-1">
                            <div className="text-[11px] text-zinc-400">Добавить или уменьшить к текущему остатку:</div>
                            <div className="flex flex-wrap gap-1.5">
                              {[
                                { label: "-1ч", delta: -60 },
                                { label: "-30м", delta: -30 },
                                { label: "-15м", delta: -15 },
                                { label: "+15м", delta: 15 },
                                { label: "+30м", delta: 30 },
                                { label: "+1ч", delta: 60 },
                                { label: "+2ч", delta: 120 },
                                { label: "+3ч", delta: 180 },
                              ].map((b) => (
                                <button
                                  key={b.label}
                                  type="button"
                                  disabled={busy}
                                  onClick={async () => {
                                    setBusy(true);
                                    try {
                                      const next = await editRentSteamRental(r.id, {
                                        add_minutes: b.delta,
                                        notify_chat: timeNotify,
                                      });
                                      applyNewState(
                                        next,
                                        `Время для ${r.login} изменено (${b.label})${timeNotify && r.chat_id ? ", покупатель уведомлён" : ""}`,
                                        "success",
                                        r.id
                                      );
                                    } catch (e) {
                                      reportRentalError(r.id, e, "Не удалось изменить время");
                                    } finally {
                                      setBusy(false);
                                    }
                                  }}
                                  className={`px-2.5 py-1 rounded-lg border text-[11px] transition ${
                                    b.delta < 0
                                      ? "bg-rose-500/10 border-rose-500/30 text-rose-300 hover:border-rose-400"
                                      : "bg-[#121C15] border-[#22C55E]/30 text-[#22C55E] hover:border-[#22C55E]"
                                  }`}
                                >
                                  {b.label}
                                </button>
                              ))}
                            </div>
                          </div>

                          <div className="space-y-1.5 pt-1 border-t border-[#1A1A20]">
                            <div className="text-[11px] text-zinc-400">
                              Или установить точный остаток заново (например, ровно 3 часа с этого момента):
                            </div>
                            <div className="flex flex-wrap gap-1.5">
                              {[
                                { label: "30м", mins: 30 },
                                { label: "1ч", mins: 60 },
                                { label: "2ч", mins: 120 },
                                { label: "3ч", mins: 180 },
                                { label: "5ч", mins: 300 },
                                { label: "12ч", mins: 720 },
                                { label: "24ч", mins: 1440 },
                              ].map((p) => (
                                <button
                                  key={p.label}
                                  type="button"
                                  disabled={busy}
                                  onClick={async () => {
                                    setBusy(true);
                                    try {
                                      const next = await editRentSteamRental(r.id, {
                                        remaining_minutes: p.mins,
                                        notify_chat: timeNotify,
                                      });
                                      applyNewState(
                                        next,
                                        `Установлено ровно ${p.label} для ${r.login}${timeNotify && r.chat_id ? ", покупатель уведомлён" : ""}`,
                                        "success",
                                        r.id
                                      );
                                    } catch (e) {
                                      reportRentalError(r.id, e, "Не удалось установить время");
                                    } finally {
                                      setBusy(false);
                                    }
                                  }}
                                  className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-zinc-200 hover:border-cyan-400/60"
                                >
                                  {p.label}
                                </button>
                              ))}
                            </div>
                            <div className="flex flex-wrap items-center gap-2 pt-1">
                              <input
                                type="number"
                                min={1}
                                value={timeVal}
                                onChange={(e) => setTimeVal(e.target.value)}
                                className="w-24 bg-[#111114] border border-[#27272A] rounded-lg px-2.5 py-1.5 text-xs text-white outline-none focus:border-[#22C55E]"
                              />
                              <select
                                value={timeUnit}
                                onChange={(e) => setTimeUnit(e.target.value)}
                                className="bg-[#111114] border border-[#27272A] rounded-lg px-2.5 py-1.5 text-xs text-white [color-scheme:dark]"
                              >
                                <option value="h">часов</option>
                                <option value="m">минут</option>
                              </select>
                              <button
                                type="button"
                                disabled={busy || !(Number(timeVal) > 0)}
                                onClick={async () => {
                                  const rawNum = Math.max(1, Number(timeVal) || 1);
                                  const mins = timeUnit === "h" ? Math.round(rawNum * 60) : Math.round(rawNum);
                                  setBusy(true);
                                  try {
                                    const next = await editRentSteamRental(r.id, {
                                      remaining_minutes: mins,
                                      notify_chat: timeNotify,
                                    });
                                    applyNewState(
                                      next,
                                      `Установлено ровно ${rawNum}${timeUnit === "h" ? "ч" : "м"} для ${r.login}${timeNotify && r.chat_id ? ", покупатель уведомлён" : ""}`,
                                      "success",
                                      r.id
                                    );
                                    setTimeBoxOpen(false);
                                  } catch (e) {
                                    reportRentalError(r.id, e, "Не удалось установить время");
                                  } finally {
                                    setBusy(false);
                                  }
                                }}
                                className="px-3.5 py-1.5 rounded-lg bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 disabled:opacity-40"
                              >
                                Применить
                              </button>
                            </div>
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })()}
              </div>
            </div>
          </div>
        </div>
      );
    }

    if (tab === "groups") {
      return (
        <div className={`${cardCls} space-y-4`}>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-semibold text-white">Подгруппы лотов (напр. CS 2, Dota 2)</h3>
              <p className="text-[11px] text-zinc-400">
                Создайте подгруппу, привяжите к ней конкретные лоты FunPay и Steam-аккаунты. При 0 свободных аккаунтов привязанные лоты скрываются, при появлении свободного — снова включаются.
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={busy}
                title="Сверить свободные аккаунты и обновить активность привязанных лотов на FunPay"
                onClick={async () => {
                  setBusy(true);
                  try {
                    const res = await syncRentSteamLots();
                    const msg =
                      res?.updated > 0
                        ? `Лоты FunPay обновлены (${res.updated} изм.: +${res.activated?.length || 0} вкл., -${res.hidden?.length || 0} скрыто)`
                        : `Все привязанные лоты (${res?.checked || 0}) уже актуальны`;
                    applyNewState(res?.state, msg);
                  } catch (e) {
                    setNotice(formatWorkerError(e, "Не удалось синхронизировать лоты"));
                  } finally {
                    setBusy(false);
                  }
                }}
                className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-cyan-300 hover:border-cyan-400/50 transition disabled:opacity-50"
              >
                🔄 Синхронизировать лоты
              </button>
              <button
                type="button"
                onClick={() => {
                  setLotSearch("");
                  setGrpModal({
                    name: "",
                    game_name: "",
                    rent_minutes: 60,
                    review_bonus_minutes: 0,
                    max_codes_per_rent: 0,
                    max_active_per_buyer: 0,
                    lot_ids: [],
                    account_ids: [],
                    lot_keywords: "",
                    auto_hide_empty: true,
                    notes: "",
                  });
                  setAccPickSearch("");
                }}
                className="px-3.5 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 transition"
              >
                + Создать подгруппу
              </button>
            </div>
          </div>

          {groups.length === 0 ? (
            <div className="py-10 text-center text-xs text-zinc-500 border border-dashed border-[#23232A] rounded-xl">
              Подгрупп пока нет. Создайте подгруппу (например «CS 2»), привяжите лоты FunPay и добавьте аккаунты.
            </div>
          ) : (
            <div className="grid md:grid-cols-2 gap-3">
              {groups.map((g) => {
                const st = g.stats || {};
                const lots = g.lot_ids || [];
                const bonusDesc =
                  Number(g.review_bonus_minutes || 0) < 0
                    ? "Отключён для подгруппы"
                    : Number(g.review_bonus_minutes || 0) > 0
                    ? `+${g.review_bonus_minutes}м`
                    : "Как в общих";
                return (
                  <div key={g.id} className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-4 space-y-3">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="text-sm font-bold text-white">{g.name}</span>
                          {g.game_name && (
                            <span className="px-2 py-0.5 rounded-md bg-[#18181B] text-[10px] text-zinc-300 border border-[#27272A]">
                              {g.game_name}
                            </span>
                          )}
                        </div>
                        <div className="text-[11px] text-zinc-400 mt-1">
                          По умолч.: <b className="text-zinc-200">{g.rent_minutes} мин.</b> • Бонус (если нет #Review):{" "}
                          <b className="text-amber-300">{bonusDesc}</b>
                        </div>
                      </div>
                      <div className="flex items-center gap-1.5">
                        {lots.length > 0 && (
                          <button
                            type="button"
                            disabled={busy}
                            title="Проверить теги #Hours и #Review в описании привязанных лотов на FunPay"
                            onClick={async () => {
                              setBusy(true);
                              try {
                                const next = await inspectRentSteamGroupLots(g.id);
                                applyNewState(next, `Теги #Hours/#Review лотов подгруппы «${g.name}» обновлены`);
                              } catch (e) {
                                setNotice(formatWorkerError(e, "Не удалось проверить лоты"));
                              } finally {
                                setBusy(false);
                              }
                            }}
                            className="px-2 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-cyan-300 hover:border-cyan-400/50"
                          >
                            🔍 Теги
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => {
                            setLotSearch("");
                            setAccPickSearch("");
                            setGrpModal({
                              ...JSON.parse(JSON.stringify(g)),
                              account_ids: accounts.filter((a) => a.group_id === g.id).map((a) => a.id),
                            });
                          }}
                          className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-zinc-200 hover:border-[#22C55E]/50"
                        >
                          Изменить
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={async () => {
                            setBusy(true);
                            try {
                              const next = await deleteRentSteamGroup(g.id);
                              applyNewState(next, `Подгруппа «${g.name}» удалена`);
                            } catch (e) {
                              setNotice(formatWorkerError(e, "Ошибка удаления"));
                            } finally {
                              setBusy(false);
                            }
                          }}
                          className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-rose-400 hover:border-rose-500/50"
                        >
                          Удалить
                        </button>
                      </div>
                    </div>

                    <div className="flex flex-wrap gap-1.5 text-[10px]">
                      <span className="px-2 py-0.5 rounded-full bg-[#22C55E]/15 text-[#22C55E] border border-[#22C55E]/30">
                        Свободно: {st.free || 0}
                      </span>
                      <span className="px-2 py-0.5 rounded-full bg-cyan-500/15 text-cyan-300 border border-cyan-500/30">
                        В аренде: {st.rented || 0}
                      </span>
                      {(st.check_needed || 0) > 0 && (
                        <span className="px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-300 border border-amber-500/30">
                          Проверка: {st.check_needed}
                        </span>
                      )}
                      {g.auto_hide_empty && (
                        <span className="px-2 py-0.5 rounded-full bg-violet-500/15 text-violet-300 border border-violet-500/30">
                          Авто-скрытие при 0
                        </span>
                      )}
                    </div>

                    <div className="space-y-1">
                      <div className="text-[11px] text-zinc-400">Привязанные лоты FunPay ({lots.length}):</div>
                      {lots.length === 0 ? (
                        <div className="text-[11px] text-zinc-500">Лоты не привязаны — нажмите «Изменить» и выберите лоты</div>
                      ) : (
                        <div className="space-y-1 max-h-28 overflow-y-auto">
                          {lots.map((l) => {
                            const liveLot = lotInfoMap[String(l.id)];
                            return (
                              <div key={l.id || l.title} className="flex items-center justify-between gap-2 text-[11px] bg-[#09090B] border border-[#1A1A20] rounded-lg px-2.5 py-1">
                                <div className="flex items-center gap-1.5 min-w-0">
                                  {liveLot && (
                                    <span
                                      title={liveLot.active ? "Лот сейчас активен на FunPay" : "Лот сейчас скрыт (неактивен) на FunPay"}
                                      className={`w-1.5 h-1.5 rounded-full shrink-0 ${liveLot.active ? "bg-[#22C55E]" : "bg-zinc-500"}`}
                                    />
                                  )}
                                  <span className="text-zinc-200 truncate">{l.title || `#${l.id}`}</span>
                                </div>
                                <div className="flex items-center gap-1 shrink-0 text-[10px]">
                                  {liveLot && (
                                    <span className={liveLot.active ? "text-[#22C55E]" : "text-zinc-500"}>
                                      {liveLot.active ? "Активен" : "Скрыт"}
                                    </span>
                                  )}
                                  {l.hours != null ? (
                                    <span className="px-1.5 py-0.5 rounded bg-[#22C55E]/15 text-[#22C55E]">#Hours:{l.hours}</span>
                                  ) : l.tags_checked_at ? (
                                    <span className="px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-300">нет #Hours</span>
                                  ) : null}
                                  {l.review_hours != null && (
                                    <span className="px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-300">#Review:{l.review_hours}</span>
                                  )}
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </div>

                    <div className="space-y-1">
                      <div className="text-[11px] text-zinc-400">
                        Steam-аккаунты в подгруппе ({accounts.filter((a) => a.group_id === g.id).length}):
                      </div>
                      {accounts.filter((a) => a.group_id === g.id).length === 0 ? (
                        <div className="text-[11px] text-zinc-500">Нет аккаунтов — привяжите в «Изменить» или добавьте ниже</div>
                      ) : (
                        <div className="flex flex-wrap gap-1.5 max-h-24 overflow-y-auto">
                          {accounts
                            .filter((a) => a.group_id === g.id)
                            .map((a) => (
                              <span
                                key={a.id}
                                className="px-2 py-0.5 rounded-lg bg-[#09090B] border border-[#1A1A20] text-[10px] text-zinc-200 flex items-center gap-1.5"
                              >
                                <span
                                  className={`w-1.5 h-1.5 rounded-full ${
                                    a.status === "free"
                                      ? "bg-[#22C55E]"
                                      : a.status === "rented"
                                      ? "bg-cyan-400"
                                      : "bg-amber-400"
                                  }`}
                                />
                                {a.login}
                              </span>
                            ))}
                        </div>
                      )}
                    </div>

                    <div className="grid grid-cols-2 gap-2">
                      <button
                        type="button"
                        onClick={() =>
                          setLinkAccModal({
                            group: g,
                            account_ids: accounts.filter((a) => a.group_id === g.id).map((a) => a.id),
                            search: "",
                          })
                        }
                        className="py-1.5 px-2 rounded-lg bg-[#18181B] border border-cyan-500/40 text-[11px] text-cyan-300 hover:border-cyan-400"
                      >
                        🔗 Привязать аккаунты
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setLotSearch("");
                          setAccModal({
                            group_id: g.id,
                            label: "",
                            login: "",
                            password: "",
                            shared_secret: "",
                            identity_secret: "",
                            steam_id: "",
                            mafile_json: "",
                            lot_ids: [],
                            auto_hide_empty: true,
                            status: "free",
                          });
                        }}
                        className="py-1.5 px-2 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-[#22C55E] hover:border-[#22C55E]/50"
                      >
                        + Новый аккаунт
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      );
    }

    if (tab === "accounts") {
      return (
        <div className={`${cardCls} space-y-4`}>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-semibold text-white">Steam-аккаунты и коды Steam Guard</h3>
              <p className="text-[11px] text-zinc-400">
                Добавляйте по одному или пакетно (.maFile / список), следите за живым Steam Guard и возвращайте в продажу после проверки.
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={() => load(true)}
                className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-zinc-200 hover:border-[#22C55E]/50 transition"
                title="Обновить актуальные пароли, статусы и коды Steam Guard"
              >
                🔄 Обновить
              </button>
              <button
                type="button"
                onClick={() => setBulkModal({ group_id: groups[0]?.id || "", lines_text: "", mafiles: [] })}
                className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-cyan-300 hover:border-cyan-400/50 transition"
              >
                📥 Массовый импорт
              </button>
              <button
                type="button"
                onClick={() => {
                  setLotSearch("");
                  setAccModal({
                    group_id: groups[0]?.id || "",
                    label: "",
                    login: "",
                    password: "",
                    shared_secret: "",
                    identity_secret: "",
                    steam_id: "",
                    mafile_json: "",
                    lot_ids: [],
                    auto_hide_empty: true,
                    status: "free",
                  });
                }}
                className="px-3.5 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 transition"
              >
                + Добавить аккаунт
              </button>
            </div>
          </div>

          <div className="flex flex-wrap gap-2">
            <input
              type="text"
              value={accSearch}
              onChange={(e) => setAccSearch(e.target.value)}
              placeholder="🔍 Поиск (логин, SteamID, покупатель)..."
              className="flex-1 min-w-[200px] bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-1.5 text-xs text-white outline-none focus:border-[#22C55E]/60"
            />
            <select
              value={accFilterGroup}
              onChange={(e) => setAccFilterGroup(e.target.value)}
              className="bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-1.5 text-xs text-white [color-scheme:dark]"
            >
              <option value="all">Все группы лотов</option>
              {groups.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name}
                </option>
              ))}
            </select>
            <select
              value={accFilterStatus}
              onChange={(e) => setAccFilterStatus(e.target.value)}
              className="bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-1.5 text-xs text-white [color-scheme:dark]"
            >
              <option value="all">Все статусы</option>
              <option value="free">Свободен</option>
              <option value="rented">В аренде</option>
              <option value="check_needed">Требуется проверка</option>
              <option value="disabled">Выключен</option>
            </select>
          </div>

          {filteredAccounts.length === 0 ? (
            <div className="py-10 text-center text-xs text-zinc-500 border border-dashed border-[#23232A] rounded-xl">
              Аккаунтов пока нет. Добавьте аккаунт или воспользуйтесь массовым импортом.
            </div>
          ) : (
            <div className="grid md:grid-cols-2 gap-3">
              {filteredAccounts.map((acc) => {
                const grp = groupMap[acc.group_id];
                const pwdShown = Boolean(showPwdMap[acc.id]);
                const stBadge =
                  acc.status === "free"
                    ? "bg-[#22C55E]/15 text-[#22C55E] border-[#22C55E]/30"
                    : acc.status === "rented"
                    ? "bg-cyan-500/15 text-cyan-300 border-cyan-500/30"
                    : acc.status === "check_needed"
                    ? "bg-amber-500/15 text-amber-300 border-amber-500/30"
                    : "bg-zinc-800 text-zinc-400 border-zinc-700";
                const stText =
                  acc.status === "free"
                    ? "Свободен"
                    : acc.status === "rented"
                    ? `В аренде (${acc.active_buyer || "покупатель"})`
                    : acc.status === "check_needed"
                    ? "Нужна проверка"
                    : "Отключён";
                const liveGuard = getLiveGuard(acc);
                const ttl = liveGuard.ttl;
                const ttlPct = liveGuard.pct;
                const activeLeftSec =
                  acc.status === "rented" && Number(acc.active_expires_at || 0) > 0
                    ? Math.max(0, Number(acc.active_expires_at) - nowSec)
                    : 0;
                const mafileBadge = acc.has_mafile_secrets
                  ? "shared + identity (автосмена OK)"
                  : acc.shared_secret
                  ? "только shared_secret"
                  : "нет секретов .maFile";
                return (
                  <div key={acc.id} className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-4 space-y-2.5">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-sm font-bold text-white truncate">{acc.label || acc.login}</span>
                          <span className={`px-2 py-0.5 rounded-full text-[10px] border shrink-0 ${stBadge}`}>
                            {stText}
                          </span>
                          {acc.password_changing && (
                            <span className="px-2 py-0.5 rounded-full text-[10px] border bg-cyan-500/15 text-cyan-300 border-cyan-500/30 animate-pulse">
                              🔐 Меняется пароль в Steam...
                            </span>
                          )}
                          {!acc.has_mafile_secrets && acc.shared_secret && (
                            <span
                              title="Добавьте identity_secret из .maFile, чтобы бот автоматически менял пароль на Steam после аренды"
                              className="px-2 py-0.5 rounded-full text-[10px] border bg-amber-500/10 text-amber-300 border-amber-500/30"
                            >
                              Нет identity_secret
                            </span>
                          )}
                        </div>
                        <div className="text-[11px] text-zinc-400 mt-0.5">
                          Логин: <code className="text-zinc-200">{acc.login}</code> • Группа:{" "}
                          <span className={grp ? "text-cyan-300" : "text-rose-400"}>
                            {grp ? grp.name : "Не привязан"}
                          </span>
                        </div>
                        {acc.last_password_error && (
                          <div className="mt-1.5 text-[10px] text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-lg px-2 py-1 leading-snug">
                            ⚠️ Автосмена пароля: {acc.last_password_error}
                          </div>
                        )}
                        {(acc.lot_ids || []).length > 0 && (
                          <div className="mt-1 flex flex-wrap gap-1">
                            {(acc.lot_ids || []).map((l) => {
                              const liveLot = lotInfoMap[String(l.id)];
                              return (
                                <span
                                  key={l.id || l.title}
                                  className="px-1.5 py-0.5 rounded bg-[#09090B] border border-[#23232A] text-[10px] text-zinc-300 inline-flex items-center gap-1 max-w-[180px]"
                                  title={l.title || `#${l.id}`}
                                >
                                  {liveLot && (
                                    <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${liveLot.active ? "bg-[#22C55E]" : "bg-zinc-500"}`} />
                                  )}
                                  <span className="truncate">{l.title || `#${l.id}`}</span>
                                </span>
                              );
                            })}
                          </div>
                        )}
                      </div>
                      <div className="text-right shrink-0 w-28">
                        {acc.guard_code ? (
                          <button
                            type="button"
                            title="Скопировать Steam Guard"
                            onClick={() => {
                              navigator.clipboard?.writeText(acc.guard_code);
                              setNotice(`Код ${acc.guard_code} скопирован`);
                            }}
                            className="w-full px-2.5 py-1 rounded-lg bg-[#18181D] border border-cyan-500/30 hover:border-cyan-400 text-center"
                          >
                            <div className="flex items-center justify-between font-mono text-sm font-bold text-cyan-300">
                              <span>{acc.guard_code}</span>
                              <span className="text-[10px] text-zinc-400">{ttl}с</span>
                            </div>
                            <div className="h-1 mt-1 bg-zinc-800 rounded-full overflow-hidden">
                              <div className="h-full bg-cyan-400 transition-all" style={{ width: `${ttlPct}%` }} />
                            </div>
                          </button>
                        ) : (
                          <span className="text-[10px] text-zinc-500">Нет maFile</span>
                        )}
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] bg-[#09090B] border border-[#1A1A20] rounded-lg px-2.5 py-1.5">
                      <div className="text-zinc-400 truncate">
                        Пароль: <code className="text-zinc-200 select-all">{pwdShown ? acc.password : "••••••••••"}</code>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        <button type="button" onClick={() => setShowPwdMap((m) => ({ ...m, [acc.id]: !m[acc.id] }))} className="text-zinc-400 hover:text-white">
                          {pwdShown ? "Скрыть" : "Показать"}
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            navigator.clipboard?.writeText(String(acc.password || ""));
                            setNotice(`Пароль от ${acc.login} скопирован`);
                          }}
                          className="text-zinc-300 hover:text-white"
                        >
                          Коп. пароль
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            navigator.clipboard?.writeText(`${acc.login}:${acc.password}`);
                            setNotice(`Скопировано: ${acc.login}:${acc.password ? "•••" : ""}`);
                          }}
                          className="text-cyan-300 hover:underline"
                        >
                          Логин:Пароль
                        </button>
                      </div>
                    </div>

                    <div className="grid grid-cols-2 gap-x-3 gap-y-1 text-[10px] text-zinc-400 bg-[#09090B]/70 border border-[#18181F] rounded-lg px-2.5 py-1.5">
                      <div className="truncate">
                        Смена пароля:{" "}
                        <span className="text-zinc-200">
                          {acc.last_password_change_at ? formatTs(acc.last_password_change_at) : "ещё не менялся"}
                        </span>
                      </div>
                      <div className="truncate">
                        .maFile:{" "}
                        <span className={acc.has_mafile_secrets ? "text-[#22C55E]" : "text-amber-300"}>
                          {mafileBadge}
                        </span>
                      </div>
                      {acc.steam_id && (
                        <div className="truncate">
                          SteamID:{" "}
                          <button
                            type="button"
                            onClick={() => {
                              navigator.clipboard?.writeText(String(acc.steam_id));
                              setNotice(`SteamID ${acc.steam_id} скопирован`);
                            }}
                            className="text-zinc-200 font-mono hover:text-cyan-300"
                          >
                            {acc.steam_id}
                          </button>
                        </div>
                      )}
                      {acc.status === "rented" && Number(acc.active_expires_at || 0) > 0 && (
                        <div className="truncate">
                          Осталось:{" "}
                          <span className="text-cyan-300 font-mono">
                            {formatLeft(activeLeftSec)} (до {formatTs(acc.active_expires_at)})
                          </span>
                        </div>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                      <div className="text-[10px] text-zinc-500">
                        Аренд: {acc.total_rents || 0}
                        {acc.last_buyer ? ` • последн.: ${acc.last_buyer}` : ""}
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {acc.status === "check_needed" && (
                          <button
                            type="button"
                            onClick={() =>
                              setReleaseModal({
                                account: acc,
                                newPassword: "",
                                generatePassword: Boolean(acc.has_mafile_secrets),
                                changeOnSteam: Boolean(acc.has_mafile_secrets),
                              })
                            }
                            className="px-2.5 py-1 rounded-lg bg-[#22C55E]/15 border border-[#22C55E]/40 text-[11px] font-medium text-[#22C55E] hover:bg-[#22C55E]/25"
                          >
                            🔓 Вернуть в продажу
                          </button>
                        )}
                        {acc.status !== "rented" && acc.has_mafile_secrets && (
                          <button
                            type="button"
                            disabled={busy || acc.password_changing}
                            title="Автоматически войти в Steam по .maFile, подтвердить и сменить пароль на новый"
                            onClick={async () => {
                              setBusy(true);
                              setBanner(`Меняем пароль Steam для ${acc.login}...`, "info");
                              try {
                                const next = await changeRentSteamPassword(acc.id, {
                                  generate_password: true,
                                  return_to_sale: acc.status === "check_needed" ? true : null,
                                });
                                applyNewState(next, `🔐 Пароль Steam для ${acc.login} обновлён!`);
                              } catch (e) {
                                setBanner(formatWorkerError(e, "Не удалось сменить пароль Steam"), "error");
                              } finally {
                                setBusy(false);
                              }
                            }}
                            className="px-2.5 py-1 rounded-lg bg-cyan-500/10 border border-cyan-500/35 text-[11px] text-cyan-300 hover:bg-cyan-500/20 disabled:opacity-40"
                          >
                            🔐 Сменить пароль
                          </button>
                        )}
                        {(acc.status === "free" || acc.status === "disabled") && (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={async () => {
                              setBusy(true);
                              try {
                                const nextSt = acc.status === "disabled" ? "free" : "disabled";
                                const next = await updateRentSteamAccount(acc.id, { status: nextSt });
                                applyNewState(next, `Статус ${acc.login}: ${nextSt === "free" ? "Свободен" : "Отключён"}`);
                              } catch (e) {
                                setNotice(formatWorkerError(e, "Ошибка статуса"));
                              } finally {
                                setBusy(false);
                              }
                            }}
                            className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-zinc-300"
                          >
                            {acc.status === "disabled" ? "Включить" : "Пауза"}
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => {
                            setShowPwdMap((m) => ({ ...m, [acc.id]: true }));
                            setAccInfoModalId(acc.id);
                          }}
                          className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-sky-300 hover:border-sky-400/60"
                        >
                          📋 Данные
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setLotSearch("");
                            setAccModal({
                              ...acc,
                              mafile_json: "",
                              lot_ids: acc.lot_ids || [],
                              auto_hide_empty: acc.auto_hide_empty !== false,
                            });
                          }}
                          className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-zinc-200 hover:border-[#22C55E]/50"
                        >
                          Изменить
                        </button>
                        <button
                          type="button"
                          disabled={busy || acc.status === "rented"}
                          onClick={async () => {
                            setBusy(true);
                            try {
                              const next = await deleteRentSteamAccount(acc.id);
                              applyNewState(next, `Аккаунт ${acc.login} удалён`);
                            } catch (e) {
                              setNotice(formatWorkerError(e, "Не удалось удалить"));
                            } finally {
                              setBusy(false);
                            }
                          }}
                          className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-rose-400 disabled:opacity-40"
                        >
                          Удалить
                        </button>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      );
    }

    if (tab === "autopilot") {
      const rbOn = Boolean(cfg.review_bonus_enabled);
      const warnOn = cfg.warn_reminders_enabled !== false;
      const warnList = Array.isArray(cfg.warn_minutes_list) && cfg.warn_minutes_list.length > 0 ? cfg.warn_minutes_list : [15, 10, 5];
      const extMode = cfg.multi_extend_mode || "ask_buyer";
      const extModes = [
        {
          id: "ask_buyer",
          title: "Спрашивать покупателя",
          desc: "Бот напишет в чат и попросит выбрать: продлить конкретный аккаунт (!продлить 1), поделить время поровну (!продлить все) или выдать новый.",
        },
        {
          id: "split_evenly",
          title: "Делить поровну между всеми",
          desc: "Оплаченное время автоматически делится равными долями на все активные аккаунты покупателя в этой подгруппе (напр. 1ч на 2 акк. = по +30м).",
        },
        {
          id: "earliest_expiring",
          title: "Продлевать с наименьшим остатком",
          desc: "Всё оплаченное время сразу добавляется тому аккаунту покупателя, у которого раньше других истекает срок аренды.",
        },
      ];
      return (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 bg-[#111114] border border-[#1F1F24] rounded-2xl px-4 py-2.5">
            <div className="text-xs text-zinc-400">
              Команды всегда начинаются с <code className="text-cyan-300 font-semibold">!</code> (пробел после <code className="text-white">!</code> поддерживается). Автовыдача, ×шт. и автовозврат включены.
            </div>
            <button
              type="button"
              disabled={busy}
              onClick={() => saveConfig({ ...cfg, command_prefix: "!" })}
              className="px-4 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 shrink-0"
            >
              💾 Сохранить настройки
            </button>
          </div>

          <div className="grid grid-cols-1 xl:grid-cols-2 gap-4 items-start">
            {/* Левый столбец: Бонус за отзыв + Напоминания */}
            <div className="space-y-4">
              <div className={`${cardCls} space-y-3`}>
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <h3 className="text-sm font-semibold text-white">⭐ Бонус времени за отзыв</h3>
                    <p className="text-[11px] text-zinc-400">
                      При отзыве автоматически продлевает активную аренду и пишет в чат.
                    </p>
                  </div>
                  <Switch checked={rbOn} onChange={(v) => saveConfig({ ...cfg, review_bonus_enabled: v })} />
                </div>

                <div className={`grid sm:grid-cols-2 gap-2.5 ${!rbOn ? "opacity-60" : ""}`}>
                  <div className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3 space-y-1.5">
                    <div className="text-[11px] text-zinc-400">Бонус минут (по умолч.)</div>
                    <input
                      type="number"
                      min={1}
                      disabled={!rbOn}
                      value={cfg.review_bonus_minutes ?? 60}
                      onChange={(e) => setCfgField("review_bonus_minutes", e.target.value === "" ? "" : Number(e.target.value))}
                      onBlur={(e) => {
                        if (e.target.value === "") setCfgField("review_bonus_minutes", 60);
                      }}
                      className={inputCls}
                    />
                    <div className="flex flex-wrap gap-1">
                      {[15, 30, 60, 120, 180].map((m) => (
                        <button
                          key={m}
                          type="button"
                          disabled={!rbOn}
                          onClick={() => setCfgField("review_bonus_minutes", m)}
                          className="px-2 py-0.5 rounded bg-[#18181B] border border-[#27272A] text-[10px] text-zinc-300"
                        >
                          +{m >= 60 ? `${m / 60}ч` : `${m}м`}
                        </button>
                      ))}
                    </div>
                  </div>

                  <div className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3 space-y-1.5">
                    <div className="text-[11px] text-zinc-400">Минимальная оценка</div>
                    <select
                      disabled={!rbOn}
                      value={cfg.review_bonus_min_stars ?? 5}
                      onChange={(e) => setCfgField("review_bonus_min_stars", Number(e.target.value))}
                      className={`${inputCls} [color-scheme:dark]`}
                    >
                      <option value={5}>Только 5★</option>
                      <option value={4}>От 4★ и выше (4★–5★)</option>
                      <option value={3}>От 3★ и выше</option>
                      <option value={1}>За любой отзыв (1★–5★)</option>
                    </select>
                    <div className="text-[10px] text-zinc-500">В лотах можно задать #Review:N</div>
                  </div>
                </div>
              </div>

              <div className={`${cardCls} space-y-3`}>
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <h3 className="text-sm font-semibold text-white">⏰ Напоминания до конца аренды</h3>
                    <p className="text-[11px] text-zinc-400">
                      Предупреждает перед концом и предлагает <code className="text-cyan-300">!продлить</code>. Подтверждение заказа — после завершения.
                    </p>
                  </div>
                  <Switch checked={warnOn} onChange={(v) => saveConfig({ ...cfg, warn_reminders_enabled: v })} />
                </div>
                <div className={`space-y-2 ${!warnOn ? "opacity-60" : ""}`}>
                  <div className="flex flex-wrap items-center gap-2">
                    <input
                      type="text"
                      disabled={!warnOn}
                      placeholder="15, 10, 5"
                      value={warnText}
                      onChange={(e) => setWarnText(e.target.value)}
                      onBlur={() => {
                        const arr = String(warnText || "")
                          .split(/[^0-9]+/)
                          .map((x) => Number(x))
                          .filter((x) => x > 0);
                        const finalArr = arr.length > 0 ? arr : [15, 10, 5];
                        setWarnText(finalArr.join(", "));
                        setCfgField("warn_minutes_list", finalArr);
                      }}
                      className="w-36 bg-[#09090B] border border-[#23232A] focus:border-[#22C55E] outline-none rounded-xl px-3 py-1.5 text-xs text-white font-mono"
                    />
                    <button
                      type="button"
                      disabled={!warnOn}
                      onClick={() => {
                        setWarnText("15, 10, 5");
                        setCfgField("warn_minutes_list", [15, 10, 5]);
                      }}
                      className={`px-2.5 py-1.5 rounded-lg border text-[10px] transition ${
                        warnList.join(",") === "15,10,5"
                          ? "bg-[#22C55E]/15 border-[#22C55E]/50 text-[#22C55E]"
                          : "bg-[#18181B] border-[#27272A] text-zinc-300 hover:border-[#22C55E]/50"
                      }`}
                    >
                      ↺ По умолчанию (15, 10, 5)
                    </button>
                    {[
                      { label: "10 и 5м", val: [10, 5] },
                      { label: "5м", val: [5] },
                    ].map((p) => (
                      <button
                        key={p.label}
                        type="button"
                        disabled={!warnOn}
                        onClick={() => {
                          setWarnText(p.val.join(", "));
                          setCfgField("warn_minutes_list", p.val);
                        }}
                        className="px-2 py-1.5 rounded-lg bg-[#18181B] border border-[#27272A] hover:border-[#22C55E]/50 text-[10px] text-zinc-300"
                      >
                        {p.label}
                      </button>
                    ))}
                  </div>
                  <div className="text-[10px] text-zinc-500">
                    Укажите минуты до конца аренды через запятую или пробел (например: <code className="text-zinc-300">30, 15, 5</code> или <code className="text-zinc-300">20 10 3</code>).
                  </div>
                </div>
              </div>
            </div>

            {/* Правый столбец: Безопасность (Автосмена пароля) + Steam Guard + Продление 2+ акк + ЧС */}
            <div className="space-y-4">
              <div className={`${cardCls} space-y-3`}>
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <h3 className="text-sm font-semibold text-white">🔐 Автосмена пароля Steam после аренды</h3>
                    <p className="text-[11px] text-zinc-400">
                      По завершении аренды бот сам входит в Steam по <code className="text-cyan-300">.maFile</code>, подтверждает смену пароля и задаёт новый, чтобы старый покупатель потерял доступ.
                    </p>
                  </div>
                  <Switch
                    checked={cfg.auto_change_password !== false}
                    onChange={(v) => saveConfig({ ...cfg, auto_change_password: v })}
                  />
                </div>
                <div className={`bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3 space-y-1.5 ${cfg.auto_change_password === false ? "opacity-50" : ""}`}>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-[11px] text-zinc-400">Длина нового случайного пароля</span>
                    <div className="flex items-center gap-1.5">
                      {[14, 16, 20].map((len) => (
                        <button
                          key={len}
                          type="button"
                          disabled={cfg.auto_change_password === false}
                          onClick={() => setCfgField("auto_password_length", len)}
                          className={`px-2 py-0.5 rounded-lg border text-[10px] transition ${
                            Number(cfg.auto_password_length || 16) === len
                              ? "bg-[#22C55E]/15 border-[#22C55E]/50 text-[#22C55E]"
                              : "bg-[#18181B] border-[#27272A] text-zinc-300"
                          }`}
                        >
                          {len} симв.
                        </button>
                      ))}
                    </div>
                  </div>
                  <div className="text-[10px] text-zinc-500">
                    Если в <code className="text-zinc-300">.maFile</code> нет <code className="text-zinc-300">identity_secret</code> или Steam отклонил запрос — аккаунт переводится в <span className="text-amber-300">«Нужна проверка»</span>, старый пароль повторно не выдаётся.
                  </div>
                </div>
              </div>

              <div className={`${cardCls} space-y-3`}>
                <h3 className="text-sm font-semibold text-white">⚙ Steam Guard и продление</h3>

                <label className="block text-[11px] text-zinc-400">
                  Кулдаун выдачи !код SteamGuard (сек. на 1 аккаунт)
                  <div className="flex items-center gap-1.5 mt-1">
                    <input
                      type="number"
                      min={0}
                      value={cfg.guard_cooldown_sec ?? 180}
                      onChange={(e) => setCfgField("guard_cooldown_sec", e.target.value === "" ? "" : Number(e.target.value))}
                      onBlur={(e) => {
                        if (e.target.value === "") setCfgField("guard_cooldown_sec", 180);
                      }}
                      className={inputCls}
                    />
                    {[60, 180, 300].map((s) => (
                      <button
                        key={s}
                        type="button"
                        onClick={() => setCfgField("guard_cooldown_sec", s)}
                        className={`px-2.5 py-2 rounded-xl border text-[10px] shrink-0 transition ${
                          Number(cfg.guard_cooldown_sec ?? 180) === s
                            ? "bg-[#22C55E]/15 border-[#22C55E]/50 text-[#22C55E]"
                            : "bg-[#09090B] border-[#23232A] text-zinc-300 hover:border-zinc-500"
                        }`}
                      >
                        {s / 60} мин
                      </button>
                    ))}
                  </div>
                </label>

                <div className="space-y-2">
                  <label className="block text-[11px] text-zinc-400">
                    При продлении, если у покупателя 2+ аккаунта
                    <select
                      value={extMode}
                      onChange={(e) => setCfgField("multi_extend_mode", e.target.value)}
                      className={`${inputCls} mt-1 [color-scheme:dark]`}
                    >
                      {extModes.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.title}
                        </option>
                      ))}
                    </select>
                  </label>
                  <div className="space-y-1.5 bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-2.5">
                    {extModes.map((m) => (
                      <div
                        key={m.id}
                        className={`text-[11px] leading-snug rounded-lg px-2 py-1.5 transition ${
                          extMode === m.id
                            ? "bg-[#22C55E]/10 border border-[#22C55E]/30 text-zinc-200"
                            : "text-zinc-500"
                        }`}
                      >
                        <span className={extMode === m.id ? "text-[#22C55E] font-semibold" : "text-zinc-400 font-medium"}>
                          • {m.title}:
                        </span>{" "}
                        {m.desc}
                      </div>
                    ))}
                  </div>
                </div>
              </div>

              <div className={`${cardCls} space-y-3`}>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-sm font-semibold text-white">⛔ Чёрный список ({blacklist.length})</h3>
                    <p className="text-[11px] text-zinc-400">Покупателям из ЧС аккаунты не выдаются.</p>
                  </div>
                  <div className="flex items-center gap-2 text-[11px] text-zinc-300">
                    <span>Тихий отказ</span>
                    <Switch checked={Boolean(cfg.blacklist_silent)} onChange={(v) => saveConfig({ ...cfg, blacklist_silent: v })} />
                  </div>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-12 gap-2">
                  <input value={blForm.buyer} onChange={(e) => setBlForm({ ...blForm, buyer: e.target.value })} placeholder="Ник" className={`${inputCls} sm:col-span-4`} />
                  <input value={blForm.chat_id} onChange={(e) => setBlForm({ ...blForm, chat_id: e.target.value })} placeholder="chat_id" className={`${inputCls} sm:col-span-3`} />
                  <input value={blForm.reason} onChange={(e) => setBlForm({ ...blForm, reason: e.target.value })} placeholder="Причина" className={`${inputCls} sm:col-span-3`} />
                  <button
                    type="button"
                    disabled={busy}
                    onClick={async () => {
                      setBusy(true);
                      try {
                        const next = await addRentSteamBlacklist(blForm);
                        applyNewState(next, "Добавлено в ЧС");
                        setBlForm({ buyer: "", chat_id: "", reason: "" });
                      } catch (e) {
                        setNotice(formatWorkerError(e, "Ошибка ЧС"));
                      } finally {
                        setBusy(false);
                      }
                    }}
                    className="sm:col-span-2 px-3 py-2 rounded-xl bg-rose-500/20 border border-rose-500/40 text-xs font-semibold text-rose-300"
                  >
                    + В ЧС
                  </button>
                </div>
                {blacklist.length > 0 && (
                  <div className="divide-y divide-[#1A1A20] max-h-40 overflow-y-auto">
                    {blacklist.filter(Boolean).map((b, idx) => (
                      <div key={b.id || idx} className="py-1.5 flex items-center justify-between gap-2 text-xs">
                        <div className="truncate">
                          <b className="text-white">{b.buyer || `#${b.chat_id}`}</b>{" "}
                          {b.chat_id && b.buyer && <span className="text-zinc-500">(#{b.chat_id})</span>}
                          <span className="text-zinc-400"> — {b.reason}</span>
                        </div>
                        <button
                          type="button"
                          onClick={async () => {
                            const next = await removeRentSteamBlacklist(b.id);
                            applyNewState(next, "Удалено из ЧС");
                          }}
                          className="text-[11px] text-[#22C55E] hover:underline shrink-0"
                        >
                          Убрать
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      );
    }

    if (tab === "templates") {
      const tpls = cfg.templates || {};
      return (
        <div className="space-y-4">
          <div className={`${cardCls} space-y-3`}>
            <h3 className="text-sm font-semibold text-white">Симулятор команд покупателя (без отправки в FunPay)</h3>
            <div className="grid sm:grid-cols-12 gap-2">
              <input value={simText} onChange={(e) => setSimText(e.target.value)} placeholder="!код логин, !время, !аккаунты, !бонус, !правила" className={`${inputCls} sm:col-span-5`} />
              <input value={simBuyer} onChange={(e) => setSimBuyer(e.target.value)} placeholder="Ник покупателя" className={`${inputCls} sm:col-span-3`} />
              <input value={simChatId} onChange={(e) => setSimChatId(e.target.value)} placeholder="chat_id" className={`${inputCls} sm:col-span-2`} />
              <button
                type="button"
                onClick={async () => {
                  try {
                    setSimResult(await simulateRentSteamCommand(simText, simChatId, simBuyer));
                  } catch (e) {
                    setNotice(formatWorkerError(e, "Ошибка проверки"));
                  }
                }}
                className="sm:col-span-2 px-3 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold"
              >
                Проверить
              </button>
            </div>
            {simResult && (
              <div className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3 text-xs space-y-1.5">
                <div className={simResult.matched ? "text-[#22C55E] font-semibold" : "text-zinc-400"}>
                  {simResult.matched ? `✓ Ответ плагина (${simResult.kind})` : "Команда не сработала (нет активной аренды или неизвестная команда)"}
                </div>
                {simResult.reply && (
                  <pre className="whitespace-pre-wrap text-[11px] text-zinc-200 bg-[#09090B] border border-[#1F1F24] rounded-lg p-2.5 font-sans">
                    {simResult.reply}
                  </pre>
                )}
              </div>
            )}
          </div>

          <div className={`${cardCls} space-y-3`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-semibold text-white">Шаблоны сообщений покупателю</h3>
                <p className="text-[11px] text-zinc-400">Нажмите на переменную под полем, чтобы добавить её в шаблон</p>
              </div>
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      applyNewState(await resetRentSteamTemplates(), "Шаблоны сброшены");
                    } finally {
                      setBusy(false);
                    }
                  }}
                  className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-zinc-300"
                >
                  ↺ Сбросить
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => saveConfig({ templates: cfg.templates })}
                  className="px-3.5 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold"
                >
                  💾 Сохранить шаблоны
                </button>
              </div>
            </div>
            <div className="space-y-3">
              {TEMPLATE_META.map((item) => (
                <div key={item.key} className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3 space-y-2">
                  <div className="text-xs font-semibold text-white">{item.title}</div>
                  <textarea
                    rows={item.rows}
                    value={tpls[item.key] ?? ""}
                    onChange={(e) => setTplField(item.key, e.target.value)}
                    className={`${inputCls} font-mono`}
                  />
                  <div className="flex flex-wrap gap-1">
                    {item.vars.map((v) => (
                      <button
                        key={v}
                        type="button"
                        onClick={() => setTplField(item.key, `${tpls[item.key] || ""}${tpls[item.key] ? " " : ""}${v}`)}
                        className="px-1.5 py-0.5 rounded bg-[#09090B] border border-[#23232A] hover:border-[#22C55E]/50 font-mono text-[10px] text-emerald-300"
                      >
                        {v}
                      </button>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      );
    }

    if (tab === "logs") {
      const logs = state?.logs || [];
      return (
        <div className="rounded-2xl border border-[#1F1F24] bg-[#111114] p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-white">Логи RentSteam ({logs.length})</h3>
              <p className="text-xs text-zinc-400">
                События выдачи аккаунтов, генерации Steam Guard, автопродлений, бонусов за отзывы и проверок.
              </p>
            </div>
            <button
              type="button"
              onClick={() => load(false)}
              className="px-3 py-1.5 rounded-xl bg-[#09090B] border border-[#23232A] text-xs text-zinc-300 hover:text-white"
            >
              🔄 Обновить
            </button>
          </div>
          {logs.length === 0 ? (
            <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-4 text-xs text-zinc-500">
              Логов пока нет. После оплаты заказа или команды покупателя события появятся здесь.
            </div>
          ) : (
            <div className="max-h-[460px] overflow-y-auto divide-y divide-[#1A1A20] rounded-xl border border-[#1F1F24] bg-[#09090B] px-3">
              {logs.map((l, i) => (
                <div key={i} className="py-2 flex gap-2.5 text-[11px]">
                  <span className="text-zinc-500 font-mono shrink-0">{l.ts}</span>
                  <span
                    className={
                      l.level === "ERROR"
                        ? "text-rose-400"
                        : l.level === "WARN"
                        ? "text-amber-300"
                        : "text-zinc-300"
                    }
                  >
                    {l.message}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      );
    }

    // guide tab (по единому шаблону плагинов, как в AutoRobux API)
    return (
      <div className="space-y-4">
        <div className="rounded-2xl border border-[#1F1F24] bg-[#111114] p-5 space-y-3">
          <h3 className="text-sm font-semibold text-white">🚀 Быстрый старт (4 шага)</h3>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
            <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
              <div className="text-[#22C55E] font-semibold">Шаг 1 · Подгруппы лотов</div>
              <div className="text-zinc-400">
                Во вкладке «Подгруппы лотов» создайте тарифы по играм (напр. <code className="text-white">CS 2</code>,{" "}
                <code className="text-white">Rust</code>) и выберите ваши лоты FunPay. Если нужные выключенные лоты не видны, нажмите <span className="text-[#22C55E]">🔍 Найти скрытые лоты</span> или добавьте категорию по ссылке.
              </div>
            </div>
            <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
              <div className="text-[#22C55E] font-semibold">Шаг 2 · Теги в описании лота</div>
              <div className="text-zinc-400">
                Внизу подробного описания каждого лота на FunPay добавьте{" "}
                <code className="text-emerald-300">#Hours:1</code> и <code className="text-amber-300">#Review:1</code> — проверьте
                кнопкой <span className="text-zinc-200">🔍 Теги</span>.
              </div>
            </div>
            <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
              <div className="text-[#22C55E] font-semibold">Шаг 3 · Steam-аккаунты</div>
              <div className="text-zinc-400">
                Добавьте аккаунты с логином, паролем и <code className="text-white">.maFile</code> (или{" "}
                <code className="text-white">shared_secret</code>) и привяжите их к нужной подгруппе.
              </div>
            </div>
            <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
              <div className="text-[#22C55E] font-semibold">Шаг 4 · Запуск и автовыдача</div>
              <div className="text-zinc-400">
                Нажмите <span className="text-zinc-200">▶ Запустить</span>. Бот сам выдаст свободный аккаунт после оплаты, а по{" "}
                <code className="text-cyan-300">!код</code> пришлёт 2FA Steam Guard.
              </div>
            </div>
          </div>
        </div>

        <div className="rounded-2xl border border-[#22C55E]/30 bg-[#111114] p-5 space-y-3 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-white">🏷️ Разметка лотов на FunPay (#Hours и #Review)</h3>
            <span className="px-2 py-0.5 rounded-full bg-[#22C55E]/15 text-[#22C55E] border border-[#22C55E]/30 text-[10px]">
              Без ключевых слов в названии заказа
            </span>
          </div>
          <p className="text-zinc-400">
            RentSteam определяет тариф не по ключевым словам, а по <b className="text-zinc-200">привязке лота к подгруппе</b> и
            тегам в подробном описании лота на FunPay. Время автоматически умножается на количество (<code className="text-white">шт.</code>) в заказе.
          </p>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3 space-y-1">
              <div className="text-white font-semibold">#Hours:&lt;часы&gt;</div>
              <div className="text-zinc-400">
                Сколько часов аренды даёт 1 шт. лота: <code className="text-emerald-300">#Hours:1</code> (1 ч),{" "}
                <code className="text-emerald-300">#Hours:0.5</code> (30 мин), <code className="text-emerald-300">#Hours:24</code> (сутки).
              </div>
            </div>
            <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3 space-y-1">
              <div className="text-white font-semibold">#Review:&lt;часы&gt;</div>
              <div className="text-zinc-400">
                Бонус часов за отзыв 5★ (настраивается отдельно для каждого лота):{" "}
                <code className="text-amber-300">#Review:1</code> (+1 ч), <code className="text-amber-300">#Review:0</code> (без бонуса).
              </div>
            </div>
          </div>
          <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3 text-[11px] text-zinc-400 space-y-1">
            <div>
              <span className="text-white font-medium">Пример (срок):</span> лот CS2 с <code className="text-emerald-300">#Hours:2</code> и{" "}
              <code className="text-amber-300">#Review:1</code>. Покупатель оплачивает <b className="text-zinc-200">3 шт.</b> — бот
              выдаёт свободный аккаунт сразу на <b className="text-[#22C55E]">6 часов</b>, а после отзыва добавляет ещё <b className="text-amber-300">+1 час</b>.
            </div>
            <div>
              <span className="text-white font-medium">Как купить 2+ аккаунта:</span> один заказ (даже на 2+ шт.) выдаёт{" "}
              <b className="text-zinc-200">1 аккаунт</b>. Если покупателю нужны <b className="text-cyan-300">2 аккаунта по 2 часа</b> — сначала оплачивается лот на 2 часа, а затем <b className="text-zinc-200">отдельно ещё один заказ</b> (бот спросит: выдать «новый» или «продлить» текущий).
            </div>
          </div>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="rounded-2xl border border-[#1F1F24] bg-[#111114] p-5 space-y-2.5 text-xs">
            <h3 className="text-sm font-semibold text-white">💬 Команды покупателя и продление 2+ аккаунтов</h3>
            <ul className="space-y-1.5 text-zinc-400">
              <li>
                • <code className="text-cyan-300">!код логин</code> / <code className="text-cyan-300">! код логин</code>{" "}
                (при 1 аренде работает и просто <code className="text-cyan-300">!код</code>) — выдать 2FA Steam Guard код без ограничения количества, но с кулдауном (по умолч. <b className="text-zinc-200">1 раз в 3 минуты</b> для каждого аккаунта отдельно). Пробел после <code className="text-white">!</code> допустим во всех командах.
              </li>
              <li>
                • <code className="text-cyan-300">!аккаунты</code> — показывает игры и наличие каждого аккаунта (🟢 свободен / 🔴 занят) без раскрытия логинов и паролей. Работает даже до покупки!
              </li>
              <li>
                • <code className="text-cyan-300">!данные</code> — логины, пароли и остаток времени по активным арендам покупателя.
              </li>
              <li>
                • <code className="text-cyan-300">!время</code> — точный остаток времени и информация о бонусе за отзыв.
              </li>
              <li>
                • <code className="text-cyan-300">!продлить all</code> / <code className="text-cyan-300">!продлить все</code> /{" "}
                <code className="text-cyan-300">!продлить 1</code> — если у покупателя 2+ активных аккаунта одной группы и он докупил время (например 1 шт.), бот спросит, разделить ли время поровну или продлить конкретный аккаунт.
              </li>
              <li>
                • <code className="text-cyan-300">!бонус</code> · <code className="text-cyan-300">!правила</code> ·{" "}
                <code className="text-cyan-300">!позвать</code> — памятка по бонусу, правила группы и вызов продавца.
              </li>
            </ul>
          </div>

          <div className="rounded-2xl border border-[#1F1F24] bg-[#111114] p-5 space-y-2.5 text-xs">
            <h3 className="text-sm font-semibold text-white">🛡️ Защита аккаунтов и ручное управление</h3>
            <ul className="space-y-1.5 text-zinc-400">
              <li>
                • <b className="text-zinc-200">1 аккаунт = 1 арендатор:</b> выданный аккаунт блокируется на весь срок аренды и не попадёт другому покупателю.
              </li>
              <li>
                • <b className="text-zinc-200">Ожидание и автоскрытие:</b> если свободных аккаунтов нет, заказ становится в очередь (<i>ожидание</i>), а привязанные лоты можно автоматически скрывать на FunPay до освобождения.
              </li>
              <li>
                • <b className="text-zinc-200">Полный контроль в «Арендах»:</b> выдача вручную, замена аккаунта «на лету», пауза/снятие с паузы, добавление/убавление минут, отправка кода, произвольное сообщение и сброс аренды.
              </li>
              <li>
                • <b className="text-zinc-200">Переменные шаблонов:</b>{" "}
                <code className="text-emerald-300">{"{order_id}"}</code>, <code className="text-emerald-300">{"{group_name}"}</code>,{" "}
                <code className="text-emerald-300">{"{login}"}</code>, <code className="text-emerald-300">{"{password}"}</code>,{" "}
                <code className="text-emerald-300">{"{guard_code}"}</code>, <code className="text-emerald-300">{"{remaining}"}</code>,{" "}
                <code className="text-emerald-300">{"{expires_at}"}</code>, <code className="text-emerald-300">{"{added_time}"}</code>,{" "}
                <code className="text-emerald-300">{"{username}"}</code>, <code className="text-emerald-300">{"{review_bonus_block}"}</code>,{" "}
                <code className="text-emerald-300">{"{group_notes_block}"}</code>.
              </li>
            </ul>
          </div>
        </div>

        <div className="rounded-2xl border border-[#1F1F24] bg-[#111114] p-5 space-y-2 text-xs text-zinc-400">
          <h3 className="text-sm font-semibold text-white">⚙️ Как проходит полный цикл аренды и возврат в продажу</h3>
          <ol className="list-decimal list-inside space-y-1">
            <li>Покупатель оплачивает привязанный лот — плагин сверяет теги <code className="text-emerald-300">#Hours</code>/<code className="text-amber-300">#Review</code>, проверяет лимит на 1 покупателя и ЧС.</li>
            <li>Если у покупателя нет активного аккаунта в этой группе — выдаётся свободный аккаунт и запускается таймер (или заказ встаёт в очередь).</li>
            <li>Если активный аккаунт 1 — время автоматически продлевается; если 2+ — бот просит выбрать аккаунт (<code className="text-cyan-300">!продлить 1</code> или <code className="text-cyan-300">!продлить все</code>).</li>
            <li>За 15, 10 и 5 минут до конца бот напоминает о завершении аренды и предлагает <code className="text-cyan-300">!продлить</code>; после окончания просит подтвердить заказ, а при 5★ отзыве — начисляет бонус <code className="text-amber-300">#Review</code>.</li>
            <li>По истечении срока аккаунт переходит в статус «На проверке» (чтобы вы сменили пароль при необходимости) или сразу возвращается в продажу в 1 клик.</li>
          </ol>
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-4">
      {onBack && (
        <button type="button" onClick={onBack} className="text-xs text-zinc-400 hover:text-white transition">
          ← Все плагины
        </button>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="w-11 h-11 rounded-2xl bg-[#22C55E]/15 border border-[#22C55E]/30 flex items-center justify-center text-xl">
            🔑
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-lg font-bold text-white">RentSteam</h2>
              <span
                className={`text-[10px] px-2 py-0.5 rounded-full border ${
                  enabled
                    ? "bg-[#22C55E]/15 text-[#22C55E] border-[#22C55E]/40"
                    : "bg-zinc-800/80 text-zinc-400 border-zinc-700"
                }`}
              >
                {enabled ? "• Запущен" : "• Остановлен"}
              </span>
            </div>
            <p className="text-xs text-zinc-400">
              Автовыдача Steam-аккаунтов в аренду: подгруппы лотов, Steam Guard 2FA, +время за отзыв и возврат в продажу
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => load(false)}
            className="px-3 py-1.5 rounded-xl bg-[#111114] border border-[#23232A] hover:border-zinc-500 text-xs text-zinc-200 transition"
          >
            🔄 Обновить
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => saveConfig({ enabled: !enabled }, !enabled ? "RentSteam запущен" : "RentSteam остановлен")}
            className={`px-4 py-1.5 rounded-xl text-xs font-semibold transition disabled:opacity-50 ${
              enabled
                ? "bg-rose-500/15 text-rose-300 border border-rose-500/40 hover:bg-rose-500/25"
                : "bg-[#22C55E] text-[#09090B] hover:bg-[#16A34A]"
            }`}
          >
            {enabled ? "⏸ Остановить" : "▶ Запустить"}
          </button>
        </div>
      </div>

      {notice && (() => {
        const nObj = typeof notice === "string" ? { type: "success", text: notice } : notice;
        const cls =
          nObj.type === "error"
            ? "border-rose-500/40 bg-rose-500/10 text-rose-300"
            : nObj.type === "warn"
            ? "border-amber-500/40 bg-amber-500/10 text-amber-300"
            : nObj.type === "info"
            ? "border-sky-500/40 bg-sky-500/10 text-sky-300"
            : "border-[#22C55E]/35 bg-[#22C55E]/10 text-[#22C55E]";
        return (
          <div className={`rounded-xl border px-3.5 py-2 text-xs flex items-center justify-between gap-2 ${cls}`}>
            <span>{nObj.text}</span>
            <button type="button" onClick={() => setNotice(null)} className="opacity-70 hover:opacity-100 shrink-0">✕</button>
          </div>
        );
      })()}

      {/* Сводка KPI */}
      <div className="grid grid-cols-2 sm:grid-cols-5 border border-[#1F1F24] rounded-2xl divide-x divide-[#1F1F24] bg-[#111114] overflow-hidden">
        {[
          { label: "Активных аренд", val: activeRentals.length, color: "text-cyan-400" },
          { label: "Свободно акк.", val: stats.accounts_free || 0, color: "text-[#22C55E]" },
          { label: "На проверке", val: stats.accounts_check || 0, color: "text-amber-300" },
          { label: "Кодов выдано", val: stats.codes_issued_total || 0, color: "text-violet-400" },
          { label: "Бонусов за отзыв", val: stats.review_bonuses_total || 0, color: "text-pink-400" },
        ].map((c) => (
          <div key={c.label} className="px-3.5 py-3">
            <div className="text-[11px] text-zinc-400 truncate">{c.label}</div>
            <div className={`text-xl font-bold mt-1 ${c.color}`}>{c.val}</div>
          </div>
        ))}
      </div>

      {/* Навигация по единому шаблону плагинов */}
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

      {loading && !state ? <div className="p-8 text-xs text-zinc-400">Загрузка RentSteam...</div> : renderTab()}

      {/* Быстрая привязка подключённых Steam-аккаунтов к подгруппе */}
      {linkAccModal && (
        <Modal onClose={() => setLinkAccModal(null)} maxWidth="max-w-lg">
          <div className="flex items-center justify-between">
            <div className="text-sm font-bold text-white">
              🔗 Привязать Steam-аккаунты к «{linkAccModal.group.name}»
            </div>
            <button type="button" onClick={() => setLinkAccModal(null)} className="text-zinc-400 hover:text-white">✕</button>
          </div>
          <p className="text-[11px] text-zinc-400">
            Отметьте уже подключённые Steam-аккаунты, которые должны выдаваться в этой подгруппе.
          </p>
          <input
            value={linkAccModal.search}
            onChange={(e) => setLinkAccModal({ ...linkAccModal, search: e.target.value })}
            placeholder="Поиск по логину или метке..."
            className={inputCls}
          />
          <div className="max-h-64 overflow-y-auto bg-[#09090B] border border-[#23232A] rounded-xl p-2 space-y-1">
            {accounts.length === 0 ? (
              <div className="text-xs text-zinc-500 py-4 text-center">
                Сначала добавьте хотя бы один Steam-аккаунт во вкладке «🎮 Аккаунты»
              </div>
            ) : (
              accounts
                .filter(
                  (a) =>
                    !linkAccModal.search.trim() ||
                    `${a.login} ${a.label || ""}`.toLowerCase().includes(linkAccModal.search.toLowerCase())
                )
                .map((a) => {
                  const checked = (linkAccModal.account_ids || []).includes(a.id);
                  const otherGrp = a.group_id && a.group_id !== linkAccModal.group.id ? groupMap[a.group_id]?.name : null;
                  const disabled = a.status === "rented" && a.group_id !== linkAccModal.group.id;
                  return (
                    <button
                      key={a.id}
                      type="button"
                      disabled={disabled}
                      onClick={() => {
                        const prev = linkAccModal.account_ids || [];
                        const next = checked ? prev.filter((id) => id !== a.id) : [...new Set([...prev, a.id])];
                        setLinkAccModal({ ...linkAccModal, account_ids: next });
                      }}
                      className={`w-full flex items-center gap-2.5 text-xs py-2 px-2.5 rounded-xl border text-left transition disabled:opacity-45 ${
                        checked
                          ? "border-[#22C55E]/60 bg-[#121C15] text-white"
                          : "border-[#1F1F24] bg-[#0C0C0E] text-zinc-200 hover:border-zinc-700"
                      }`}
                    >
                      <span className="flex-1 truncate font-medium">
                        {a.login}
                        {a.label && a.label !== a.login ? ` (${a.label})` : ""}
                      </span>
                      {checked && (
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-[#22C55E]/20 text-[#22C55E] border border-[#22C55E]/40 shrink-0">
                          ✓ Выбран
                        </span>
                      )}
                      <span className="text-[10px] text-zinc-500 shrink-0">
                        {otherGrp ? `сейчас в «${otherGrp}»` : a.group_id === linkAccModal.group.id ? "привязан" : "без группы"}
                      </span>
                    </button>
                  );
                })
            )}
          </div>
          <div className="flex justify-end gap-2 pt-1">
            <button type="button" onClick={() => setLinkAccModal(null)} className="px-3.5 py-2 rounded-xl bg-[#18181B] text-xs text-zinc-300">
              Отмена
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                try {
                  const next = await updateRentSteamGroup(linkAccModal.group.id, {
                    account_ids: linkAccModal.account_ids,
                  });
                  applyNewState(next, `Аккаунты подгруппы «${linkAccModal.group.name}» обновлены`);
                  setLinkAccModal(null);
                } catch (e) {
                  setNotice(formatWorkerError(e, "Не удалось привязать аккаунты"));
                } finally {
                  setBusy(false);
                }
              }}
              className="px-4 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold"
            >
              Сохранить ({(linkAccModal.account_ids || []).length})
            </button>
          </div>
        </Modal>
      )}

      {/* Модал группы лотов */}
      {grpModal && (
        <Modal onClose={() => setGrpModal(null)} maxWidth="max-w-xl">
            <div className="flex items-center justify-between">
              <div className="text-sm font-bold text-white">
                {grpModal.id ? "Редактировать подгруппу лотов" : "Новая подгруппа лотов"}
              </div>
              <button type="button" onClick={() => setGrpModal(null)} className="text-zinc-400 hover:text-white">✕</button>
            </div>
            <div className="grid sm:grid-cols-2 gap-3">
              <label className="text-[11px] text-zinc-400">
                Название подгруппы (напр. CS 2)
                <input value={grpModal.name} onChange={(e) => setGrpModal({ ...grpModal, name: e.target.value })} className={`${inputCls} mt-1`} />
              </label>
              <label className="text-[11px] text-zinc-400">
                Игра (необязательно, для метки)
                <input value={grpModal.game_name || ""} onChange={(e) => setGrpModal({ ...grpModal, game_name: e.target.value })} placeholder="CS2 / Dota 2 / Rust" className={`${inputCls} mt-1`} />
              </label>
              <label className="text-[11px] text-zinc-400">
                Срок по умолч. (мин., если нет #Hours:)
                <input
                  type="number"
                  min={1}
                  value={grpModal.rent_minutes ?? 60}
                  onChange={(e) => setGrpModal({ ...grpModal, rent_minutes: e.target.value === "" ? "" : Number(e.target.value) })}
                  onBlur={(e) => {
                    if (e.target.value === "") setGrpModal({ ...grpModal, rent_minutes: 60 });
                  }}
                  className={`${inputCls} mt-1`}
                />
                <div className="flex flex-wrap gap-1 mt-1">
                  {[30, 60, 180, 360, 720, 1440].map((m) => (
                    <button key={m} type="button" onClick={() => setGrpModal({ ...grpModal, rent_minutes: m })} className="px-1.5 py-0.5 rounded bg-[#18181B] border border-[#27272A] text-[10px] text-zinc-300">
                      {m >= 60 ? `${m / 60}ч` : `${m}м`}
                    </button>
                  ))}
                </div>
              </label>
              <label className="text-[11px] text-zinc-400">
                Бонус по умолч. (мин: 0=общий, если нет #Review:)
                <input
                  type="number"
                  min={-1}
                  value={grpModal.review_bonus_minutes ?? 0}
                  onChange={(e) => setGrpModal({ ...grpModal, review_bonus_minutes: e.target.value === "" ? "" : Number(e.target.value) })}
                  onBlur={(e) => {
                    if (e.target.value === "") setGrpModal({ ...grpModal, review_bonus_minutes: 0 });
                  }}
                  className={`${inputCls} mt-1`}
                />
              </label>
              <label className="text-[11px] text-zinc-400 sm:col-span-2">
                Макс. аккаунтов на 1 покупателя (0 = ∞)
                <input
                  type="number"
                  min={0}
                  value={grpModal.max_active_per_buyer ?? 0}
                  onChange={(e) => setGrpModal({ ...grpModal, max_active_per_buyer: e.target.value === "" ? "" : Number(e.target.value) })}
                  onBlur={(e) => {
                    if (e.target.value === "") setGrpModal({ ...grpModal, max_active_per_buyer: 0 });
                  }}
                  className={`${inputCls} mt-1`}
                />
              </label>
            </div>

            <div className="flex items-center justify-between bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs gap-3">
              <div>
                <div className="text-zinc-200 font-medium">Авто-видимость привязанных лотов на FunPay</div>
                <div className="text-[10px] text-zinc-500">Если хоть 1 аккаунт свободен — лоты активны; если все заняты — скрываются</div>
              </div>
              <Switch checked={grpModal.auto_hide_empty !== false} onChange={(v) => setGrpModal({ ...grpModal, auto_hide_empty: v })} />
            </div>

            <div className="space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] text-zinc-400">Привязанные лоты FunPay (выбрано: {(grpModal.lot_ids || []).length})</span>
                <button
                  type="button"
                  disabled={loadingLots}
                  onClick={refreshFunPayLots}
                  className="text-[11px] text-cyan-300 hover:underline disabled:opacity-50"
                >
                  {loadingLots ? "Загрузка..." : "🔄 Загрузить лоты FunPay"}
                </button>
              </div>
              <FunPayLotDiscoveryBar
                compact
                onLotsUpdated={() => load(true)}
                onNotify={(m) => setNotice(m)}
              />
              <input value={lotSearch} onChange={(e) => setLotSearch(e.target.value)} placeholder="Поиск по лотам и категориям FunPay..." className={inputCls} />
              <div className="max-h-40 overflow-y-auto bg-[#09090B] border border-[#23232A] rounded-xl p-2 space-y-1">
                {availableLots.length === 0 ? (
                  <div className="text-[11px] text-zinc-500 py-2 text-center">
                    Нажмите «🔄 Загрузить лоты FunPay» или «🔍 Найти скрытые лоты» выше для выбора лотов
                  </div>
                ) : (
                  availableLots
                    .filter((l) => !lotSearch.trim() || `${l.title} ${l.subcategory || ""} ${l.id}`.toLowerCase().includes(lotSearch.toLowerCase()))
                    .map((l) => {
                      const checked = (grpModal.lot_ids || []).some((x) => String(x.id) === String(l.id));
                      return (
                        <button
                          key={l.id}
                          type="button"
                          onClick={() => {
                            const prev = grpModal.lot_ids || [];
                            const next = checked
                              ? prev.filter((x) => String(x.id) !== String(l.id))
                              : [...prev, { id: String(l.id), title: l.title }];
                            setGrpModal({ ...grpModal, lot_ids: next });
                          }}
                          className={`w-full flex items-center gap-2 text-[11px] py-1.5 px-2.5 rounded-lg border text-left transition ${
                            checked
                              ? "border-[#22C55E]/60 bg-[#121C15] text-white"
                              : "border-transparent bg-transparent text-zinc-200 hover:bg-[#18181B]"
                          }`}
                        >
                          <div className="min-w-0 flex-1">
                            <div className="truncate">{l.title}</div>
                            {l.subcategory && <div className="text-[10px] text-zinc-500 truncate">{l.subcategory}</div>}
                          </div>
                          {!l.active && (
                            <span className="px-1.5 py-0.5 rounded text-[9px] bg-zinc-800 text-zinc-400 shrink-0">Выкл</span>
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
            </div>

            <div className="space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] text-zinc-400">
                  Steam-аккаунты подгруппы (выбрано: {(grpModal.account_ids || []).length})
                </span>
                <button
                  type="button"
                  onClick={() => {
                    setLotSearch("");
                    setAccModal({
                      group_id: grpModal.id || "",
                      label: "",
                      login: "",
                      password: "",
                      shared_secret: "",
                      identity_secret: "",
                      steam_id: "",
                      mafile_json: "",
                      lot_ids: [],
                      auto_hide_empty: true,
                      status: "free",
                      attachToGrpModal: true,
                    });
                  }}
                  className="text-[11px] text-[#22C55E] hover:underline"
                >
                  + Новый Steam-аккаунт
                </button>
              </div>
              <input
                value={accPickSearch}
                onChange={(e) => setAccPickSearch(e.target.value)}
                placeholder="Поиск по добавленным аккаунтам..."
                className={inputCls}
              />
              <div className="max-h-36 overflow-y-auto bg-[#09090B] border border-[#23232A] rounded-xl p-2 space-y-1">
                {accounts.length === 0 ? (
                  <div className="text-[11px] text-zinc-500 py-2 text-center">
                    Аккаунтов пока нет — нажмите «+ Новый Steam-аккаунт» выше
                  </div>
                ) : (
                  accounts
                    .filter(
                      (a) =>
                        !accPickSearch.trim() ||
                        `${a.login} ${a.label || ""}`.toLowerCase().includes(accPickSearch.toLowerCase())
                    )
                    .map((a) => {
                      const checked = (grpModal.account_ids || []).includes(a.id);
                      const otherGrp = a.group_id && a.group_id !== grpModal.id ? groupMap[a.group_id]?.name : null;
                      const disabled = a.status === "rented" && a.group_id !== grpModal.id;
                      return (
                        <button
                          key={a.id}
                          type="button"
                          disabled={disabled}
                          onClick={() => {
                            const prev = grpModal.account_ids || [];
                            const next = checked ? prev.filter((id) => id !== a.id) : [...new Set([...prev, a.id])];
                            setGrpModal({ ...grpModal, account_ids: next });
                          }}
                          className={`w-full flex items-center gap-2 text-[11px] py-1.5 px-2.5 rounded-lg border text-left transition disabled:opacity-45 ${
                            checked
                              ? "border-[#22C55E]/60 bg-[#121C15] text-white"
                              : "border-transparent bg-transparent text-zinc-200 hover:bg-[#18181B]"
                          }`}
                        >
                          <span className="truncate flex-1 font-medium">
                            {a.login}
                            {a.label && a.label !== a.login ? ` (${a.label})` : ""}
                          </span>
                          {checked && (
                            <span className="px-1.5 py-0.5 rounded text-[9px] bg-[#22C55E]/20 text-[#22C55E] shrink-0">
                              ✓ Выбран
                            </span>
                          )}
                          <span className="text-[10px] text-zinc-500 shrink-0">
                            {otherGrp ? `в «${otherGrp}»` : a.group_id ? "в этой группе" : "без группы"}
                          </span>
                        </button>
                      );
                    })
                )}
              </div>
            </div>

            <div className="bg-[#09090B] border border-[#23232A] rounded-xl p-3 space-y-1.5 text-[11px]">
              <div className="font-semibold text-zinc-200">Переменные внизу подробного описания лота на FunPay:</div>
              <div className="text-zinc-400 leading-relaxed">
                Добавьте эти строки в конец описания каждого привязанного лота на FunPay — плагин сам прочитает их при покупке:
              </div>
              <div className="flex flex-wrap gap-1.5 pt-0.5">
                {[
                  { tok: "#Hours:1", desc: "часов аренды за 1 шт." },
                  { tok: "#Review:1", desc: "часов бонуса за отзыв 5★" },
                ].map((t) => (
                  <button
                    key={t.tok}
                    type="button"
                    title={t.desc}
                    onClick={() => {
                      navigator.clipboard?.writeText(t.tok);
                      setNotice(`Скопировано: ${t.tok}`);
                    }}
                    className="px-2 py-1 rounded-lg bg-[#18181B] border border-[#27272A] hover:border-[#22C55E]/50 font-mono text-[10px] text-emerald-300"
                  >
                    {t.tok} <span className="font-sans text-zinc-400">— {t.desc}</span>
                  </button>
                ))}
              </div>
            </div>

            <label className="text-[11px] text-zinc-400 block">
              Правила / памятка для покупателя этой группы
              <textarea rows={2} value={grpModal.notes} onChange={(e) => setGrpModal({ ...grpModal, notes: e.target.value })} placeholder="Не меняйте настройки безопасности, запрещён софт." className={`${inputCls} mt-1`} />
            </label>

            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setGrpModal(null)} className="px-3.5 py-2 rounded-xl bg-[#18181B] text-xs text-zinc-300">Отмена</button>
              <button
                type="button"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    const next = grpModal.id ? await updateRentSteamGroup(grpModal.id, grpModal) : await createRentSteamGroup(grpModal);
                    applyNewState(next, `Группа «${grpModal.name}» сохранена`);
                    setGrpModal(null);
                  } catch (e) {
                    setNotice(formatWorkerError(e, "Ошибка сохранения группы"));
                  } finally {
                    setBusy(false);
                  }
                }}
                className="px-4 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold"
              >
                Сохранить группу
              </button>
            </div>
        </Modal>
      )}

      {/* Модал одного аккаунта */}
      {accModal && (
        <Modal onClose={() => setAccModal(null)} maxWidth="max-w-lg">
            <div className="flex items-center justify-between">
              <div className="text-sm font-bold text-white">{accModal.id ? "Редактировать аккаунт" : "Добавить Steam-аккаунт"}</div>
              <button type="button" onClick={() => setAccModal(null)} className="text-zinc-400 hover:text-white">✕</button>
            </div>
            <div className="bg-[#09090B] border border-[#23232A] rounded-xl p-3 flex flex-wrap items-center justify-between gap-2">
              <div className="text-[11px] text-zinc-300">Загрузить .maFile (подставит логин и shared_secret)</div>
              <input ref={maFileInputRef} type="file" accept=".maFile,.json,application/json" className="hidden" onChange={handleSingleMaFile} />
              <button type="button" onClick={() => maFileInputRef.current?.click()} className="px-3 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-cyan-300">
                📄 Выбрать .maFile
              </button>
            </div>
            <div className="grid sm:grid-cols-2 gap-3">
              <label className="text-[11px] text-zinc-400">
                Группа лотов
                <select value={accModal.group_id} onChange={(e) => setAccModal({ ...accModal, group_id: e.target.value })} className={`${inputCls} mt-1 [color-scheme:dark]`}>
                  <option value="">— Без группы —</option>
                  {groups.map((g) => (<option key={g.id} value={g.id}>{g.name}</option>))}
                </select>
              </label>
              <label className="text-[11px] text-zinc-400">
                Метка аккаунта
                <input value={accModal.label} onChange={(e) => setAccModal({ ...accModal, label: e.target.value })} placeholder="Напр. CS2 #1" className={`${inputCls} mt-1`} />
              </label>
              <label className="text-[11px] text-zinc-400">
                Логин Steam
                <input value={accModal.login} onChange={(e) => setAccModal({ ...accModal, login: e.target.value })} className={`${inputCls} mt-1 font-mono`} />
              </label>
              <label className="text-[11px] text-zinc-400">
                Пароль Steam
                <input value={accModal.password} onChange={(e) => setAccModal({ ...accModal, password: e.target.value })} className={`${inputCls} mt-1 font-mono`} />
              </label>
              <label className="text-[11px] text-zinc-400 sm:col-span-2">
                shared_secret (base64 из maFile — для !код)
                <input value={accModal.shared_secret || ""} onChange={(e) => setAccModal({ ...accModal, shared_secret: e.target.value })} className={`${inputCls} mt-1 font-mono`} />
              </label>
              <label className="text-[11px] text-zinc-400">
                identity_secret (из maFile — для автосмены пароля)
                <input value={accModal.identity_secret || ""} onChange={(e) => setAccModal({ ...accModal, identity_secret: e.target.value })} placeholder="Необязательно, берётся из .maFile" className={`${inputCls} mt-1 font-mono`} />
              </label>
              <label className="text-[11px] text-zinc-400">
                SteamID64 (опционально)
                <input value={accModal.steam_id || ""} onChange={(e) => setAccModal({ ...accModal, steam_id: e.target.value })} placeholder="76561198..." className={`${inputCls} mt-1 font-mono`} />
              </label>
              <div className="sm:col-span-2 text-[10px] px-2.5 py-1.5 rounded-lg bg-[#09090B] border border-[#1F1F24]">
                {accModal.shared_secret && accModal.identity_secret ? (
                  <span className="text-[#22C55E]">✓ Есть shared_secret и identity_secret — автоматическая смена пароля Steam доступна.</span>
                ) : (
                  <span className="text-amber-300">⚠ Для автоматической смены пароля в Steam загрузите полный .maFile (нужен identity_secret).</span>
                )}
              </div>
              <div className="sm:col-span-2 space-y-1.5 pt-1 border-t border-[#1F1F24]">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[11px] text-zinc-400">
                    Привязанные лоты лично к аккаунту ({(accModal.lot_ids || []).length}, необяз.)
                  </span>
                  <button
                    type="button"
                    disabled={loadingLots}
                    onClick={refreshFunPayLots}
                    className="text-[11px] text-cyan-300 hover:underline disabled:opacity-50"
                  >
                    {loadingLots ? "Загрузка..." : "🔄 Загрузить лоты"}
                  </button>
                </div>
                <FunPayLotDiscoveryBar
                  compact
                  onLotsUpdated={() => load(true)}
                  onNotify={(m) => setNotice(m)}
                />
                <input
                  value={lotSearch}
                  onChange={(e) => setLotSearch(e.target.value)}
                  placeholder="Поиск лота или категории (пусто = все лоты подгруппы)..."
                  className={inputCls}
                />
                <div className="max-h-32 overflow-y-auto bg-[#09090B] border border-[#23232A] rounded-xl p-2 space-y-1">
                  {availableLots.length === 0 ? (
                    <div className="text-[11px] text-zinc-500 py-1.5 text-center">Нажмите «🔄 Загрузить лоты» или «🔍 Найти скрытые лоты» выше</div>
                  ) : (
                    availableLots
                      .filter((l) => !lotSearch.trim() || `${l.title} ${l.subcategory || ""} ${l.id}`.toLowerCase().includes(lotSearch.toLowerCase()))
                      .map((l) => {
                        const checked = (accModal.lot_ids || []).some((x) => String(x.id) === String(l.id));
                        return (
                          <button
                            key={l.id}
                            type="button"
                            onClick={() => {
                              const prev = accModal.lot_ids || [];
                              const next = checked
                                ? prev.filter((x) => String(x.id) !== String(l.id))
                                : [...prev, { id: String(l.id), title: l.title }];
                              setAccModal({ ...accModal, lot_ids: next });
                            }}
                            className={`w-full flex items-center gap-2 text-[11px] py-1.5 px-2.5 rounded-lg border text-left transition ${
                              checked
                                ? "border-[#22C55E]/60 bg-[#121C15] text-white"
                                : "border-transparent bg-transparent text-zinc-200 hover:bg-[#18181B]"
                            }`}
                          >
                            <div className="min-w-0 flex-1">
                              <div className="truncate">{l.title}</div>
                              {l.subcategory && <div className="text-[10px] text-zinc-500 truncate">{l.subcategory}</div>}
                            </div>
                            {!l.active && (
                              <span className="px-1.5 py-0.5 rounded text-[9px] bg-zinc-800 text-zinc-400 shrink-0">Выкл</span>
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
                {(accModal.lot_ids || []).length > 0 && (
                  <div className="flex items-center justify-between bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-1.5 text-[11px]">
                    <span className="text-zinc-300">Скрывать привязанные лоты, когда аккаунт(ы) заняты</span>
                    <Switch
                      checked={accModal.auto_hide_empty !== false}
                      onChange={(v) => setAccModal({ ...accModal, auto_hide_empty: v })}
                    />
                  </div>
                )}
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setAccModal(null)} className="px-3.5 py-2 rounded-xl bg-[#18181B] text-xs text-zinc-300">Отмена</button>
              <button
                type="button"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    const next = accModal.id ? await updateRentSteamAccount(accModal.id, accModal) : await createRentSteamAccount(accModal);
                    if (accModal.attachToGrpModal) {
                      const created = (next?.accounts || []).find(
                        (a) => String(a.login || "").toLowerCase() === String(accModal.login || "").trim().toLowerCase()
                      );
                      if (created?.id) {
                        setGrpModal((prev) =>
                          prev
                            ? { ...prev, account_ids: [...new Set([...(prev.account_ids || []), created.id])] }
                            : prev
                        );
                      }
                    }
                    applyNewState(next, `Аккаунт ${accModal.login} сохранён`);
                    setAccModal(null);
                  } catch (e) {
                    setNotice(formatWorkerError(e, "Ошибка сохранения аккаунта"));
                  } finally {
                    setBusy(false);
                  }
                }}
                className="px-4 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold"
              >
                Сохранить аккаунт
              </button>
            </div>
        </Modal>
      )}

      {/* Модал массового импорта */}
      {bulkModal && (
        <Modal onClose={() => setBulkModal(null)} maxWidth="max-w-xl">
            <div className="flex items-center justify-between">
              <div className="text-sm font-bold text-white">📥 Массовый импорт аккаунтов Steam</div>
              <button type="button" onClick={() => setBulkModal(null)} className="text-zinc-400 hover:text-white">✕</button>
            </div>
            <label className="text-[11px] text-zinc-400 block">
              Привязать к группе лотов
              <select value={bulkModal.group_id} onChange={(e) => setBulkModal({ ...bulkModal, group_id: e.target.value })} className={`${inputCls} mt-1 [color-scheme:dark]`}>
                <option value="">— Без группы —</option>
                {groups.map((g) => (<option key={g.id} value={g.id}>{g.name}</option>))}
              </select>
            </label>
            <div className="bg-[#09090B] border border-[#23232A] rounded-xl p-3 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs text-zinc-300">1) Загрузить сразу несколько .maFile файлов</span>
                <input ref={bulkMaInputRef} type="file" multiple accept=".maFile,.json,application/json" className="hidden" onChange={handleBulkMaFiles} />
                <button type="button" onClick={() => bulkMaInputRef.current?.click()} className="px-3 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-cyan-300">
                  📄 Выбрать .maFile ({(bulkModal.mafiles || []).length})
                </button>
              </div>
              {(bulkModal.mafiles || []).map((mf, i) => (
                <div key={i} className="grid grid-cols-12 gap-2 items-center text-[11px]">
                  <span className="col-span-6 text-zinc-200 truncate">{mf.login} ({mf.name})</span>
                  <input
                    value={mf.password}
                    onChange={(e) => {
                      const next = [...bulkModal.mafiles];
                      next[i] = { ...mf, password: e.target.value };
                      setBulkModal({ ...bulkModal, mafiles: next });
                    }}
                    placeholder="Пароль для этого аккаунта"
                    className={`${inputCls} col-span-6`}
                  />
                </div>
              ))}
            </div>
            <label className="text-[11px] text-zinc-400 block">
              2) Или вставьте списком построчно (`login:password` или `login:password:shared_secret`)
              <textarea
                rows={4}
                value={bulkModal.lines_text}
                onChange={(e) => setBulkModal({ ...bulkModal, lines_text: e.target.value })}
                placeholder={"acc_one:Pass123!:base64secret=\nacc_two:Pass456!:base64secret2="}
                className={`${inputCls} mt-1 font-mono`}
              />
            </label>
            <div className="flex justify-end gap-2 pt-1">
              <button type="button" onClick={() => setBulkModal(null)} className="px-3.5 py-2 rounded-xl bg-[#18181B] text-xs text-zinc-300">Отмена</button>
              <button
                type="button"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    const res = await bulkImportRentSteamAccounts(bulkModal);
                    applyNewState(
                      res.state,
                      `Импортировано: ${res.added}` + (res.errors?.length ? ` • ошибок: ${res.errors.length}` : "")
                    );
                    setBulkModal(null);
                  } catch (e) {
                    setNotice(formatWorkerError(e, "Ошибка импорта"));
                  } finally {
                    setBusy(false);
                  }
                }}
                className="px-4 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold"
              >
                Импортировать
              </button>
            </div>
        </Modal>
      )}

      {/* Модал возврата в продажу */}
      {releaseModal && (
        <Modal onClose={() => setReleaseModal(null)} maxWidth="max-w-md">
            <div className="text-sm font-bold text-white">🔓 Вернуть {releaseModal.account.login} в продажу</div>
            <p className="text-xs text-zinc-400">Укажите новый пароль после проверки доступа (или сгенерируйте случайный).</p>
            {releaseModal.account.last_password_error && (
              <div className="text-[11px] text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-xl px-3 py-2">
                ⚠️ Последняя ошибка автосмены: {releaseModal.account.last_password_error}
              </div>
            )}
            <input
              value={releaseModal.newPassword}
              disabled={releaseModal.generatePassword}
              onChange={(e) => setReleaseModal({ ...releaseModal, newPassword: e.target.value })}
              placeholder={releaseModal.generatePassword ? "Будет сгенерирован случайный пароль" : "Новый пароль (необязательно)"}
              className={inputCls}
            />
            <div
              onClick={() => setReleaseModal({ ...releaseModal, generatePassword: !releaseModal.generatePassword })}
              className="flex items-center justify-between gap-2 rounded-xl border border-[#23232A] bg-[#09090B] px-3 py-2 text-xs text-zinc-300 cursor-pointer select-none"
            >
              <span>Сгенерировать случайный пароль</span>
              <Switch
                checked={releaseModal.generatePassword}
                onChange={(v) => setReleaseModal({ ...releaseModal, generatePassword: v })}
              />
            </div>
            <div
              onClick={() => {
                if (releaseModal.account.has_mafile_secrets) {
                  setReleaseModal({ ...releaseModal, changeOnSteam: !releaseModal.changeOnSteam });
                }
              }}
              className={`flex items-center justify-between gap-2 rounded-xl border border-[#23232A] bg-[#09090B] px-3 py-2 text-xs select-none ${
                releaseModal.account.has_mafile_secrets ? "text-cyan-300 cursor-pointer" : "text-zinc-500 opacity-60 cursor-not-allowed"
              }`}
            >
              <span>Сменить пароль реально на самом Steam (через .maFile)</span>
              <Switch
                disabled={!releaseModal.account.has_mafile_secrets}
                checked={Boolean(releaseModal.changeOnSteam)}
                onChange={(v) => setReleaseModal({ ...releaseModal, changeOnSteam: v })}
              />
            </div>
            <div className="flex justify-end gap-2 pt-1">
              <button type="button" onClick={() => setReleaseModal(null)} className="px-3.5 py-2 rounded-xl bg-[#18181B] text-xs text-zinc-300">Отмена</button>
              <button
                type="button"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    const next = await releaseRentSteamAccount(releaseModal.account.id, {
                      new_password: releaseModal.newPassword,
                      generate_password: releaseModal.generatePassword,
                      change_on_steam: Boolean(releaseModal.changeOnSteam),
                    });
                    applyNewState(next, `Аккаунт ${releaseModal.account.login} снова в продаже`);
                    setReleaseModal(null);
                  } catch (e) {
                    setNotice(formatWorkerError(e, "Ошибка возврата"));
                  } finally {
                    setBusy(false);
                  }
                }}
                className="px-4 py-2 rounded-xl bg-[#22C55E] text-[#09090B] text-xs font-semibold"
              >
                {releaseModal.changeOnSteam ? "🔐 Сменить и вернуть" : "Подтвердить и вернуть"}
              </button>
            </div>
        </Modal>
      )}

      {/* Модал ручной выдачи */}
      {manualModal && (
        <Modal onClose={() => setManualModal(null)} maxWidth="max-w-md">
            <div className="text-sm font-bold text-white">Выдать аккаунт вручную</div>
            <label className="text-[11px] text-zinc-400 block">
              Группа лотов
              <select
                value={manualForm.group_id}
                onChange={(e) => {
                  const gid = e.target.value;
                  const g = groupMap[gid];
                  setManualForm({ ...manualForm, group_id: gid, minutes: g?.rent_minutes || 60 });
                }}
                className={`${inputCls} mt-1 [color-scheme:dark]`}
              >
                {groups.map((g) => (<option key={g.id} value={g.id}>{g.name} (свободно: {g.stats?.free || 0})</option>))}
              </select>
            </label>
            <label className="text-[11px] text-zinc-400 block">
              Конкретный Steam-аккаунт (по умолч. авто-свободный из подгруппы)
              <select
                value={manualForm.account_id}
                onChange={(e) => setManualForm({ ...manualForm, account_id: e.target.value })}
                className={`${inputCls} mt-1 [color-scheme:dark]`}
              >
                <option value="">Авто (первый свободный из подгруппы)</option>
                {accounts
                  .filter((a) => a.status === "free" && (!manualForm.group_id || a.group_id === manualForm.group_id))
                  .map((a) => (
                    <option key={a.id} value={a.id}>{a.login} ({a.label || a.login})</option>
                  ))}
              </select>
            </label>
            <div className="grid grid-cols-2 gap-2">
              <label className="text-[11px] text-zinc-400">Ник покупателя<input value={manualForm.buyer} onChange={(e) => setManualForm({ ...manualForm, buyer: e.target.value })} className={`${inputCls} mt-1`} /></label>
              <label className="text-[11px] text-zinc-400">chat_id FunPay<input value={manualForm.chat_id} onChange={(e) => setManualForm({ ...manualForm, chat_id: e.target.value })} className={`${inputCls} mt-1`} /></label>
              <label className="text-[11px] text-zinc-400">ID заказа<input value={manualForm.order_id} onChange={(e) => setManualForm({ ...manualForm, order_id: e.target.value })} className={`${inputCls} mt-1`} /></label>
              <label className="text-[11px] text-zinc-400">Срок (мин.)<input type="number" min={1} value={manualForm.minutes} onChange={(e) => setManualForm({ ...manualForm, minutes: e.target.value === "" ? "" : Number(e.target.value) })} onBlur={(e) => { if (e.target.value === "") setManualForm({ ...manualForm, minutes: 60 }); }} className={`${inputCls} mt-1`} /></label>
            </div>
            <div
              onClick={() => setManualForm({ ...manualForm, notify_chat: !manualForm.notify_chat })}
              className="flex items-center justify-between gap-2 rounded-xl border border-[#23232A] bg-[#09090B] px-3 py-2 text-xs text-zinc-300 cursor-pointer select-none"
            >
              <span>Отправить логин/пароль и инструкцию в чат</span>
              <Switch
                checked={manualForm.notify_chat}
                onChange={(v) => setManualForm({ ...manualForm, notify_chat: v })}
              />
            </div>
            <div className="flex justify-end gap-2 pt-1">
              <button type="button" onClick={() => setManualModal(false)} className="px-3.5 py-2 rounded-xl bg-[#18181B] text-xs text-zinc-300">Отмена</button>
              <button
                type="button"
                disabled={busy || !manualForm.group_id}
                onClick={async () => {
                  setBusy(true);
                  try {
                    applyNewState(await issueManualRentSteam(manualForm), "Аренда выдана");
                    setManualModal(false);
                  } catch (e) {
                    setNotice(formatWorkerError(e, "Не удалось выдать аренду"));
                  } finally {
                    setBusy(false);
                  }
                }}
                className="px-4 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold"
              >
                Выдать
              </button>
            </div>
        </Modal>
      )}

      {/* Модал полного ручного управления арендой */}
      {editModal && (
        <Modal onClose={() => setEditModal(null)} maxWidth="max-w-lg">
          <div className="flex items-center justify-between">
            <div className="text-sm font-bold text-white">
              ✏️ Ручное управление арендой #{editModal.rental.order_id}
            </div>
            <button type="button" onClick={() => setEditModal(null)} className="text-zinc-400 hover:text-white">✕</button>
          </div>

          <div className="grid sm:grid-cols-2 gap-3">
            <div className="text-[11px] text-zinc-400 sm:col-span-2 space-y-1.5">
              <div>Выставить точное оставшееся время (мин., отсчёт обновится с этого момента)</div>
              <input
                type="number"
                min={1}
                value={editModal.remaining_minutes}
                onChange={(e) => setEditModal({ ...editModal, remaining_minutes: e.target.value === "" ? "" : Number(e.target.value) })}
                onBlur={(e) => {
                  if (e.target.value === "") setEditModal({ ...editModal, remaining_minutes: 1 });
                }}
                className={inputCls}
              />
              <div className="flex flex-wrap gap-1">
                {[
                  { label: "30м", m: 30 },
                  { label: "1ч", m: 60 },
                  { label: "2ч", m: 120 },
                  { label: "3ч", m: 180 },
                  { label: "5ч", m: 300 },
                  { label: "12ч", m: 720 },
                  { label: "24ч", m: 1440 },
                ].map((p) => (
                  <button
                    key={p.label}
                    type="button"
                    onClick={() => setEditModal({ ...editModal, remaining_minutes: p.m })}
                    className="px-2 py-0.5 rounded bg-[#18181B] border border-[#27272A] text-[10px] text-zinc-200 hover:border-[#22C55E]"
                  >
                    ={p.label}
                  </button>
                ))}
                {[-30, 30, 60].map((d) => (
                  <button
                    key={d}
                    type="button"
                    onClick={() =>
                      setEditModal((prev) => ({
                        ...prev,
                        remaining_minutes: Math.max(1, (Number(prev.remaining_minutes) || 0) + d),
                      }))
                    }
                    className="px-2 py-0.5 rounded bg-[#18181B] border border-[#27272A] text-[10px] text-cyan-300"
                  >
                    {d > 0 ? `+${d}м` : `${d}м`}
                  </button>
                ))}
              </div>
            </div>
            <label className="text-[11px] text-zinc-400">
              Ник покупателя
              <input value={editModal.buyer} onChange={(e) => setEditModal({ ...editModal, buyer: e.target.value })} className={`${inputCls} mt-1`} />
            </label>
            <label className="text-[11px] text-zinc-400">
              chat_id FunPay
              <input value={editModal.chat_id} onChange={(e) => setEditModal({ ...editModal, chat_id: e.target.value })} className={`${inputCls} mt-1`} />
            </label>
            <label className="text-[11px] text-zinc-400 sm:col-span-2">
              Заменить Steam-аккаунт (старый освободится, новый уйдёт покупателю)
              <select
                value={editModal.account_id}
                onChange={(e) => setEditModal({ ...editModal, account_id: e.target.value })}
                className={`${inputCls} mt-1 [color-scheme:dark]`}
              >
                <option value={editModal.rental.account_id}>Текущий: {editModal.rental.login}</option>
                {accounts
                  .filter((a) => a.status === "free" && a.id !== editModal.rental.account_id)
                  .map((a) => (
                    <option key={a.id} value={a.id}>{a.login} ({groupMap[a.group_id]?.name || "без группы"})</option>
                  ))}
              </select>
            </label>
          </div>

          <div
            onClick={() => setEditModal({ ...editModal, notify_chat: !editModal.notify_chat })}
            className="flex items-center justify-between gap-2 rounded-xl border border-[#23232A] bg-[#09090B] px-3 py-2 text-xs text-zinc-300 cursor-pointer select-none"
          >
            <span>Уведомить покупателя в чате об изменениях</span>
            <Switch
              checked={editModal.notify_chat}
              onChange={(v) => setEditModal({ ...editModal, notify_chat: v })}
            />
          </div>

          <div className="flex flex-wrap gap-2 pt-1">
            <button
              type="button"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                try {
                  const next = await resetRentSteamRental(editModal.rental.id, null, editModal.notify_chat);
                  handleResetResultFeedback(next, editModal.rental, editModal.notify_chat);
                  setEditModal(null);
                } catch (e) {
                  reportRentalError(editModal.rental.id, e, "Ошибка сброса");
                } finally {
                  setBusy(false);
                }
              }}
              className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-sky-500/40 text-xs text-sky-300"
            >
              🔄 Начать заново
            </button>
            {!editModal.rental.review_bonus_granted && (
              <button
                type="button"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    const next = await grantRentSteamReviewBonus(editModal.rental.id, {
                      add_minutes: Number(cfg.review_bonus_minutes || 60),
                      rating: 5,
                      notify_chat: editModal.notify_chat,
                    });
                    applyNewState(next, "Бонус за отзыв начислен", "success", editModal.rental.id);
                    setEditModal(null);
                  } catch (e) {
                    reportRentalError(editModal.rental.id, e, "Не удалось начислить бонус");
                  } finally {
                    setBusy(false);
                  }
                }}
                className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-amber-500/40 text-xs text-amber-300"
              >
                ⭐ +Бонус за отзыв
              </button>
            )}
            <button
              type="button"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                try {
                  const next = await editRentSteamRental(editModal.rental.id, {
                    remaining_minutes: editModal.remaining_minutes,
                    buyer: editModal.buyer,
                    chat_id: editModal.chat_id,
                    account_id: editModal.account_id,
                    notify_chat: editModal.notify_chat,
                  });
                  applyNewState(next, `Изменения по #${editModal.rental.order_id} сохранены`, "success", editModal.rental.id);
                  setEditModal(null);
                } catch (e) {
                  reportRentalError(editModal.rental.id, e, "Ошибка сохранения");
                } finally {
                  setBusy(false);
                }
              }}
              className="ml-auto px-4 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold"
            >
              💾 Применить
            </button>
          </div>

          <div className="border-t border-[#1F1F24] pt-3 space-y-2">
            <div className="text-[11px] font-medium text-zinc-300">💬 Написать своё сообщение покупателю в чат FunPay:</div>
            <div className="flex gap-2">
              <input
                value={editModal.custom_msg}
                onChange={(e) => setEditModal({ ...editModal, custom_msg: e.target.value })}
                placeholder="Текст сообщения покупателю..."
                className={inputCls}
              />
              <button
                type="button"
                disabled={busy || !editModal.custom_msg.trim()}
                onClick={async () => {
                  setBusy(true);
                  try {
                    const res = await sendCustomRentSteamMessage(editModal.rental.id, editModal.custom_msg);
                    applyNewState(
                      res.state,
                      res.ok ? "Сообщение отправлено в чат" : "Сообщение не отправлено",
                      res.ok ? "success" : "warn",
                      editModal.rental.id
                    );
                    setEditModal((prev) => ({ ...prev, custom_msg: "" }));
                  } catch (e) {
                    reportRentalError(editModal.rental.id, e, "Ошибка отправки сообщения");
                  } finally {
                    setBusy(false);
                  }
                }}
                className="px-3.5 py-2 rounded-xl bg-[#22C55E] text-[#09090B] text-xs font-semibold shrink-0 disabled:opacity-40"
              >
                Отправить
              </button>
            </div>
          </div>
        </Modal>
      )}

      {/* Модал перезапуска выдачи заново */}
      {resetModal && (() => {
        const rr = resetModal.rental;
        const grpObj = groupMap[rr.group_id];
        const freeSameGroup = accounts.filter(
          (a) => a.status === "free" && a.id !== rr.account_id && a.group_id === rr.group_id
        );
        const freeOther = accounts.filter(
          (a) => a.status === "free" && a.id !== rr.account_id && a.group_id !== rr.group_id
        );
        const freeChoices = [...freeSameGroup, ...freeOther];
        const plannedMin = Number(rr.planned_minutes || grpObj?.rent_minutes || 60);
        return (
          <Modal onClose={() => !busy && setResetModal(null)} maxWidth="max-w-md">
            <div className="flex items-center justify-between">
              <div className="text-sm font-bold text-white">
                🔄 Начать выдачу заново — #{rr.order_id || "MANUAL"}
              </div>
              <button type="button" disabled={busy} onClick={() => setResetModal(null)} className="text-zinc-400 hover:text-white">
                ✕
              </button>
            </div>
            <div className="bg-[#09090B] border border-[#23232A] rounded-xl p-3 text-xs text-zinc-300 space-y-1">
              <div>• Таймер аренды обнулится и запустится заново на <b className="text-white">{plannedMin} мин.</b></div>
              <div>• Счётчики кодов Guard, продлений, бонуса и напоминаний сбросятся.</div>
              <div>• Статус заказа вернётся в <b className="text-[#22C55E]">«Активна»</b>.</div>
            </div>
            <div className="space-y-2 text-xs">
              <div className="text-[11px] text-zinc-400">Какой Steam-аккаунт использовать:</div>
              <button
                type="button"
                onClick={() => setResetModal({ ...resetModal, accountMode: "keep", accountId: "" })}
                className={`w-full flex items-center justify-between gap-2 rounded-xl border px-3 py-2 text-left transition ${
                  resetModal.accountMode === "keep"
                    ? "border-cyan-400/60 bg-cyan-500/10 text-white"
                    : "border-[#23232A] bg-[#09090B] text-zinc-300 hover:border-zinc-700"
                }`}
              >
                <span>Оставить текущий ({rr.login || "автоподбор свободного"})</span>
                {resetModal.accountMode === "keep" && (
                  <span className="px-2 py-0.5 rounded-full text-[10px] bg-cyan-500/20 text-cyan-200 border border-cyan-400/40 shrink-0">
                    ✓ Выбран
                  </span>
                )}
              </button>
              {freeSameGroup.length > 0 && (
                <button
                  type="button"
                  onClick={() => setResetModal({ ...resetModal, accountMode: "auto_new", accountId: "" })}
                  className={`w-full flex items-center justify-between gap-2 rounded-xl border px-3 py-2 text-left transition ${
                    resetModal.accountMode === "auto_new"
                      ? "border-cyan-400/60 bg-cyan-500/10 text-white"
                      : "border-[#23232A] bg-[#09090B] text-zinc-300 hover:border-zinc-700"
                  }`}
                >
                  <span>Выдать другой свободный из «{rr.group_name || "группы"}»</span>
                  {resetModal.accountMode === "auto_new" && (
                    <span className="px-2 py-0.5 rounded-full text-[10px] bg-cyan-500/20 text-cyan-200 border border-cyan-400/40 shrink-0">
                      ✓ Выбран
                    </span>
                  )}
                </button>
              )}
              {freeChoices.length > 0 && (
                <div className="space-y-1.5">
                  <button
                    type="button"
                    onClick={() =>
                      setResetModal({
                        ...resetModal,
                        accountMode: "pick",
                        accountId: resetModal.accountId || freeChoices[0]?.id || "",
                      })
                    }
                    className={`w-full flex items-center justify-between gap-2 rounded-xl border px-3 py-2 text-left transition ${
                      resetModal.accountMode === "pick"
                        ? "border-cyan-400/60 bg-cyan-500/10 text-white"
                        : "border-[#23232A] bg-[#09090B] text-zinc-300 hover:border-zinc-700"
                    }`}
                  >
                    <span>Выбрать конкретный свободный аккаунт</span>
                    {resetModal.accountMode === "pick" && (
                      <span className="px-2 py-0.5 rounded-full text-[10px] bg-cyan-500/20 text-cyan-200 border border-cyan-400/40 shrink-0">
                        ✓ Выбран
                      </span>
                    )}
                  </button>
                  {resetModal.accountMode === "pick" && (
                    <select
                      value={resetModal.accountId}
                      onChange={(e) => setResetModal({ ...resetModal, accountId: e.target.value })}
                      className={`${inputCls} [color-scheme:dark]`}
                    >
                      {freeChoices.map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.login} ({groupMap[a.group_id]?.name || "без группы"})
                        </option>
                      ))}
                    </select>
                  )}
                </div>
              )}
            </div>
            <div
              onClick={() => setResetModal({ ...resetModal, notifyChat: !resetModal.notifyChat })}
              className="flex items-center justify-between gap-2 rounded-xl border border-[#23232A] bg-[#09090B] px-3 py-2 text-xs text-zinc-300 cursor-pointer select-none"
            >
              <span>Отправить логин, пароль и инструкцию покупателю в чат FunPay</span>
              <Switch
                checked={resetModal.notifyChat}
                onChange={(v) => setResetModal({ ...resetModal, notifyChat: v })}
              />
            </div>
            {resetError && (
              <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
                {resetError}
              </div>
            )}
            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                disabled={busy}
                onClick={() => setResetModal(null)}
                className="px-3.5 py-2 rounded-xl bg-[#18181B] text-xs text-zinc-300"
              >
                Отмена
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  setResetError("");
                  try {
                    const next = await resetRentSteamRental(rr.id, null, resetModal.notifyChat, {
                      newAccount: resetModal.accountMode === "auto_new",
                      accountId: resetModal.accountMode === "pick" ? resetModal.accountId : "",
                    });
                    handleResetResultFeedback(next, rr, resetModal.notifyChat);
                    setResetModal(null);
                  } catch (e) {
                    const msg = reportRentalError(rr.id, e, "Ошибка перезапуска выдачи");
                    setResetError(msg);
                  } finally {
                    setBusy(false);
                  }
                }}
                className="px-4 py-2 rounded-xl bg-sky-400 text-[#09090B] text-xs font-semibold hover:brightness-110 disabled:opacity-50"
              >
                {busy ? "Перезапуск..." : "🔄 Перезапустить выдачу"}
              </button>
            </div>
          </Modal>
        );
      })()}

      {/* Модал актуальных данных аккаунта Steam */}
      {accInfoModalId && (() => {
        const acc = accounts.find((a) => a.id === accInfoModalId);
        if (!acc) return null;
        const grp = groupMap[acc.group_id];
        const liveGuard = getLiveGuard(acc);
        const pwdShown = Boolean(showPwdMap[acc.id]);
        const activeLeftSec =
          acc.status === "rented" && Number(acc.active_expires_at || 0) > 0
            ? Math.max(0, Number(acc.active_expires_at) - nowSec)
            : 0;
        const stLabel =
          acc.status === "free"
            ? "Свободен"
            : acc.status === "rented"
            ? `В аренде (${acc.active_buyer || "покупатель"})`
            : acc.status === "check_needed"
            ? "Нужна проверка"
            : "Отключён";
        const fullCredsText =
          `Логин: ${acc.login || "-"}\n` +
          `Пароль: ${acc.password || "-"}\n` +
          (liveGuard.code ? `Steam Guard: ${liveGuard.code} (~${liveGuard.ttl}с)\n` : "") +
          (acc.steam_id ? `SteamID64: ${acc.steam_id}\n` : "");
        return (
          <Modal title={`📋 Актуальные данные: ${acc.label || acc.login}`} onClose={() => setAccInfoModalId("")}>
            <div className="space-y-3 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="px-2 py-0.5 rounded-full text-[11px] bg-[#18181D] border border-[#27272A] text-white">
                    {stLabel}
                  </span>
                  <span className="px-2 py-0.5 rounded-full text-[11px] bg-cyan-500/10 border border-cyan-500/30 text-cyan-300">
                    {grp ? grp.name : "Без группы"}
                  </span>
                  {acc.password_changing && (
                    <span className="px-2 py-0.5 rounded-full text-[11px] bg-amber-500/15 border border-amber-500/30 text-amber-300 animate-pulse">
                      🔐 Идёт смена пароля...
                    </span>
                  )}
                </div>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => load(true)}
                  className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-zinc-200 hover:border-[#22C55E]/50"
                >
                  🔄 Обновить
                </button>
              </div>

              <div className="bg-[#09090B] border border-[#23232A] rounded-xl p-3 space-y-2.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-zinc-400">Логин Steam</span>
                  <div className="flex items-center gap-2">
                    <code className="text-white font-mono text-sm select-all">{acc.login || "—"}</code>
                    <button
                      type="button"
                      onClick={() => {
                        navigator.clipboard?.writeText(String(acc.login || ""));
                        setBanner(`Логин ${acc.login} скопирован`, "success");
                      }}
                      className="px-2 py-0.5 rounded bg-[#18181B] border border-[#27272A] text-[11px] text-zinc-300 hover:text-white"
                    >
                      Коп.
                    </button>
                  </div>
                </div>

                <div className="flex items-center justify-between gap-2 border-t border-[#18181F] pt-2">
                  <span className="text-zinc-400">Актуальный пароль</span>
                  <div className="flex items-center gap-2">
                    <code className="text-[#22C55E] font-mono text-sm select-all">
                      {pwdShown ? acc.password || "—" : "••••••••••••"}
                    </code>
                    <button
                      type="button"
                      onClick={() => setShowPwdMap((m) => ({ ...m, [acc.id]: !m[acc.id] }))}
                      className="px-2 py-0.5 rounded bg-[#18181B] border border-[#27272A] text-[11px] text-zinc-300 hover:text-white"
                    >
                      {pwdShown ? "Скрыть" : "Показать"}
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        navigator.clipboard?.writeText(String(acc.password || ""));
                        setBanner(`Пароль от ${acc.login} скопирован`, "success");
                      }}
                      className="px-2 py-0.5 rounded bg-[#18181B] border border-[#27272A] text-[11px] text-cyan-300 hover:border-cyan-400/50"
                    >
                      Коп.
                    </button>
                  </div>
                </div>

                <div className="flex items-center justify-between gap-2 border-t border-[#18181F] pt-2">
                  <span className="text-zinc-400">Steam Guard (live)</span>
                  {liveGuard.code ? (
                    <div className="flex items-center gap-2">
                      <code className="text-cyan-300 font-mono text-base font-bold tracking-wider select-all">
                        {liveGuard.code}
                      </code>
                      <span className="text-[11px] text-zinc-400 font-mono w-8 text-right">{liveGuard.ttl}с</span>
                      <button
                        type="button"
                        onClick={() => {
                          navigator.clipboard?.writeText(liveGuard.code);
                          setBanner(`Код Guard ${liveGuard.code} скопирован`, "success");
                        }}
                        className="px-2 py-0.5 rounded bg-[#18181B] border border-[#27272A] text-[11px] text-cyan-300 hover:border-cyan-400/50"
                      >
                        Коп.
                      </button>
                    </div>
                  ) : (
                    <span className="text-zinc-500">Нет shared_secret (.maFile)</span>
                  )}
                </div>

                {liveGuard.code && (
                  <div className="h-1 bg-zinc-800 rounded-full overflow-hidden">
                    <div className="h-full bg-cyan-400 transition-all" style={{ width: `${liveGuard.pct}%` }} />
                  </div>
                )}
              </div>

              <div className="bg-[#09090B] border border-[#23232A] rounded-xl p-3 grid grid-cols-2 gap-2 text-[11px]">
                <div>
                  <div className="text-zinc-500">SteamID64</div>
                  <div className="text-zinc-200 font-mono select-all">{acc.steam_id || "Не указан"}</div>
                </div>
                <div>
                  <div className="text-zinc-500">Секреты .maFile</div>
                  <div className={acc.has_mafile_secrets ? "text-[#22C55E]" : "text-amber-300"}>
                    {acc.has_mafile_secrets
                      ? "shared + identity (OK)"
                      : acc.shared_secret
                      ? "Только shared_secret"
                      : "Отсутствуют"}
                  </div>
                </div>
                <div>
                  <div className="text-zinc-500">Последняя смена пароля</div>
                  <div className="text-zinc-200">
                    {acc.last_password_change_at ? formatTs(acc.last_password_change_at) : "Не выполнялась"}
                  </div>
                </div>
                <div>
                  <div className="text-zinc-500">Аренды / Последний</div>
                  <div className="text-zinc-200">
                    {acc.total_rents || 0} шт.{acc.last_buyer ? ` · ${acc.last_buyer}` : ""}
                  </div>
                </div>
                {acc.status === "rented" && Number(acc.active_expires_at || 0) > 0 && (
                  <div className="col-span-2 pt-1 border-t border-[#18181F]">
                    <span className="text-zinc-500">Текущая аренда до: </span>
                    <span className="text-cyan-300 font-mono">
                      {formatTs(acc.active_expires_at)} (осталось {formatLeft(activeLeftSec)})
                    </span>
                  </div>
                )}
              </div>

              {acc.last_password_error && (
                <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
                  ⚠️ Последняя ошибка смены пароля: {acc.last_password_error}
                </div>
              )}

              <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => {
                    navigator.clipboard?.writeText(fullCredsText.trim());
                    setBanner(`Все данные ${acc.login} скопированы`, "success");
                  }}
                  className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-white hover:border-[#22C55E]/50"
                >
                  📋 Скопировать всё
                </button>
                {acc.status !== "rented" && acc.has_mafile_secrets && (
                  <button
                    type="button"
                    disabled={busy || acc.password_changing}
                    onClick={async () => {
                      setBusy(true);
                      setBanner(`Меняем пароль Steam для ${acc.login}...`, "info");
                      try {
                        const next = await changeRentSteamPassword(acc.id, {
                          generate_password: true,
                          return_to_sale: acc.status === "check_needed" ? true : null,
                        });
                        applyNewState(next, `🔐 Пароль Steam для ${acc.login} обновлён!`);
                      } catch (e) {
                        setBanner(formatWorkerError(e, "Не удалось сменить пароль Steam"), "error");
                      } finally {
                        setBusy(false);
                      }
                    }}
                    className="px-3 py-1.5 rounded-xl bg-cyan-500/15 border border-cyan-500/40 text-xs text-cyan-300 hover:bg-cyan-500/25 disabled:opacity-40"
                  >
                    🔐 Сменить пароль в Steam
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => setAccInfoModalId("")}
                  className="px-3.5 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold"
                >
                  Закрыть
                </button>
              </div>
            </div>
          </Modal>
        );
      })()}
    </div>
  );
}

class RentSteamErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  render() {
    if (this.state.error) {
      return (
        <div className="bg-[#111114] border border-rose-500/40 rounded-2xl p-6 space-y-3 text-xs text-zinc-200">
          <div className="text-sm font-bold text-rose-300">Ошибка отображения вкладки RentSteam</div>
          <div className="font-mono text-[11px] text-zinc-400 bg-[#09090B] border border-[#23232A] rounded-xl p-3 break-all">
            {String(this.state.error?.message || this.state.error)}
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => this.setState({ error: null })}
              className="px-3.5 py-2 rounded-xl bg-white text-[#09090B] font-semibold"
            >
              Перезагрузить плагин
            </button>
            {this.props.onBack && (
              <button
                type="button"
                onClick={this.props.onBack}
                className="px-3.5 py-2 rounded-xl bg-[#18181D] border border-[#27272A] text-zinc-200"
              >
                Назад
              </button>
            )}
          </div>
        </div>
      );
    }
    return <RentSteamViewInner {...this.props} />;
  }
}

export default RentSteamErrorBoundary;

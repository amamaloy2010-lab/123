import { useEffect, useMemo, useRef, useState } from "react";
import {
  createRentSteamAccount,
  createRentSteamGroup,
  deleteRentSteamAccount,
  deleteRentSteamGroup,
  extendRentSteamRental,
  fetchRentSteamState,
  finishRentSteamRental,
  issueManualRentSteam,
  parseRentSteamMaFile,
  releaseRentSteamAccount,
  sendRentSteamRentalCode,
  simulateRentSteamCommand,
  updateRentSteamAccount,
  updateRentSteamConfig,
  updateRentSteamGroup,
} from "../../api/pluginsApi";
import { formatWorkerError } from "../../api/workerApi";

const TABS = [
  { id: "rentals", label: "Аренды", icon: "⏱" },
  { id: "groups", label: "Группы лотов", icon: "📦" },
  { id: "accounts", label: "Steam-аккаунты", icon: "🎮" },
  { id: "settings", label: "Настройки и шаблоны", icon: "⚙" },
  { id: "logs", label: "Логи и тест", icon: "📜" },
  { id: "docs", label: "Инструкция", icon: "📖" },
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

const TEMPLATE_LABELS = [
  { key: "delivered", title: "Выдача аккаунта после оплаты", vars: "$order_id, $group_name, $login, $password, $expires_at, $remaining, $cmd_prefix" },
  { key: "extended", title: "Продление аренды", vars: "$order_id, $login, $added_time, $expires_at, $remaining, $cmd_prefix" },
  { key: "guard_code", title: "Выдача кода Steam Guard (!код)", vars: "$login, $guard_code, $code_ttl, $remaining" },
  { key: "multi_guard_prompt", title: "Выбор аккаунта при нескольких арендах", vars: "$active_count, $accounts_numbered, $cmd_prefix, $example_login" },
  { key: "status_info", title: "Ответ на !время / !статус", vars: "$active_count, $accounts_numbered, $cmd_prefix" },
  { key: "account_info", title: "Ответ на !аккаунты / !данные", vars: "$active_count, $accounts_credentials, $cmd_prefix" },
  { key: "expiring_soon", title: "Предупреждение до окончания аренды", vars: "$login, $remaining, $expires_at" },
  { key: "expired", title: "Уведомление об окончании срока", vars: "$login, $order_id, $group_name" },
  { key: "no_free_accounts", title: "Когда нет свободных аккаунтов", vars: "$order_id, $group_name" },
];

export default function RentSteamView({ onBack, onPluginToggled } = {}) {
  const [tab, setTab] = useState("rentals");
  const [state, setState] = useState(null);
  const [draftCfg, setDraftCfg] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [nowSec, setNowSec] = useState(() => Math.floor(Date.now() / 1000));

  // Группы
  const [grpModal, setGrpModal] = useState(null); // null | {id?, name, rent_minutes, ...}
  const [lotSearch, setLotSearch] = useState("");

  // Аккаунты
  const [accFilterGroup, setAccFilterGroup] = useState("all");
  const [accFilterStatus, setAccFilterStatus] = useState("all");
  const [accModal, setAccModal] = useState(null);
  const [showPwdMap, setShowPwdMap] = useState({});
  const [releaseModal, setReleaseModal] = useState(null); // {account, newPassword, generatePassword}
  const maFileInputRef = useRef(null);

  // Ручная выдача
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

  // Симулятор команд
  const [simText, setSimText] = useState("!код");
  const [simBuyer, setSimBuyer] = useState("");
  const [simChatId, setSimChatId] = useState("");
  const [simResult, setSimResult] = useState(null);

  const load = async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const data = await fetchRentSteamState();
      setState(data);
      setDraftCfg((prev) => (silent && prev ? prev : JSON.parse(JSON.stringify(data.config || {}))));
    } catch (e) {
      setNotice(formatWorkerError(e, "Не удалось загрузить RentSteam"));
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
    const t = setInterval(() => setNowSec(Math.floor(Date.now() / 1000)), 1000);
    return () => clearInterval(t);
  }, []);

  const cfg = draftCfg || state?.config || {};
  const enabled = Boolean(state?.config?.enabled ?? cfg.enabled);
  const groups = state?.groups || [];
  const accounts = state?.accounts || [];
  const rentals = state?.rentals || [];
  const availableLots = state?.available_lots || [];
  const stats = state?.stats || {};

  const applyNewState = (next, msg = "") => {
    if (next) {
      setState(next);
      setDraftCfg(JSON.parse(JSON.stringify(next.config || {})));
      if (typeof next?.config?.enabled === "boolean") {
        onPluginToggled?.(next.config.enabled);
      }
    }
    if (msg) setNotice(msg);
  };

  const saveConfig = async (patch, okMsg = "Настройки сохранены") => {
    setBusy(true);
    setNotice("");
    try {
      const next = await updateRentSteamConfig(patch || cfg);
      applyNewState(next, okMsg);
    } catch (e) {
      setNotice(formatWorkerError(e, "Не удалось сохранить настройки"));
    } finally {
      setBusy(false);
    }
  };

  const handleMaFileUpload = async (e) => {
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
      }));
      setNotice(`Файл .maFile распознан (${parsed.login || "shared_secret загружен"})`);
    } catch (err) {
      setNotice(formatWorkerError(err, "Не удалось прочитать .maFile"));
    }
  };

  const activeRentals = useMemo(
    () => rentals.filter((r) => r.status === "active" && Number(r.expires_at || 0) > nowSec),
    [rentals, nowSec]
  );
  const historyRentals = useMemo(
    () => rentals.filter((r) => r.status !== "active" || Number(r.expires_at || 0) <= nowSec),
    [rentals, nowSec]
  );

  const filteredAccounts = useMemo(() => {
    return accounts.filter((a) => {
      if (accFilterGroup !== "all" && a.group_id !== accFilterGroup) return false;
      if (accFilterStatus !== "all" && a.status !== accFilterStatus) return false;
      return true;
    });
  }, [accounts, accFilterGroup, accFilterStatus]);

  const groupMap = useMemo(() => Object.fromEntries(groups.map((g) => [g.id, g])), [groups]);

  const renderTab = () => {
    if (tab === "rentals") {
      return (
        <div className="space-y-4">
          <div className={`${cardCls} space-y-3`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-semibold text-white">Активные аренды ({activeRentals.length})</h3>
                <p className="text-[11px] text-zinc-400">
                  Обратный отсчёт в реальном времени. Покупатель может запрашивать код через <code className="text-emerald-300">{cfg.command_prefix || "!"}код</code> в чате заказа.
                </p>
              </div>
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
                className="px-3.5 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 transition"
              >
                + Выдать вручную
              </button>
            </div>

            {activeRentals.length === 0 ? (
              <div className="py-8 text-center text-xs text-zinc-500 border border-dashed border-[#23232A] rounded-xl">
                Сейчас нет активных аренд. Оплаченные заказы привязанных лотов появятся здесь автоматически.
              </div>
            ) : (
              <div className="space-y-2.5">
                {activeRentals.map((r) => {
                  const leftSec = Math.max(0, Number(r.expires_at || 0) - nowSec);
                  return (
                    <div key={r.id} className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3.5 flex flex-wrap items-center justify-between gap-3">
                      <div className="space-y-1 min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-xs font-bold text-white">{r.login}</span>
                          <span className="px-2 py-0.5 rounded-full text-[10px] bg-cyan-500/15 text-cyan-300 border border-cyan-500/30">
                            {r.group_name}
                          </span>
                          <span className="text-[11px] text-zinc-400">
                            Покупатель: <b className="text-zinc-200">{r.buyer}</b> • #{r.order_id}
                          </span>
                        </div>
                        <div className="flex flex-wrap items-center gap-3 text-[11px] text-zinc-400">
                          <span>
                            Осталось: <b className="text-[#22C55E] font-mono">{formatLeft(leftSec)}</b> (до {formatTs(r.expires_at)})
                          </span>
                          <span>Кодов выдано: {r.codes_issued || 0}{r.max_codes ? ` / ${r.max_codes}` : ""}</span>
                          {r.chat_id && <span>Чат #{r.chat_id}</span>}
                        </div>
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <button
                          type="button"
                          disabled={busy || !r.chat_id}
                          onClick={async () => {
                            setBusy(true);
                            try {
                              const res = await sendRentSteamRentalCode(r.id);
                              applyNewState(res.state, `Код ${res.code} отправлен в чат #${r.chat_id}`);
                            } catch (e) {
                              setNotice(formatWorkerError(e, "Ошибка отправки кода"));
                            } finally {
                              setBusy(false);
                            }
                          }}
                          className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-cyan-300 hover:border-cyan-400/50 disabled:opacity-40"
                        >
                          🔐 Отправить код
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={async () => {
                            setBusy(true);
                            try {
                              const next = await extendRentSteamRental(r.id, 60, true);
                              applyNewState(next, `Аренда ${r.login} продлена на +60 мин.`);
                            } catch (e) {
                              setNotice(formatWorkerError(e, "Ошибка продления"));
                            } finally {
                              setBusy(false);
                            }
                          }}
                          className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-[#22C55E] hover:border-[#22C55E]/50"
                        >
                          +1 час
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={async () => {
                            setBusy(true);
                            try {
                              const next = await finishRentSteamRental(r.id, true);
                              applyNewState(next, `Аренда ${r.login} завершена`);
                            } catch (e) {
                              setNotice(formatWorkerError(e, "Ошибка завершения"));
                            } finally {
                              setBusy(false);
                            }
                          }}
                          className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-rose-400 hover:border-rose-500/50"
                        >
                          ⏹ Завершить
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          <div className={`${cardCls} space-y-2.5`}>
            <h3 className="text-sm font-semibold text-white">История аренд ({historyRentals.length})</h3>
            {historyRentals.length === 0 ? (
              <div className="text-xs text-zinc-500">История пока пуста</div>
            ) : (
              <div className="max-h-72 overflow-y-auto divide-y divide-[#1A1A20]">
                {historyRentals.slice(0, 50).map((r) => (
                  <div key={r.id} className="py-2 flex flex-wrap items-center justify-between gap-2 text-[11px]">
                    <div className="text-zinc-300">
                      <b>{r.login}</b> • {r.buyer} (#{r.order_id}) • <span className="text-zinc-500">{r.group_name}</span>
                    </div>
                    <div className="flex items-center gap-2 text-zinc-400">
                      <span>кодов: {r.codes_issued || 0}</span>
                      <span>до {formatTs(r.expires_at)}</span>
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] border ${
                          r.status === "cancelled"
                            ? "text-rose-300 border-rose-500/30 bg-rose-500/10"
                            : r.status === "finished"
                            ? "text-[#22C55E] border-[#22C55E]/30 bg-[#22C55E]/10"
                            : "text-amber-300 border-amber-500/30 bg-amber-500/10"
                        }`}
                      >
                        {r.status === "cancelled" ? "Возврат" : r.status === "finished" ? "Возвращён" : "Истекла"}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      );
    }

    if (tab === "groups") {
      return (
        <div className={`${cardCls} space-y-4`}>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-semibold text-white">Группы лотов (Тарифы аренды)</h3>
              <p className="text-[11px] text-zinc-400">
                Создайте группу лотов (например «CS2 Prime 1ч»), привяжите к ней лоты FunPay, затем добавьте аккаунты в эту группу.
              </p>
            </div>
            <button
              type="button"
              onClick={() => {
                setLotSearch("");
                setGrpModal({
                  name: "",
                  rent_minutes: 60,
                  max_codes_per_rent: 0,
                  lot_ids: [],
                  lot_keywords: "",
                  auto_hide_empty: false,
                  notes: "",
                });
              }}
              className="px-3.5 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 transition"
            >
              + Создать группу лотов
            </button>
          </div>

          {groups.length === 0 ? (
            <div className="py-10 text-center text-xs text-zinc-500 border border-dashed border-[#23232A] rounded-xl">
              Групп лотов пока нет. Нажмите «+ Создать группу лотов», укажите срок аренды и привяжите лоты FunPay.
            </div>
          ) : (
            <div className="grid md:grid-cols-2 gap-3">
              {groups.map((g) => {
                const st = g.stats || {};
                const lots = g.lot_ids || [];
                return (
                  <div key={g.id} className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-4 space-y-3">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="text-sm font-bold text-white">{g.name}</div>
                        <div className="text-[11px] text-zinc-400 mt-0.5">
                          Срок: <b className="text-zinc-200">{g.rent_minutes} мин.</b> • Лимит кодов:{" "}
                          <b className="text-zinc-200">{g.max_codes_per_rent ? g.max_codes_per_rent : "безлимит"}</b>
                        </div>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => {
                            setLotSearch("");
                            setGrpModal(JSON.parse(JSON.stringify(g)));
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
                              applyNewState(next, `Группа «${g.name}» удалена`);
                            } catch (e) {
                              setNotice(formatWorkerError(e, "Ошибка удаления группы"));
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
                          Авто-скрытие лотов при 0
                        </span>
                      )}
                    </div>

                    <div className="text-[11px] text-zinc-400 space-y-1">
                      <div>
                        Привязанные лоты ({lots.length}):{" "}
                        {lots.length > 0 ? (
                          <span className="text-zinc-200">
                            {lots.map((l) => l.title || `#${l.id}`).join(", ")}
                          </span>
                        ) : (
                          <span className="text-zinc-500">не выбраны</span>
                        )}
                      </div>
                      {g.lot_keywords && (
                        <div>
                          Ключевые слова: <code className="text-cyan-300">{g.lot_keywords}</code>
                        </div>
                      )}
                    </div>

                    <button
                      type="button"
                      onClick={() => {
                        setAccModal({
                          group_id: g.id,
                          label: "",
                          login: "",
                          password: "",
                          shared_secret: "",
                          identity_secret: "",
                          steam_id: "",
                          mafile_json: "",
                          status: "free",
                        });
                      }}
                      className="w-full py-1.5 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-[#22C55E] hover:border-[#22C55E]/50"
                    >
                      + Добавить Steam-аккаунт в эту группу
                    </button>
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
                Добавляйте аккаунты с .maFile / shared_secret и привязывайте к группе лотов. Живые коды обновляются автоматически.
              </p>
            </div>
            <button
              type="button"
              onClick={() =>
                setAccModal({
                  group_id: groups[0]?.id || "",
                  label: "",
                  login: "",
                  password: "",
                  shared_secret: "",
                  identity_secret: "",
                  steam_id: "",
                  mafile_json: "",
                  status: "free",
                })
              }
              className="px-3.5 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 transition"
            >
              + Добавить аккаунт
            </button>
          </div>

          <div className="flex flex-wrap gap-2">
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
              Аккаунтов пока нет. Добавьте Steam-аккаунт и выберите для него группу лотов.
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
                    ? "Нужна проверка доступа"
                    : "Отключён";
                return (
                  <div key={acc.id} className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-4 space-y-2.5">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="text-sm font-bold text-white truncate">{acc.label || acc.login}</span>
                          <span className={`px-2 py-0.5 rounded-full text-[10px] border shrink-0 ${stBadge}`}>
                            {stText}
                          </span>
                        </div>
                        <div className="text-[11px] text-zinc-400 mt-0.5">
                          Логин: <code className="text-zinc-200">{acc.login}</code> • Группа:{" "}
                          <span className={grp ? "text-cyan-300" : "text-rose-400"}>
                            {grp ? grp.name : "Не привязан"}
                          </span>
                        </div>
                      </div>
                      <div className="text-right shrink-0">
                        {acc.guard_code ? (
                          <button
                            type="button"
                            title="Нажмите, чтобы скопировать код Steam Guard"
                            onClick={() => {
                              navigator.clipboard?.writeText(acc.guard_code);
                              setNotice(`Код ${acc.guard_code} скопирован`);
                            }}
                            className="px-2.5 py-1 rounded-lg bg-[#18181D] border border-cyan-500/30 font-mono text-sm font-bold text-cyan-300 hover:border-cyan-400"
                          >
                            {acc.guard_code} <span className="text-[10px] text-zinc-400">{acc.guard_ttl}с</span>
                          </button>
                        ) : (
                          <span className="text-[10px] text-zinc-500">Нет maFile</span>
                        )}
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] bg-[#09090B] border border-[#1A1A20] rounded-lg px-2.5 py-1.5">
                      <div className="text-zinc-400">
                        Пароль:{" "}
                        <code className="text-zinc-200">{pwdShown ? acc.password : "••••••••••"}</code>
                      </div>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => setShowPwdMap((m) => ({ ...m, [acc.id]: !m[acc.id] }))}
                          className="text-zinc-400 hover:text-white"
                        >
                          {pwdShown ? "Скрыть" : "Показать"}
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            navigator.clipboard?.writeText(`${acc.login}:${acc.password}`);
                            setNotice(`Скопировано: ${acc.login}`);
                          }}
                          className="text-cyan-300 hover:underline"
                        >
                          Копировать
                        </button>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                      <div className="text-[10px] text-zinc-500">Аренд: {acc.total_rents || 0}</div>
                      <div className="flex flex-wrap gap-1.5">
                        {acc.status === "check_needed" && (
                          <button
                            type="button"
                            onClick={() =>
                              setReleaseModal({ account: acc, newPassword: "", generatePassword: false })
                            }
                            className="px-2.5 py-1 rounded-lg bg-[#22C55E]/15 border border-[#22C55E]/40 text-[11px] font-medium text-[#22C55E] hover:bg-[#22C55E]/25"
                          >
                            🔓 Вернуть в продажу
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => setAccModal({ ...acc, mafile_json: "" })}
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
                              setNotice(formatWorkerError(e, "Не удалось удалить аккаунт"));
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

    if (tab === "settings") {
      const tpls = cfg.templates || {};
      const setCfgField = (k, v) => setDraftCfg((prev) => ({ ...(prev || cfg), [k]: v }));
      const setTplField = (k, v) =>
        setDraftCfg((prev) => ({
          ...(prev || cfg),
          templates: { ...((prev || cfg).templates || {}), [k]: v },
        }));

      return (
        <div className="space-y-4">
          <div className={`${cardCls} space-y-3`}>
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-white">Основные параметры аренды</h3>
              <button
                type="button"
                disabled={busy}
                onClick={() => saveConfig(cfg)}
                className="px-3.5 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200"
              >
                💾 Сохранить настройки
              </button>
            </div>

            <div className="grid sm:grid-cols-2 gap-3 text-xs">
              <div className="flex items-center justify-between bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3.5 py-2.5">
                <div>
                  <div className="text-white font-medium">Автовыдача после оплаты заказа</div>
                  <div className="text-[11px] text-zinc-400">Мгновенно выдаёт свободный аккаунт из подходящей группы</div>
                </div>
                <Switch checked={cfg.auto_issue !== false} onChange={(v) => setCfgField("auto_issue", v)} />
              </div>

              <div className="flex items-center justify-between bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3.5 py-2.5">
                <div>
                  <div className="text-white font-medium">Умножать срок на количество шт.</div>
                  <div className="text-[11px] text-zinc-400">Например: 1ч × 3 шт. = 3 часа аренды</div>
                </div>
                <Switch checked={cfg.scale_by_amount !== false} onChange={(v) => setCfgField("scale_by_amount", v)} />
              </div>

              <div className="flex items-center justify-between bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3.5 py-2.5">
                <div>
                  <div className="text-white font-medium">Автопродление при повторном заказе</div>
                  <div className="text-[11px] text-zinc-400">Если у покупателя уже активна аренда этой группы — добавит время</div>
                </div>
                <Switch
                  checked={(cfg.extension_mode || "extend_active") === "extend_active"}
                  onChange={(v) => setCfgField("extension_mode", v ? "extend_active" : "new_account")}
                />
              </div>

              <div className="flex items-center justify-between bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3.5 py-2.5">
                <div>
                  <div className="text-white font-medium">Автовозврат в продажу без проверки</div>
                  <div className="text-[11px] text-zinc-400">Если выкл — после аренды статус «Нужна проверка доступа»</div>
                </div>
                <Switch checked={Boolean(cfg.auto_return_to_sale)} onChange={(v) => setCfgField("auto_return_to_sale", v)} />
              </div>
            </div>

            <div className="grid sm:grid-cols-3 gap-3 pt-1">
              <label className="text-[11px] text-zinc-400">
                Префикс команд в чате
                <input
                  value={cfg.command_prefix ?? "!"}
                  onChange={(e) => setCfgField("command_prefix", e.target.value)}
                  className={`${inputCls} mt-1 font-mono`}
                />
              </label>
              <label className="text-[11px] text-zinc-400">
                Напоминание до окончания (мин, 0 = выкл)
                <input
                  type="number"
                  min={0}
                  value={cfg.warn_before_minutes ?? 10}
                  onChange={(e) => setCfgField("warn_before_minutes", Number(e.target.value || 0))}
                  className={`${inputCls} mt-1`}
                />
              </label>
              <label className="text-[11px] text-zinc-400">
                Кулдаун на запрос !код (сек)
                <input
                  type="number"
                  min={0}
                  value={cfg.guard_cooldown_sec ?? 8}
                  onChange={(e) => setCfgField("guard_cooldown_sec", Number(e.target.value || 0))}
                  className={`${inputCls} mt-1`}
                />
              </label>
            </div>
          </div>

          <div className={`${cardCls} space-y-3`}>
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-sm font-semibold text-white">Шаблоны сообщений покупателю</h3>
                <p className="text-[11px] text-zinc-400">Простые и понятные ответы для диалога с клиентом на FunPay</p>
              </div>
              <button
                type="button"
                disabled={busy}
                onClick={() => saveConfig({ templates: cfg.templates })}
                className="px-3.5 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-white hover:border-[#22C55E]/50"
              >
                Сохранить шаблоны
              </button>
            </div>
            <div className="space-y-3">
              {TEMPLATE_LABELS.map((item) => (
                <div key={item.key} className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3 space-y-1.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-white">{item.title}</span>
                    <span className="text-[10px] font-mono text-emerald-300">{item.vars}</span>
                  </div>
                  <textarea
                    rows={item.key === "delivered" ? 6 : 3}
                    value={tpls[item.key] ?? ""}
                    onChange={(e) => setTplField(item.key, e.target.value)}
                    className={`${inputCls} font-mono`}
                  />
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
        <div className="space-y-4">
          <div className={`${cardCls} space-y-3`}>
            <h3 className="text-sm font-semibold text-white">Симулятор команд покупателя (без отправки в FunPay)</h3>
            <div className="grid sm:grid-cols-12 gap-2">
              <input
                value={simText}
                onChange={(e) => setSimText(e.target.value)}
                placeholder="!код или !код 1 или !время"
                className={`${inputCls} sm:col-span-5`}
              />
              <input
                value={simBuyer}
                onChange={(e) => setSimBuyer(e.target.value)}
                placeholder="Ник покупателя (как в аренде)"
                className={`${inputCls} sm:col-span-3`}
              />
              <input
                value={simChatId}
                onChange={(e) => setSimChatId(e.target.value)}
                placeholder="chat_id (необязательно)"
                className={`${inputCls} sm:col-span-2`}
              />
              <button
                type="button"
                onClick={async () => {
                  try {
                    const r = await simulateRentSteamCommand(simText, simChatId, simBuyer);
                    setSimResult(r);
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

          <div className={`${cardCls} space-y-2`}>
            <h3 className="text-sm font-semibold text-white">Логи RentSteam</h3>
            {logs.length === 0 ? (
              <div className="text-xs text-zinc-500">Пока пусто</div>
            ) : (
              <div className="max-h-96 overflow-y-auto divide-y divide-[#1A1A20]">
                {logs.map((l, i) => (
                  <div key={i} className="py-1.5 flex gap-2 text-[11px]">
                    <span className="text-zinc-500 shrink-0">{l.ts}</span>
                    <span className={l.level === "ERROR" ? "text-rose-400" : l.level === "WARN" ? "text-amber-300" : "text-zinc-300"}>
                      {l.message}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      );
    }

    // docs
    return (
      <div className={`${cardCls} space-y-4 text-xs text-zinc-300 leading-relaxed`}>
        <div>
          <h3 className="text-sm font-bold text-white">📖 Как настроить RentSteam</h3>
          <p className="text-[11px] text-zinc-400 mt-0.5">Полная автоматизация сдачи Steam-аккаунтов в аренду на FunPay</p>
        </div>
        <div className="grid sm:grid-cols-2 gap-3">
          <div className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3.5 space-y-1">
            <div className="font-semibold text-white">1. Создайте группу лотов</div>
            <p className="text-[11px] text-zinc-400">
              Во вкладке «Группы лотов» создайте тариф (например «CS2 Prime 1ч»), укажите время аренды, лимит кодов и отметьте нужные лоты FunPay. Можно также включить авто-скрытие лотов, если свободных аккаунтов 0.
            </p>
          </div>
          <div className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3.5 space-y-1">
            <div className="font-semibold text-white">2. Добавьте Steam-аккаунты и .maFile</div>
            <p className="text-[11px] text-zinc-400">
              Загрузите <code className="text-emerald-300">.maFile</code> из Steam Desktop Authenticator (или вставьте <code className="text-emerald-300">shared_secret</code> вручную), укажите пароль и выберите группу лотов.
            </p>
          </div>
          <div className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3.5 space-y-1">
            <div className="font-semibold text-white">3. Команды для покупателя в чате</div>
            <p className="text-[11px] text-zinc-400">
              Пока не вышел срок аренды, покупатель пишет: <code className="text-cyan-300">!код</code> (или <code className="text-cyan-300">!код 1</code> / <code className="text-cyan-300">!код логин</code> если арендовано несколько аккаунтов), <code className="text-cyan-300">!время</code>, <code className="text-cyan-300">!аккаунты</code>.
            </p>
          </div>
          <div className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3.5 space-y-1">
            <div className="font-semibold text-white">4. Завершение и возврат в продажу</div>
            <p className="text-[11px] text-zinc-400">
              Когда время заканчивается, доступ к кодам закрывается автоматически, а аккаунт переходит в статус «Нужна проверка доступа». Проверьте/смените пароль одной кнопкой «🔓 Вернуть в продажу» — и лот снова активен!
            </p>
          </div>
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
          <div className="w-11 h-11 rounded-xl bg-gradient-to-br from-sky-500/20 to-indigo-500/25 border border-sky-400/35 flex items-center justify-center text-lg shadow-[0_0_18px_-6px_rgba(56,189,248,0.65)]">
            🔑
          </div>
          <div>
            <h2 className="text-base font-bold text-white flex items-center gap-2">
              RentSteam
              <span
                className={`text-[10px] px-2 py-0.5 rounded-full border ${
                  enabled
                    ? "text-[#22C55E] border-[#22C55E]/40 bg-[#22C55E]/10"
                    : "text-zinc-400 border-[#23232A]"
                }`}
              >
                {enabled ? "Запущен" : "Остановлен"}
              </span>
            </h2>
            <p className="text-[11px] text-zinc-400">
              Аренда Steam-аккаунтов: группы лотов, Steam Guard (.maFile), таймер и возврат в продажу
            </p>
          </div>
        </div>
        <button
          type="button"
          disabled={busy}
          onClick={() => saveConfig({ enabled: !enabled }, !enabled ? "RentSteam запущен" : "RentSteam остановлен")}
          className={`px-3.5 py-1.5 rounded-xl text-xs font-semibold disabled:opacity-50 ${
            enabled ? "bg-[#111114] border border-rose-500/40 text-rose-400" : "bg-white text-[#09090B]"
          }`}
        >
          {enabled ? "⏹ Остановить" : "▶ Запустить"}
        </button>
      </div>

      {notice && (
        <div className="text-xs px-3 py-2 rounded-xl bg-[#0C0C0E] border border-[#1F1F24] text-zinc-200">{notice}</div>
      )}

      {/* Сводка */}
      <div className="grid grid-cols-2 sm:grid-cols-4 border border-[#1F1F24] rounded-2xl divide-x divide-[#1F1F24] bg-[#111114] overflow-hidden">
        {[
          { label: "Активных аренд", val: activeRentals.length, color: "text-cyan-400" },
          { label: "Свободно аккаунтов", val: stats.accounts_free || 0, color: "text-[#22C55E]" },
          { label: "На проверке", val: stats.accounts_check || 0, color: "text-amber-300" },
          { label: "Кодов выдано", val: stats.codes_issued_total || 0, color: "text-violet-400" },
        ].map((c) => (
          <div key={c.label} className="px-4 py-3">
            <div className="text-[11px] text-zinc-400">{c.label}</div>
            <div className={`text-2xl font-bold mt-1 ${c.color}`}>{c.val}</div>
          </div>
        ))}
      </div>

      {/* Навигация */}
      <div className="flex flex-wrap gap-1 bg-[#111114] border border-[#1F1F24] rounded-2xl p-1.5">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setTab(t.id)}
            className={`px-3.5 py-2 rounded-xl text-xs font-medium transition flex items-center gap-1.5 ${
              tab === t.id
                ? "bg-[#22C55E]/15 text-[#22C55E] border border-[#22C55E]/30"
                : "text-zinc-400 hover:text-zinc-200 border border-transparent"
            }`}
          >
            <span>{t.icon}</span>
            {t.label}
          </button>
        ))}
      </div>

      {loading && !state ? <div className="p-8 text-xs text-zinc-400">Загрузка RentSteam...</div> : renderTab()}

      {/* Модал группы лотов */}
      {grpModal && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4" onClick={() => setGrpModal(null)}>
          <div className="w-full max-w-xl bg-[#111114] border border-[#27272A] rounded-2xl p-5 space-y-3 max-h-[90vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between">
              <div className="text-sm font-bold text-white">
                {grpModal.id ? "Редактировать группу лотов" : "Новая группа лотов"}
              </div>
              <button type="button" onClick={() => setGrpModal(null)} className="text-zinc-400 hover:text-white">✕</button>
            </div>
            <div className="grid sm:grid-cols-2 gap-3">
              <label className="text-[11px] text-zinc-400 sm:col-span-2">
                Название группы (напр. CS2 Prime 1ч)
                <input
                  value={grpModal.name}
                  onChange={(e) => setGrpModal({ ...grpModal, name: e.target.value })}
                  className={`${inputCls} mt-1`}
                />
              </label>
              <label className="text-[11px] text-zinc-400">
                Срок аренды (минуты)
                <input
                  type="number"
                  min={1}
                  value={grpModal.rent_minutes}
                  onChange={(e) => setGrpModal({ ...grpModal, rent_minutes: Number(e.target.value || 60) })}
                  className={`${inputCls} mt-1`}
                />
                <div className="flex flex-wrap gap-1 mt-1">
                  {[30, 60, 180, 360, 720, 1440].map((m) => (
                    <button
                      key={m}
                      type="button"
                      onClick={() => setGrpModal({ ...grpModal, rent_minutes: m })}
                      className="px-1.5 py-0.5 rounded bg-[#18181B] border border-[#27272A] text-[10px] text-zinc-300"
                    >
                      {m >= 60 ? `${m / 60}ч` : `${m}м`}
                    </button>
                  ))}
                </div>
              </label>
              <label className="text-[11px] text-zinc-400">
                Лимит кодов Steam Guard (0 = безлимит)
                <input
                  type="number"
                  min={0}
                  value={grpModal.max_codes_per_rent}
                  onChange={(e) => setGrpModal({ ...grpModal, max_codes_per_rent: Number(e.target.value || 0) })}
                  className={`${inputCls} mt-1`}
                />
              </label>
            </div>

            <div className="flex items-center justify-between bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs">
              <span className="text-zinc-300">Скрывать привязанные лоты на FunPay, когда 0 свободных аккаунтов</span>
              <Switch
                checked={Boolean(grpModal.auto_hide_empty)}
                onChange={(v) => setGrpModal({ ...grpModal, auto_hide_empty: v })}
              />
            </div>

            <div className="space-y-1.5">
              <div className="text-[11px] text-zinc-400">Привязанные лоты FunPay (выбрано: {(grpModal.lot_ids || []).length})</div>
              <input
                value={lotSearch}
                onChange={(e) => setLotSearch(e.target.value)}
                placeholder="Поиск по вашим лотам..."
                className={inputCls}
              />
              <div className="max-h-40 overflow-y-auto bg-[#09090B] border border-[#23232A] rounded-xl p-2 space-y-1">
                {availableLots.length === 0 ? (
                  <div className="text-[11px] text-zinc-500 py-2 text-center">
                    Лоты ещё не загружены (обновите профиль FunPay или укажите ключевые слова ниже)
                  </div>
                ) : (
                  availableLots
                    .filter((l) => !lotSearch.trim() || `${l.title} ${l.id}`.toLowerCase().includes(lotSearch.toLowerCase()))
                    .map((l) => {
                      const checked = (grpModal.lot_ids || []).some((x) => String(x.id) === String(l.id));
                      return (
                        <label key={l.id} className="flex items-center gap-2 text-[11px] text-zinc-200 py-1 px-1.5 rounded hover:bg-[#18181B] cursor-pointer">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={(e) => {
                              const prev = grpModal.lot_ids || [];
                              const next = e.target.checked
                                ? [...prev, { id: String(l.id), title: l.title }]
                                : prev.filter((x) => String(x.id) !== String(l.id));
                              setGrpModal({ ...grpModal, lot_ids: next });
                            }}
                          />
                          <span className="truncate flex-1">{l.title}</span>
                          <span className="text-zinc-500 shrink-0">#{l.id}</span>
                        </label>
                      );
                    })
                )}
              </div>
            </div>

            <label className="text-[11px] text-zinc-400 block">
              Ключевые слова в названии заказа (через запятую, дополнение к выбранным лотам)
              <input
                value={grpModal.lot_keywords}
                onChange={(e) => setGrpModal({ ...grpModal, lot_keywords: e.target.value })}
                placeholder="cs2 prime, кс2 аренда"
                className={`${inputCls} mt-1`}
              />
            </label>

            <label className="text-[11px] text-zinc-400 block">
              Примечание/правила группы (добавляется при выдаче покупателю)
              <textarea
                rows={2}
                value={grpModal.notes}
                onChange={(e) => setGrpModal({ ...grpModal, notes: e.target.value })}
                placeholder="Запрещено использовать читы и менять настройки безопасности."
                className={`${inputCls} mt-1`}
              />
            </label>

            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setGrpModal(null)} className="px-3.5 py-2 rounded-xl bg-[#18181B] text-xs text-zinc-300">
                Отмена
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    const next = grpModal.id
                      ? await updateRentSteamGroup(grpModal.id, grpModal)
                      : await createRentSteamGroup(grpModal);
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
          </div>
        </div>
      )}

      {/* Модал аккаунта Steam */}
      {accModal && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4" onClick={() => setAccModal(null)}>
          <div className="w-full max-w-lg bg-[#111114] border border-[#27272A] rounded-2xl p-5 space-y-3 max-h-[90vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between">
              <div className="text-sm font-bold text-white">
                {accModal.id ? "Редактировать Steam-аккаунт" : "Добавить Steam-аккаунт"}
              </div>
              <button type="button" onClick={() => setAccModal(null)} className="text-zinc-400 hover:text-white">✕</button>
            </div>

            <div className="bg-[#09090B] border border-[#23232A] rounded-xl p-3 flex flex-wrap items-center justify-between gap-2">
              <div className="text-[11px] text-zinc-300">Загрузить .maFile (подставит логин и shared_secret)</div>
              <input ref={maFileInputRef} type="file" accept=".maFile,.json,application/json" className="hidden" onChange={handleMaFileUpload} />
              <button
                type="button"
                onClick={() => maFileInputRef.current?.click()}
                className="px-3 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-cyan-300 hover:border-cyan-400/50"
              >
                📄 Выбрать .maFile
              </button>
            </div>

            <div className="grid sm:grid-cols-2 gap-3">
              <label className="text-[11px] text-zinc-400">
                Группа лотов
                <select
                  value={accModal.group_id}
                  onChange={(e) => setAccModal({ ...accModal, group_id: e.target.value })}
                  className={`${inputCls} mt-1 [color-scheme:dark]`}
                >
                  <option value="">— Без группы —</option>
                  {groups.map((g) => (
                    <option key={g.id} value={g.id}>{g.name}</option>
                  ))}
                </select>
              </label>
              <label className="text-[11px] text-zinc-400">
                Название / метка
                <input
                  value={accModal.label}
                  onChange={(e) => setAccModal({ ...accModal, label: e.target.value })}
                  placeholder="Напр. CS2 #1"
                  className={`${inputCls} mt-1`}
                />
              </label>
              <label className="text-[11px] text-zinc-400">
                Логин Steam
                <input
                  value={accModal.login}
                  onChange={(e) => setAccModal({ ...accModal, login: e.target.value })}
                  className={`${inputCls} mt-1 font-mono`}
                />
              </label>
              <label className="text-[11px] text-zinc-400">
                Пароль Steam
                <input
                  value={accModal.password}
                  onChange={(e) => setAccModal({ ...accModal, password: e.target.value })}
                  className={`${inputCls} mt-1 font-mono`}
                />
              </label>
              <label className="text-[11px] text-zinc-400 sm:col-span-2">
                shared_secret (из maFile, для кодов Steam Guard)
                <input
                  value={accModal.shared_secret}
                  onChange={(e) => setAccModal({ ...accModal, shared_secret: e.target.value })}
                  placeholder="Base64 строка или загрузите .maFile выше"
                  className={`${inputCls} mt-1 font-mono`}
                />
              </label>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setAccModal(null)} className="px-3.5 py-2 rounded-xl bg-[#18181B] text-xs text-zinc-300">
                Отмена
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    const next = accModal.id
                      ? await updateRentSteamAccount(accModal.id, accModal)
                      : await createRentSteamAccount(accModal);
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
          </div>
        </div>
      )}

      {/* Модал возврата в продажу после проверки */}
      {releaseModal && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4" onClick={() => setReleaseModal(null)}>
          <div className="w-full max-w-md bg-[#111114] border border-[#27272A] rounded-2xl p-5 space-y-3" onClick={(e) => e.stopPropagation()}>
            <div className="text-sm font-bold text-white">🔓 Вернуть {releaseModal.account.login} в продажу</div>
            <p className="text-xs text-zinc-400">
              После проверки доступа при необходимости задайте новый пароль перед возвратом аккаунта в свободные.
            </p>
            <input
              value={releaseModal.newPassword}
              disabled={releaseModal.generatePassword}
              onChange={(e) => setReleaseModal({ ...releaseModal, newPassword: e.target.value })}
              placeholder="Новый пароль (или оставьте пустым)"
              className={inputCls}
            />
            <label className="flex items-center gap-2 text-xs text-zinc-300 cursor-pointer">
              <input
                type="checkbox"
                checked={releaseModal.generatePassword}
                onChange={(e) => setReleaseModal({ ...releaseModal, generatePassword: e.target.checked })}
              />
              Сгенерировать случайный новый пароль в базе
            </label>
            <div className="flex justify-end gap-2 pt-1">
              <button type="button" onClick={() => setReleaseModal(null)} className="px-3.5 py-2 rounded-xl bg-[#18181B] text-xs text-zinc-300">
                Отмена
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    const next = await releaseRentSteamAccount(releaseModal.account.id, {
                      new_password: releaseModal.newPassword,
                      generate_password: releaseModal.generatePassword,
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
                Подтвердить и вернуть
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Модал ручной выдачи */}
      {manualModal && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4" onClick={() => setManualModal(null)}>
          <div className="w-full max-w-md bg-[#111114] border border-[#27272A] rounded-2xl p-5 space-y-3" onClick={(e) => e.stopPropagation()}>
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
                {groups.map((g) => (
                  <option key={g.id} value={g.id}>{g.name} (свободно: {g.stats?.free || 0})</option>
                ))}
              </select>
            </label>
            <div className="grid grid-cols-2 gap-2">
              <label className="text-[11px] text-zinc-400">
                Ник покупателя
                <input value={manualForm.buyer} onChange={(e) => setManualForm({ ...manualForm, buyer: e.target.value })} className={`${inputCls} mt-1`} />
              </label>
              <label className="text-[11px] text-zinc-400">
                chat_id FunPay
                <input value={manualForm.chat_id} onChange={(e) => setManualForm({ ...manualForm, chat_id: e.target.value })} className={`${inputCls} mt-1`} />
              </label>
              <label className="text-[11px] text-zinc-400">
                ID заказа (необяз.)
                <input value={manualForm.order_id} onChange={(e) => setManualForm({ ...manualForm, order_id: e.target.value })} className={`${inputCls} mt-1`} />
              </label>
              <label className="text-[11px] text-zinc-400">
                Срок (мин.)
                <input type="number" min={1} value={manualForm.minutes} onChange={(e) => setManualForm({ ...manualForm, minutes: Number(e.target.value || 60) })} className={`${inputCls} mt-1`} />
              </label>
            </div>
            <label className="flex items-center gap-2 text-xs text-zinc-300 cursor-pointer">
              <input type="checkbox" checked={manualForm.notify_chat} onChange={(e) => setManualForm({ ...manualForm, notify_chat: e.target.checked })} />
              Отправить логин/пароль и инструкцию в чат покупателю
            </label>
            <div className="flex justify-end gap-2 pt-1">
              <button type="button" onClick={() => setManualModal(false)} className="px-3.5 py-2 rounded-xl bg-[#18181B] text-xs text-zinc-300">
                Отмена
              </button>
              <button
                type="button"
                disabled={busy || !manualForm.group_id}
                onClick={async () => {
                  setBusy(true);
                  try {
                    const next = await issueManualRentSteam(manualForm);
                    applyNewState(next, "Аренда выдана");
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
          </div>
        </div>
      )}
    </div>
  );
}

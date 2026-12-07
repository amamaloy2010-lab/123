import { useState } from "react";
import {
  bulkUpdateLots,
  connectFunPay,
  createClient,
  raiseLots,
  setGlobalHide,
  setSetting,
  toggleLot,
  updateLotPrice,
} from "../api/workerApi";
import { usePulse } from "../context/PulseContext";

export default function AccountsPage({ onOpenChat, workspaceMode = "funpay", onOpenAccountMode }) {
  const {
    profile,
    setProfile,
    lotsData,
    setLotsData,
    chats,
    orders,
    logs,
    autoBump,
    setAutoBump,
    syncAll,
    syncing,
  } = usePulse();

  const [subTab, setSubTab] = useState("overview"); // overview | lots | chats | orders | logs | settings
  const [rebindMode, setRebindMode] = useState(false);
  const [goldenKeyInput, setGoldenKeyInput] = useState("");
  const [bindBusy, setBindBusy] = useState(false);
  const [bindError, setBindError] = useState("");
  const [actionMsg, setActionMsg] = useState("");
  const [togglingIds, setTogglingIds] = useState({});

  const handleConnectKey = async (e) => {
    e?.preventDefault();
    const key = goldenKeyInput.trim();
    if (!key) {
      setBindError("Введите golden_key");
      return;
    }
    setBindBusy(true);
    setBindError("");
    try {
      const curUrl = localStorage.getItem("worker_url") || "";
      if ((curUrl.includes("127.0.0.1") || curUrl.includes("localhost")) && window.electronAPI?.startLocalWorker) {
        const st = await window.electronAPI.startLocalWorker();
        if (!st?.ok) {
          throw new Error(st?.error || "Локальный воркер не запущен");
        }
      }
      const res = await connectFunPay(key);
      localStorage.setItem("funpay_golden_key", key);
      setProfile(res);
      setRebindMode(false);
      setGoldenKeyInput("");
      await syncAll(false);
    } catch (err) {
      setBindError(err?.response?.data?.detail || err?.message || "Не удалось подключить golden_key");
    } finally {
      setBindBusy(false);
    }
  };

  const handleToggleAutoBump = async () => {
    const next = !autoBump;
    try {
      await setSetting("auto_bump", next ? "true" : "false");
      setAutoBump(next);
      localStorage.setItem("cache_auto_bump", String(next));
    } catch {}
  };

  const handleToggleLot = async (lot) => {
    const lid = String(lot.id);
    if (togglingIds[lid]) return;
    const nextActive = !lot.active;
    setTogglingIds((prev) => ({ ...prev, [lid]: true }));
    try {
      const res = await toggleLot(lot.id, nextActive);
      const finalActive = res?.active !== undefined ? Boolean(res.active) : nextActive;
      setLotsData((prev) => {
        const nextLots = (prev?.lots || []).map((l) =>
          String(l.id) === lid ? { ...l, active: finalActive } : l
        );
        return {
          ...(prev || {}),
          lots: nextLots,
          active_lots_count: nextLots.filter((l) => l.active).length,
        };
      });
    } catch (err) {
      setActionMsg(err?.response?.data?.detail || err?.message || "Не удалось изменить статус лота");
    } finally {
      setTogglingIds((prev) => {
        const copy = { ...prev };
        delete copy[lid];
        return copy;
      });
    }
  };

  const handleBulk = async (active) => {
    const ids = (lotsData?.lots || [])
      .filter((l) => Boolean(l.active) !== active)
      .map((l) => l.id)
      .filter(Boolean);
    if (!ids.length) {
      setActionMsg(active ? "Все лоты уже включены" : "Все лоты уже выключены");
      return;
    }
    const chunkSize = 5;
    let done = 0;
    try {
      for (let i = 0; i < ids.length; i += chunkSize) {
        const chunk = ids.slice(i, i + chunkSize);
        setActionMsg(
          `${active ? "Включаем" : "Выключаем"} лоты: ${done} / ${ids.length}...`
        );
        const res = await bulkUpdateLots(chunk, active);
        const updatedSet = new Set(
          (res?.updated || []).map((u) => String(u?.lot_id || "")).filter(Boolean)
        );
        setLotsData((prev) => {
          if (!prev) return prev;
          const nextLots = (prev.lots || []).map((l) =>
            updatedSet.has(String(l.id)) ? { ...l, active } : l
          );
          return {
            ...prev,
            lots: nextLots,
            active_lots_count: nextLots.filter((l) => l.active).length,
          };
        });
        done += chunk.length;
      }
      setActionMsg(`${active ? "Включено" : "Выключено"} лотов: ${done}`);
      setTimeout(() => setActionMsg(""), 3000);
    } catch (err) {
      setActionMsg(err?.response?.data?.detail || err?.message || "Ошибка массового обновления");
    }
  };

  const handleRaiseAll = async () => {
    setActionMsg("Поднимаем лоты...");
    try {
      await raiseLots(null);
      setActionMsg("Лоты подняты");
      setTimeout(() => setActionMsg(""), 2500);
    } catch (err) {
      setActionMsg(err?.message || "Ошибка поднятия");
    }
  };

  const handleGlobalHide = async () => {
    const next = !profile?.global_hidden;
    try {
      await setGlobalHide(next);
      setProfile((prev) => ({ ...(prev || {}), global_hidden: next }));
    } catch {
      // ignore
    }
  };

  if (!profile || rebindMode) {
    return (
      <div className="space-y-6 max-w-xl">
        <div className="flex items-center justify-between">
          <h1 className="text-xl font-bold text-white">Привязка FunPay аккаунта</h1>
          {profile && (
            <button
              type="button"
              onClick={() => setRebindMode(false)}
              className="text-xs text-zinc-400 hover:text-white"
            >
              Назад
            </button>
          )}
        </div>

        <form onSubmit={handleConnectKey} className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-6 space-y-4">
          <div className="bg-[#16161B] border border-[#1F1F24] rounded-xl p-4 text-xs text-zinc-300 space-y-1.5">
            <div className="font-semibold text-white">Где взять golden_key</div>
            <p>1. Войдите в нужный аккаунт на funpay.com.</p>
            <p>2. Нажмите F12 → Application → Cookies → funpay.com.</p>
            <p>3. Скопируйте значение golden_key и вставьте ниже.</p>
            <button
              type="button"
              onClick={() => window.electronAPI?.openExternal?.("https://funpay.com")}
              className="mt-2 inline-flex items-center gap-1.5 text-[#22C55E] hover:underline font-medium"
            >
              Открыть FunPay в браузере →
            </button>
          </div>

          <div className="space-y-1.5">
            <label className="text-xs text-zinc-400">golden_key</label>
            <input
              type="password"
              value={goldenKeyInput}
              onChange={(e) => setGoldenKeyInput(e.target.value)}
              placeholder="Вставьте golden_key"
              className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3.5 py-2.5 text-sm text-white focus:outline-none focus:border-[#22C55E]"
            />
          </div>

          {bindError && <p className="text-xs text-rose-400">{bindError}</p>}

          <button
            type="submit"
            disabled={bindBusy}
            className="w-full py-2.5 rounded-xl bg-white hover:bg-zinc-200 text-[#09090B] text-sm font-semibold transition disabled:opacity-50"
          >
            {bindBusy ? "Подключаем..." : "Привязать аккаунт"}
          </button>
        </form>
      </div>
    );
  }

  const lots = lotsData?.lots || [];

  if (workspaceMode === "target") {
    return (
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold text-white">Все аккаунты</h1>
            <p className="text-xs text-zinc-400 mt-0.5">Подключение и состояние аккаунтов FunPay.</p>
          </div>
          <button
            type="button"
            onClick={() => onOpenAccountMode?.()}
            className="px-4 py-2 rounded-xl bg-white text-black text-xs font-semibold hover:bg-zinc-200 transition"
          >
            Открыть аккаунт {profile.funpay_username || "FunPay"} →
          </button>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4">
            <div className="text-xs text-zinc-400">Всего</div>
            <div className="text-xl font-bold text-white mt-1">1</div>
          </div>
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4">
            <div className="text-xs text-zinc-400">Работают</div>
            <div className="text-xl font-bold text-[#22C55E] mt-1">{profile.is_active ? 1 : 0}</div>
          </div>
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4">
            <div className="text-xs text-zinc-400">Нужна проверка</div>
            <div className="text-xl font-bold text-white mt-1">{profile.is_active ? 0 : 1}</div>
          </div>
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4">
            <div className="text-xs text-zinc-400">Остановлены</div>
            <div className="text-xl font-bold text-white mt-1">0</div>
          </div>
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4">
            <div className="text-xs text-zinc-400">Баланс</div>
            <div className="text-xl font-bold text-white mt-1">{Number(profile.balance || 0).toFixed(2)} ₽</div>
          </div>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
          <div className="lg:col-span-8 bg-[#111114] border border-[#1F1F24] rounded-2xl p-4">
            <div
              onClick={() => onOpenAccountMode?.()}
              className="cursor-pointer rounded-xl border border-[#27272A] bg-[#18181B]/60 hover:border-[#22C55E]/60 p-4 flex items-center justify-between gap-4 transition"
            >
              <div className="flex items-center gap-3">
                {profile.avatar_url ? (
                  <img src={profile.avatar_url} alt="" className="w-10 h-10 rounded-full object-cover" />
                ) : (
                  <div className="w-10 h-10 rounded-full bg-[#1C1C22] flex items-center justify-center font-bold text-white">
                    {(profile.funpay_username || "F")[0].toUpperCase()}
                  </div>
                )}
                <div>
                  <div className="text-sm font-semibold text-white">{profile.funpay_username || "FunPay"}</div>
                  <div className="text-[11px] text-zinc-400">FunPay • #{profile.funpay_id || "—"}</div>
                </div>
              </div>
              <div className="flex items-center gap-6">
                <div className="text-right">
                  <div className="text-xs font-bold text-white">{Number(profile.balance || 0).toFixed(2)} ₽</div>
                  <div className="text-[11px] text-[#22C55E]">{profile.is_active ? "• Работает" : "• Ошибка"}</div>
                </div>
                <span className="text-zinc-400 text-sm">›</span>
              </div>
            </div>
          </div>

          <div className="lg:col-span-4 bg-[#111114] border border-[#1F1F24] rounded-2xl p-4 space-y-3">
            <div className="flex items-center gap-3">
              {profile.avatar_url ? (
                <img src={profile.avatar_url} alt="" className="w-10 h-10 rounded-full object-cover" />
              ) : (
                <div className="w-10 h-10 rounded-full bg-[#1C1C22] flex items-center justify-center font-bold text-white">
                  {(profile.funpay_username || "F")[0].toUpperCase()}
                </div>
              )}
              <div>
                <div className="text-sm font-bold text-white">{profile.funpay_username || "FunPay"}</div>
                <div className="text-[11px] text-zinc-400">FunPay • #{profile.funpay_id || "—"}</div>
              </div>
            </div>
            <div className="rounded-xl bg-[#0F291E]/60 border border-[#1C4532] px-3 py-2 text-xs text-[#22C55E]">
              ✓ Подключение к FunPay активно
            </div>
            <div className="grid grid-cols-2 gap-2 text-xs">
              <div className="bg-[#18181B] border border-[#27272A] rounded-xl p-2.5">
                <div className="text-zinc-400 text-[11px]">Баланс</div>
                <div className="font-bold text-white mt-0.5">{Number(profile.balance || 0).toFixed(2)} ₽</div>
              </div>
              <div className="bg-[#18181B] border border-[#27272A] rounded-xl p-2.5">
                <div className="text-zinc-400 text-[11px]">Отзывы</div>
                <div className="font-bold text-white mt-0.5">★ {profile.rating || "—"} · {profile.reviews_count || 0}</div>
              </div>
            </div>
            <button
              type="button"
              onClick={() => onOpenAccountMode?.()}
              className="w-full py-2.5 rounded-xl bg-white text-black text-xs font-semibold hover:bg-zinc-200 transition"
            >
              Открыть аккаунт →
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="text-xs text-zinc-500">← Аккаунты / {profile.funpay_username || "FunPay"}</div>

      {/* Account Header + 5 KPI Strip (1-to-1 Pulse style) */}
      <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-4">
            {profile.avatar_url ? (
              <img src={profile.avatar_url} alt="" className="w-14 h-14 rounded-full object-cover border border-[#27272E]" />
            ) : (
              <div className="w-14 h-14 rounded-full bg-[#1C1C22] flex items-center justify-center text-xl font-bold text-white">
                {(profile.funpay_username || "F")[0].toUpperCase()}
              </div>
            )}
            <div>
              <h2 className="text-lg font-bold text-white">{profile.funpay_username || "FunPay"}</h2>
              <div className="flex items-center gap-2.5 mt-1">
                <span
                  className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-medium ${
                    profile.is_active ? "bg-[#0F291E] text-[#22C55E] border border-[#1C4532]" : "bg-rose-950 text-rose-400"
                  }`}
                >
                  <span className={`w-1.5 h-1.5 rounded-full ${profile.is_active ? "bg-[#22C55E]" : "bg-rose-400"}`} />
                  {profile.is_active ? "Работает" : "Требуется ключ"}
                </span>
                <span className="text-xs text-zinc-500">#{profile.funpay_id || "—"}</span>
                <span className="text-xs text-zinc-500">RUB</span>
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => syncAll(true)}
              disabled={syncing}
              className="px-3.5 py-2 rounded-xl bg-[#18181D] hover:bg-[#222229] border border-[#27272E] text-xs font-medium text-white transition"
            >
              {syncing ? "Обновление..." : "↻ Обновить"}
            </button>
            {Boolean(profile?.funpay_username || profile?.funpay_id || profile?.connected) && (
              <button
                type="button"
                onClick={async () => {
                  if (!window.confirm(`Удалить аккаунт ${profile.funpay_username || "FunPay"}?`)) return;
                  try {
                    await createClient().delete("/api/funpay/disconnect");
                    localStorage.removeItem("funpay_golden_key");
                    localStorage.removeItem("cache_fp_profile");
                    localStorage.removeItem("cache_fp_lots");
                    localStorage.removeItem("cache_fp_chats");
                    localStorage.removeItem("cache_fp_orders");
                    setProfile(null);
                    window.location.reload();
                  } catch (e) {
                    setBindError(e?.response?.data?.detail || e?.message || "Не удалось удалить аккаунт");
                  }
                }}
                className="px-3.5 py-2 rounded-xl bg-rose-500/10 hover:bg-rose-500/20 border border-rose-500/30 text-xs font-medium text-rose-400 transition"
              >
                🗑 Удалить аккаунт
              </button>
            )}
            <button
              type="button"
              onClick={handleGlobalHide}
              className="px-3.5 py-2 rounded-xl bg-[#18181D] hover:bg-[#222229] border border-[#27272E] text-xs font-medium text-white transition"
            >
              {profile.global_hidden ? "Показать лоты" : "Скрыть лоты"}
            </button>
          </div>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-5 border border-[#1F1F24] rounded-xl divide-y sm:divide-y-0 sm:divide-x divide-[#1F1F24] bg-[#0D0D10]">
          <div className="p-3.5">
            <div className="text-[11px] text-zinc-400">Баланс</div>
            <div className="text-base font-bold text-white mt-1">{Number(profile.balance || 0).toFixed(2)} ₽</div>
          </div>
          <div className="p-3.5">
            <div className="text-[11px] text-zinc-400">Сегодня</div>
            <div className="text-base font-bold text-white mt-1">
              {profile.today_orders > 0 ? `${Number(profile.today_revenue || 0).toFixed(2)} ₽` : "Нет продаж"}
            </div>
          </div>
          <div className="p-3.5">
            <div className="text-[11px] text-zinc-400">Заказов в работе</div>
            <div className="text-base font-bold text-white mt-1">{profile.active_orders_count || 0}</div>
          </div>
          <div className="p-3.5">
            <div className="text-[11px] text-zinc-400">Рейтинг</div>
            <div className="text-base font-bold text-white mt-1">{profile.rating || "—"}</div>
          </div>
          <div className="p-3.5">
            <div className="text-[11px] text-zinc-400">Отзывы</div>
            <div className="text-base font-bold text-white mt-1">{profile.reviews_count || 0}</div>
          </div>
        </div>
      </div>

      {/* Sub-tabs */}
      <div className="flex items-center gap-1 border-b border-[#1F1F24] pb-1 overflow-x-auto">
        {[
          ["overview", "Обзор"],
          ["lots", `Лоты (${lots.length})`],
          ["chats", `Чаты (${chats.length})`],
          ["orders", `Заказы (${orders.length})`],
          ["logs", "Логи"],
          ["settings", "Настройки"],
        ].map(([id, label]) => (
          <button
            key={id}
            type="button"
            onClick={() => setSubTab(id)}
            className={`px-3.5 py-2 text-xs font-medium rounded-t-lg border-b-2 transition whitespace-nowrap ${
              subTab === id
                ? "border-[#22C55E] text-white bg-[#13251B]/50"
                : "border-transparent text-zinc-400 hover:text-zinc-200"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {subTab === "overview" && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-4">
            <div>
              <h3 className="text-sm font-semibold text-white">Автоматизация</h3>
              <p className="text-xs text-zinc-400">Что Target делает за вас на этом аккаунте</p>
            </div>
            <div className="flex items-center justify-between py-2.5 border-t border-[#1F1F24]">
              <div>
                <div className="text-xs font-medium text-white">Автоподнятие лотов</div>
                <div className="text-[11px] text-zinc-400">Подъём по расписанию</div>
              </div>
              <button
                type="button"
                onClick={handleToggleAutoBump}
                className={`w-10 h-5 rounded-full transition relative ${autoBump ? "bg-[#22C55E]" : "bg-zinc-700"}`}
              >
                <span
                  className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition ${autoBump ? "left-5" : "left-0.5"}`}
                />
              </button>
            </div>
          </div>

          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
            <div>
              <h3 className="text-sm font-semibold text-white">Подключение</h3>
              <p className="text-xs text-zinc-400">
                Обновлено: {profile.last_sync ? new Date(profile.last_sync).toLocaleTimeString() : "—"}
              </p>
            </div>
            <div className="flex items-center justify-between py-2 border-t border-[#1F1F24] text-xs">
              <span className="text-zinc-400">Статус</span>
              <span className="text-[#22C55E]">● Работает</span>
            </div>
            <div className="flex items-center justify-between py-2 border-t border-[#1F1F24] text-xs">
              <span className="text-zinc-400">Голден кей</span>
              <button
                type="button"
                onClick={() => setRebindMode(true)}
                className="px-3 py-1.5 rounded-lg bg-[#1C1C22] hover:bg-[#27272F] text-white text-xs font-medium"
              >
                Обновить ключ
              </button>
            </div>
          </div>
        </div>
      )}

      {subTab === "lots" && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 bg-[#111114] border border-[#1F1F24] rounded-xl p-3">
            <span className="text-xs font-semibold text-white">
              Активные лоты ({profile.active_lots_count || 0} / {lots.length})
            </span>
            <div className="flex flex-wrap items-center gap-2">
              {actionMsg && <span className="text-xs text-[#22C55E]">{actionMsg}</span>}
              <button
                type="button"
                onClick={() => handleBulk(true)}
                className="px-3 py-1.5 rounded-lg bg-[#18181D] border border-[#27272E] text-xs text-white hover:bg-[#23232B]"
              >
                Включить все
              </button>
              <button
                type="button"
                onClick={() => handleBulk(false)}
                className="px-3 py-1.5 rounded-lg bg-[#18181D] border border-orange-900/60 text-xs text-orange-300 hover:bg-orange-950/40"
              >
                Выключить все
              </button>
              <button
                type="button"
                onClick={handleRaiseAll}
                className="px-3 py-1.5 rounded-lg bg-[#13251B] border border-[#1F3D2B] text-xs text-[#22C55E] hover:bg-[#193325]"
              >
                ↑ Поднять все
              </button>
            </div>
          </div>

          {lots.length === 0 ? (
            <div className="bg-[#111114] border border-[#1F1F24] rounded-xl p-6 text-xs text-zinc-400">
              Лоты ещё не загружены или отсутствуют.
            </div>
          ) : (
            <div className="space-y-2">
              {lots.map((lot) => (
                <div
                  key={lot.id}
                  className="bg-[#111114] border border-[#1F1F24] rounded-xl px-4 py-3 flex items-center justify-between gap-4"
                >
                  <div className="min-w-0 flex-1">
                    <div className="text-xs font-medium text-white truncate">
                      {lot.description || lot.title || `Лот #${lot.id}`}
                    </div>
                    <div className="text-[11px] text-zinc-500 mt-0.5">
                      {lot.subcategory || "FunPay"} • #{lot.id}
                    </div>
                  </div>
                  <div className="flex items-center gap-4 shrink-0">
                    <button
                      type="button"
                      onClick={async () => {
                        const val = window.prompt("Новая цена (₽):", String(lot.price || 0));
                        if (val && !Number.isNaN(Number(val))) {
                          await updateLotPrice(lot.id, Number(val));
                          syncAll(true);
                        }
                      }}
                      className="text-xs font-semibold text-[#22C55E] hover:underline"
                    >
                      {Number(lot.price || 0).toFixed(2)} ₽
                    </button>
                    <button
                      type="button"
                      disabled={Boolean(togglingIds[String(lot.id)])}
                      onClick={() => handleToggleLot(lot)}
                      className={`w-9 h-5 rounded-full transition-colors duration-300 ease-out relative ${lot.active ? "bg-[#22C55E]" : "bg-zinc-700"} ${togglingIds[String(lot.id)] ? "opacity-50 cursor-wait" : ""}`}
                    >
                      <span
                        className={`absolute top-0.5 left-0.5 w-4 h-4 rounded-full bg-white transition-transform duration-300 ease-out ${lot.active ? "translate-x-4" : "translate-x-0"}`}
                      />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {subTab === "chats" && (
        <div className="space-y-2">
          {chats.length === 0 ? (
            <div className="bg-[#111114] border border-[#1F1F24] rounded-xl p-6 text-xs text-zinc-400">Чатов пока нет.</div>
          ) : (
            chats.map((ch) => (
              <div
                key={ch.chat_id}
                onClick={() => onOpenChat?.(ch.chat_id)}
                className={`cursor-pointer bg-[#111114] hover:border-[#2E2E38] border rounded-xl px-4 py-3 flex items-center justify-between transition ${
                  ch.unread ? "border-[#22C55E]/50" : "border-[#1F1F24]"
                }`}
              >
                <div className="min-w-0">
                  <div className="text-xs font-semibold text-white">{ch.name || `Чат #${ch.chat_id}`}</div>
                  <div className="text-xs text-zinc-400 truncate mt-0.5">{ch.last_message || "—"}</div>
                </div>
                {ch.unread && (
                  <span className="px-2 py-0.5 rounded-full bg-[#22C55E] text-[#09090B] text-[10px] font-bold">Новое</span>
                )}
              </div>
            ))
          )}
        </div>
      )}

      {subTab === "orders" && (
        <div className="space-y-2">
          {orders.length === 0 ? (
            <div className="bg-[#111114] border border-[#1F1F24] rounded-xl p-6 text-xs text-zinc-400">Заказов пока нет.</div>
          ) : (
            orders.map((o) => (
              <div key={o.order_id} className="bg-[#111114] border border-[#1F1F24] rounded-xl px-4 py-3 flex items-center justify-between">
                <div>
                  <div className="text-xs font-semibold text-white">
                    #{o.order_id} • {o.description || "Заказ"}
                  </div>
                  <div className="text-[11px] text-zinc-400 mt-0.5">
                    Покупатель: {o.buyer || "—"} • {o.status}
                  </div>
                </div>
                <div className="text-xs font-bold text-[#22C55E]">{Number(o.price || 0).toFixed(2)} ₽</div>
              </div>
            ))
          )}
        </div>
      )}

      {subTab === "logs" && (
        <div className="bg-[#0B0B0D] border border-[#1F1F24] rounded-xl p-4 font-mono text-xs space-y-1 max-h-96 overflow-y-auto">
          {logs.length === 0 ? (
            <div className="text-zinc-500">Логов пока нет.</div>
          ) : (
            logs.map((l) => (
              <div key={l.id} className="text-zinc-300">
                <span className="text-zinc-500">[{l.timestamp}]</span>{" "}
                <span className="text-[#22C55E]">[{l.plugin}]</span> {l.message}
              </div>
            ))
          )}
        </div>
      )}

      {subTab === "settings" && (
        <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-4 max-w-2xl">
          <h3 className="text-sm font-semibold text-white">Настройки аккаунта</h3>
          <div className="space-y-2">
            <label className="text-xs text-zinc-400">Новый golden_key</label>
            <div className="flex gap-2">
              <input
                type="password"
                value={goldenKeyInput}
                onChange={(e) => setGoldenKeyInput(e.target.value)}
                placeholder="Вставьте новый golden_key"
                className="flex-1 bg-[#09090B] border border-[#23232A] rounded-xl px-3.5 py-2 text-xs text-white"
              />
              <button
                type="button"
                onClick={handleConnectKey}
                disabled={bindBusy}
                className="px-4 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200"
              >
                Обновить ключ
              </button>
            </div>
            {bindError && <p className="text-xs text-rose-400">{bindError}</p>}
          </div>

          <div className="flex items-center justify-between pt-3 border-t border-[#1F1F24]">
            <div>
              <div className="text-xs font-medium text-white">Автоподнятие лотов</div>
              <div className="text-[11px] text-zinc-400">Автоматически поднимать все лоты по расписанию</div>
            </div>
            <button
              type="button"
              onClick={handleToggleAutoBump}
              className={`w-10 h-5 rounded-full transition relative ${autoBump ? "bg-[#22C55E]" : "bg-zinc-700"}`}
            >
              <span
                className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition ${autoBump ? "left-5" : "left-0.5"}`}
              />
            </button>
          </div>

          <div className="flex items-center justify-between pt-3 border-t border-[#1F1F24]">
            <div>
              <div className="text-xs font-medium text-rose-400">Удалить аккаунт</div>
              <div className="text-[11px] text-zinc-400">Отвязать этот аккаунт FunPay от Target</div>
            </div>
            <button
              type="button"
              onClick={async () => {
                if (!window.confirm(`Удалить аккаунт ${profile?.funpay_username || "FunPay"}?`)) return;
                try {
                  await createClient().delete("/api/funpay/disconnect");
                  localStorage.removeItem("funpay_golden_key");
                  localStorage.removeItem("cache_fp_profile");
                  localStorage.removeItem("cache_fp_lots");
                  localStorage.removeItem("cache_fp_chats");
                  localStorage.removeItem("cache_fp_orders");
                  setProfile(null);
                  window.location.reload();
                } catch (e) {
                  setBindError(e?.response?.data?.detail || e?.message || "Не удалось удалить аккаунт");
                }
              }}
              className="px-3.5 py-1.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs font-medium text-rose-400 hover:bg-rose-500/20"
            >
              🗑 Удалить аккаунт
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

import { useEffect, useState } from "react";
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
    clearLogs,
    autoBump,
    setAutoBump,
    syncAll,
    syncing,
  } = usePulse();

  const [logCategory, setLogCategory] = useState("all"); // all | plugins | services | errors
  const [logQuery, setLogQuery] = useState("");

  const [subTab, setSubTab] = useState("overview"); // overview | lots | chats | orders | logs | settings
  const [rebindMode, setRebindMode] = useState(false);
  const [goldenKeyInput, setGoldenKeyInput] = useState("");
  const [bindBusy, setBindBusy] = useState(false);
  const [bindError, setBindError] = useState("");
  const [cardinalMsg, setCardinalMsg] = useState("");
  const [editingReviewStar, setEditingReviewStar] = useState(null);
  const [helpModal, setHelpModal] = useState(null);
  const [newCmdTrigger, setNewCmdTrigger] = useState("");
  const [newCmdReply, setNewCmdReply] = useState("");
  const [unrepliedReviews, setUnrepliedReviews] = useState([]);
  const [selectedReviews, setSelectedReviews] = useState({});
  const [loadingReviews, setLoadingReviews] = useState(false);
  const [replyingReviews, setReplyingReviews] = useState(false);
  const [reviewsBatchMsg, setReviewsBatchMsg] = useState("");
  const [cardinalCfg, setCardinalCfg] = useState({
    always_online: true,
    greeting_enabled: false,
    greeting_ignore_system: true,
    greeting_only_new: true,
    greeting_cooldown_days: 2,
    greeting_triggers: "",
    greeting_text: "Привет, $chat_name!",
    custom_commands: [],
    confirm_enabled: false,
    confirm_watermark: true,
    confirm_text: "$username, спасибо за подтверждение заказа $order_id!\nЕсли не сложно, оставь, пожалуйста, отзыв!",
    reviews: {
      1: { enabled: false, text: "😔 $username, жаль, что заказ #$order_id ($order_title) не оправдал ожиданий. Напишите нам в чат — всё решим!" },
      2: { enabled: false, text: "🙏 $username, спасибо за обратную связь по заказу #$order_id! Напишите, что можно улучшить." },
      3: { enabled: false, text: "🙂 $username, спасибо за оценку заказа #$order_id! Будем рады помочь снова." },
      4: { enabled: false, text: "✨ $username, спасибо за хороший отзыв по заказу #$order_id ($game)! Ждём вас снова!" },
      5: { enabled: false, text: "🔥 $username, огромное спасибо за 5★ по заказу #$order_id ($order_title)! Удачных покупок!" },
    },
  });

  useEffect(() => {
    try {
      const cached = localStorage.getItem("cardinal_features");
      if (cached) {
        setCardinalCfg((prev) => ({ ...prev, ...JSON.parse(cached) }));
      }
    } catch {
      // ignore
    }
    createClient()
      .get("/api/settings")
      .then((res) => {
        const list = res?.data;
        const item = (Array.isArray(list) ? list : []).find((s) => s.key === "cardinal_features");
        if (item?.value) {
          try {
            const parsed = JSON.parse(item.value);
            localStorage.setItem("cardinal_features", JSON.stringify(parsed));
            setCardinalCfg((prev) => ({ ...prev, ...parsed }));
          } catch {
            // ignore
          }
        }
      })
      .catch(() => {});
  }, []);

  const saveCardinalCfg = async (nextCfg) => {
    setCardinalCfg(nextCfg);
    try {
      localStorage.setItem("cardinal_features", JSON.stringify(nextCfg));
    } catch {
      // ignore
    }
    try {
      await setSetting("cardinal_features", JSON.stringify(nextCfg));
      setCardinalMsg("✓ Настройки сохранены");
      setTimeout(() => setCardinalMsg(""), 2500);
    } catch {
      setCardinalMsg("Сохранено локально (воркер недоступен)");
    }
  };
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
        <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5 text-xs">
              {[
                { id: "all", label: `Все (${logs.length})` },
                { id: "plugins", label: "🔌 Плагины" },
                { id: "services", label: "⚙️ Сервисы" },
                { id: "errors", label: "⚠️ Ошибки" },
              ].map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setLogCategory(t.id)}
                  className={`px-3 py-1.5 rounded-lg border font-medium transition ${
                    logCategory === t.id
                      ? "bg-[#13251B] border-[#22C55E] text-white"
                      : "bg-[#0C0C0E] border-[#1F1F24] text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>
            <div className="flex items-center gap-2">
              <input
                type="text"
                value={logQuery}
                onChange={(e) => setLogQuery(e.target.value)}
                placeholder="🔍 Поиск по логам..."
                className="w-48 bg-[#0C0C0E] border border-[#1F1F24] rounded-lg px-3 py-1.5 text-xs text-white outline-none focus:border-[#22C55E]"
              />
              <button
                type="button"
                onClick={clearLogs}
                className="px-3 py-1.5 rounded-lg bg-[#0C0C0E] border border-[#1F1F24] text-xs text-zinc-400 hover:text-white"
              >
                🗑 Очистить
              </button>
            </div>
          </div>

          <div className="bg-[#0B0B0D] border border-[#1F1F24] rounded-xl p-3 font-mono text-xs space-y-1.5 max-h-[28rem] overflow-y-auto">
            {(() => {
              const q = logQuery.trim().toLowerCase();
              const isPluginEntry = (l) => {
                if (l.category === "plugins") return true;
                const p = String(l.plugin || "").toLowerCase();
                return ["autorobux", "cardinal", "autoraise", "autodelivery", "autoreply"].some((k) => p.includes(k));
              };
              const list = [...logs].reverse().filter((l) => {
                const lvl = String(l.level || "info").toLowerCase();
                if (logCategory === "errors" && lvl !== "error" && lvl !== "warn") return false;
                if (logCategory === "plugins" && !isPluginEntry(l)) return false;
                if (logCategory === "services" && isPluginEntry(l)) return false;
                if (q) {
                  const hay = `${l.message || ""} ${l.plugin || ""} ${l.account || ""}`.toLowerCase();
                  if (!hay.includes(q)) return false;
                }
                return true;
              });
              if (list.length === 0) {
                return <div className="py-6 text-center text-zinc-500">Логов по выбранному фильтру пока нет.</div>;
              }
              return list.map((l) => {
                const lvl = String(l.level || "info").toLowerCase();
                const badgeCls =
                  lvl === "error"
                    ? "bg-red-500/15 text-red-400 border-red-500/30"
                    : lvl === "warn"
                    ? "bg-amber-500/15 text-amber-300 border-amber-500/30"
                    : "bg-[#22C55E]/15 text-[#22C55E] border-[#22C55E]/30";
                return (
                  <div key={l.id} className="flex flex-wrap items-start gap-2 py-1 border-b border-[#141418] last:border-0 text-zinc-300">
                    <span className="text-zinc-500 shrink-0">[{l.timestamp}]</span>
                    <span className={`px-1.5 py-0.2 rounded border text-[10px] shrink-0 ${badgeCls}`}>
                      {lvl.toUpperCase()}
                    </span>
                    <span className="px-1.5 py-0.2 rounded bg-[#18181B] border border-[#27272A] text-zinc-300 text-[10px] shrink-0">
                      {l.plugin || "Worker"}
                    </span>
                    <span className="break-words text-zinc-200">{l.message}</span>
                  </div>
                );
              });
            })()}
          </div>
        </div>
      )}

      {subTab === "settings" && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 items-start">
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-4">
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

          {cardinalMsg && <div className="text-xs text-[#22C55E]">{cardinalMsg}</div>}
        </div>

          {/* 0. Вечный онлайн */}
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 flex items-center justify-between gap-4">
            <div>
              <div className="text-xs font-semibold text-white">🟢 Вечный онлайн</div>
              <div className="text-[11px] text-zinc-400">
                Поддерживает статус «Онлайн» на FunPay 24/7 за счёт регулярной активности сессии
              </div>
            </div>
            <button
              type="button"
              onClick={() => saveCardinalCfg({ ...cardinalCfg, always_online: !(cardinalCfg.always_online ?? true) })}
              className={`w-10 h-5 rounded-full transition relative ${
                (cardinalCfg.always_online ?? true) ? "bg-[#22C55E]" : "bg-zinc-700"
              }`}
            >
              <span
                className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition ${
                  (cardinalCfg.always_online ?? true) ? "left-5" : "left-0.5"
                }`}
              />
            </button>
          </div>

          {/* 1. Приветственное сообщение */}
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
            <div className="flex items-center justify-between">
              <div>
                <div className="text-xs font-semibold text-white">👋 Приветственное сообщение</div>
                <div className="text-[11px] text-zinc-400">Автоматическое приветствие новых покупателей в чате</div>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setHelpModal("greeting")}
                  className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-zinc-300 hover:text-white"
                >
                  📖 Инструкция
                </button>
                <button
                  type="button"
                  onClick={() => saveCardinalCfg({ ...cardinalCfg, greeting_enabled: !cardinalCfg.greeting_enabled })}
                  className={`w-10 h-5 rounded-full transition relative ${cardinalCfg.greeting_enabled ? "bg-[#22C55E]" : "bg-zinc-700"}`}
                >
                  <span className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition ${cardinalCfg.greeting_enabled ? "left-5" : "left-0.5"}`} />
                </button>
              </div>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-[11px]">
              <label className="flex items-center justify-between bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 cursor-pointer">
                <span className="text-zinc-300">Игнорировать системные сообщения</span>
                <input
                  type="checkbox"
                  checked={!!cardinalCfg.greeting_ignore_system}
                  onChange={(e) => saveCardinalCfg({ ...cardinalCfg, greeting_ignore_system: e.target.checked })}
                />
              </label>
              <label className="flex items-center justify-between bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 cursor-pointer">
                <span className="text-zinc-300">Только в новых диалогах</span>
                <input
                  type="checkbox"
                  checked={!!cardinalCfg.greeting_only_new}
                  onChange={(e) => saveCardinalCfg({ ...cardinalCfg, greeting_only_new: e.target.checked })}
                />
              </label>
            </div>
            <div className="flex items-center gap-2">
              <span className="text-[11px] text-zinc-400">Кулдаун (дн.):</span>
              <input
                type="number"
                min={0}
                value={cardinalCfg.greeting_cooldown_days ?? 2}
                onChange={(e) => setCardinalCfg({ ...cardinalCfg, greeting_cooldown_days: Number(e.target.value || 0) })}
                className="w-20 bg-[#09090B] border border-[#23232A] rounded-lg px-2.5 py-1 text-xs text-white"
              />
            </div>
            <div className="space-y-1">
              <div className="text-[11px] text-zinc-400">
                Триггеры приветствия (через запятую, например: <code className="text-zinc-300">привет, тут, здравствуй</code> — пусто = на любое первое сообщение)
              </div>
              <input
                type="text"
                value={cardinalCfg.greeting_triggers || ""}
                onChange={(e) => setCardinalCfg({ ...cardinalCfg, greeting_triggers: e.target.value })}
                placeholder="привет, тут, здравствуй, ку (или оставьте пустым)"
                className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-1.5 text-xs text-white"
              />
            </div>
            <textarea
              rows={2}
              value={cardinalCfg.greeting_text}
              onChange={(e) => setCardinalCfg({ ...cardinalCfg, greeting_text: e.target.value })}
              placeholder="Привет, $chat_name!"
              className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white"
            />
            <button
              type="button"
              onClick={() => saveCardinalCfg(cardinalCfg)}
              className="px-3.5 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-white hover:border-[#22C55E]/50"
            >
              Сохранить приветствие
            </button>
          </div>

          {/* 2. Ответ на подтверждение заказа */}
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
            <div className="flex items-center justify-between">
              <div>
                <div className="text-xs font-semibold text-white">✅ Ответ на подтверждение заказа</div>
                <div className="text-[11px] text-zinc-400">Переменные: $username, $order_id</div>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setHelpModal("confirm")}
                  className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-zinc-300 hover:text-white"
                >
                  📖 Инструкция
                </button>
                <button
                  type="button"
                  onClick={() => saveCardinalCfg({ ...cardinalCfg, confirm_enabled: !cardinalCfg.confirm_enabled })}
                  className={`w-10 h-5 rounded-full transition relative ${cardinalCfg.confirm_enabled ? "bg-[#22C55E]" : "bg-zinc-700"}`}
                >
                  <span className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition ${cardinalCfg.confirm_enabled ? "left-5" : "left-0.5"}`} />
                </button>
              </div>
            </div>
            <label className="flex items-center justify-between bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-[11px] cursor-pointer">
              <span className="text-zinc-300">Вотермарка сообщений</span>
              <input
                type="checkbox"
                checked={!!cardinalCfg.confirm_watermark}
                onChange={(e) => saveCardinalCfg({ ...cardinalCfg, confirm_watermark: e.target.checked })}
              />
            </label>
            <div className="space-y-1">
              <div className="text-[11px] text-zinc-400">
                Триггеры приветствия (через запятую, например: <code className="text-zinc-300">привет, тут, здравствуй</code> — пусто = на любое первое сообщение)
              </div>
              <input
                type="text"
                value={cardinalCfg.greeting_triggers || ""}
                onChange={(e) => setCardinalCfg({ ...cardinalCfg, greeting_triggers: e.target.value })}
                placeholder="привет, тут, здравствуй, ку (или оставьте пустым)"
                className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-1.5 text-xs text-white"
              />
            </div>
            <textarea
              rows={2}
              disabled={!cardinalCfg.confirm_watermark}
              value={cardinalCfg.confirm_text}
              onChange={(e) => setCardinalCfg({ ...cardinalCfg, confirm_text: e.target.value })}
              className={`w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white ${
                !cardinalCfg.confirm_watermark ? "opacity-50 cursor-not-allowed" : ""
              }`}
            />
            <button
              type="button"
              disabled={!cardinalCfg.confirm_watermark}
              onClick={() => saveCardinalCfg(cardinalCfg)}
              className="px-3.5 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-white hover:border-[#22C55E]/50 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              Сохранить ответ на подтверждение
            </button>
          </div>

          {/* 3. Ответ на отзывы */}
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <div>
                <div className="text-xs font-semibold text-white">⭐ Ответ на отзывы</div>
                <div className="text-[11px] text-zinc-400">Автоответ на отзывы покупателей по количеству звёзд</div>
              </div>
              <button
                type="button"
                onClick={() => setHelpModal("reviews")}
                className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-zinc-300 hover:text-white shrink-0"
              >
                📖 Инструкция
              </button>
            </div>
            {[1, 2, 3, 4, 5].map((stars) => {
              const r = cardinalCfg.reviews?.[stars] || { enabled: false, text: "" };
              const isEditing = editingReviewStar === stars;
              return (
                <div key={stars} className="bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs text-amber-400 w-20 shrink-0">{"★".repeat(stars)}</span>
                    <button
                      type="button"
                      onClick={() =>
                        saveCardinalCfg({
                          ...cardinalCfg,
                          reviews: { ...cardinalCfg.reviews, [stars]: { ...r, enabled: !r.enabled } },
                        })
                      }
                      className={`w-9 h-5 rounded-full transition relative shrink-0 ${r.enabled ? "bg-[#22C55E]" : "bg-zinc-700"}`}
                    >
                      <span className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition ${r.enabled ? "left-4" : "left-0.5"}`} />
                    </button>
                    <span className="flex-1 text-[11px] text-zinc-400 truncate">{r.text || "Текст не задан"}</span>
                    <button
                      type="button"
                      onClick={() => setEditingReviewStar(isEditing ? null : stars)}
                      className="px-2 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-xs hover:border-[#22C55E]/50"
                      title="Редактировать текст"
                    >
                      ✏️
                    </button>
                  </div>
                  {isEditing && (
                    <div className="space-y-2 pt-1 border-t border-[#1F1F24]">
                      <textarea
                        rows={2}
                        value={r.text}
                        onChange={(e) =>
                          setCardinalCfg({
                            ...cardinalCfg,
                            reviews: { ...cardinalCfg.reviews, [stars]: { ...r, text: e.target.value } },
                          })
                        }
                        placeholder={`Ответ на ${stars}★`}
                        className="w-full bg-[#111114] border border-[#27272E] rounded-lg px-2.5 py-1.5 text-xs text-white outline-none"
                      />
                      <div className="text-[10px] text-zinc-500">
                        Переменные: $username, $order_id, $order_title, $game, $date, $time
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => saveCardinalCfg(cardinalCfg)}
                className="px-3.5 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-white hover:border-[#22C55E]/50"
              >
                Сохранить ответы на отзывы
              </button>
              <button
                type="button"
                disabled={loadingReviews}
                onClick={async () => {
                  setLoadingReviews(true);
                  setReviewsBatchMsg("");
                  try {
                    const { data } = await createClient().get("/api/funpay/reviews/unreplied");
                    const list = Array.isArray(data) ? data : [];
                    setUnrepliedReviews(list);
                    const sel = {};
                    list.forEach((rv) => {
                      sel[rv.order_id] = true;
                    });
                    setSelectedReviews(sel);
                    if (list.length === 0) {
                      setReviewsBatchMsg("Все отзывы уже с ответами.");
                    }
                  } catch (e) {
                    setReviewsBatchMsg(e?.response?.data?.detail || "Не удалось загрузить отзывы");
                  } finally {
                    setLoadingReviews(false);
                  }
                }}
                className="px-3.5 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-sky-400 hover:border-sky-400 disabled:opacity-50"
              >
                {loadingReviews ? "Поиск..." : "🔍 Найти отзывы без ответа"}
              </button>
            </div>
            {reviewsBatchMsg && <div className="text-[11px] text-zinc-300">{reviewsBatchMsg}</div>}
            {unrepliedReviews.length > 0 && (
              <div className="bg-[#09090B] border border-[#23232A] rounded-xl p-3 space-y-2.5">
                <div className="flex items-center justify-between text-[11px]">
                  <span className="text-zinc-300 font-medium">
                    Найдено отзывов без ответа: {unrepliedReviews.length}
                  </span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => {
                        const all = {};
                        unrepliedReviews.forEach((rv) => {
                          all[rv.order_id] = true;
                        });
                        setSelectedReviews(all);
                      }}
                      className="text-sky-400 hover:underline"
                    >
                      Выбрать все
                    </button>
                    <button
                      type="button"
                      onClick={() => setSelectedReviews({})}
                      className="text-zinc-400 hover:underline"
                    >
                      Снять все
                    </button>
                  </div>
                </div>
                <div className="max-h-56 overflow-y-auto space-y-1.5 pr-1">
                  {unrepliedReviews.map((rv) => (
                    <label
                      key={rv.order_id}
                      className="flex items-start gap-2.5 bg-[#111114] border border-[#1F1F24] rounded-lg p-2 cursor-pointer text-[11px]"
                    >
                      <input
                        type="checkbox"
                        checked={Boolean(selectedReviews[rv.order_id])}
                        onChange={(e) =>
                          setSelectedReviews((prev) => ({ ...prev, [rv.order_id]: e.target.checked }))
                        }
                        className="mt-0.5"
                      />
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-semibold text-white">
                            {"★".repeat(rv.stars || 5)} · {rv.author}
                          </span>
                          <span className="font-mono text-zinc-500">#{rv.order_id}</span>
                        </div>
                        {rv.text && <div className="text-zinc-300 truncate">{rv.text}</div>}
                        {rv.order_title && <div className="text-[10px] text-zinc-500 truncate">{rv.order_title}</div>}
                      </div>
                    </label>
                  ))}
                </div>
                <button
                  type="button"
                  disabled={
                    replyingReviews || unrepliedReviews.filter((rv) => selectedReviews[rv.order_id]).length === 0
                  }
                  onClick={async () => {
                    const chosen = unrepliedReviews.filter((rv) => selectedReviews[rv.order_id]);
                    if (!chosen.length) return;
                    setReplyingReviews(true);
                    setReviewsBatchMsg("Отправляем ответы по шаблонам...");
                    try {
                      await saveCardinalCfg(cardinalCfg);
                      const { data } = await createClient().post("/api/funpay/reviews/reply", { items: chosen });
                      const sentSet = new Set(data?.sent_ids || []);
                      setUnrepliedReviews((prev) => prev.filter((rv) => !sentSet.has(rv.order_id)));
                      const errPart = data?.errors?.length ? ` (ошибок: ${data.errors.length})` : "";
                      setReviewsBatchMsg(`✓ Отвечено: ${data?.sent || 0}${errPart}`);
                    } catch (e) {
                      setReviewsBatchMsg(e?.response?.data?.detail || "Ошибка массового ответа");
                    } finally {
                      setReplyingReviews(false);
                    }
                  }}
                  className="px-3.5 py-1.5 rounded-xl bg-[#22C55E] text-[#09090B] text-xs font-semibold hover:bg-[#16A34A] disabled:opacity-50"
                >
                  {replyingReviews
                    ? "Отправка..."
                    : `📨 Ответить по шаблонам (${unrepliedReviews.filter((rv) => selectedReviews[rv.order_id]).length})`}
                </button>
              </div>
            )}
          </div>

          {/* 4. Команды и триггеры в чате (!робуксы, тут? и др.) */}
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
            <div>
              <div className="text-xs font-semibold text-white">🤖 Команды и триггеры в чате</div>
              <div className="text-[11px] text-zinc-400">
                Задайте команды (например, <code className="text-zinc-300">!робуксы</code>) или слова-триггеры (например, <code className="text-zinc-300">тут?</code>) — бот сам ответит в чат
              </div>
            </div>
            <div className="space-y-2">
              {(cardinalCfg.custom_commands || []).map((cmd, idx) => (
                <div key={idx} className="bg-[#09090B] border border-[#23232A] rounded-xl p-2.5 flex items-start gap-2.5">
                  <button
                    type="button"
                    onClick={() => {
                      const next = [...(cardinalCfg.custom_commands || [])];
                      next[idx] = { ...cmd, enabled: cmd.enabled === false };
                      saveCardinalCfg({ ...cardinalCfg, custom_commands: next });
                    }}
                    className={`w-9 h-5 rounded-full transition relative shrink-0 mt-0.5 ${
                      cmd.enabled !== false ? "bg-[#22C55E]" : "bg-zinc-700"
                    }`}
                  >
                    <span
                      className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition ${
                        cmd.enabled !== false ? "left-4" : "left-0.5"
                      }`}
                    />
                  </button>
                  <div className="flex-1 min-w-0 space-y-1">
                    <div className="text-xs font-mono font-semibold text-[#22C55E]">{cmd.trigger}</div>
                    <div className="text-[11px] text-zinc-300 whitespace-pre-wrap break-words">{cmd.reply}</div>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      const next = (cardinalCfg.custom_commands || []).filter((_, i) => i !== idx);
                      saveCardinalCfg({ ...cardinalCfg, custom_commands: next });
                    }}
                    className="px-2 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-red-400 hover:border-red-500/40"
                    title="Удалить команду"
                  >
                    ✕
                  </button>
                </div>
              ))}
            </div>
            <div className="bg-[#09090B] border border-[#23232A] rounded-xl p-3 space-y-2">
              <input
                type="text"
                value={newCmdTrigger}
                onChange={(e) => setNewCmdTrigger(e.target.value)}
                placeholder="Команда или слово (напр. !робуксы или тут?, работаешь?)"
                className="w-full bg-[#111114] border border-[#27272E] rounded-lg px-2.5 py-1.5 text-xs text-white outline-none"
              />
              <textarea
                rows={2}
                value={newCmdReply}
                onChange={(e) => setNewCmdReply(e.target.value)}
                placeholder="Ответ бота (можно использовать $username / $chat_name)"
                className="w-full bg-[#111114] border border-[#27272E] rounded-lg px-2.5 py-1.5 text-xs text-white outline-none"
              />
              <button
                type="button"
                onClick={() => {
                  const trig = newCmdTrigger.trim();
                  const rep = newCmdReply.trim();
                  if (!trig || !rep) return;
                  const next = [...(cardinalCfg.custom_commands || []), { trigger: trig, reply: rep, enabled: true }];
                  setNewCmdTrigger("");
                  setNewCmdReply("");
                  saveCardinalCfg({ ...cardinalCfg, custom_commands: next });
                }}
                className="px-3.5 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200"
              >
                + Добавить команду
              </button>
            </div>
          </div>
        </div>
      )}

      {helpModal && (
        <div
          className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4"
          onClick={() => setHelpModal(null)}
        >
          <div
            className="w-full max-w-md bg-[#111114] border border-[#27272A] rounded-2xl p-5 space-y-3"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between">
              <div className="text-sm font-semibold text-white">
                {helpModal === "greeting" && "👋 Приветственное сообщение"}
                {helpModal === "confirm" && "✅ Ответ на подтверждение заказа"}
                {helpModal === "reviews" && "⭐ Ответ на отзывы"}
              </div>
              <button
                type="button"
                onClick={() => setHelpModal(null)}
                className="text-zinc-400 hover:text-white text-sm"
              >
                ✕
              </button>
            </div>
            <div className="text-xs text-zinc-300 space-y-2 leading-relaxed">
              {helpModal === "greeting" && (
                <>
                  <p>Отправляет приветствие покупателю, когда он впервые пишет вам в чат (с учётом кулдауна в днях).</p>
                  <p className="text-zinc-400">Доступные переменные:</p>
                  <div className="bg-[#09090B] border border-[#23232A] rounded-xl p-2.5 font-mono text-[11px] text-[#22C55E] space-y-1">
                    <div>$chat_name — имя/ник собеседника</div>
                    <div>$date — текущая дата (ДД.ММ.ГГГГ)</div>
                    <div>$time — текущее время (ЧЧ:ММ)</div>
                  </div>
                </>
              )}
              {helpModal === "confirm" && (
                <>
                  <p>Отправляет сообщение покупателю сразу после того, как он нажмёт «Подтвердить выполнение заказа».</p>
                  <p className="text-zinc-400">Доступные переменные:</p>
                  <div className="bg-[#09090B] border border-[#23232A] rounded-xl p-2.5 font-mono text-[11px] text-[#22C55E] space-y-1">
                    <div>$username — ник покупателя</div>
                    <div>$order_id — ID заказа (без #)</div>
                    <div>$order_title — название лота</div>
                    <div>$date — текущая дата</div>
                    <div>$time — текущее время</div>
                  </div>
                </>
              )}
              {helpModal === "reviews" && (
                <>
                  <p>Автоматически отвечает на новый отзыв покупателя в зависимости от поставленной оценки (от 1★ до 5★).</p>
                  <p className="text-zinc-400">Доступные переменные:</p>
                  <div className="bg-[#09090B] border border-[#23232A] rounded-xl p-2.5 font-mono text-[11px] text-[#22C55E] space-y-1">
                    <div>$username — ник покупателя</div>
                    <div>$order_id — ID заказа (без #)</div>
                    <div>$order_title — название заказа</div>
                    <div>$game — название игры</div>
                    <div>$date / $time — дата и время</div>
                  </div>
                </>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

import { useEffect, useMemo, useRef, useState } from "react";
import { usePulse } from "../context/PulseContext";
import { getFinanceOverview, getFunpayProxy } from "../api/workerApi";

function localDateKey(d) {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function extractOrderDayKey(o) {
  const iso = o?.date_iso || o?.created_at;
  if (iso) {
    const dt = new Date(iso);
    if (!Number.isNaN(dt.getTime())) return localDateKey(dt);
    const mIso = String(iso).match(/^(\d{4}-\d{2}-\d{2})/);
    if (mIso) return mIso[1];
  }
  const raw = String(o?.date || "").trim();
  const mDot = raw.match(/^(\d{2})\.(\d{2})(?:\.(\d{2,4}))?/);
  if (mDot) {
    const dd = Number(mDot[1]);
    const mm = Number(mDot[2]);
    const now = new Date();
    let yy = mDot[3] ? Number(mDot[3]) : now.getFullYear();
    if (yy < 100) yy += 2000;
    if (!mDot[3] && mm > now.getMonth() + 1) yy -= 1;
    return `${yy}-${String(mm).padStart(2, "0")}-${String(dd).padStart(2, "0")}`;
  }
  return "";
}

export default function HomePage({ onNavigate, workspaceMode = "target" }) {
  const { profile, chats, orders, lotsData, socketConnected, syncAll } = usePulse();
  const [daysRange, setDaysRange] = useState(7);
  const [financeData, setFinanceData] = useState(null);
  const [selectedDayIdx, setSelectedDayIdx] = useState(null);
  const finReqRef = useRef(0);
  const [workTab, setWorkTab] = useState("all");
  // null = ещё не проверили, true = прокси подключён, false = нужен прокси
  const [proxyConfigured, setProxyConfigured] = useState(null);
  // Баннер можно скрыть вручную (запоминаем между перезапусками)
  const [proxyBannerDismissed, setProxyBannerDismissed] = useState(
    () => localStorage.getItem("ru_proxy_banner_dismissed") === "1"
  );

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const data = await getFunpayProxy();
        if (!cancelled) setProxyConfigured(Boolean(data?.enabled && data?.address));
      } catch {
        // воркер недоступен — не показываем баннер, чтобы не мешать
        if (!cancelled) setProxyConfigured(true);
      }
    };
    load();
    const timer = setInterval(load, 60000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, []);

  const safeOrders = Array.isArray(orders) ? orders : [];

  useEffect(() => {
    const reqId = ++finReqRef.current;
    const period = daysRange <= 7 ? "week" : "month";
    getFinanceOverview({ period })
      .then((res) => {
        if (finReqRef.current === reqId) setFinanceData(res);
      })
      .catch(() => {});
  }, [daysRange, safeOrders.length]);

  const safeChats = Array.isArray(chats) ? chats : [];
  const unreadChats = safeChats.filter((c) => c.unread).length;
  const waitingOrders = safeOrders.filter((o) =>
    ["paid", "pending", "open"].includes(String(o.status || "").toLowerCase())
  );

  const chartDays = useMemo(() => {
    const arr = [];
    const byKey = new Map();
    const now = new Date();
    for (let i = daysRange - 1; i >= 0; i--) {
      const d = new Date(now);
      d.setDate(now.getDate() - i);
      const label = d.toLocaleDateString("ru-RU", { day: "numeric", month: "short" }).replace(".", "");
      const fullLabel = d.toLocaleDateString("ru-RU", { day: "numeric", month: "long", year: "numeric" });
      const key = localDateKey(d);
      const item = { key, label, fullLabel, created: 0, completed: 0, sum: 0 };
      arr.push(item);
      byKey.set(key, item);
    }

    for (const pt of financeData?.chart || []) {
      const item = byKey.get(String(pt.date || "").slice(0, 10));
      if (item) {
        const comp = Number(pt.orders || 0);
        const cr = Number(pt.created_orders ?? comp);
        item.created = Math.max(cr, comp);
        item.completed = comp;
        item.sum = Number(pt.revenue || 0);
      }
    }

    const liveMap = new Map();
    for (const o of safeOrders) {
      const key = extractOrderDayKey(o);
      if (!key || !byKey.has(key)) continue;
      if (!liveMap.has(key)) liveMap.set(key, { created: 0, completed: 0, sum: 0 });
      const bucket = liveMap.get(key);
      bucket.created += 1;
      const st = String(o.status || "").toUpperCase();
      if (st.includes("CLOSED") || st.includes("COMPLET") || st.includes("DONE") || st.includes("CONFIRM")) {
        bucket.completed += 1;
        bucket.sum += Number(o.price || 0);
      }
    }
    for (const [key, b] of liveMap.entries()) {
      const item = byKey.get(key);
      if (item) {
        item.created = Math.max(item.created, b.created);
        item.completed = Math.max(item.completed, b.completed);
        item.sum = Math.max(item.sum, b.sum);
      }
    }
    return arr;
  }, [safeOrders, daysRange, financeData]);

  const rangeTotals = useMemo(
    () =>
      chartDays.reduce(
        (acc, d) => ({
          created: acc.created + d.created,
          completed: acc.completed + d.completed,
          sum: acc.sum + d.sum,
        }),
        { created: 0, completed: 0, sum: 0 }
      ),
    [chartDays]
  );

  const activeDay =
    chartDays[
      selectedDayIdx !== null && selectedDayIdx >= 0 && selectedDayIdx < chartDays.length
        ? selectedDayIdx
        : chartDays.length - 1
    ] || null;

  const maxVal = Math.max(3, ...chartDays.map((d) => Math.max(d.created, d.completed)));
  const todayStr = activeDay?.fullLabel || new Date().toLocaleDateString("ru-RU", {
    day: "numeric",
    month: "long",
    year: "numeric",
  });

  return (
    <div className="space-y-4">
      {/* Top Hero Card */}
      <div className="ft-hero relative overflow-hidden rounded-3xl p-6">
        <div className="pointer-events-none absolute right-48 top-1/2 -translate-y-1/2 hidden lg:flex ft-hero-tile w-28 h-28 rounded-[28px] items-center justify-center text-white text-6xl font-black italic">
          F
        </div>
        <div className="relative flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2.5">
              {workspaceMode === "funpay" && profile?.avatar_url ? (
                <img src={profile.avatar_url} alt="" className="w-8 h-8 rounded-lg object-cover border border-[#22C55E]/30" />
              ) : (
                <div className="w-8 h-8 rounded-lg bg-[#16281D] border border-[#22C55E]/30 flex items-center justify-center text-[#22C55E] font-bold text-sm">
                  {workspaceMode === "funpay" ? "F" : "T"}
                </div>
              )}
              <h1 className="text-2xl font-bold text-white">
                {workspaceMode === "funpay" ? "Аккаунт " : "Добро пожаловать в "}
                <span className="ft-grad-text">
                  {workspaceMode === "funpay" ? profile?.funpay_username || "FunPay" : "FunPay Target"}
                </span>
              </h1>
              <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-medium bg-[#22C55E]/10 text-[#22C55E] border border-[#22C55E]/25">
                <span className="w-1.5 h-1.5 rounded-full bg-[#22C55E]" />
                {workspaceMode === "funpay"
                  ? `Лотов активно: ${lotsData?.active_lots_count ?? profile?.active_lots_count ?? 0}`
                  : `Аккаунтов онлайн: ${profile ? 1 : 0}`}
              </span>
              <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-medium bg-[#18181B] text-zinc-300 border border-[#27272A]">
                <span className={`w-1.5 h-1.5 rounded-full ${socketConnected ? "bg-[#22C55E]" : "bg-amber-400"}`} />
                {socketConnected ? "FunPay отвечает" : "Опрос сервера"}
              </span>
            </div>
            <p className="text-xs text-zinc-400">
              {workspaceMode === "funpay"
                ? `Рейтинг ${profile?.rating || "—"} • Отзывов: ${profile?.reviews_count || 0} • Управление лотами, плагинами и заказами аккаунта.`
                : "Заказы, диалоги, динамика и аккаунты FunPay в одном окне."}
            </p>
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <button
                type="button"
                onClick={() => onNavigate("plugins")}
                className="px-3.5 py-2 rounded-xl bg-white text-black font-semibold text-xs hover:bg-zinc-200 transition"
              >
                Открыть плагины →
              </button>
              <button
                type="button"
                onClick={() => onNavigate(workspaceMode === "funpay" ? "lots" : "autodelivery")}
                className="px-3.5 py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-zinc-200 text-xs font-medium hover:border-zinc-500 transition"
              >
                {workspaceMode === "funpay" ? "📦 Лоты аккаунта" : "⚡ Автовыдача"}
              </button>
              <button
                type="button"
                onClick={() => onNavigate("accounts")}
                className="px-3.5 py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-zinc-200 text-xs font-medium hover:border-zinc-500 transition"
              >
                {workspaceMode === "funpay" ? "⚙ Профиль аккаунта" : "+ Добавить аккаунт"}
              </button>
            </div>
          </div>

          <div className="flex items-center gap-3 self-start lg:self-center">
            <div
              onClick={() => onNavigate("accounts")}
              className="cursor-pointer px-4 py-2.5 rounded-xl bg-[#111114]/90 border border-[#27272A] hover:border-[#22C55E]/40 transition text-right"
            >
              <div className="text-[11px] text-zinc-400">Баланс FunPay</div>
              <div className="text-base font-bold text-[#22C55E]">
                {profile ? `${Number(profile.balance || 0).toFixed(2)} ₽` : "Не привязан"}
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* RU Proxy Banner — показываем только если прокси НЕ подключён */}
      {proxyConfigured === false && !proxyBannerDismissed && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#3A2E1E] bg-[#14110C] px-4 py-3">
          <div className="flex items-start gap-3">
            <div className="w-7 h-7 rounded-full bg-amber-500/10 border border-amber-500/30 flex items-center justify-center text-amber-400 text-xs shrink-0 mt-0.5">
              !
            </div>
            <div>
              <div className="text-xs font-semibold text-white">
                FunPay часто блокирует серверные IP — подключите RU-прокси
              </div>
              <div className="text-[11px] text-zinc-400 mt-0.5">
                Для стабильной работы заказов и чатов добавьте индивидуальный российский IPv4-прокси в настройках.
              </div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                setProxyBannerDismissed(true);
                try {
                  localStorage.setItem("ru_proxy_banner_dismissed", "1");
                } catch {
                  /* ignore */
                }
              }}
              className="px-2.5 py-1.5 rounded-xl text-[11px] text-zinc-500 hover:text-zinc-300 transition"
            >
              Скрыть
            </button>
            <button
              type="button"
              onClick={() => onNavigate("settings")}
              className="px-3.5 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs font-medium text-zinc-200 hover:border-[#22C55E]/50 transition"
            >
              Настроить RU-прокси
            </button>
          </div>
        </div>
      )}

      {/* 4 KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        <div
          onClick={() => onNavigate("orders")}
          className="cursor-pointer bg-[#111114] hover:border-[#2E2E38] border border-[#1F1F24] rounded-2xl p-4 transition"
        >
          <div className="text-xs text-zinc-400">Ждут выдачи</div>
          <div className="text-2xl font-bold text-white mt-1.5">{waitingOrders.length}</div>
          <div className="text-[11px] text-zinc-500 mt-1">В загруженных заказах</div>
        </div>

        <div
          onClick={() => onNavigate("inbox")}
          className="cursor-pointer bg-[#111114] hover:border-[#2E2E38] border border-[#1F1F24] rounded-2xl p-4 transition"
        >
          <div className="text-xs text-zinc-400">Непрочитанные чаты</div>
          <div className="text-2xl font-bold text-white mt-1.5">{unreadChats}</div>
          <div className="text-[11px] text-zinc-500 mt-1">Всего диалогов: {chats.length}</div>
        </div>

        <div
          onClick={() => onNavigate("accounts")}
          className="cursor-pointer bg-[#111114] hover:border-[#2E2E38] border border-[#1F1F24] rounded-2xl p-4 transition"
        >
          <div className="text-xs text-zinc-400">Подключённые аккаунты</div>
          <div className="text-2xl font-bold text-[#22C55E] mt-1.5">{profile ? 1 : 0}</div>
          <div className="text-[11px] text-zinc-500 mt-1">
            {profile ? "Все сессии активны" : "Нажмите для привязки"}
          </div>
        </div>

        <div
          onClick={() => onNavigate("accounts")}
          className="cursor-pointer bg-[#111114] hover:border-[#2E2E38] border border-[#1F1F24] rounded-2xl p-4 transition flex flex-col justify-between"
        >
          <div className="text-xs text-zinc-400">Площадки</div>
          <div className="mt-2 flex items-center justify-between bg-[#18181B] border border-[#27272A] rounded-xl px-3 py-2">
            <div className="flex items-center gap-2">
              <span className="w-5 h-5 rounded bg-blue-600/20 text-blue-400 text-[11px] font-bold flex items-center justify-center">
                F
              </span>
              <span className="text-xs font-medium text-white">FunPay</span>
            </div>
            <span className="text-[11px] text-[#22C55E]">• Работают: {profile ? 1 : 0} →</span>
          </div>
        </div>
      </div>

      {/* Order Dynamics */}
      <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-white">Динамика заказов</h2>
            <p className="text-[11px] text-zinc-500 mt-0.5">
              {profile?.funpay_username || "Аккаунт"} • по дате создания • время Москвы
            </p>
          </div>
          <div className="flex items-center gap-1 bg-[#18181B] border border-[#27272A] rounded-xl p-1">
            {[7, 14, 30].map((d) => (
              <button
                key={d}
                type="button"
                onClick={() => {
                  setSelectedDayIdx(null);
                  setDaysRange(d);
                }}
                className={`px-2.5 py-1 rounded-lg text-[11px] font-medium transition ${
                  daysRange === d
                    ? "bg-[#22C55E]/15 text-[#22C55E] border border-[#22C55E]/30"
                    : "text-zinc-400 hover:text-white"
                }`}
              >
                {d} дней
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 border-y border-[#1F1F24] py-3">
          <div>
            <div className="text-[11px] text-zinc-400">Заказов создано ({daysRange} дн.)</div>
            <div className="text-xl font-bold text-white mt-0.5">{rangeTotals.created}</div>
          </div>
          <div>
            <div className="text-[11px] text-zinc-400">Завершены ({daysRange} дн.)</div>
            <div className="text-xl font-bold text-white mt-0.5">{rangeTotals.completed}</div>
          </div>
          <div>
            <div className="text-[11px] text-zinc-400 flex items-center gap-1.5">
              <span>Сумма завершённых ({daysRange} дн.)</span>
              {financeData?.is_complete === false && (
                <span className="px-1.5 py-0.5 rounded text-[9px] bg-amber-500/15 text-amber-300 border border-amber-400/30">
                  обновляется…
                </span>
              )}
            </div>
            <div className="text-xl font-bold text-[#22C55E] mt-0.5">
              {financeData?.is_complete === false
                ? "⏳ Обновляется…"
                : rangeTotals.sum > 0
                ? `${rangeTotals.sum.toFixed(2)} ₽`
                : "Нет завершённых"}
            </div>
          </div>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-4 gap-4 items-end">
          <div className="lg:col-span-3">
            <div className="flex items-center gap-4 text-[11px] text-zinc-400 mb-2">
              <span className="flex items-center gap-1.5">
                <span className="w-3 h-0.5 bg-[#22C55E]" /> Созданы
              </span>
              <span className="flex items-center gap-1.5">
                <span className="w-3 h-0.5 border-b border-dashed border-sky-400" /> Завершены
              </span>
            </div>
            <div className="h-36 w-full bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3 flex flex-col justify-between">
              <svg viewBox="0 0 600 100" className="w-full h-24 overflow-visible">
                {[20, 50, 80].map((y) => (
                  <line key={y} x1="0" y1={y} x2="600" y2={y} stroke="#1F1F24" strokeWidth="1" />
                ))}
                <polyline
                  fill="none"
                  stroke="#38BDF8"
                  strokeWidth="1.75"
                  strokeDasharray="4 3"
                  points={chartDays
                    .map((d, i) => {
                      const x = chartDays.length > 1 ? (i / (chartDays.length - 1)) * 580 + 10 : 300;
                      const y = 90 - (d.completed / maxVal) * 75;
                      return `${x},${y}`;
                    })
                    .join(" ")}
                />
                <polyline
                  fill="none"
                  stroke="#22C55E"
                  strokeWidth="2"
                  points={chartDays
                    .map((d, i) => {
                      const x = chartDays.length > 1 ? (i / (chartDays.length - 1)) * 580 + 10 : 300;
                      const y = 90 - (d.created / maxVal) * 75;
                      return `${x},${y}`;
                    })
                    .join(" ")}
                />
                {chartDays.map((d, i) => {
                  const x = chartDays.length > 1 ? (i / (chartDays.length - 1)) * 580 + 10 : 300;
                  const yCr = 90 - (d.created / maxVal) * 75;
                  const yComp = 90 - (d.completed / maxVal) * 75;
                  const isActive = activeDay?.key === d.key;
                  return (
                    <g
                      key={d.key}
                      className="cursor-pointer"
                      onMouseEnter={() => setSelectedDayIdx(i)}
                      onClick={() => setSelectedDayIdx(i)}
                    >
                      <rect x={x - 10} y="0" width="20" height="100" fill="transparent" />
                      <circle cx={x} cy={yComp} r={isActive ? "3.5" : "2.5"} fill="#38BDF8" />
                      <circle cx={x} cy={yCr} r={isActive ? "4.5" : "3"} fill="#22C55E" />
                    </g>
                  );
                })}
              </svg>
              <div className="flex justify-between text-[10px] text-zinc-500 px-1">
                <span>{chartDays[0]?.label}</span>
                <span>{chartDays[Math.floor(chartDays.length / 2)]?.label}</span>
                <span>{chartDays[chartDays.length - 1]?.label}</span>
              </div>
            </div>
          </div>

          <div className="bg-[#18181B] border border-[#27272A] rounded-xl p-3.5 space-y-2.5">
            <div className="text-[11px] text-zinc-400">Выбранный день</div>
            <div className="text-sm font-semibold text-white">{todayStr}</div>
            <div className="space-y-1 text-xs pt-1 border-t border-[#27272A]">
              <div className="flex justify-between">
                <span className="text-zinc-400">Созданы</span>
                <span className="text-white font-medium">{activeDay?.created || 0}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-zinc-400">Завершены</span>
                <span className="text-white font-medium">{activeDay?.completed || 0}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-zinc-400">Выручка</span>
                <span className="text-[#22C55E] font-medium">{(activeDay?.sum || 0).toFixed(2)} ₽</span>
              </div>
            </div>
            <button
              type="button"
              onClick={() => onNavigate("orders")}
              className="w-full pt-2 border-t border-[#27272A] flex items-center justify-between text-xs text-zinc-300 hover:text-[#22C55E] transition"
            >
              <span>К списку заказов</span>
              <span>→</span>
            </button>
          </div>
        </div>
      </div>

      {/* Bottom Workspace Section */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5">
              {[
                { id: "all", label: "Вся работа" },
                { id: "orders", label: "Оплаченные заказы" },
                { id: "chats", label: "Диалоги" },
              ].map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setWorkTab(t.id)}
                  className={`px-3 py-1.5 rounded-xl text-xs font-medium transition ${
                    workTab === t.id
                      ? "bg-[#18181B] text-white border border-[#27272A]"
                      : "text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={() => syncAll?.(true)}
              className="px-3 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-zinc-200 hover:border-zinc-500 transition"
            >
              🔄 Обновить заказы
            </button>
          </div>

          {(workTab === "all" || workTab === "orders") && (
            <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4">
              <div className="flex items-center justify-between mb-3">
                <span className="text-xs font-semibold text-white">Оплаченные заказы</span>
                <button
                  type="button"
                  onClick={() => onNavigate("orders")}
                  className="text-[11px] text-zinc-400 hover:text-[#22C55E]"
                >
                  Все заказы →
                </button>
              </div>
              {safeOrders.length === 0 ? (
                <div className="py-6 text-center text-xs text-zinc-500">Заказов пока нет</div>
              ) : (
                <div className="divide-y divide-[#1A1A20]">
                  {safeOrders.slice(0, 4).map((o) => (
                    <div key={o.order_id} className="py-2 flex items-center justify-between text-xs">
                      <div className="truncate pr-3">
                        <span className="text-zinc-500 font-mono mr-2">#{o.order_id}</span>
                        <span className="text-zinc-200">{o.description}</span>
                      </div>
                      <span className="text-[#22C55E] font-semibold shrink-0">
                        {Number(o.price || 0).toFixed(2)} ₽
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {(workTab === "all" || workTab === "chats") && (
            <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4">
              <div className="flex items-center justify-between mb-3">
                <span className="text-xs font-semibold text-white">Диалоги с покупателями</span>
                <button
                  type="button"
                  onClick={() => onNavigate("inbox")}
                  className="text-[11px] text-zinc-400 hover:text-[#22C55E]"
                >
                  Все чаты →
                </button>
              </div>
              {safeChats.length === 0 ? (
                <div className="py-6 text-center text-xs text-zinc-500">Диалогов пока нет</div>
              ) : (
                <div className="divide-y divide-[#1A1A20]">
                  {safeChats.slice(0, 4).map((c) => (
                    <div
                      key={c.chat_id}
                      onClick={() => onNavigate("inbox")}
                      className="py-2 flex items-center justify-between text-xs cursor-pointer hover:bg-[#18181B]/60 px-2 rounded-lg"
                    >
                      <div className="truncate pr-3">
                        <span className="text-white font-medium mr-2">{c.name}</span>
                        <span className="text-zinc-400">{c.last_message_text || "—"}</span>
                      </div>
                      {c.unread ? (
                        <span className="px-2 py-0.5 rounded-full bg-[#22C55E]/15 text-[#22C55E] text-[10px]">
                          Новое
                        </span>
                      ) : null}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>

        {/* Right Column */}
        <div className="space-y-3">
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4 space-y-3">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-white">Аккаунты {profile ? 1 : 0}</span>
              <button
                type="button"
                onClick={() => onNavigate("accounts")}
                className="text-[11px] text-zinc-400 hover:text-[#22C55E]"
              >
                Управление →
              </button>
            </div>
            <div className="flex items-center justify-between bg-[#18181B] border border-[#27272A] rounded-xl px-3 py-2.5">
              <div className="flex items-center gap-2">
                <span className="text-xs font-medium text-white">
                  {profile?.funpay_username || "Не привязан"}
                </span>
                <span className="px-1.5 py-0.5 rounded bg-blue-600/20 text-blue-400 text-[10px]">FunPay</span>
              </div>
              <span className="text-[11px] text-[#22C55E]">
                • {profile ? "Подключён" : "Офлайн"}
              </span>
            </div>
          </div>

          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-white">Продажи</span>
              <span className="text-[11px] text-zinc-400">{daysRange} дней</span>
            </div>
            <div className="text-lg font-bold text-white">
              {rangeTotals.sum > 0 ? `${rangeTotals.sum.toFixed(2)} ₽` : "Нет завершённых"}
            </div>
            <div className="text-[11px] text-zinc-500">
              Завершено заказов: {rangeTotals.completed}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

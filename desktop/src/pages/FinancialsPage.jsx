import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { formatWorkerError, getFinanceOverview, getFinanceSyncStatus, syncAllFinanceHistory } from "../api/workerApi";
import { usePulse } from "../context/PulseContext";

/* ---------------- helpers ---------------- */
const CUR_SIGN = { RUB: "₽", USD: "$", EUR: "€" };
const money = (v, cur = "RUB") =>
  `${Number(v || 0).toLocaleString("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${CUR_SIGN[cur] || cur}`;
const moneyShort = (v) => {
  const n = Number(v || 0);
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1000) return `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k`;
  return n.toFixed(0);
};
const dayLabel = (iso) =>
  iso && iso.length === 7
    ? new Date(`${iso}-01T00:00:00`).toLocaleDateString("ru-RU", { month: "short", year: "2-digit" })
    : new Date(`${iso}T00:00:00`).toLocaleDateString("ru-RU", { day: "numeric", month: "short" });
const dateTime = (iso) =>
  new Date(iso).toLocaleString("ru-RU", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

const PERIODS = [
  ["day", "Сегодня"],
  ["week", "7 дней"],
  ["month", "30 дней"],
  ["all", "Всё время"],
];
const PLATFORM_COLORS = {
  funpay: { from: "#3b82f6", to: "#22d3ee", solid: "#38bdf8", letter: "F" },
  starvell: { from: "#7c3aed", to: "#a855f7", solid: "#a855f7", letter: "S" },
  playerok: { from: "#db2777", to: "#ec4899", solid: "#ec4899", letter: "P" },
};
const STATUS_META = {
  completed: { label: "Завершено", cls: "bg-emerald-500/10 text-emerald-300 border-emerald-500/30", icon: "✓" },
  processing: { label: "В обработке", cls: "bg-sky-500/10 text-sky-300 border-sky-500/30", icon: "↻" },
  cancelled: { label: "Отменено", cls: "bg-zinc-500/10 text-zinc-300 border-zinc-500/30", icon: "✕" },
  refund: { label: "Возврат", cls: "bg-rose-500/10 text-rose-300 border-rose-500/30", icon: "↩" },
};

const card = "rounded-2xl border border-[rgba(129,140,248,0.14)] bg-[linear-gradient(160deg,rgba(26,28,60,0.66),rgba(16,18,40,0.62))] backdrop-blur-xl";

function Skel({ className = "" }) {
  return <div className={`animate-pulse rounded-lg bg-white/[0.06] ${className}`} />;
}

function Delta({ value }) {
  if (value === null || value === undefined) {
    return <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-white/5 text-zinc-500 border border-white/10">—</span>;
  }
  const up = value >= 0;
  return (
    <span
      className={`px-2 py-0.5 rounded-full text-[10px] font-semibold border ${
        up ? "bg-emerald-500/10 text-emerald-300 border-emerald-500/30" : "bg-rose-500/10 text-rose-300 border-rose-500/30"
      }`}
      title="К предыдущему периоду такой же длины"
    >
      {up ? "▲" : "▼"} {up ? "+" : ""}
      {value}%
    </span>
  );
}

function StatCard({ icon, label, value, delta, loading, hint, updating = false, updatingHint = "" }) {
  return (
    <div className={`${card} p-4 flex items-center gap-3.5 hover:-translate-y-0.5 hover:border-[rgba(129,140,248,0.3)]`}>
      <div className="w-11 h-11 shrink-0 rounded-xl bg-gradient-to-br from-blue-500/25 to-violet-500/25 border border-indigo-400/30 flex items-center justify-center text-lg shadow-[0_0_18px_-6px_rgba(99,102,241,0.8)]">
        {icon}
      </div>
      <div className="min-w-0 flex-1">
        <div className="text-[11px] text-zinc-400 truncate">{label}</div>
        {loading ? (
          <Skel className="h-6 w-28 mt-1.5" />
        ) : updating ? (
          <>
            <div className="mt-1">
              <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-lg bg-amber-500/15 border border-amber-400/30 text-amber-200 text-xs font-semibold animate-pulse">
                ⏳ Обновляется…
              </span>
            </div>
            {updatingHint && <div className="text-[10px] text-zinc-500 truncate mt-1">{updatingHint}</div>}
          </>
        ) : (
          <>
            <div className="text-xl font-bold text-white truncate">{value}</div>
            {hint && <div className="text-[10px] text-zinc-500 truncate">{hint}</div>}
          </>
        )}
      </div>
      {!loading && <Delta value={updating ? null : delta} />}
    </div>
  );
}

/* ---------------- revenue chart (SVG area) ---------------- */
function RevenueChart({ data }) {
  const wrapRef = useRef(null);
  const [w, setW] = useState(700);
  const [hover, setHover] = useState(null);
  const H = 230;
  const pad = { l: 48, r: 16, t: 18, b: 28 };

  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return undefined;
    const ro = new ResizeObserver(([e]) => setW(Math.max(320, e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const max = Math.max(...data.map((d) => d.revenue), 1);
  const niceMax = Math.ceil(max / 4 / 10 ** Math.floor(Math.log10(max / 4 || 1))) * 10 ** Math.floor(Math.log10(max / 4 || 1)) * 4 || 4;
  const iw = w - pad.l - pad.r;
  const ih = H - pad.t - pad.b;
  const x = (i) => pad.l + (data.length <= 1 ? iw / 2 : (i / (data.length - 1)) * iw);
  const y = (v) => pad.t + ih - (v / niceMax) * ih;
  const pts = data.map((d, i) => [x(i), y(d.revenue)]);

  const path = pts.reduce((acc, [px, py], i) => {
    if (i === 0) return `M${px},${py}`;
    const [qx, qy] = pts[i - 1];
    const cx = (qx + px) / 2;
    return `${acc} C${cx},${qy} ${cx},${py} ${px},${py}`;
  }, "");
  const area = pts.length ? `${path} L${pts[pts.length - 1][0]},${pad.t + ih} L${pts[0][0]},${pad.t + ih} Z` : "";
  const labelStep = Math.max(1, Math.ceil(data.length / 8));

  const onMove = (e) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    let best = 0;
    pts.forEach(([px], i) => {
      if (Math.abs(px - mx) < Math.abs(pts[best][0] - mx)) best = i;
    });
    setHover(best);
  };

  return (
    <div ref={wrapRef} className="relative w-full">
      <svg width={w} height={H} onMouseMove={onMove} onMouseLeave={() => setHover(null)} className="block">
        <defs>
          <linearGradient id="ftRevLine" x1="0" x2="1">
            <stop offset="0%" stopColor="#22d3ee" />
            <stop offset="60%" stopColor="#6366f1" />
            <stop offset="100%" stopColor="#a855f7" />
          </linearGradient>
          <linearGradient id="ftRevFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#7c3aed" stopOpacity="0.55" />
            <stop offset="100%" stopColor="#3b82f6" stopOpacity="0.02" />
          </linearGradient>
          <filter id="ftGlow">
            <feGaussianBlur stdDeviation="4" result="b" />
            <feMerge>
              <feMergeNode in="b" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>
        {[0, 1, 2, 3, 4].map((i) => {
          const v = (niceMax / 4) * i;
          return (
            <g key={i}>
              <line x1={pad.l} x2={w - pad.r} y1={y(v)} y2={y(v)} stroke="rgba(129,140,248,0.1)" strokeDasharray="3 4" />
              <text x={pad.l - 8} y={y(v) + 3} textAnchor="end" fontSize="10" fill="#71718a">
                {moneyShort(v)}
              </text>
            </g>
          );
        })}
        {data.map((d, i) =>
          i % labelStep === 0 || i === data.length - 1 ? (
            <text key={d.date} x={x(i)} y={H - 8} textAnchor="middle" fontSize="10" fill="#71718a">
              {dayLabel(d.date)}
            </text>
          ) : null
        )}
        <path d={area} fill="url(#ftRevFill)" style={{ transition: "d 400ms ease" }} />
        <path d={path} fill="none" stroke="url(#ftRevLine)" strokeWidth="2.5" filter="url(#ftGlow)" style={{ transition: "d 400ms ease" }} />
        {hover !== null && pts[hover] && (
          <g>
            <line x1={pts[hover][0]} x2={pts[hover][0]} y1={pad.t} y2={pad.t + ih} stroke="rgba(168,85,247,0.35)" />
            <circle cx={pts[hover][0]} cy={pts[hover][1]} r="6" fill="#a855f7" opacity="0.3" />
            <circle cx={pts[hover][0]} cy={pts[hover][1]} r="3.5" fill="#fff" stroke="#a855f7" strokeWidth="2" />
          </g>
        )}
      </svg>
      {hover !== null && data[hover] && (
        <div
          className="pointer-events-none absolute -translate-x-1/2 -translate-y-full rounded-xl border border-violet-400/40 bg-[#14163a]/95 px-3 py-2 shadow-[0_0_24px_-6px_rgba(168,85,247,0.8)]"
          style={{ left: Math.min(Math.max(pts[hover][0], 70), w - 70), top: pts[hover][1] - 10 }}
        >
          <div className="text-xs font-bold text-white whitespace-nowrap">{money(data[hover].revenue)}</div>
          <div className="text-[10px] text-zinc-400 whitespace-nowrap">
            {dayLabel(data[hover].date)} • {data[hover].orders} заказ(ов)
          </div>
        </div>
      )}
    </div>
  );
}

/* ---------------- donut ---------------- */
function Donut({ platforms, total }) {
  const R = 62;
  const C = 2 * Math.PI * R;
  let offset = 0;
  const segs = platforms.filter((p) => p.revenue > 0);
  return (
    <div className="relative w-[168px] h-[168px] shrink-0">
      <svg viewBox="0 0 168 168" className="w-full h-full -rotate-90">
        <circle cx="84" cy="84" r={R} fill="none" stroke="rgba(129,140,248,0.1)" strokeWidth="16" />
        {segs.map((p) => {
          const frac = total ? p.revenue / total : 0;
          const len = frac * C;
          const el = (
            <circle
              key={p.id}
              cx="84"
              cy="84"
              r={R}
              fill="none"
              stroke={PLATFORM_COLORS[p.id]?.solid}
              strokeWidth="16"
              strokeLinecap={segs.length > 1 ? "butt" : "round"}
              strokeDasharray={`${len} ${C - len}`}
              strokeDashoffset={-offset}
              style={{ transition: "stroke-dasharray 600ms ease, stroke-dashoffset 600ms ease", filter: `drop-shadow(0 0 6px ${PLATFORM_COLORS[p.id]?.solid})` }}
            />
          );
          offset += len;
          return el;
        })}
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        <div className="text-lg font-bold text-white">{moneyShort(total)} ₽</div>
        <div className="text-[10px] text-zinc-400">Всего</div>
      </div>
    </div>
  );
}

/* ---------------- page ---------------- */
export default function FinancialsPage({ workspaceMode = "target", onOpenAccountMode, onNavigate }) {
  const { orders, profile, lotsData } = usePulse();
  const isAccountMode = workspaceMode === "funpay";
  const [period, setPeriod] = useState("week");
  const [range, setRange] = useState({ start: "", end: "" });
  const [calOpen, setCalOpen] = useState(false);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [platformFilter, setPlatformFilter] = useState("all");
  const [showAll, setShowAll] = useState(false);
  const [notice, setNotice] = useState("");
  const [syncLive, setSyncLive] = useState(null);
  const [syncBusy, setSyncBusy] = useState(false);
  const reqId = useRef(0);
  const wasSyncRunningRef = useRef(false);

  const targetPeriodKey = range.start ? `custom:${range.start}:${range.end || range.start}` : period;

  const load = useCallback(
    async (silent = false) => {
      const id = ++reqId.current;
      const reqKey = range.start ? `custom:${range.start}:${range.end || range.start}` : period;
      if (!silent) setLoading(true);
      try {
        const res = await getFinanceOverview(range.start ? { start: range.start, end: range.end } : { period });
        if (id !== reqId.current) return;
        setData({ ...res, _reqKey: reqKey });
        if (res?.sync_status) {
          setSyncLive(res.sync_status);
        }
        setError("");
      } catch (e) {
        if (id !== reqId.current) return;
        setError(formatWorkerError(e, "Не удалось загрузить финансы"));
      } finally {
        if (id === reqId.current) setLoading(false);
      }
    },
    [period, range.start, range.end]
  );

  useEffect(() => {
    load(false);
  }, [load]);

  // Автообновление при поступлении новых операций/смене статусов
  const ordersSig = useMemo(() => (orders || []).map((o) => `${o.order_id}:${o.status}`).join("|"), [orders]);
  const firstSig = useRef(true);
  useEffect(() => {
    if (firstSig.current) {
      firstSig.current = false;
      return undefined;
    }
    const t = setTimeout(() => load(true), 800);
    return () => clearTimeout(t);
  }, [ordersSig, load]);
  useEffect(() => {
    const t = setInterval(() => load(true), 60000);
    return () => clearInterval(t);
  }, [load]);

  const syncRunning = Boolean(syncLive?.running);
  const lastSyncPageRef = useRef(0);
  useEffect(() => {
    if (!syncRunning) {
      if (wasSyncRunningRef.current) {
        wasSyncRunningRef.current = false;
        load(true);
      }
      return undefined;
    }
    wasSyncRunningRef.current = true;
    const t = setInterval(async () => {
      try {
        const st = await getFinanceSyncStatus();
        setSyncLive((prev) => ({ ...(prev || {}), ...(st || {}) }));
        const pg = Number(st?.pages || 0);
        if (!st?.running) {
          wasSyncRunningRef.current = false;
          load(true);
        } else if (pg > 0 && pg !== lastSyncPageRef.current && pg % 3 === 0) {
          lastSyncPageRef.current = pg;
          load(true);
        }
      } catch {
        // ignore transient poll error
      }
    }, 2500);
    return () => clearInterval(t);
  }, [syncRunning, load]);

  const startHistorySync = async (force = true) => {
    setSyncBusy(true);
    try {
      const st = await syncAllFinanceHistory(force);
      setSyncLive((prev) => ({ ...(prev || {}), ...(st || {}), running: true }));
      setNotice("Запущена загрузка полной истории заказов с FunPay...");
      setTimeout(() => setNotice(""), 3500);
    } catch (e) {
      setError(formatWorkerError(e, "Не удалось запустить синхронизацию истории"));
    } finally {
      setSyncBusy(false);
    }
  };

  const periodMatches = Boolean(data && data._reqKey === targetPeriodKey);
  const viewData = periodMatches ? data : null;
  const viewLoading = loading || (!periodMatches && !error);
  const periodIncomplete = Boolean(viewData && viewData.is_complete === false);
  const periodsReady = viewData?.periods_ready || data?.periods_ready || {};
  const cur = viewData?.current;
  const deltas = viewData?.deltas || {};
  const platforms = viewData?.platforms || data?.platforms || [];
  const totalPlatformRevenue = platforms.reduce((s, p) => s + Number(p.revenue || 0), 0);
  const connectedAccounts = platforms.reduce((s, p) => s + Number(p.accounts || 0), 0);
  const balanceObj = viewData?.balance || data?.balance || {};
  const balanceTotal = balanceObj?.total ?? profile?.balance ?? 0;
  const balanceAvailable = balanceObj?.available ?? profile?.available_balance ?? null;
  const balanceFrozen = balanceObj?.frozen ?? profile?.frozen_balance ?? null;
  const balanceByCur = balanceObj?.by_currency || profile?.withdraw_balance || null;
  const withdrawSchedule = viewData?.withdraw_schedule || data?.withdraw_schedule || null;
  const periodsSummary = viewData?.periods_summary || data?.periods_summary || null;
  const fmtBucket = (b) => {
    if (!b) return "0,00 ₽";
    const parts = [];
    if (Number(b.RUB || 0) > 0) parts.push(`+${money(b.RUB, "RUB")}`);
    if (Number(b.USD || 0) > 0) parts.push(`+${money(b.USD, "USD")}`);
    if (Number(b.EUR || 0) > 0) parts.push(`+${money(b.EUR, "EUR")}`);
    return parts.length ? parts.join(", ") : "0,00 ₽";
  };
  const periodLabel = range.start
    ? `${range.start} — ${range.end || range.start}`
    : PERIODS.find(([id]) => id === period)?.[1];
  const oldestSyncLabel = syncLive?.oldest_order_date
    ? new Date(syncLive.oldest_order_date).toLocaleDateString("ru-RU", { day: "numeric", month: "short", year: "numeric" })
    : "";

  const ops = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (viewData?.operations || []).filter((o) => {
      if (statusFilter !== "all" && o.status !== statusFilter) return false;
      if (platformFilter !== "all" && o.platform !== platformFilter) return false;
      if (q && !`${o.id} ${o.title} ${o.buyer}`.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [viewData, query, statusFilter, platformFilter]);

  const exportCsv = () => {
    if (!viewData || !cur) return;
    const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const lines = [
      ["Отчёт по доходу", periodLabel].map(esc).join(";"),
      ["Выручка (завершённые)", cur.revenue, "RUB"].map(esc).join(";"),
      ["Заказов", cur.orders].map(esc).join(";"),
      ["Средний чек", cur.average_check].map(esc).join(";"),
      ["В обработке", cur.pending_amount].map(esc).join(";"),
      ["Возвраты", cur.refunds_amount].map(esc).join(";"),
      "",
      ["ID", "Товар", "Покупатель", "Площадка", "Сумма", "Валюта", "Статус", "Дата"].map(esc).join(";"),
      ...(viewData.operations || []).map((o) =>
        [o.id, o.title, o.buyer, o.platform_label, o.amount, o.currency, STATUS_META[o.status]?.label, dateTime(o.date)]
          .map(esc)
          .join(";")
      ),
    ];
    const blob = new Blob([`\uFEFF${lines.join("\r\n")}`], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `finance-report-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(url);
    setNotice("Отчёт выгружен в CSV");
    setTimeout(() => setNotice(""), 2500);
  };

  const openExternal = (url) => {
    if (window.electronAPI?.openExternal) window.electronAPI.openExternal(url);
    else window.open(url, "_blank");
  };

  const quickActions = [
    ["💳", "Вывести средства", "FunPay • раздел баланса", () => openExternal("https://funpay.com/account/balance")],
    ["＋", "Пополнить баланс", "FunPay • пополнение", () => openExternal("https://funpay.com/account/balance")],
    ["🕘", "История выплат", "Операции и выводы", () => onNavigate?.("operations")],
    ["📊", "Отчёт по доходу", "Скачать CSV за период", exportCsv],
  ];

  const topProducts = viewData?.top_products || [];
  const maxTopRev = Math.max(...topProducts.map((t) => Number(t.revenue || 0)), 1);

  return (
    <div className="space-y-4 max-w-[1680px] mx-auto">
      {/* ---------- Header ---------- */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3.5">
          <div className="w-12 h-12 rounded-2xl ft-logo-tile flex items-center justify-center text-xl">
            {isAccountMode && profile?.avatar_url ? (
              <img src={profile.avatar_url} alt="" className="w-full h-full rounded-2xl object-cover" />
            ) : (
              "👛"
            )}
          </div>
          <div>
            <h1 className="text-2xl font-bold text-white leading-tight">
              {isAccountMode ? `Финансы • ${profile?.funpay_username || "FunPay"}` : "Финансы • Target"}
            </h1>
            <p className="text-xs text-zinc-400">
              {isAccountMode
                ? "Баланс, выручка и аналитика выбранного аккаунта FunPay"
                : "Общий баланс, выручка и аналитика по всем подключённым площадкам"}
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className={`${card} p-1 flex gap-1`}>
            {PERIODS.map(([id, label]) => {
              const active = !range.start && period === id;
              const isStillLoading = periodsReady[id] === false;
              return (
                <button
                  key={id}
                  type="button"
                  title={isStillLoading ? "Данные за этот период ещё догружаются с FunPay" : undefined}
                  onClick={() => {
                    setRange({ start: "", end: "" });
                    setPeriod(id);
                  }}
                  className={`px-4 py-1.5 rounded-xl text-xs font-medium inline-flex items-center gap-1.5 ${
                    active
                      ? "bg-gradient-to-r from-blue-500 to-violet-500 text-white shadow-[0_0_18px_-4px_rgba(99,102,241,0.9)]"
                      : "text-zinc-400 hover:text-white hover:bg-white/5"
                  }`}
                >
                  <span>{label}</span>
                  {isStillLoading && <span className="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse" />}
                </button>
              );
            })}
          </div>
          <div className="relative">
            <button
              type="button"
              onClick={() => setCalOpen((v) => !v)}
              title="Произвольный период"
              className={`${card} w-10 h-10 flex items-center justify-center text-zinc-300 hover:text-white ${range.start ? "!border-violet-400/60" : ""}`}
            >
              📅
            </button>
            {calOpen && (
              <div className={`${card} absolute right-0 mt-2 z-30 p-3.5 w-64 space-y-2.5 shadow-2xl`}>
                <div className="text-xs font-semibold text-white">Произвольный период</div>
                {[
                  ["start", "С"],
                  ["end", "По"],
                ].map(([k, l]) => (
                  <label key={k} className="flex items-center gap-2 text-[11px] text-zinc-400">
                    <span className="w-5">{l}</span>
                    <input
                      type="date"
                      value={range[k] || ""}
                      max={new Date().toISOString().slice(0, 10)}
                      onChange={(e) => setRange((r) => ({ ...r, [k]: e.target.value }))}
                      className="flex-1 bg-black/30 border border-white/10 rounded-lg px-2 py-1.5 text-xs text-white [color-scheme:dark] outline-none focus:border-violet-400"
                    />
                  </label>
                ))}
                <div className="flex justify-end gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => {
                      setRange({ start: "", end: "" });
                      setCalOpen(false);
                    }}
                    className="px-3 py-1.5 rounded-lg text-[11px] text-zinc-400 hover:text-white"
                  >
                    Сбросить
                  </button>
                  <button
                    type="button"
                    onClick={() => setCalOpen(false)}
                    className="px-3 py-1.5 rounded-lg text-[11px] font-semibold text-white bg-gradient-to-r from-blue-500 to-violet-500"
                  >
                    Готово
                  </button>
                </div>
              </div>
            )}
          </div>
          <button
            type="button"
            disabled={!viewData || viewLoading}
            onClick={exportCsv}
            className={`${card} h-10 px-4 text-xs font-medium text-zinc-200 hover:text-white hover:border-violet-400/50 disabled:opacity-40`}
          >
            ⤓ Экспорт
          </button>
        </div>
      </div>

      {notice && <div className="text-xs text-cyan-300">{notice}</div>}

      {syncLive && (
        <div
          className={`flex flex-wrap items-center justify-between gap-3 rounded-2xl border px-4 py-2.5 text-xs ${
            syncLive.running
              ? "border-sky-500/35 bg-sky-500/10 text-sky-200"
              : syncLive.error
              ? "border-amber-500/35 bg-amber-500/10 text-amber-200"
              : "border-[rgba(129,140,248,0.16)] bg-white/[0.03] text-zinc-300"
          }`}
        >
          <div className="flex flex-wrap items-center gap-2 min-w-0">
            <span>{syncLive.running ? "⏳" : syncLive.error ? "⚠️" : "🗂️"}</span>
            {syncLive.running ? (
              <span>
                Выгрузка истории заказов FunPay: <b>{syncLive.pages || 0}</b> стр., проверено{" "}
                <b>{syncLive.synced || 0}</b>, добавлено <b>+{syncLive.added || 0}</b>
                {syncLive.error ? ` (${syncLive.error})` : ""}
              </span>
            ) : (
              <span>
                В базе заказов: <b className="text-white">{syncLive.total_in_db ?? 0}</b>
                {syncLive.oldest_order_date ? (
                  <>
                    {" "}
                    • самый ранний:{" "}
                    <b className="text-white">
                      {new Date(syncLive.oldest_order_date).toLocaleDateString("ru-RU", {
                        day: "numeric",
                        month: "short",
                        year: "numeric",
                      })}
                    </b>
                  </>
                ) : null}
                {syncLive.error ? (
                  <span className="text-amber-300"> • последняя ошибка: {syncLive.error}</span>
                ) : syncLive.full_sync_done ? (
                  <span className="text-emerald-300"> • полная история выгружена</span>
                ) : (
                  <span className="text-amber-300"> • история выгружена не полностью</span>
                )}
              </span>
            )}
          </div>
          <button
            type="button"
            disabled={syncBusy || syncLive.running}
            onClick={() => startHistorySync(true)}
            className="px-3 py-1.5 rounded-xl bg-white/10 border border-white/15 text-[11px] font-medium text-white hover:bg-white/15 disabled:opacity-45 shrink-0"
          >
            {syncLive.running
              ? "Загрузка..."
              : syncLive.full_sync_done && !syncLive.error
              ? "↻ Пересинхронизировать всю историю"
              : "🔄 Загрузить всю историю"}
          </button>
        </div>
      )}

      {error && (
        <div className="flex items-center justify-between gap-3 rounded-2xl border border-rose-500/30 bg-rose-500/10 px-4 py-3">
          <div className="text-xs text-rose-200">
            <span className="font-semibold">Ошибка загрузки финансов:</span> {error}
            {data && <span className="text-rose-300/70"> • показаны последние полученные данные</span>}
          </div>
          <button
            type="button"
            onClick={() => load(false)}
            className="px-3 py-1.5 rounded-lg bg-rose-500/20 border border-rose-400/40 text-[11px] text-white hover:bg-rose-500/30"
          >
            Повторить
          </button>
        </div>
      )}

      {/* ---------- Stat cards ---------- */}
      <div className="grid grid-cols-2 xl:grid-cols-4 gap-3">
        <StatCard
          icon="👛"
          label={isAccountMode ? "Баланс аккаунта" : "Общий баланс"}
          value={money(balanceTotal)}
          delta={null}
          loading={loading && !data}
          hint={
            balanceAvailable !== null
              ? `К выводу: ${money(balanceAvailable)}${Number(balanceFrozen || 0) > 0 ? ` · Холд: ${money(balanceFrozen)}` : ""}`
              : isAccountMode
              ? `FunPay • ${profile?.funpay_username || "не привязан"}`
              : "Сумма по подключённым аккаунтам"
          }
        />
        <StatCard
          icon="🪙"
          label={`Выручка (${periodLabel})`}
          value={money(cur?.revenue)}
          delta={deltas.revenue}
          loading={viewLoading}
          updating={periodIncomplete}
          updatingHint={cur?.revenue ? `Частично в базе: ${money(cur.revenue)}` : "Загрузка истории с FunPay"}
          hint={cur?.pending_amount ? `+ ${money(cur.pending_amount)} в обработке` : "Только завершённые заказы"}
        />
        <StatCard
          icon="🛒"
          label="Заказов"
          value={cur?.orders ?? 0}
          delta={deltas.orders}
          loading={viewLoading}
          updating={periodIncomplete}
          updatingHint={cur?.orders ? `Пока загружено: ${cur.orders} зак.` : "Сбор заказов с FunPay"}
          hint={`Завершено: ${cur?.completed_orders ?? 0}`}
        />
        <StatCard
          icon="🧾"
          label="Средний чек"
          value={money(cur?.average_check)}
          delta={deltas.average_check}
          loading={viewLoading}
          updating={periodIncomplete}
          updatingHint="Появится после полной загрузки"
          hint="По завершённым заказам"
        />
      </div>

      {/* ---------- Withdraw / Hold + Multi-period Sales & Refunds ---------- */}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3">
        <div className={`${card} p-5 min-w-0`}>
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <div className="text-sm font-semibold text-white flex items-center gap-2">
              <span className="text-emerald-300">💸</span> Доступно к выводу и холд (48 ч)
            </div>
            <div className="flex items-center gap-1.5 text-[11px]">
              {balanceByCur && Number(balanceByCur.total_usd || 0) > 0 && (
                <span className="px-2 py-0.5 rounded-lg bg-white/5 border border-white/10 text-zinc-200 tabular-nums">
                  {money(balanceByCur.available_usd ?? balanceByCur.total_usd, "USD")}
                </span>
              )}
              {balanceByCur && Number(balanceByCur.total_eur || 0) > 0 && (
                <span className="px-2 py-0.5 rounded-lg bg-white/5 border border-white/10 text-zinc-200 tabular-nums">
                  {money(balanceByCur.available_eur ?? balanceByCur.total_eur, "EUR")}
                </span>
              )}
            </div>
          </div>

          <div className="grid grid-cols-2 gap-2.5 mb-3">
            <div className="rounded-xl border border-emerald-500/25 bg-emerald-500/[0.06] px-3.5 py-2.5">
              <div className="text-[11px] text-emerald-200/80">Можно вывести сейчас</div>
              <div className="text-lg font-bold text-white tabular-nums mt-0.5">
                {balanceAvailable !== null ? money(balanceAvailable) : "—"}
              </div>
            </div>
            <div className="rounded-xl border border-amber-500/25 bg-amber-500/[0.06] px-3.5 py-2.5">
              <div className="text-[11px] text-amber-200/80">Заморожено (холд FunPay)</div>
              <div className="text-lg font-bold text-white tabular-nums mt-0.5">
                {balanceFrozen !== null ? money(balanceFrozen) : "—"}
              </div>
            </div>
          </div>

          <div className="grid grid-cols-3 gap-2">
            {[
              ["Через 1 час", withdrawSchedule?.in_1h],
              ["Через 1 день", withdrawSchedule?.in_1d],
              ["Через 2 дня", withdrawSchedule?.in_2d],
            ].map(([label, bucket]) => (
              <div key={label} className="rounded-xl border border-white/[0.07] bg-black/25 px-3 py-2">
                <div className="text-[10px] text-zinc-400">{label}</div>
                <div className="text-xs font-semibold text-zinc-100 tabular-nums mt-0.5">
                  {fmtBucket(bucket)}
                </div>
                {Number(bucket?.count || 0) > 0 && (
                  <div className="text-[10px] text-zinc-500 mt-0.5">{bucket.count} зак.</div>
                )}
              </div>
            ))}
          </div>

          <div className="mt-2.5 text-[10px] text-zinc-500 leading-relaxed">
            {balanceAvailable === null
              ? "Откройте профиль FunPay или нажмите «Обновить», чтобы загрузить баланс вывода."
              : Number(withdrawSchedule?.tracked_count || 0) > 0
              ? `В таймере разморозки отслеживается заказов за 48ч: ${withdrawSchedule.tracked_count}.`
              : Number(balanceFrozen || 0) > 0
              ? "Новые подтверждённые заказы автоматически попадут в расписание разблокировки (+1ч / +1д / +2д)."
              : "Все подтверждённые средства сейчас доступны к выводу."}
          </div>
        </div>

        <div className={`${card} p-5 min-w-0`}>
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <div className="text-sm font-semibold text-white flex items-center gap-2">
              <span className="text-rose-300">📊</span> Продажи и возвраты по периодам
            </div>
            <div className="text-[11px] text-zinc-400">
              В работе: <span className="text-white font-semibold tabular-nums">{cur?.processing_orders ?? 0}</span>
              {cur?.pending_amount ? ` (${money(cur.pending_amount)})` : ""}
            </div>
          </div>

          <div className="divide-y divide-white/[0.06] text-xs">
            {PERIODS.map(([pid, plabel]) => {
              const row = periodsSummary?.[pid];
              const isReady = row ? row.ready !== false : false;
              const isSel = !range.start && period === pid;
              return (
                <div
                  key={pid}
                  onClick={() => {
                    setRange({ start: "", end: "" });
                    setPeriod(pid);
                  }}
                  className={`py-2 px-2 -mx-2 rounded-lg flex items-center justify-between gap-3 cursor-pointer hover:bg-white/[0.04] ${
                    isSel ? "bg-violet-500/[0.08]" : ""
                  }`}
                >
                  <span className={`w-20 shrink-0 font-medium ${isSel ? "text-violet-200" : "text-zinc-300"}`}>
                    {plabel}
                  </span>
                  {!row ? (
                    <span className="text-zinc-500 text-[11px]">—</span>
                  ) : !isReady ? (
                    <span className="text-amber-300 text-[11px]">⏳ Обновляется…</span>
                  ) : (
                    <>
                      <div className="flex-1 min-w-0 text-right tabular-nums">
                        <span className="text-emerald-300 font-semibold">{row.sales_count} прод.</span>
                        <span className="text-zinc-400 ml-1.5">{money(row.sales_amount)}</span>
                      </div>
                      <div className="w-36 shrink-0 text-right tabular-nums">
                        {row.refunds_count > 0 ? (
                          <span className="text-rose-300">
                            {row.refunds_count} возвр. ({row.refund_rate}%)
                          </span>
                        ) : (
                          <span className="text-zinc-500">0 возвр.</span>
                        )}
                      </div>
                    </>
                  )}
                </div>
              );
            })}
          </div>
          {cur && (
            <div className="mt-2.5 flex items-center justify-between text-[10px] text-zinc-500">
              <span>
                Возвраты ({periodLabel}): {cur.refunds_count ?? 0} шт. на {money(cur.refunds_amount)}
              </span>
              <span>Отмен: {cur.cancelled_count ?? 0}</span>
            </div>
          )}
        </div>
      </div>

      {/* ---------- Chart + Donut ---------- */}
      <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1.75fr)_minmax(0,1fr)] gap-3">
        <div className={`${card} p-5 min-w-0`}>
          <div className="flex items-center justify-between gap-2 mb-2">
            <div className="text-sm font-semibold text-white flex items-center gap-2">
              <span className="text-violet-300">▤</span> График выручки
            </div>
            <div className="text-[11px] text-zinc-500">{periodLabel} • завершённые заказы</div>
          </div>
          {viewLoading ? (
            <Skel className="h-[230px] w-full" />
          ) : periodIncomplete ? (
            <div className="h-[230px] flex flex-col items-center justify-center text-center gap-2.5 px-4 rounded-xl border border-amber-400/20 bg-amber-500/[0.04]">
              <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-amber-500/15 border border-amber-400/30 text-amber-200 text-xs font-semibold animate-pulse">
                ⏳ Данные за период «{periodLabel}» ещё обновляются…
              </div>
              <div className="text-[11px] text-zinc-400 max-w-md leading-relaxed">
                {syncLive?.total_in_db
                  ? `Сейчас в базе загружено ${syncLive.total_in_db} зак.${oldestSyncLabel ? ` (до ${oldestSyncLabel})` : ""}. `
                  : ""}
                Подтверждённые периоды («Сегодня» и загруженные дни) уже показывают точные цифры.
              </div>
              {!syncRunning && (
                <button
                  type="button"
                  disabled={syncBusy}
                  onClick={() => startHistorySync(false)}
                  className="px-3 py-1.5 rounded-xl bg-white/10 border border-white/15 text-[11px] font-medium text-white hover:bg-white/15 disabled:opacity-45"
                >
                  🔄 Догрузить историю
                </button>
              )}
            </div>
          ) : (viewData?.chart || []).every((d) => !d.revenue) ? (
            <div className="h-[230px] flex flex-col items-center justify-center text-center gap-1">
              <div className="text-2xl opacity-60">📉</div>
              <div className="text-xs text-zinc-400">Нет завершённых продаж за выбранный период</div>
            </div>
          ) : (
            <RevenueChart data={viewData.chart} />
          )}
        </div>

        <div className={`${card} p-5 min-w-0`}>
          <div className="text-sm font-semibold text-white flex items-center gap-2 mb-4">
            <span className="text-pink-300">{isAccountMode ? "🏆" : "◔"}</span>{" "}
            {isAccountMode ? "Топ товаров аккаунта" : "Выручка по площадкам"}
          </div>
          {viewLoading ? (
            <div className="flex items-center gap-5">
              <Skel className="w-[168px] h-[168px] !rounded-full" />
              <div className="flex-1 space-y-3">
                <Skel className="h-4" />
                <Skel className="h-4" />
                <Skel className="h-4" />
              </div>
            </div>
          ) : periodIncomplete ? (
            <div className="h-[168px] flex flex-col items-center justify-center text-center gap-2 px-3 rounded-xl border border-amber-400/20 bg-amber-500/[0.04]">
              <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-amber-500/15 border border-amber-400/30 text-amber-200 text-[11px] font-semibold animate-pulse">
                ⏳ Обновляется…
              </span>
              <span className="text-[11px] text-zinc-400 max-w-[260px]">
                Статистика появится сразу после завершения загрузки истории за «{periodLabel}».
              </span>
            </div>
          ) : isAccountMode ? (
            topProducts.length === 0 ? (
              <div className="h-[168px] flex items-center justify-center text-xs text-zinc-500">
                Нет завершённых продаж за выбранный период
              </div>
            ) : (
              <div className="space-y-3">
                {topProducts.map((tp) => {
                  const pct = Math.max(4, Math.round((Number(tp.revenue || 0) / maxTopRev) * 100));
                  return (
                    <div key={tp.title} className="space-y-1">
                      <div className="flex items-center justify-between gap-2 text-xs">
                        <span className="text-zinc-200 truncate" title={tp.title}>
                          {tp.title}
                        </span>
                        <span className="shrink-0 text-white font-semibold tabular-nums">
                          {money(tp.revenue)} <span className="text-zinc-500 font-normal">({tp.count} шт.)</span>
                        </span>
                      </div>
                      <div className="h-1.5 rounded-full bg-white/[0.06] overflow-hidden">
                        <div
                          className="h-full rounded-full bg-gradient-to-r from-cyan-400 to-violet-500"
                          style={{ width: `${pct}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            )
          ) : (
            <div className="flex items-center gap-5 flex-wrap 2xl:flex-nowrap">
              <Donut platforms={platforms} total={totalPlatformRevenue} />
              <div className="flex-1 min-w-[180px] space-y-3">
                {platforms.map((p) => {
                  const pct = totalPlatformRevenue ? ((p.revenue / totalPlatformRevenue) * 100).toFixed(1) : "0.0";
                  return (
                    <div key={p.id} className="flex items-center justify-between gap-2 text-xs">
                      <span className="flex items-center gap-2 min-w-0">
                        <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ background: PLATFORM_COLORS[p.id]?.solid, boxShadow: `0 0 8px ${PLATFORM_COLORS[p.id]?.solid}` }} />
                        <span className={`truncate ${p.connected ? "text-zinc-200" : "text-zinc-500"}`}>{p.label}</span>
                      </span>
                      <span className="text-zinc-400 tabular-nums w-12 text-right">{p.connected ? `${pct}%` : "—"}</span>
                      <span className={`tabular-nums font-semibold w-28 text-right ${p.connected ? "text-white" : "text-zinc-600"}`}>
                        {p.connected ? money(p.revenue) : "не подключена"}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* ---------- Accounts ---------- */}
      {isAccountMode ? (
        <div className={`${card} p-5 flex flex-wrap items-center justify-between gap-4`}>
          <div className="flex items-center gap-3.5 min-w-0">
            <div
              className="w-11 h-11 rounded-xl flex items-center justify-center text-white font-bold shrink-0"
              style={{ background: `linear-gradient(135deg, ${PLATFORM_COLORS.funpay.from}, ${PLATFORM_COLORS.funpay.to})` }}
            >
              F
            </div>
            <div className="min-w-0">
              <div className="text-sm font-semibold text-white truncate">
                {profile?.funpay_username || "Аккаунт FunPay"}
              </div>
              <div className="text-[11px] text-zinc-400 flex flex-wrap items-center gap-2">
                <span className={profile?.is_active ? "text-emerald-300" : "text-amber-300"}>
                  ● {profile?.is_active ? "Активен" : "Нет связи"}
                </span>
                <span>• Лотов активно: {lotsData?.active_lots_count ?? profile?.active_lots_count ?? 0}</span>
                {profile?.rating ? <span>• Рейтинг: {profile.rating}</span> : null}
              </div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => onNavigate?.("lots")}
              className="px-3 py-1.5 rounded-xl border border-white/10 bg-white/5 text-[11px] text-zinc-200 hover:text-white hover:border-cyan-400/50"
            >
              📦 Лоты аккаунта
            </button>
            <button
              type="button"
              onClick={() => onNavigate?.("accounts")}
              className="px-3 py-1.5 rounded-xl border border-white/10 bg-white/5 text-[11px] text-zinc-200 hover:text-white hover:border-violet-400/50"
            >
              ⚙ Профиль аккаунта
            </button>
          </div>
        </div>
      ) : (
      <div className={`${card} p-5`}>
        <div className="flex items-center justify-between gap-2 mb-4">
          <div className="text-sm font-semibold text-white flex items-center gap-2">
            <span className="text-sky-300">👥</span> Аккаунты по площадкам ({connectedAccounts})
          </div>
          <button
            type="button"
            onClick={() => onNavigate?.("accounts")}
            className="px-3 py-1.5 rounded-xl border border-white/10 bg-white/5 text-[11px] text-zinc-200 hover:text-white hover:border-violet-400/50"
          >
            ⚙ Управление аккаунтами
          </button>
        </div>
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
          {(loading && !data ? [0, 1, 2] : platforms).map((p, idx) =>
            typeof p === "number" ? (
              <Skel key={idx} className="h-[72px]" />
            ) : (
              <div
                key={p.id}
                onClick={p.id === "funpay" && p.connected ? () => onOpenAccountMode?.() : undefined}
                className={`rounded-xl border border-white/[0.07] bg-black/20 px-4 py-3 flex items-center gap-3 hover:border-white/15 ${p.connected ? "cursor-pointer" : "opacity-60"}`}
              >
                <div
                  className="w-10 h-10 rounded-xl flex items-center justify-center text-white font-bold shrink-0"
                  style={{ background: `linear-gradient(135deg, ${PLATFORM_COLORS[p.id]?.from}, ${PLATFORM_COLORS[p.id]?.to})`, boxShadow: `0 0 16px -4px ${PLATFORM_COLORS[p.id]?.solid}` }}
                >
                  {PLATFORM_COLORS[p.id]?.letter}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-semibold text-white truncate">{p.label}</div>
                  <div className="text-[11px] text-zinc-400 flex items-center gap-1.5">
                    {p.connected ? `${p.accounts} аккаунт(ов)` : "Интеграция не подключена"}
                    {p.connected && (
                      <>
                        <span>•</span>
                        <span className={p.active_accounts ? "text-emerald-300" : "text-amber-300"}>
                          {p.active_accounts ? "Активен" : "Нет связи"}
                        </span>
                      </>
                    )}
                  </div>
                </div>
                <div className="text-right shrink-0">
                  <div className="text-[10px] text-zinc-500 flex items-center justify-end gap-1.5">
                    Баланс
                    <span className={`w-1.5 h-1.5 rounded-full ${p.connected && p.active_accounts ? "bg-emerald-400 ft-live-dot" : "bg-zinc-600"}`} />
                  </div>
                  <div className="text-sm font-bold text-white tabular-nums">{p.connected ? money(p.balance, p.currency) : "—"}</div>
                </div>
              </div>
            )
          )}
        </div>
      </div>
      )}

      {/* ---------- Operations + Quick actions ---------- */}
      <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1.75fr)_minmax(0,1fr)] gap-3">
        <div className={`${card} p-5 min-w-0`}>
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <div className="text-sm font-semibold text-white flex items-center gap-2">
              <span className="text-cyan-300">⇄</span> Последние операции
              {periodIncomplete && (
                <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-amber-500/15 border border-amber-400/30 text-amber-200">
                  часть истории ещё загружается
                </span>
              )}
            </div>
            <button type="button" onClick={() => onNavigate?.("orders")} className="text-[11px] text-sky-300 hover:text-white">
              Все операции →
            </button>
          </div>
          <div className="flex flex-wrap items-center gap-2 mb-3">
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="🔍 Поиск по ID, товару, покупателю"
              className="flex-1 min-w-[200px] bg-black/25 border border-white/10 rounded-xl px-3 py-2 text-xs text-white outline-none focus:border-violet-400"
            />
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="bg-black/25 border border-white/10 rounded-xl px-2.5 py-2 text-xs text-zinc-200 outline-none focus:border-violet-400 [color-scheme:dark]"
            >
              <option value="all">Все статусы</option>
              {Object.entries(STATUS_META).map(([k, v]) => (
                <option key={k} value={k}>
                  {v.label}
                </option>
              ))}
            </select>
            <select
              value={platformFilter}
              onChange={(e) => setPlatformFilter(e.target.value)}
              className="bg-black/25 border border-white/10 rounded-xl px-2.5 py-2 text-xs text-zinc-200 outline-none focus:border-violet-400 [color-scheme:dark]"
            >
              <option value="all">Все площадки</option>
              {platforms.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label}
                </option>
              ))}
            </select>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-xs min-w-[640px]">
              <thead>
                <tr className="text-[10px] uppercase tracking-wide text-zinc-500 text-left">
                  <th className="py-2 font-medium">ID</th>
                  <th className="py-2 font-medium">Товар</th>
                  <th className="py-2 font-medium">Площадка</th>
                  <th className="py-2 font-medium text-right">Сумма</th>
                  <th className="py-2 font-medium pl-4">Статус</th>
                  <th className="py-2 font-medium text-right">Дата</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.05]">
                {viewLoading
                  ? [0, 1, 2, 3, 4].map((i) => (
                      <tr key={i}>
                        <td colSpan={6} className="py-2.5">
                          <Skel className="h-5" />
                        </td>
                      </tr>
                    ))
                  : (showAll ? ops : ops.slice(0, 8)).map((o) => {
                      const st = STATUS_META[o.status] || STATUS_META.processing;
                      return (
                        <tr key={o.id} className="hover:bg-white/[0.03]">
                          <td className="py-2.5 text-zinc-400 tabular-nums whitespace-nowrap">#{o.id}</td>
                          <td className="py-2.5 pr-3 max-w-[280px]">
                            <div className="text-zinc-200 truncate" title={o.title}>
                              {o.title || "Без названия"}
                            </div>
                            {o.buyer && <div className="text-[10px] text-zinc-500 truncate">{o.buyer}</div>}
                          </td>
                          <td className="py-2.5">
                            <span
                              className="inline-flex w-6 h-6 rounded-md items-center justify-center text-[10px] font-bold text-white"
                              style={{ background: `linear-gradient(135deg, ${PLATFORM_COLORS[o.platform]?.from}, ${PLATFORM_COLORS[o.platform]?.to})` }}
                              title={o.platform_label}
                            >
                              {PLATFORM_COLORS[o.platform]?.letter}
                            </span>
                          </td>
                          <td className={`py-2.5 text-right font-semibold tabular-nums whitespace-nowrap ${o.status === "refund" || o.status === "cancelled" ? "text-zinc-500 line-through" : "text-white"}`}>
                            {money(o.amount, o.currency)}
                          </td>
                          <td className="py-2.5 pl-4">
                            <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full border text-[10px] font-medium whitespace-nowrap ${st.cls}`}>
                              {st.icon} {st.label}
                            </span>
                          </td>
                          <td className="py-2.5 text-right text-zinc-400 whitespace-nowrap">{dateTime(o.date)}</td>
                        </tr>
                      );
                    })}
              </tbody>
            </table>
            {!viewLoading && viewData && ops.length === 0 && (
              <div className="py-10 text-center text-xs text-zinc-500">
                {(viewData.operations || []).length ? "Нет операций по заданным фильтрам" : "Операций за этот период пока нет"}
              </div>
            )}
          </div>
          {ops.length > 8 && (
            <button type="button" onClick={() => setShowAll((v) => !v)} className="mt-3 text-[11px] text-zinc-400 hover:text-white">
              {showAll ? "Свернуть" : `Показать ещё ${ops.length - 8}`}
            </button>
          )}
        </div>

        <div className={`${card} p-5 min-w-0`}>
          <div className="text-sm font-semibold text-white flex items-center gap-2 mb-4">
            <span className="text-violet-300">⚡</span> Быстрые действия
          </div>
          <div className="grid grid-cols-2 gap-3">
            {quickActions.map(([icon, label, sub, fn]) => (
              <button
                key={label}
                type="button"
                onClick={fn}
                disabled={label === "Отчёт по доходу" && !data}
                className="group rounded-xl border border-white/[0.08] bg-black/20 px-4 py-4 text-left hover:border-violet-400/50 hover:bg-violet-500/10 hover:-translate-y-0.5 disabled:opacity-40"
              >
                <div className="w-9 h-9 rounded-lg bg-gradient-to-br from-blue-500/25 to-violet-500/25 border border-indigo-400/30 flex items-center justify-center text-base mb-2.5 group-hover:shadow-[0_0_16px_-4px_rgba(139,92,246,0.9)]">
                  {icon}
                </div>
                <div className="text-xs font-semibold text-white">{label}</div>
                <div className="text-[10px] text-zinc-500 mt-0.5">{sub}</div>
              </button>
            ))}
          </div>
          <div className="mt-4 text-[10px] text-zinc-500 leading-relaxed">
            Вывод и пополнение выполняются на стороне площадки — приложение открывает её официальный раздел баланса и не проводит
            платежи само.
          </div>
        </div>
      </div>
    </div>
  );
}

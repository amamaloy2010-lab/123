import { useEffect, useState } from "react";
import { addProxy, checkAllProxies, deleteProxy, getProxies, importProxies } from "../../api/workerApi";
import FunpayProxyCard from "./FunpayProxyCard";

export default function ProxiesTab() {
  const [items, setItems] = useState([]);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all"); // all | ok | error | unchecked
  const [protoFilter, setProtoFilter] = useState("ALL");
  const [showAdd, setShowAdd] = useState(false);
  const [showImport, setShowImport] = useState(false);
  const [singleAddr, setSingleAddr] = useState("");
  const [bulkText, setBulkText] = useState("");
  const [checking, setChecking] = useState(false);
  const [msg, setMsg] = useState("");

  useEffect(() => {
    getProxies().then(setItems).catch(() => {});
  }, []);

  const okCount = items.filter((i) => i.status === "ok").length;
  const errCount = items.filter((i) => i.status === "error").length;
  const uncheckedCount = items.filter((i) => i.status === "unchecked").length;
  const latencies = items.map((i) => i.latency_ms).filter((v) => typeof v === "number");
  const avgPing = latencies.length ? `${Math.round(latencies.reduce((a, b) => a + b, 0) / latencies.length)} мс` : "—";

  const filtered = items.filter((i) => {
    if (statusFilter !== "all" && i.status !== statusFilter) return false;
    if (protoFilter !== "ALL" && i.protocol !== protoFilter) return false;
    const q = search.trim().toLowerCase();
    if (!q) return true;
    return (i.address || "").toLowerCase().includes(q) || (i.account || "").toLowerCase().includes(q);
  });

  const handleAdd = async (e) => {
    e.preventDefault();
    if (!singleAddr.trim()) return;
    const created = await addProxy(singleAddr.trim());
    setItems((prev) => [...prev, created]);
    setSingleAddr("");
    setShowAdd(false);
  };

  const handleImport = async (e) => {
    e.preventDefault();
    if (!bulkText.trim()) return;
    const updated = await importProxies(bulkText);
    setItems(updated);
    setBulkText("");
    setShowImport(false);
  };

  const handleCheckAll = async () => {
    setChecking(true);
    setMsg("Проверяем прокси...");
    try {
      const res = await checkAllProxies();
      setItems(res);
      setMsg("Проверка завершена");
      setTimeout(() => setMsg(""), 2000);
    } finally {
      setChecking(false);
    }
  };

  return (
    <div className="space-y-4">
      {/* Единая карточка: активный прокси для FunPay + сохранённые прокси */}
      <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-white">Прокси</h2>
            <p className="text-xs text-zinc-400">
              Маршрут для запросов к FunPay. Прокси Telegram-бота настраивается в разделе Telegram.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={checking || !items.length}
              onClick={handleCheckAll}
              className="px-3 py-1.5 rounded-xl bg-[#0C0C0E] border border-[#23232A] text-xs text-zinc-200 hover:bg-[#18181D] disabled:opacity-50"
            >
              {checking ? "Проверка..." : "↻ Проверить все"}
            </button>
            <button
              type="button"
              onClick={() => {
                setShowImport((v) => !v);
                setShowAdd(false);
              }}
              className="px-3 py-1.5 rounded-xl bg-[#0C0C0E] border border-[#23232A] text-xs text-zinc-200 hover:bg-[#18181D]"
            >
              ⬆ Импорт
            </button>
            <button
              type="button"
              onClick={() => {
                setShowAdd((v) => !v);
                setShowImport(false);
              }}
              className="px-3.5 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200"
            >
              + Добавить
            </button>
          </div>
        </div>

        <FunpayProxyCard embedded />
      </div>

      {/* 5 KPI Cards */}
      <div className="grid grid-cols-2 sm:grid-cols-5 border border-[#1F1F24] rounded-2xl divide-y sm:divide-y-0 sm:divide-x divide-[#1F1F24] bg-[#111114]">
        <div className="p-4">
          <div className="text-[11px] text-zinc-400">Всего</div>
          <div className="text-lg font-bold text-white mt-1">{items.length}</div>
        </div>
        <div className="p-4">
          <div className="text-[11px] text-zinc-400">Работают</div>
          <div className="text-lg font-bold text-[#22C55E] mt-1">{okCount}</div>
        </div>
        <div className="p-4">
          <div className="text-[11px] text-zinc-400">С ошибкой</div>
          <div className="text-lg font-bold text-rose-400 mt-1">{errCount}</div>
        </div>
        <div className="p-4">
          <div className="text-[11px] text-zinc-400">Не проверены</div>
          <div className="text-lg font-bold text-amber-400 mt-1">{uncheckedCount}</div>
        </div>
        <div className="p-4">
          <div className="text-[11px] text-zinc-400">Средний отклик</div>
          <div className="text-lg font-bold text-white mt-1">{avgPing}</div>
        </div>
      </div>

      {showAdd && (
        <form onSubmit={handleAdd} className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4 flex gap-2">
          <input
            type="text"
            value={singleAddr}
            onChange={(e) => setSingleAddr(e.target.value)}
            placeholder="ip:port:user:pass или socks5://user:pass@ip:port"
            className="flex-1 bg-[#09090B] border border-[#23232A] rounded-xl px-3.5 py-2 text-xs text-white"
          />
          <button type="submit" className="px-4 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold">
            Сохранить
          </button>
        </form>
      )}

      {showImport && (
        <form onSubmit={handleImport} className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4 space-y-2.5">
          <div className="text-xs text-zinc-300 font-medium">Вставьте список прокси (по одному на строку)</div>
          <textarea
            rows={4}
            value={bulkText}
            onChange={(e) => setBulkText(e.target.value)}
            placeholder={"185.12.44.10:8000:login:pass\nsocks5://login:pass@1.2.3.4:1080"}
            className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3.5 py-2 text-xs text-white font-mono"
          />
          <button type="submit" className="px-4 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold">
            Импортировать список
          </button>
        </form>
      )}

      {/* Search & Filters */}
      <div className="flex flex-wrap items-center gap-2">
        <input
          type="text"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Адрес, аккаунт или логин"
          className="flex-1 min-w-[200px] bg-[#111114] border border-[#1F1F24] rounded-xl px-3.5 py-2 text-xs text-white"
        />
        <div className="flex bg-[#111114] border border-[#1F1F24] rounded-xl p-1 gap-1">
          {[
            ["all", `Все ${items.length}`],
            ["ok", `Работают ${okCount}`],
            ["error", `С ошибкой ${errCount}`],
            ["unchecked", `Не проверены ${uncheckedCount}`],
          ].map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setStatusFilter(id)}
              className={`px-2.5 py-1 rounded-lg text-[11px] transition ${
                statusFilter === id ? "bg-[#1C1C22] text-white" : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        <select
          value={protoFilter}
          onChange={(e) => setProtoFilter(e.target.value)}
          className="bg-[#111114] border border-[#1F1F24] rounded-xl px-3 py-2 text-xs text-white"
        >
          <option value="ALL">Все протоколы</option>
          <option value="HTTP">HTTP</option>
          <option value="HTTPS">HTTPS</option>
          <option value="SOCKS5">SOCKS5</option>
        </select>
      </div>

      {msg && <div className="text-xs text-[#22C55E]">{msg}</div>}

      {/* Table / Empty state */}
      <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl overflow-hidden">
        <div className="grid grid-cols-12 px-4 py-2.5 border-b border-[#1F1F24] text-[11px] text-zinc-500">
          <div className="col-span-5">Адрес</div>
          <div className="col-span-2">Протокол</div>
          <div className="col-span-2">Отклик</div>
          <div className="col-span-2">Состояние</div>
          <div className="col-span-1 text-right"></div>
        </div>

        {filtered.length === 0 ? (
          <div className="py-12 text-center space-y-3">
            <div className="text-sm font-semibold text-white">Прокси ещё не добавлены</div>
            <div className="text-xs text-zinc-500 max-w-md mx-auto">
              Импортируйте список или добавьте вручную. Каждый прокси может обслуживать отдельный аккаунт FunPay.
            </div>
            <button
              type="button"
              onClick={() => setShowImport(true)}
              className="px-4 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200"
            >
              ⬆ Импортировать список
            </button>
          </div>
        ) : (
          <div className="divide-y divide-[#1A1A20]">
            {filtered.map((p) => (
              <div key={p.id} className="grid grid-cols-12 items-center px-4 py-3 text-xs">
                <div className="col-span-5 font-mono text-zinc-200 truncate pr-2">{p.address}</div>
                <div className="col-span-2 text-zinc-400">{p.protocol}</div>
                <div className="col-span-2 text-zinc-300">{p.latency_ms !== null ? `${p.latency_ms} мс` : "—"}</div>
                <div className="col-span-2">
                  {p.status === "ok" && <span className="text-[#22C55E]">● Работает</span>}
                  {p.status === "error" && <span className="text-rose-400">● Ошибка</span>}
                  {p.status === "unchecked" && <span className="text-amber-400">● Не проверен</span>}
                </div>
                <div className="col-span-1 text-right">
                  <button
                    type="button"
                    onClick={async () => {
                      await deleteProxy(p.id);
                      setItems((prev) => prev.filter((x) => x.id !== p.id));
                    }}
                    className="text-rose-400 hover:underline text-[11px]"
                  >
                    Удалить
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

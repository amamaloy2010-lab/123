import { useCallback, useEffect, useState } from "react";
import {
  clearFunpayProxy,
  disableFunpayProxy,
  getFunpayProxy,
  saveFunpayProxy,
  testFunpayProxy,
  toggleFunpayProxy,
} from "../../api/workerApi";

export default function FunpayProxyCard({ embedded = false, refreshKey = 0, onChanged }) {
  const [info, setInfo] = useState(null);
  const [address, setAddress] = useState("");
  const [check, setCheck] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [showHelp, setShowHelp] = useState(false);

  const load = useCallback(async () => {
    try {
      const data = await getFunpayProxy();
      setInfo(data);
      setAddress(data.address || "");
      if (data.last_check && Object.keys(data.last_check).length) {
        setCheck(data.last_check);
      } else {
        setCheck(null);
      }
      return data;
    } catch {
      return null;
    }
  }, []);

  useEffect(() => {
    load();
  }, [load, refreshKey]);

  const handleTest = async () => {
    setError("");
    setCheck(null);
    setBusy("test");
    try {
      const res = await testFunpayProxy(address.trim());
      setCheck(res);
      if (!res.ok) setError(res.error || "Прокси не работает");
    } catch (e) {
      setError(e?.response?.data?.detail || e.message || "Ошибка проверки");
    } finally {
      setBusy("");
    }
  };

  const handleSave = async () => {
    setError("");
    setBusy("save");
    try {
      const res = await saveFunpayProxy(address.trim());
      setCheck(res.check || null);
      const next = await load();
      onChanged?.(next || res);
    } catch (e) {
      setError(e?.response?.data?.detail || e.message || "Не удалось сохранить");
    } finally {
      setBusy("");
    }
  };

  const handleToggle = async (nextEnabled) => {
    setError("");
    const addrTrim = address.trim();
    if (nextEnabled && !addrTrim && info?.source !== "env") {
      setError("Сначала введите адрес прокси ниже");
      return;
    }
    setBusy(nextEnabled ? "on" : "off");
    try {
      const res = nextEnabled
        ? await toggleFunpayProxy(true, addrTrim)
        : await disableFunpayProxy();
      if (res?.check) setCheck(res.check);
      const next = await load();
      onChanged?.(next || res);
    } catch (e) {
      setError(e?.response?.data?.detail || e.message || "Не удалось переключить прокси");
    } finally {
      setBusy("");
    }
  };

  const handleClear = async () => {
    setError("");
    setBusy("clear");
    try {
      await clearFunpayProxy();
      setAddress("");
      setCheck(null);
      const next = await load();
      onChanged?.(next || { enabled: false, address: "" });
    } catch (e) {
      setError(e?.response?.data?.detail || e.message || "Не удалось очистить прокси");
    } finally {
      setBusy("");
    }
  };

  const enabled = Boolean(info?.enabled);
  const canToggleOn = Boolean(address.trim() || info?.has_saved || info?.source === "env");

  return (
    <div
      className={
        embedded
          ? "space-y-3"
          : "bg-[#111114] border border-[#1F1F24] rounded-2xl p-4 space-y-3"
      }
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          {!embedded && (
            <h3 className="text-sm font-semibold text-white">
              🌐 Прокси для FunPay
              {enabled ? (
                <span className="ml-2 text-[11px] text-[#22C55E]">● Включён</span>
              ) : (
                <span className="ml-2 text-[11px] text-zinc-500">○ Выключен</span>
              )}
            </h3>
          )}
          {embedded && (
            <div className="text-[11px] text-zinc-300 font-medium">
              Активный прокси для FunPay{" "}
              {enabled ? (
                <span className="text-[#22C55E]">● включён</span>
              ) : (
                <span className="text-zinc-500">○ выключен</span>
              )}
            </div>
          )}
          <p className="text-[11px] text-zinc-400 mt-0.5">
            Нужен, если FunPay блокирует IP вашего сервера. Через прокси пойдут заказы, чаты и
            отзывы. Выдача Robux (RBXCRATE) работает напрямую и не затрагивается.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <button
            type="button"
            role="switch"
            aria-checked={enabled}
            disabled={busy !== "" || (!enabled && !canToggleOn)}
            title={
              enabled
                ? "Выключить прокси (сохранённый адрес останется)"
                : canToggleOn
                ? "Включить прокси"
                : "Сначала введите адрес прокси"
            }
            onClick={() => handleToggle(!enabled)}
            className={`w-10 h-5 rounded-full transition-colors duration-300 relative shrink-0 ${
              enabled ? "bg-[#22C55E]" : "bg-zinc-700"
            } ${busy !== "" || (!enabled && !canToggleOn) ? "opacity-40 cursor-not-allowed" : "cursor-pointer"}`}
          >
            <span
              className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition-all duration-300 ${
                enabled ? "left-5" : "left-0.5"
              }`}
            />
          </button>
          <button
            type="button"
            onClick={() => setShowHelp((v) => !v)}
            className="text-[11px] text-zinc-400 hover:text-[#22C55E]"
          >
            {showHelp ? "Скрыть справку" : "Какой прокси нужен? →"}
          </button>
        </div>
      </div>

      {showHelp && (
        <div className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3 text-[11px] text-zinc-300 space-y-2">
          <div className="font-semibold text-white">Рекомендации по выбору</div>
          <ul className="space-y-1 list-disc pl-4">
            <li>
              <span className="text-[#22C55E]">Страна — Россия.</span> FunPay — российская площадка,
              иностранный IP вызывает подозрения и повышает риск блокировки аккаунта.
            </li>
            <li>
              <span className="text-[#22C55E]">Тип — резидентный (residential).</span> Датацентровые
              прокси FunPay блокирует так же, как IP сервера.
            </li>
            <li>
              <span className="text-[#22C55E]">Статический IP.</span> При смене IP сессия FunPay
              сбрасывается и бот разлогинивается.
            </li>
            <li>
              <span className="text-[#22C55E]">HTTP/HTTPS</span>, не SOCKS — проще и надёжнее.
            </li>
            <li>
              Достаточно <span className="text-white">1 прокси</span> на аккаунт.
            </li>
          </ul>
          <div className="text-zinc-500 pt-1">
            Форматы адреса: <span className="font-mono">ip:port:login:password</span>,{" "}
            <span className="font-mono">login:password@ip:port</span> или{" "}
            <span className="font-mono">http://login:password@ip:port</span>.
          </div>
        </div>
      )}

      <div className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3 space-y-2.5">
        <div className="flex flex-wrap gap-2">
          <input
            type="text"
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            placeholder="ip:port:login:password"
            className="flex-1 min-w-[240px] bg-[#09090B] border border-[#23232A] rounded-xl px-3.5 py-2 text-xs text-white font-mono"
          />
          <button
            type="button"
            disabled={busy !== "" || !address.trim()}
            onClick={handleTest}
            className="px-3.5 py-2 rounded-xl bg-[#18181D] border border-[#23232A] text-xs text-zinc-200 hover:bg-[#202027] disabled:opacity-50"
          >
            {busy === "test" ? "Проверка..." : "Проверить"}
          </button>
          <button
            type="button"
            disabled={busy !== "" || !address.trim()}
            onClick={handleSave}
            className="px-4 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 disabled:opacity-50"
          >
            {busy === "save" ? "Сохранение..." : enabled ? "Сохранить" : "Сохранить и вкл"}
          </button>
          {enabled ? (
            <button
              type="button"
              disabled={busy !== ""}
              onClick={() => handleToggle(false)}
              className="px-3.5 py-2 rounded-xl bg-[#18181D] border border-amber-500/40 text-xs text-amber-300 hover:bg-amber-500/10 disabled:opacity-50"
            >
              {busy === "off" ? "Выключение..." : "Выключить"}
            </button>
          ) : canToggleOn ? (
            <button
              type="button"
              disabled={busy !== ""}
              onClick={() => handleToggle(true)}
              className="px-3.5 py-2 rounded-xl bg-[#18181D] border border-[#22C55E]/40 text-xs text-[#22C55E] hover:bg-[#22C55E]/10 disabled:opacity-50"
            >
              {busy === "on" ? "Включение..." : "Включить"}
            </button>
          ) : null}
          {Boolean(info?.address || address.trim()) && (
            <button
              type="button"
              disabled={busy !== ""}
              onClick={handleClear}
              title="Удалить сохранённый прокси"
              className="px-3 py-2 rounded-xl bg-[#18181D] border border-rose-500/30 text-xs text-rose-400 hover:bg-rose-500/10 disabled:opacity-50"
            >
              {busy === "clear" ? "..." : "Удалить"}
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="text-[11px] text-rose-400 bg-rose-500/10 border border-rose-500/30 rounded-xl px-3 py-2">
          {error}
        </div>
      )}

      {check?.ok && (
        <div className="text-[11px] space-y-1.5 bg-[#0C0C0E] border border-[#1F1F24] rounded-xl px-3 py-2.5">
          <div className="text-[#22C55E] font-semibold">✓ Прокси работает, FunPay доступен</div>
          <div className="text-zinc-300 grid grid-cols-2 sm:grid-cols-4 gap-2">
            <div>
              <span className="text-zinc-500">IP: </span>
              <span className="font-mono">{check.ip || "—"}</span>
            </div>
            <div>
              <span className="text-zinc-500">Страна: </span>
              <span className={check.country === "RU" ? "text-[#22C55E]" : "text-amber-400"}>
                {check.country || "—"}
              </span>
            </div>
            <div>
              <span className="text-zinc-500">Город: </span>
              {check.city || "—"}
            </div>
            <div>
              <span className="text-zinc-500">Отклик: </span>
              {check.latency_ms != null ? `${check.latency_ms} мс` : "—"}
            </div>
          </div>
          {check.org && (
            <div className="text-zinc-500">
              Провайдер: <span className="text-zinc-300">{check.org}</span>
            </div>
          )}
          {(check.warnings || []).map((w, i) => (
            <div key={i} className="text-amber-400">
              ⚠ {w}
            </div>
          ))}
        </div>
      )}

      {info && (
        <div className="text-[11px] text-zinc-500">
          Связь с FunPay:{" "}
          {info.funpay_available ? (
            <span className="text-[#22C55E]">доступен</span>
          ) : (
            <span className="text-amber-400">
              недоступен, повтор через {info.retry_in_sec} с
            </span>
          )}
        </div>
      )}
    </div>
  );
}

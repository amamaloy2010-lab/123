import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  checkTelegramStatus,
  checkWorkerHealth,
  connectWorker,
  DEFAULT_LOCAL_URL,
  DEFAULT_REMOTE_URL,
  formatWorkerError,
  getBotInfo,
  miniappLogin,
  requestTelegramCode,
} from "../api/workerApi";
import { usePulse } from "../context/PulseContext";

export default function ConnectScreen() {
  const navigate = useNavigate();
  const { updateAuth } = usePulse();

  const [step, setStep] = useState(() => (localStorage.getItem("tg_verified") === "true" ? 2 : 1));
  const [mode, setMode] = useState("remote"); // remote (default) | local
  const [workerUrl, setWorkerUrl] = useState(() => localStorage.getItem("worker_url") || DEFAULT_REMOTE_URL);
  const [workerToken, setWorkerToken] = useState(() => localStorage.getItem("worker_token") || "");
  const [vpsHost, setVpsHost] = useState("");
  const [needVpsIp, setNeedVpsIp] = useState(false);
  const [showOwnVps, setShowOwnVps] = useState(false);
  const [installCode, setInstallCode] = useState("");
  const [installTtl, setInstallTtl] = useState(0);
  const [installError, setInstallError] = useState("");
  const [installLoading, setInstallLoading] = useState(false);
  const [botUsername, setBotUsername] = useState("target_funpaybot");
  const [authCode, setAuthCode] = useState("");
  const [codeNonce, setCodeNonce] = useState(0);
  const [ttl, setTtl] = useState(0);
  const [copied, setCopied] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [statusMsg, setStatusMsg] = useState("");
  const [miniAppMode, setMiniAppMode] = useState(() => Boolean(window.Telegram?.WebApp?.initData));
  const [miniAppState, setMiniAppState] = useState("checking"); // checking | unlinked | error
  const pollRef = useRef(null);

  useEffect(() => {
    const tg = window.Telegram?.WebApp;
    if (tg?.initData) {
      tg.ready?.();
      tg.expand?.();
      tg.setHeaderColor?.("#09090B");
      tg.setBackgroundColor?.("#09090B");
      const originBase = window.location.origin.replace(/\/+$/, "");
      setMiniAppMode(true);
      setMiniAppState("checking");
      miniappLogin(tg.initData, originBase)
        .then((res) => {
          localStorage.setItem("tg_verified", "true");
          if (res?.telegram_username) localStorage.setItem("tg_username", res.telegram_username);
          const targetWorkerUrl = res?.worker_path ? `${originBase}${res.worker_path}` : originBase;
          updateAuth(targetWorkerUrl, res.access_token);
          navigate("/dashboard", { replace: true });
        })
        .catch((err) => {
          setError(formatWorkerError(err, "Не удалось войти через Telegram Mini App"));
          setMiniAppState(err?.response?.status === 403 ? "unlinked" : "error");
        });
      return () => {
        if (pollRef.current) clearInterval(pollRef.current);
      };
    }

    localStorage.removeItem("vps_host");
    if (localStorage.getItem("worker_token") && localStorage.getItem("worker_url")) {
      navigate("/dashboard", { replace: true });
    }
    return () => {
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, [navigate, updateAuth]);

  useEffect(() => {
    if (step !== 1) return;
    let cancelled = false;
    const initCode = async () => {
      const targetBase = DEFAULT_REMOTE_URL;
      setStatusMsg("Запрашиваем код у сервера...");
      try {
        const info = await getBotInfo(targetBase);
        if (!cancelled && info?.bot_username) setBotUsername(info.bot_username);
      } catch {
        // use default botUsername
      }
      for (let attempt = 0; attempt < 3 && !cancelled; attempt++) {
        try {
          const res = await requestTelegramCode(targetBase);
          if (cancelled) return;
          setAuthCode(res.code);
          setTtl(res.expires_in || 300);
          setStatusMsg("");
          setError("");
          if (pollRef.current) clearInterval(pollRef.current);
          pollRef.current = setInterval(async () => {
            try {
              const st = await checkTelegramStatus(targetBase, res.code);
              if (st?.verified || st?.status === "verified") {
                clearInterval(pollRef.current);
                localStorage.setItem("tg_verified", "true");
                if (st.telegram_id) localStorage.setItem("tg_user_id", String(st.telegram_id));
                if (st.telegram_username) localStorage.setItem("tg_username", st.telegram_username);
                if (st.username) localStorage.setItem("tg_username", st.username);
                setStep(2);
              } else if (st?.status === "expired") {
                clearInterval(pollRef.current);
                setTtl(0);
                setError("Срок действия кода истёк. Нажмите «Обновить код».");
              }
            } catch {
              // keep polling
            }
          }, 2000);
          return;
        } catch (err) {
          if (attempt === 2 && !cancelled) {
            setStatusMsg("");
            setError(err?.response?.data?.detail || "Сервер просыпается, нажмите «Обновить код»");
          } else {
            await new Promise((r) => setTimeout(r, 2000));
          }
        }
      }
    };
    initCode();
    return () => {
      cancelled = true;
    };
  }, [step, codeNonce]);

  useEffect(() => {
    if (ttl <= 0) return undefined;
    const t = setTimeout(() => setTtl((s) => Math.max(0, s - 1)), 1000);
    return () => clearTimeout(t);
  }, [ttl]);

  useEffect(() => {
    if (installTtl <= 0) return undefined;
    const t = setTimeout(() => setInstallTtl((s) => Math.max(0, s - 1)), 1000);
    return () => clearTimeout(t);
  }, [installTtl]);

  const requestNewInstallCode = async () => {
    setInstallLoading(true);
    setInstallError("");
    try {
      const { createClient } = await import("../api/workerApi");
      const tgId = Number(localStorage.getItem("tg_user_id") || 0);
      const { data } = await createClient(DEFAULT_REMOTE_URL, "").post("/api/vps/install-code", {
        telegram_id: tgId,
      });
      if (!data?.code) {
        throw new Error("Сервер не вернул код установки");
      }
      setInstallCode(data.code);
      setInstallTtl(Number(data.expires_in) || 600);
    } catch (err) {
      setInstallCode("");
      setInstallTtl(0);
      setInstallError(
        err?.response?.data?.detail || "Не удалось получить код установки с сервера. Нажмите «Новый код»."
      );
    } finally {
      setInstallLoading(false);
    }
  };

  useEffect(() => {
    if (step !== 2 || mode !== "remote" || !showOwnVps || !installCode || installTtl <= 0) return undefined;
    let cancelled = false;
    const timer = setInterval(async () => {
      try {
        const { createClient } = await import("../api/workerApi");
        const { data } = await createClient(DEFAULT_REMOTE_URL, "").get(`/api/vps/install-status/${installCode}`);
        if (!cancelled && data?.expired) {
          clearInterval(timer);
          setInstallTtl(0);
          setInstallError("Срок действия кода (10 мин) истёк. Нажмите «Новый код».");
          return;
        }
        if (!cancelled && data?.ready && data?.ip && data?.worker_token) {
          clearInterval(timer);
          const vpsUrl = `http://${data.ip}:${data.port || 8000}`;
          let finalToken = data.worker_token;
          try {
            const authRes = await createClient(vpsUrl, "").post("/api/auth", { worker_key: data.worker_token });
            finalToken = authRes.data?.access_token || data.worker_token;
          } catch {
            // fallback to raw token
          }
          localStorage.setItem("worker_raw_token", data.worker_token);
          updateAuth(vpsUrl, finalToken);
          navigate("/dashboard", { replace: true });
        }
      } catch {
        // keep polling while valid
      }
    }, 2500);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [step, mode, showOwnVps, installCode, installTtl, navigate, updateAuth]);

  const formatTtl = (sec) => {
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return `${m}:${String(s).padStart(2, "0")}`;
  };

  const handleCopyCode = () => {
    if (!authCode) return;
    navigator.clipboard?.writeText(authCode);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  const handleConnect = async (e) => {
    e?.preventDefault();
    setError("");
    setBusy(true);
    try {
      const rawHost = vpsHost.trim().replace(/\/+$/, "");
      if (!rawHost) {
        throw new Error("Введите IP-адрес вашего VPS (например: 89.125.120.44)");
      }
      if (/^(https?:\/\/)?(127\.0\.0\.1|localhost|0\.0\.0\.0)(:\d+)?$/i.test(rawHost)) {
        throw new Error("Локальное подключение запрещено. Укажите IP-адрес вашего VPS.");
      }
      let targetUrl = rawHost;
      if (!/^https?:\/\//i.test(targetUrl)) targetUrl = `http://${targetUrl}`;
      if (!/:\d+$/.test(targetUrl)) targetUrl = `${targetUrl}:8000`;
      localStorage.setItem("vps_host", rawHost);

      setStatusMsg("Проверяем подключение к VPS...");
      await checkWorkerHealth(targetUrl);

      const tok = workerToken.trim();
      if (!tok) {
        throw new Error("Введите токен подключения (начинается с ft_...)");
      }

      let finalUrl = targetUrl;
      let finalToken = tok;
      const { createClient } = await import("../api/workerApi");

      try {
        const authRes = await createClient(finalUrl, "").post("/api/auth", { worker_key: tok });
        finalToken = authRes.data?.access_token || tok;
      } catch (err) {
        if (err?.response?.status === 401 || err?.response?.status === 403) {
          throw new Error("Неверный токен доступа для этой VPS");
        }
        throw err;
      }

      localStorage.setItem("worker_raw_token", tok);
      const tgId = Number(localStorage.getItem("tg_user_id") || 0);
      if (tgId) {
        createClient(DEFAULT_REMOTE_URL, "")
          .post("/api/auth/link-vps", { telegram_id: tgId, vps_url: finalUrl, worker_token: tok }, { timeout: 10000 })
          .catch(() => {});
      }
      updateAuth(finalUrl, finalToken);
      navigate("/dashboard", { replace: true });
    } catch (err) {
      setError(err?.response?.data?.detail || err?.message || "Сервер воркера недоступен");
    } finally {
      setBusy(false);
      setStatusMsg("");
    }
  };

  if (miniAppMode) {
    return (
      <div className="min-h-screen bg-[#09090B] text-zinc-100 flex items-center justify-center p-4">
        <div className="w-full max-w-sm bg-[#111114] border border-[#1F1F24] rounded-2xl p-6 text-center space-y-4">
          <div className="w-12 h-12 mx-auto rounded-2xl bg-gradient-to-br from-blue-500/25 to-violet-500/25 border border-indigo-400/30 flex items-center justify-center text-white font-black italic text-xl">
            F
          </div>
          {miniAppState === "checking" ? (
            <>
              <div className="text-base font-bold text-white">FunPay Target Mini App</div>
              <div className="text-xs text-zinc-400">Проверяем привязку Telegram-аккаунта и синхронизируемся...</div>
            </>
          ) : (
            <>
              <div className="text-base font-bold text-white">
                {miniAppState === "unlinked" ? "Telegram не привязан" : "Ошибка подключения"}
              </div>
              <div className="text-xs text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-xl p-3">
                {error || "Сначала привяжите этот Telegram аккаунт в ПК-приложении."}
              </div>
              <button
                type="button"
                onClick={() => window.location.reload()}
                className="w-full py-2.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold"
              >
                Повторить вход
              </button>
            </>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[#09090B] text-zinc-100 flex flex-col">
      {/* Top Stepper Header (1-to-1 Pulse) */}
      <header className="h-14 border-b border-[#18181D] px-6 flex items-center justify-between">
        <div className="flex items-center gap-4">
          <div className="flex items-center gap-2.5">
            <div className="w-7 h-7 rounded-lg bg-[#18181D] border border-[#27272E] flex items-center justify-center text-[#22C55E] font-bold text-sm">
              T
            </div>
            <span className="text-sm font-bold text-white">Target</span>
          </div>

          <div className="flex items-center gap-2 bg-[#111114] border border-[#1F1F24] rounded-full px-3 py-1 text-xs">
            <span className="flex items-center gap-1.5">
              <span
                className={`w-4 h-4 rounded-full flex items-center justify-center text-[10px] font-bold ${
                  step > 1 ? "bg-[#22C55E] text-[#09090B]" : "bg-white text-[#09090B]"
                }`}
              >
                {step > 1 ? "✓" : "1"}
              </span>
              <span className={step === 1 ? "text-white font-medium" : "text-[#22C55E]"}>Вход в Telegram</span>
            </span>
            <span className="text-zinc-600">—</span>
            <span className="flex items-center gap-1.5">
              <span
                className={`w-4 h-4 rounded-full flex items-center justify-center text-[10px] font-bold ${
                  step === 2 ? "bg-white text-[#09090B]" : "bg-[#1F1F24] text-zinc-500"
                }`}
              >
                2
              </span>
              <span className={step === 2 ? "text-white font-medium" : "text-zinc-500"}>Подключение Worker</span>
            </span>
          </div>
        </div>
      </header>

      {/* Main 2-Column Content */}
      <main className="flex-1 flex items-center justify-center p-6">
        <div className="w-full max-w-5xl grid grid-cols-1 lg:grid-cols-2 gap-8 items-center">
          {/* Left Form Card */}
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-6 space-y-5">
            {step === 1 ? (
              <>
                <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[#16161B] border border-[#23232A] text-[11px] text-zinc-300">
                  <span>⏱</span>
                  <span>Ожидаем подтверждение</span>
                </div>

                <div>
                  <h1 className="text-2xl font-bold text-white">Войдите через Telegram</h1>
                  <p className="text-xs text-zinc-400 mt-1.5 leading-relaxed">
                    Откройте бота @{botUsername} и подтвердите одноразовый код — Target войдёт сам.
                  </p>
                </div>

                <div className="bg-[#0B0B0D] border border-[#1F1F24] rounded-xl p-4 space-y-3">
                  <div className="flex items-center justify-between text-[11px] text-zinc-400">
                    <span>Одноразовый код</span>
                    <span>⏱ Истекает через {formatTtl(ttl)}</span>
                  </div>
                  <div className="flex items-center justify-between gap-3">
                    <div className="font-mono text-2xl font-bold tracking-[0.25em] text-white">
                      {authCode || "------"}
                    </div>
                    <div className="flex items-center gap-2">
                      {(!authCode || ttl === 0) && (
                        <button
                          type="button"
                          onClick={() => {
                            setError("");
                            setAuthCode("");
                            setCodeNonce((n) => n + 1);
                          }}
                          className="px-3 py-1.5 rounded-lg bg-[#13251B] hover:bg-[#193325] border border-[#1F3D2B] text-xs text-[#22C55E] transition"
                        >
                          Обновить код
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={handleCopyCode}
                        className="px-3 py-1.5 rounded-lg bg-[#18181D] hover:bg-[#222229] border border-[#27272E] text-xs text-zinc-200 transition"
                      >
                        {copied ? "Скопировано" : "Скопировать"}
                      </button>
                    </div>
                  </div>
                  {statusMsg && <div className="text-[11px] text-zinc-400">{statusMsg}</div>}
                  {error && <div className="text-[11px] text-rose-400">{error}</div>}
                  <div className="h-0.5 bg-[#1F1F24] rounded-full overflow-hidden">
                    <div
                      className="h-full bg-white transition-all duration-1000"
                      style={{ width: `${Math.min(100, Math.round((ttl / 300) * 100))}%` }}
                    />
                  </div>
                </div>

                <button
                  type="button"
                  onClick={() =>
                    window.electronAPI?.openExternal?.(`https://t.me/${botUsername}?start=${authCode}`)
                  }
                  className="w-full py-3 rounded-xl bg-white hover:bg-zinc-200 text-[#09090B] font-semibold text-sm transition flex items-center justify-center gap-2"
                >
                  <span>Открыть Telegram бот ↗</span>
                </button>

                <div className="space-y-2 pt-1 text-xs text-zinc-400">
                  <div className="flex items-center gap-2.5">
                    <span className="w-4 h-4 rounded bg-[#18181D] border border-[#27272E] flex items-center justify-center text-[10px] text-zinc-300">
                      1
                    </span>
                    <span>Нажмите «Открыть Telegram бот» — код подставится сам.</span>
                  </div>
                  <div className="flex items-center gap-2.5">
                    <span className="w-4 h-4 rounded bg-[#18181D] border border-[#27272E] flex items-center justify-center text-[10px] text-zinc-300">
                      2
                    </span>
                    <span>Подтвердите вход в диалоге с @{botUsername}.</span>
                  </div>
                  <div className="flex items-center gap-2.5">
                    <span className="w-4 h-4 rounded bg-[#18181D] border border-[#27272E] flex items-center justify-center text-[10px] text-zinc-300">
                      3
                    </span>
                    <span>Вернитесь в Target — окно переключится автоматически.</span>
                  </div>
                </div>
              </>
            ) : (
              <form onSubmit={handleConnect} className="space-y-4">
                <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[#16161B] border border-[#23232A] text-[11px] text-zinc-300">
                  <span>⚙</span>
                  <span>Настройка подключения</span>
                </div>

                <div>
                  <h1 className="text-2xl font-bold text-white">Подключите Worker на VPS</h1>
                  <p className="text-xs text-zinc-400 mt-1.5 leading-relaxed">
                    Worker на VPS обрабатывает заказы и держит плагины в сети 24/7, даже когда компьютер выключен.
                  </p>
                </div>

                {/* Mode Switcher: Remote VPS first (default), Local second */}
                <div className="p-3 rounded-xl border bg-[#18181D] border-[#2E2E38] text-white">
                  <div className="text-xs font-semibold">☁️ Подключение к VPS (24/7)</div>
                  <div className="text-[11px] text-zinc-400 mt-0.5">Работает круглосуточно на вашем сервере (порт :8000 добавляется автоматически)</div>
                </div>

                {mode === "remote" && (
                  <>
                    {/* Быстрая установка без SSH */}
                    <div className="bg-[#0B0B0D] border border-[#1F1F24] rounded-xl p-3.5 space-y-3">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-semibold text-white">⚡ Быстрая установка без SSH</span>
                        {showOwnVps && installCode && installTtl > 0 && (
                          <span className="text-[11px] text-[#22C55E]">
                            Ищем сервер · {formatTtl(installTtl)}
                          </span>
                        )}
                        {showOwnVps && installCode && installTtl === 0 && (
                          <span className="text-[11px] text-amber-400">Код истёк</span>
                        )}
                      </div>
                      <p className="text-[11px] text-zinc-400">
                        Запустите Worker одной командой на своём VPS — код действует ровно 10 минут.
                      </p>

                      <button
                        type="button"
                        onClick={async () => {
                          const next = !showOwnVps;
                          setShowOwnVps(next);
                          if (next && (!installCode || installTtl <= 0)) {
                            await requestNewInstallCode();
                          }
                        }}
                        className={`w-full p-2.5 rounded-xl border text-left transition ${
                          showOwnVps
                            ? "bg-white text-[#09090B] border-white"
                            : "bg-[#141418] text-white border-[#27272E] hover:bg-[#1C1C22]"
                        }`}
                      >
                        <div className="text-xs font-semibold">&gt;_ Свой VPS — одна команда</div>
                        <div className={`text-[10px] ${showOwnVps ? "text-zinc-600" : "text-zinc-400"}`}>
                          Ubuntu 20.04+ / Debian 11+
                        </div>
                      </button>

                      {showOwnVps && (
                        <div className="space-y-2.5 pt-1">
                          {installError && (
                            <div className="text-[11px] text-amber-300 bg-amber-500/10 border border-amber-500/30 rounded-lg px-3 py-2 flex items-center justify-between gap-2">
                              <span>{installError}</span>
                              <button
                                type="button"
                                disabled={installLoading}
                                onClick={requestNewInstallCode}
                                className="shrink-0 px-2.5 py-1 rounded bg-white text-[#09090B] font-semibold text-[11px]"
                              >
                                Новый код
                              </button>
                            </div>
                          )}

                          {installCode ? (
                            <>
                              <div className="flex items-center justify-between bg-[#111114] border border-[#23232A] rounded-lg px-3 py-2">
                                <div>
                                  <div className="text-[10px] text-zinc-400">
                                    Код установки ({installTtl > 0 ? `ещё ${formatTtl(installTtl)}` : "истёк"})
                                  </div>
                                  <div className={`font-mono text-sm font-bold ${installTtl > 0 ? "text-white" : "text-zinc-500 line-through"}`}>
                                    {installCode}
                                  </div>
                                </div>
                                <div className="flex items-center gap-1.5">
                                  <button
                                    type="button"
                                    disabled={installLoading}
                                    onClick={requestNewInstallCode}
                                    className="px-2.5 py-1 rounded-lg bg-[#18181D] border border-[#27272E] text-[11px] text-zinc-200 hover:text-white"
                                  >
                                    {installLoading ? "..." : "Новый код"}
                                  </button>
                                  {installTtl > 0 && (
                                    <button
                                      type="button"
                                      onClick={() => navigator.clipboard?.writeText(installCode)}
                                      className="px-2.5 py-1 rounded-lg bg-[#18181D] border border-[#27272E] text-[11px] text-zinc-200 hover:text-white"
                                    >
                                      Копировать
                                    </button>
                                  )}
                                </div>
                              </div>

                              {installTtl > 0 && (
                                <div className="space-y-1">
                                  <div className="flex items-center justify-between">
                                    <span className="text-[11px] text-zinc-300 font-medium">Команда для сервера</span>
                                    <button
                                      type="button"
                                      onClick={() =>
                                        navigator.clipboard?.writeText(
                                          `curl -fsSL ${DEFAULT_REMOTE_URL}/install.sh | sudo bash -s -- --code ${installCode}`
                                        )
                                      }
                                      className="px-2.5 py-1 rounded-lg bg-[#18181D] border border-[#27272E] text-[11px] text-zinc-200 hover:text-white"
                                    >
                                      Копировать команду
                                    </button>
                                  </div>
                                  <div className="bg-[#09090B] border border-[#23232A] rounded-lg p-2.5 font-mono text-[11px] text-zinc-200 break-all select-all">
                                    curl -fsSL {DEFAULT_REMOTE_URL}/install.sh | sudo bash -s -- --code {installCode}
                                  </div>
                                  <div className="text-[10px] text-zinc-500">
                                    Выполните команду на сервере от root или через sudo. Если установка упадёт — скрипт напишет причину и подсказку.
                                  </div>
                                </div>
                              )}
                            </>
                          ) : (
                            !installError && (
                              <div className="text-[11px] text-zinc-400 text-center py-2">
                                {installLoading ? "Генерируем одноразовый код установки..." : ""}
                              </div>
                            )
                          )}
                        </div>
                      )}
                    </div>

                    <div className="flex items-center gap-2 text-[10px] text-zinc-500">
                      <div className="flex-1 h-px bg-[#1F1F24]" />
                      <span>или подключитесь вручную (IP и токен)</span>
                      <div className="flex-1 h-px bg-[#1F1F24]" />
                    </div>

                    <div className="space-y-1.5">
                      <div className="flex items-center justify-between">
                        <label className="text-xs text-zinc-400">IP-адрес VPS (обязательно)</label>
                        <span className="text-[11px] text-zinc-500">Порт :8000 добавится сам</span>
                      </div>
                      <input
                        type="text"
                        required
                        value={vpsHost}
                        onChange={(e) => setVpsHost(e.target.value)}
                        placeholder="89.125.120.44"
                        className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3.5 py-2.5 text-xs text-white focus:outline-none focus:border-[#22C55E]"
                      />
                    </div>

                    <div className="space-y-1.5">
                      <div className="flex items-center justify-between">
                        <label className="text-xs text-zinc-400">Токен подключения</label>
                        <span className="text-[11px] text-zinc-500">Начинается с ft_...</span>
                      </div>
                      <div className="flex gap-2">
                        <input
                          type="password"
                          value={workerToken}
                          onChange={(e) => setWorkerToken(e.target.value)}
                          placeholder="ft_..."
                          className="flex-1 bg-[#09090B] border border-[#23232A] rounded-xl px-3.5 py-2.5 text-xs text-white focus:outline-none focus:border-[#22C55E]"
                        />
                        <button
                          type="button"
                          onClick={async () => {
                            const txt = await navigator.clipboard?.readText?.();
                            if (txt) setWorkerToken(txt.trim());
                          }}
                          className="px-3 rounded-xl bg-[#18181D] border border-[#27272E] text-xs text-zinc-300 hover:text-white"
                        >
                          Вставить
                        </button>
                      </div>
                    </div>

                    <div className="bg-[#0B0B0D] border border-[#1F1F24] rounded-xl p-3.5 text-[11px] text-zinc-400 space-y-1">
                      <div className="font-semibold text-zinc-200 mb-1">Где взять токен ft_...</div>
                      <div>1. Откройте бота Target и отправьте /vps.</div>
                      <div>2. Выберите VPS. Если Worker ещё не установлен, следуйте инструкции бота.</div>
                      <div>3. Скопируйте токен подключения и вставьте его в поле выше.</div>
                      <button
                        type="button"
                        onClick={() => window.electronAPI?.openExternal?.(`https://t.me/${botUsername}`)}
                        className="mt-2 inline-flex px-3 py-1.5 rounded-lg bg-[#18181D] border border-[#27272E] text-white font-medium hover:bg-[#222229]"
                      >
                        Открыть бота — /vps ↗
                      </button>
                    </div>
                  </>
                )}

                {statusMsg && <p className="text-xs text-zinc-400">{statusMsg}</p>}
                {error && (
                  <p className="text-xs text-rose-400 bg-rose-950/30 border border-rose-900/50 rounded-lg px-3 py-2">
                    {error}
                  </p>
                )}

                <button
                  type="submit"
                  disabled={busy}
                  className="w-full py-3 rounded-xl bg-white hover:bg-zinc-200 text-[#09090B] font-semibold text-sm transition disabled:opacity-50"
                >
                  {busy
                    ? "Подключение..."
                    : mode === "remote"
                    ? "Подключиться к VPS →"
                    : "Запустить локальный Worker →"}
                </button>
              </form>
            )}
          </div>

          {/* Right Emblem & Connection Diagram Card (1-to-1 Pulse) */}
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-6 flex flex-col justify-between min-h-[380px]">
            <div className="flex-1 flex flex-col items-center justify-center py-8">
              <div className="w-44 h-44 rounded-full border-4 border-[#22C55E]/70 shadow-[0_0_50px_rgba(34,197,94,0.18)] flex items-center justify-center bg-[#0B0B0D]">
                <span className="text-7xl font-black tracking-tighter text-zinc-200">T</span>
              </div>
              <div className="w-28 h-2.5 rounded-full bg-zinc-800/80 mt-6 blur-[1px]" />
            </div>

            <div className="border-t border-[#1F1F24] pt-4 flex items-center justify-between gap-3 text-xs">
              <div className="flex items-center gap-2.5">
                <div className="w-8 h-8 rounded-lg bg-[#18181D] border border-[#27272E] flex items-center justify-center text-[#22C55E] font-bold">
                  {step === 1 ? "✈" : "🖥"}
                </div>
                <div>
                  <div className="font-semibold text-white">{step === 1 ? "Telegram" : "Target"}</div>
                  <div className="text-[11px] text-zinc-500">
                    {step === 1 ? `@${botUsername}` : "Это устройство"}
                  </div>
                </div>
              </div>

              <div className="flex-1 h-px bg-[#27272E] relative mx-2">
                <span className="absolute right-0 -top-2 text-zinc-500">→</span>
              </div>

              <div className="flex items-center gap-2.5">
                <div className="w-8 h-8 rounded-lg bg-[#18181D] border border-[#27272E] flex items-center justify-center text-zinc-200 font-bold">
                  {step === 1 ? "🖥" : "🗄"}
                </div>
                <div>
                  <div className="font-semibold text-white">
                    {step === 1 ? "Target" : mode === "remote" ? "Worker на VPS" : "Локальный Worker"}
                  </div>
                  <div className="text-[11px] text-zinc-500">
                    {step === 1 ? "Это устройство" : "Нужно подключить"}
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}

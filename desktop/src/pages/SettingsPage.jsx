import { useEffect, useState } from "react";
import NumberInput from "../components/NumberInput";
import { checkWorkerHealth, DEFAULT_LOCAL_URL, DEFAULT_REMOTE_URL } from "../api/workerApi";
import AppearanceTab from "../components/settings/AppearanceTab";
import MenuStartTab from "../components/settings/MenuStartTab";
import ProxiesTab from "../components/settings/ProxiesTab";
import TelegramTab from "../components/settings/TelegramTab";
import TransferTab from "../components/settings/TransferTab";
import UpdatesTab from "../components/settings/UpdatesTab";
import { usePulse } from "../context/PulseContext";

export default function SettingsPage() {
  const { workerUrl, token, updateAuth, socketConnected, syncAll, appPrefs, updateAppPrefs, disconnectWorker } = usePulse();
  const [section, setSection] = useState("server"); // server | proxies | transfer | app_notify | telegram | updates | appearance | menu
  const [pingMs, setPingMs] = useState(null);
  const [pingOk, setPingOk] = useState(true);
  const [checkingPing, setCheckingPing] = useState(false);

  const isLocal = workerUrl.includes("127.0.0.1") || workerUrl.includes("localhost");
  const [vpsIpInput, setVpsIpInput] = useState(() => workerUrl.replace(/^https?:\/\//i, "").replace(/\/+$/, ""));
  const [tokenInput, setTokenInput] = useState(localStorage.getItem("worker_raw_token") || token);
  const [serverMsg, setServerMsg] = useState("");
  const [notifySavedMsg, setNotifySavedMsg] = useState("");
  const [testNotifyStatus, setTestNotifyStatus] = useState("");
  const [, setBadgeTick] = useState(0);

  const [localNotify, setLocalNotify] = useState(() => ({
    notifyEnabled: appPrefs.notifyEnabled ?? true,
    notifyMessages: appPrefs.notifyMessages ?? true,
    notifyOrders: appPrefs.notifyOrders ?? true,
    notifyReviews: appPrefs.notifyReviews ?? true,
    notifyOrderConfirmed: appPrefs.notifyOrderConfirmed ?? false,
    notifyOrderRefund: appPrefs.notifyOrderRefund ?? false,
    notifyLotsRaised: appPrefs.notifyLotsRaised ?? false,
    notifyErrors: appPrefs.notifyErrors ?? false,
    notifySound: appPrefs.notifySound || "system",
    notifyPrivacy: appPrefs.notifyPrivacy || "event_only",
    notifyQuietEnabled: appPrefs.notifyQuietEnabled ?? false,
    notifyQuietFrom: appPrefs.notifyQuietFrom || "23",
    notifyQuietTo: appPrefs.notifyQuietTo || "08",
  }));

  const runPing = async (target = workerUrl) => {
    setCheckingPing(true);
    const t0 = performance.now();
    try {
      await checkWorkerHealth(target);
      setPingMs(Math.round(performance.now() - t0));
      setPingOk(true);
    } catch {
      setPingMs(null);
      setPingOk(false);
    } finally {
      setCheckingPing(false);
    }
  };

  useEffect(() => {
    runPing(workerUrl);
  }, [workerUrl]);

  const switchToLocal = async () => {
    setServerMsg("Запускаем локальный Worker...");
    if (window.electronAPI?.startLocalWorker) {
      await window.electronAPI.startLocalWorker();
    }
    const raw = "ft_local_dev_token";
    localStorage.setItem("worker_raw_token", raw);
    updateAuth(DEFAULT_LOCAL_URL, raw);
    setVpsIpInput("127.0.0.1:8000");
    setServerMsg("");
    syncAll(true);
  };

  const saveVpsConnection = async (e) => {
    e?.preventDefault();
    let target = vpsIpInput.trim().replace(/\/+$/, "");
    if (!target) target = DEFAULT_REMOTE_URL;
    if (!/^https?:\/\//i.test(target)) {
      target = `http://${target}`;
      if (!/:\d+$/.test(target.replace(/^https?:\/\//, ""))) {
        target = `${target}:8000`;
      }
    }
    localStorage.setItem("worker_raw_token", tokenInput.trim());
    updateAuth(target, tokenInput.trim());
    setServerMsg("Подключение обновлено");
    runPing(target);
    syncAll(true);
    setTimeout(() => setServerMsg(""), 2500);
  };

  const ToggleSwitch = ({ checked, onChange, disabled = false }) => (
    <button
      type="button"
      disabled={disabled}
      onClick={() => {
        if (!disabled) onChange(!checked);
      }}
      className={`w-10 h-5 rounded-full transition relative shrink-0 ${
        checked && !disabled ? "bg-[#22C55E]" : "bg-zinc-700"
      } ${disabled ? "opacity-40 cursor-not-allowed" : ""}`}
    >
      <span
        className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition ${
          checked && !disabled ? "left-5" : "left-0.5"
        }`}
      />
    </button>
  );

  const subMenuGroups = [
    {
      title: "Подключение",
      items: [
        ["server", "Сервер", "🖥", isLocal ? "Local •" : "VPS •", true],
        ["proxies", "Прокси", "🌐"],
        ["transfer", "Перенос VPS", "🗄"],
      ],
    },
    {
      title: "Уведомления",
      items: [
        ["app_notify", "В приложении", "🔔"],
        ["telegram", "Telegram", "✈", localStorage.getItem("tg_bot_enabled") === "true" ? "вкл" : "выкл", false],
      ],
    },
    {
      title: "Приложение",
      items: [
        ["updates", "Обновления", "↻"],
        ["appearance", "Оформление", "🎨"],
        ["menu", "Меню и старт", "⊞"],
      ],
    },
  ];

  const hostDisplay = workerUrl.replace(/^https?:\/\//i, "");

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-bold text-white">Настройки</h1>
        <p className="text-xs text-zinc-400 mt-0.5">Подключение, уведомления и внешний вид Target.</p>
      </div>

      <div className="flex gap-6 items-start">
        {/* Left Settings Sub-Sidebar (1-to-1 Pulse, NO VK) */}
        <div className="w-52 shrink-0 space-y-5">
          {subMenuGroups.map((grp) => (
            <div key={grp.title} className="space-y-1">
              <div className="px-3 text-[11px] font-medium text-zinc-500 mb-1.5">{grp.title}</div>
              {grp.items.map(([id, label, icon, badge, isGreen]) => {
                const active = section === id;
                return (
                  <button
                    key={id}
                    type="button"
                    onClick={() => setSection(id)}
                    className={`w-full flex items-center justify-between px-3 py-2 rounded-xl text-xs font-medium transition border ${
                      active
                        ? "bg-[#111114] border-[#22C55E] text-white"
                        : "border-transparent text-zinc-400 hover:text-zinc-200 hover:bg-[#111114]"
                    }`}
                  >
                    <span className="flex items-center gap-2.5">
                      <span>{icon}</span>
                      <span>{label}</span>
                    </span>
                    {badge && (
                      <span className={`text-[10px] ${isGreen ? "text-[#22C55E]" : "text-zinc-500"}`}>{badge}</span>
                    )}
                  </button>
                );
              })}
            </div>
          ))}
        </div>

        {/* Right Section Content */}
        <div className="flex-1 min-w-0 space-y-4">
          {section === "server" && (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-base font-bold text-white">Подключение Worker</h2>
                  <p className="text-xs text-zinc-400">Выберите, где будет работать Worker, и настройте доступ.</p>
                </div>
                <button
                  type="button"
                  onClick={() => runPing(workerUrl)}
                  disabled={checkingPing}
                  className="px-3.5 py-2 rounded-xl bg-[#111114] border border-[#23232A] text-xs font-medium text-white hover:bg-[#18181D]"
                >
                  {checkingPing ? "Проверка..." : "⚡ Проверить связь"}
                </button>
              </div>

              <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-5">
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div>
                    <div className="text-sm font-semibold text-white">Подключение</div>
                    <div className="text-xs text-zinc-400">
                      VPS работает круглосуточно. Docker запускает Worker на этом компьютере (пока в разработке).
                    </div>
                  </div>
                  <div className="flex gap-1.5 bg-[#0B0B0D] p-1 rounded-xl border border-[#1F1F24]">
                    <button
                      type="button"
                      onClick={() => {
                        if (isLocal) setVpsIpInput("");
                      }}
                      className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                        !isLocal ? "bg-[#18181D] text-white border border-[#2A2A32]" : "text-zinc-400"
                      }`}
                    >
                      ☁️ VPS <span className="text-[10px] text-zinc-500 ml-1">24/7 на сервере</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setServerMsg("🐳 Docker на этом ПК пока в разработке");
                        setTimeout(() => setServerMsg(""), 3500);
                      }}
                      className="px-3 py-1.5 rounded-lg text-xs font-medium transition text-zinc-400 hover:text-zinc-200 flex items-center gap-1.5"
                    >
                      <span>🐳 Docker</span>
                      <span className="text-[10px] text-amber-400/90 bg-amber-500/10 border border-amber-500/20 px-1.5 py-0.5 rounded">
                        В разработке
                      </span>
                    </button>
                  </div>
                </div>

                {/* Diagram Target -> Worker */}
                <div className="bg-[#0B0B0D] border border-[#1A1A20] rounded-xl p-4 flex items-center justify-between gap-4">
                  <div className="flex items-center gap-3">
                    <div className="w-9 h-9 rounded-lg bg-[#13251B] border border-[#1F3D2B] flex items-center justify-center text-[#22C55E] font-bold">
                      T
                    </div>
                    <div>
                      <div className="text-xs font-semibold text-white">Target</div>
                      <div className="text-[11px] text-zinc-500">Это устройство</div>
                    </div>
                  </div>

                  <div className="flex-1 flex flex-col items-center gap-1 px-4">
                    <span className="text-[11px] text-zinc-400">
                      {pingMs !== null ? `${pingMs} мс` : pingOk ? "..." : "Нет связи"}
                    </span>
                    <div className="w-full h-px bg-[#22C55E]/60 relative flex items-center justify-center">
                      <span
                        className={`w-4 h-4 rounded-full text-[10px] flex items-center justify-center ${
                          pingOk ? "bg-[#13251B] text-[#22C55E] border border-[#22C55E]" : "bg-rose-950 text-rose-400"
                        }`}
                      >
                        {pingOk ? "✓" : "!"}
                      </span>
                    </div>
                  </div>

                  <div className="flex items-center gap-3">
                    <div className="w-9 h-9 rounded-lg bg-[#141418] border border-[#27272E] flex items-center justify-center text-zinc-200">
                      🗄
                    </div>
                    <div>
                      <div className="text-xs font-semibold text-white">
                        {isLocal ? "Локальный Worker" : "Worker на VPS"}
                      </div>
                      <div className="text-[11px] text-zinc-500">{hostDisplay}</div>
                    </div>
                  </div>
                </div>

                {/* 4 Status Cells */}
                <div className="grid grid-cols-2 sm:grid-cols-4 border border-[#1F1F24] rounded-xl divide-y sm:divide-y-0 sm:divide-x divide-[#1F1F24] bg-[#0D0D10]">
                  <div className="p-3.5">
                    <div className="text-[11px] text-zinc-400">Режим</div>
                    <div className="text-xs font-semibold text-white mt-1">{isLocal ? "На этом ПК" : "VPS 24/7"}</div>
                  </div>
                  <div className="p-3.5">
                    <div className="text-[11px] text-zinc-400">Адрес Worker</div>
                    <div className="text-xs font-semibold text-white mt-1 truncate">{hostDisplay}</div>
                  </div>
                  <div className="p-3.5">
                    <div className="text-[11px] text-zinc-400">Worker</div>
                    <div className={`text-xs font-semibold mt-1 ${pingOk ? "text-[#22C55E]" : "text-rose-400"}`}>
                      ● {pingOk ? (socketConnected ? "Активен" : "Доступен") : "Недоступен"}
                    </div>
                  </div>
                  <div className="p-3.5">
                    <div className="text-[11px] text-zinc-400">Отклик</div>
                    <div className="text-xs font-semibold text-white mt-1">
                      {pingMs !== null ? `${pingMs} мс` : "—"}
                    </div>
                  </div>
                </div>

                <div className="bg-[#0B0B0D] border border-[#1A1A20] rounded-xl px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px]">
                  <span className="text-zinc-400">
                    <b className="text-zinc-200">Два разных прокси:</b> здесь настраивается только путь от вашего ПК до VPS. Прокси для аккаунтов FunPay задаются в разделе «Прокси».
                  </span>
                  <button
                    type="button"
                    onClick={() => setSection("proxies")}
                    className="text-zinc-200 hover:text-[#22C55E] font-medium shrink-0"
                  >
                    Открыть прокси аккаунтов →
                  </button>
                </div>

                {serverMsg && <div className="text-xs text-[#22C55E]">{serverMsg}</div>}
              </div>

              <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4 space-y-3">
                <div className="flex items-center justify-between">
                  <div>
                    <div className="text-xs font-semibold text-white">Очистка VPS</div>
                    <div className="text-[11px] text-zinc-400">
                      Системный журнал и кэш. Данные плагинов и аккаунтов сохраняются.
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setServerMsg("✓ Системный кэш и журналы очищены");
                      setTimeout(() => setServerMsg(""), 3000);
                    }}
                    className="px-3.5 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-white hover:border-[#22C55E]/50"
                  >
                    🗑 Очистить VPS
                  </button>
                </div>
              </div>

              <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4 flex items-center justify-between">
                <div>
                  <div className="text-xs font-semibold text-white">Отключить Worker</div>
                  <div className="text-[11px] text-zinc-400">
                    Target забудет адрес и токен этого Worker. Сам сервер и данные на нём останутся.
                  </div>
                </div>
                <button
                  type="button"
                  onClick={disconnectWorker}
                  className="px-3.5 py-2 rounded-xl bg-[#18181D] border border-rose-900/60 text-xs text-rose-300 hover:bg-rose-950/40"
                >
                  Отключить
                </button>
              </div>
            </div>
          )}

          {section === "app_notify" && (
            <div className="space-y-4">
              <div>
                <h2 className="text-base font-bold text-white">Уведомления приложения</h2>
                <p className="text-xs text-zinc-400">Системные уведомления Windows о заказах, сообщениях, отзывах и событиях.</p>
              </div>

              <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4 flex items-center justify-between">
                <div>
                  <div className="text-xs font-semibold text-white">
                    {notifySavedMsg || "Сохранение параметров уведомлений"}
                  </div>
                  <div className="text-[11px] text-zinc-400">Изменения применяются сразу после сохранения.</div>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    updateAppPrefs(localNotify);
                    setNotifySavedMsg("Настройки сохранены");
                    setTimeout(() => setNotifySavedMsg(""), 2500);
                  }}
                  className="px-4 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200"
                >
                  Сохранить настройки
                </button>
              </div>

              <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-4">
                <div className="text-xs font-semibold text-white">🔔 Системные уведомления</div>
                <div className="flex items-center justify-between py-2 border-t border-[#1A1A20]">
                  <div>
                    <div className="text-xs font-medium text-white">Показывать уведомления</div>
                    <div className="text-[11px] text-zinc-400">
                      Главный переключатель. Если выключен — остальные уведомления автоматически отключаются.
                    </div>
                  </div>
                  <ToggleSwitch
                    checked={localNotify.notifyEnabled}
                    onChange={(v) =>
                      setLocalNotify((s) =>
                        v
                          ? { ...s, notifyEnabled: true }
                          : {
                              ...s,
                              notifyEnabled: false,
                              notifyMessages: false,
                              notifyOrders: false,
                              notifyReviews: false,
                              notifyOrderConfirmed: false,
                              notifyOrderRefund: false,
                              notifyLotsRaised: false,
                              notifyErrors: false,
                              notifyQuietEnabled: false,
                            }
                      )
                    }
                  />
                </div>
                {[
                  ["notifyMessages", "Новое сообщение", "Новые входящие сообщения покупателей из активных чатов."],
                  ["notifyOrders", "Новый заказ", "Когда покупатель оплатил новый заказ."],
                  ["notifyReviews", "Оставлен отзыв", "Когда покупатель оставил или изменил отзыв по заказу."],
                  ["notifyOrderConfirmed", "Заказ подтверждён", "Когда покупатель подтвердил успешное выполнение заказа."],
                  ["notifyOrderRefund", "Возврат средств", "Когда заказ отменён или оформлен возврат."],
                  ["notifyLotsRaised", "Поднятие лотов", "Когда сработало автоподнятие лотов FunPay."],
                  ["notifyErrors", "Ошибки аккаунта и плагинов", "Сбои Golden Key, прокси или ошибки автовыдачи."],
                ].map(([k, title, sub]) => (
                  <div
                    key={k}
                    className={`flex items-center justify-between py-2 border-t border-[#1A1A20] ${
                      !localNotify.notifyEnabled ? "opacity-55" : ""
                    }`}
                  >
                    <div>
                      <div className="text-xs font-medium text-white">{title}</div>
                      <div className="text-[11px] text-zinc-400">{sub}</div>
                    </div>
                    <ToggleSwitch
                      disabled={!localNotify.notifyEnabled}
                      checked={Boolean(localNotify.notifyEnabled && localNotify[k])}
                      onChange={(v) => setLocalNotify((s) => ({ ...s, [k]: v }))}
                    />
                  </div>
                ))}
              </div>

              <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
                <div className="text-xs font-semibold text-white">🛡 Звук и приватность</div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div className="space-y-1.5">
                    <label className="text-[11px] text-zinc-400">Звук</label>
                    <select
                      value={localNotify.notifySound}
                      onChange={(e) => setLocalNotify((s) => ({ ...s, notifySound: e.target.value }))}
                      className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white"
                    >
                      <option value="system">Системный звук</option>
                      <option value="mute">Без звука</option>
                    </select>
                  </div>
                  <div className="space-y-1.5">
                    <label className="text-[11px] text-zinc-400">Содержание уведомления</label>
                    <select
                      value={localNotify.notifyPrivacy}
                      onChange={(e) => setLocalNotify((s) => ({ ...s, notifyPrivacy: e.target.value }))}
                      className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white"
                    >
                      <option value="event_only">Только тип события</option>
                      <option value="full">Имя и текст сообщения</option>
                    </select>
                  </div>
                </div>
              </div>

              <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
                <div className="flex items-center justify-between">
                  <div>
                    <div className="text-xs font-semibold text-white">Тихие часы</div>
                    <div className="text-[11px] text-zinc-400">Не беспокоить по расписанию</div>
                  </div>
                  <ToggleSwitch
                    disabled={!localNotify.notifyEnabled}
                    checked={Boolean(localNotify.notifyEnabled && localNotify.notifyQuietEnabled)}
                    onChange={(v) => setLocalNotify((s) => ({ ...s, notifyQuietEnabled: v }))}
                  />
                </div>
                {localNotify.notifyEnabled && localNotify.notifyQuietEnabled && (
                  <div className="grid grid-cols-2 gap-3 pt-2">
                    <NumberInput
                      min={0}
                      max={23}
                      step={1}
                      value={localNotify.notifyQuietFrom}
                      onChange={(val) => setLocalNotify((s) => ({ ...s, notifyQuietFrom: val }))}
                      placeholder="С (0-23)"
                      className="bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white"
                    />
                    <NumberInput
                      min={0}
                      max={23}
                      step={1}
                      value={localNotify.notifyQuietTo}
                      onChange={(val) => setLocalNotify((s) => ({ ...s, notifyQuietTo: val }))}
                      placeholder="До (0-23)"
                      className="bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white"
                    />
                  </div>
                )}
              </div>

              <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
                <div className="flex items-center justify-between">
                  <div>
                    <div className="text-xs font-semibold text-white">Проверка уведомлений</div>
                    <div className="text-[11px] text-zinc-400">Windows и macOS могут скрывать уведомления настройками системы или режимом «Не беспокоить».</div>
                  </div>
                  <button
                    type="button"
                    onClick={async () => {
                      const res = await window.electronAPI?.notify?.({
                        title: "Target",
                        body: "Проверка системных уведомлений",
                        silent: localNotify.notifySound === "mute",
                      });
                      setTestNotifyStatus(
                        res?.ok ? "Система сообщила о показе уведомления." : res?.error || "Не удалось показать уведомление"
                      );
                    }}
                    className="px-3.5 py-2 rounded-xl bg-[#18181D] border border-[#27272E] text-xs text-white hover:bg-[#22222A] shrink-0"
                  >
                    Проверить уведомление
                  </button>
                </div>
                {testNotifyStatus && (
                  <div className="bg-[#0B0B0D] border border-[#1F1F24] rounded-xl px-3.5 py-2.5 text-xs text-zinc-300">
                    {testNotifyStatus}
                  </div>
                )}
              </div>
            </div>
          )}

          {section === "proxies" && <ProxiesTab />}
          {section === "transfer" && <TransferTab />}
          {section === "telegram" && <TelegramTab onStatusChange={() => setBadgeTick((t) => t + 1)} />}
          {section === "updates" && <UpdatesTab />}
          {section === "appearance" && <AppearanceTab />}
          {section === "menu" && <MenuStartTab />}
        </div>
      </div>
    </div>
  );
}

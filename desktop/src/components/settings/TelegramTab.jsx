import { useEffect, useState } from "react";
import NumberInput from "../NumberInput";
import { getTgNotifyConfig, saveTgNotifyConfig, testTgNotify } from "../../api/workerApi";

export default function TelegramTab({ onStatusChange }) {
  const [cfg, setCfg] = useState({
    enabled: false,
    bot_token: "",
    chat_id: "",
    proxy_url: "",
    notify_general: true,
    notify_messages: true,
    notify_orders: true,
    notify_order_status: TrueToBool(),
    notify_reviews: true,
    notify_key_errors: false,
    call_seller_enabled: true,
    call_seller_template: "{buyer} вызывает продавца в чате FunPay.",
    quiet_enabled: false,
    quiet_start: "23",
    quiet_end: "8",
    smart_filter: false,
    bad_reviews_always: true,
    protect_mode: "none",
    protect_password: "",
    whitelist_ids: [],
  });
  const [botStatus, setBotStatus] = useState({ token_valid: false, recipient_set: false, bot_running: false, bot_username: "", error: "" });
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [newWlId, setNewWlId] = useState("");

  function TrueToBool() {
    return true;
  }

  const refreshStatus = async () => {
    try {
      const res = await getTgNotifyConfig();
      if (res?.config) setCfg(res.config);
      if (res?.status) setBotStatus(res.status);
      localStorage.setItem("tg_bot_enabled", String(Boolean(res?.config?.enabled)));
      onStatusChange?.();
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    refreshStatus();
  }, []);

  const patchCfg = (patch) => {
    setCfg((prev) => ({ ...prev, ...patch }));
    setDirty(true);
  };

  const handleSave = async () => {
    setBusy(true);
    setErr("");
    setMsg("");
    try {
      const res = await saveTgNotifyConfig(cfg);
      if (res?.config) setCfg(res.config);
      if (res?.status) setBotStatus(res.status);
      localStorage.setItem("tg_bot_enabled", String(Boolean(res?.config?.enabled)));
      onStatusChange?.();
      setDirty(false);
      setMsg("Настройки Telegram сохранены");
      setTimeout(() => setMsg(""), 2500);
    } catch (e) {
      setErr(e?.response?.data?.detail || "Не удалось сохранить");
    } finally {
      setBusy(false);
    }
  };

  const handleTest = async () => {
    setBusy(true);
    setErr("");
    setMsg("");
    try {
      await testTgNotify();
      setMsg("Тестовое сообщение отправлено в Telegram!");
    } catch (e) {
      setErr(e?.response?.data?.detail || "Ошибка отправки теста в Telegram");
    } finally {
      setBusy(false);
    }
  };

  const Switch = ({ checked, onChange, disabled = false }) => (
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

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-base font-bold text-white">✈ Telegram</h2>
          <p className="text-xs text-zinc-400">Заказы, сообщения и отзывы в личные сообщения от вашего бота.</p>
        </div>
        <div className="flex items-center gap-2.5 bg-[#111114] border border-[#1F1F24] rounded-xl px-3 py-1.5">
          <span className="text-xs text-zinc-300">Telegram бот</span>
          <Switch
            checked={cfg.enabled}
            onChange={(v) =>
              patchCfg(
                v
                  ? { enabled: true }
                  : {
                      enabled: false,
                      notify_general: false,
                      notify_messages: false,
                      notify_orders: false,
                      notify_order_status: false,
                      notify_reviews: false,
                      notify_key_errors: false,
                      call_seller_enabled: false,
                      quiet_enabled: false,
                      smart_filter: false,
                      bad_reviews_always: false,
                    }
              )
            }
          />
        </div>
      </div>

      {!botStatus.bot_running && (
        <div className="bg-[#231B0E] border border-[#4A3514] rounded-2xl p-4 text-xs text-amber-200/90 space-y-1">
          <div className="font-semibold text-amber-300">⚠ Доставка Telegram не настроена</div>
          <div>Включите Telegram-бота, укажите токен бота от @BotFather и ID получателя, затем сохраните и нажмите «Тест».</div>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 items-start">
        {/* Left 2 Columns */}
        <div className="lg:col-span-2 space-y-4">
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
            <div className="text-xs font-semibold text-white">🔑 Бот</div>
            <div className="space-y-1">
              <label className="text-[11px] text-zinc-400">Токен бота</label>
              <input
                type="password"
                value={cfg.bot_token}
                onChange={(e) => patchCfg({ bot_token: e.target.value })}
                placeholder="123456:ABC-DEF..."
                className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white"
              />
            </div>
            <div className="space-y-1">
              <label className="text-[11px] text-zinc-400">ID получателя</label>
              <input
                type="text"
                value={cfg.chat_id}
                onChange={(e) => patchCfg({ chat_id: e.target.value })}
                placeholder="123456789"
                className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white"
              />
              <div className="text-[10px] text-zinc-500">Свой ID можно узнать у @userinfobot.</div>
            </div>
            <div className="space-y-1">
              <label className="text-[11px] text-zinc-400">Прокси для бота — необязательно</label>
              <input
                type="text"
                value={cfg.proxy_url}
                onChange={(e) => patchCfg({ proxy_url: e.target.value })}
                placeholder="http://host:port или socks5://user:pass@host:port"
                className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white"
              />
            </div>
          </div>

          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
            <div className="text-xs font-semibold text-white">🔔 Что присылать</div>
            {[
              ["notify_general", "Обычные уведомления", "Сообщения, заказы, отзывы и события плагинов."],
              ["notify_messages", "Новые сообщения", "Покупатель написал в чат."],
              ["notify_orders", "Новые заказы", "Оплата нового заказа."],
              ["notify_order_status", "Изменение статуса заказа", "Подтверждение, возврат, закрытие."],
              ["notify_reviews", "Новые отзывы", "Отзыв или его изменение."],
              ["notify_key_errors", "Ошибки Golden Key", "Сообщить, когда FunPay больше не принимает ключ аккаунта."],
            ].map(([k, title, sub]) => (
              <div
                key={k}
                className={`flex items-center justify-between py-2 border-t border-[#1A1A20] ${
                  !cfg.enabled ? "opacity-55" : ""
                }`}
              >
                <div>
                  <div className="text-xs font-medium text-white">{title}</div>
                  <div className="text-[11px] text-zinc-400">{sub}</div>
                </div>
                <Switch
                  disabled={!cfg.enabled}
                  checked={Boolean(cfg.enabled && cfg[k])}
                  onChange={(v) => patchCfg({ [k]: v })}
                />
              </div>
            ))}
          </div>

          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
            <div className="flex items-center justify-between">
              <div>
                <div className="text-xs font-semibold text-white">💬 Вызов продавца</div>
                <div className="text-[11px] text-zinc-400">Покупатель пишет !позвать или !зов в чат FunPay.</div>
              </div>
              <Switch
                disabled={!cfg.enabled}
                checked={Boolean(cfg.enabled && cfg.call_seller_enabled)}
                onChange={(v) => patchCfg({ call_seller_enabled: v })}
              />
            </div>
            <textarea
              rows={2}
              value={cfg.call_seller_template}
              onChange={(e) => patchCfg({ call_seller_template: e.target.value })}
              className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white"
            />
          </div>

          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
            <div className="flex items-center justify-between">
              <div>
                <div className="text-xs font-semibold text-white">🌙 Тихие часы</div>
                <div className="text-[11px] text-zinc-400">Ночью некритичные уведомления не присылаются.</div>
              </div>
              <Switch
                disabled={!cfg.enabled}
                checked={Boolean(cfg.enabled && cfg.quiet_enabled)}
                onChange={(v) =>
                  patchCfg(v ? { quiet_enabled: true } : { quiet_enabled: false, bad_reviews_always: false })
                }
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1">
                <label className="text-[11px] text-zinc-400">Начало, час (0–23)</label>
                <NumberInput
                  min={0}
                  max={23}
                  step={1}
                  value={cfg.quiet_start}
                  onChange={(val) => patchCfg({ quiet_start: val })}
                  className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white"
                />
              </div>
              <div className="space-y-1">
                <label className="text-[11px] text-zinc-400">Конец, час (0–23)</label>
                <NumberInput
                  min={0}
                  max={23}
                  step={1}
                  value={cfg.quiet_end}
                  onChange={(val) => patchCfg({ quiet_end: val })}
                  className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white"
                />
              </div>
            </div>
            <div className={`flex items-center justify-between py-2 border-t border-[#1A1A20] ${!cfg.enabled ? "opacity-55" : ""}`}>
              <div>
                <div className="text-xs font-medium text-white">Умная фильтрация</div>
                <div className="text-[11px] text-zinc-400">Отсеивает повторы и служебный шум.</div>
              </div>
              <Switch
                disabled={!cfg.enabled}
                checked={Boolean(cfg.enabled && cfg.smart_filter)}
                onChange={(v) => patchCfg({ smart_filter: v })}
              />
            </div>
            <div className={`flex items-center justify-between py-2 border-t border-[#1A1A20] ${!cfg.enabled || !cfg.quiet_enabled ? "opacity-55" : ""}`}>
              <div>
                <div className="text-xs font-medium text-white">Плохие отзывы — всегда</div>
                <div className="text-[11px] text-zinc-400">Отзывы на 1–2 звезды приходят даже в тихие часы.</div>
              </div>
              <Switch
                disabled={!cfg.enabled || !cfg.quiet_enabled}
                checked={Boolean(cfg.enabled && cfg.quiet_enabled && cfg.bad_reviews_always)}
                onChange={(v) => patchCfg({ bad_reviews_always: v })}
              />
            </div>
          </div>

          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
            <div className="text-xs font-semibold text-white">🛡 Защита бота</div>
            <div className="grid grid-cols-3 gap-2">
              {[
                ["none", "Без защиты"],
                ["password", "Пароль"],
                ["whitelist", "Белый список"],
              ].map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => patchCfg({ protect_mode: id })}
                  className={`py-2 rounded-xl text-xs font-medium border ${
                    cfg.protect_mode === id
                      ? "bg-[#13251B] border-[#22C55E] text-white"
                      : "bg-[#0B0B0D] border-[#1F1F24] text-zinc-400"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>

            {cfg.protect_mode === "password" && (
              <input
                type="password"
                value={cfg.protect_password}
                onChange={(e) => patchCfg({ protect_password: e.target.value })}
                placeholder="Пароль для доступа к боту"
                className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white"
              />
            )}

            {cfg.protect_mode === "whitelist" && (
              <div className="space-y-2">
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={newWlId}
                    onChange={(e) => setNewWlId(e.target.value)}
                    placeholder="Telegram ID (числа)"
                    className="flex-1 bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white"
                  />
                  <button
                    type="button"
                    onClick={() => {
                      const clean = newWlId.trim();
                      if (!clean || (cfg.whitelist_ids || []).includes(clean)) return;
                      patchCfg({ whitelist_ids: [...(cfg.whitelist_ids || []), clean] });
                      setNewWlId("");
                    }}
                    className="px-3 py-2 rounded-xl bg-[#18181D] border border-[#27272E] text-xs text-white"
                  >
                    + Добавить
                  </button>
                </div>
                {(cfg.whitelist_ids || []).length === 0 ? (
                  <div className="text-[11px] text-amber-400">Список пуст. Добавьте хотя бы один Telegram ID.</div>
                ) : (
                  <div className="flex flex-wrap gap-1.5">
                    {cfg.whitelist_ids.map((id) => (
                      <span
                        key={id}
                        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[#18181D] text-xs text-zinc-200"
                      >
                        {id}
                        <button
                          type="button"
                          onClick={() => patchCfg({ whitelist_ids: cfg.whitelist_ids.filter((x) => x !== id) })}
                          className="text-rose-400"
                        >
                          ×
                        </button>
                      </span>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>

        {/* Right Status Card */}
        <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-4 sticky top-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-white">Состояние бота</span>
            <button type="button" onClick={refreshStatus} className="text-xs text-zinc-400 hover:text-white">
              ↻
            </button>
          </div>

          <div className="space-y-2 text-xs">
            <div className={botStatus.token_valid ? "text-[#22C55E]" : "text-zinc-500"}>
              {botStatus.token_valid ? "✓" : "—"} Токен принят Telegram {botStatus.bot_username ? `(@${botStatus.bot_username})` : ""}
            </div>
            <div className={botStatus.recipient_set ? "text-[#22C55E]" : "text-zinc-500"}>
              {botStatus.recipient_set ? "✓" : "—"} Получатель указан
            </div>
            <div className={botStatus.bot_running ? "text-[#22C55E]" : "text-zinc-500"}>
              {botStatus.bot_running ? "✓" : "—"} Бот готов к отправке
            </div>
          </div>

          {err && <div className="text-[11px] text-rose-400">{err}</div>}
          {msg && <div className="text-[11px] text-[#22C55E]">{msg}</div>}

          <div className="flex gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={handleTest}
              className="flex-1 py-2 rounded-xl bg-[#18181D] border border-[#27272E] text-xs text-white hover:bg-[#22222A]"
            >
              ✈ Тест
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={handleSave}
              className={`flex-1 py-2 rounded-xl text-xs font-semibold transition ${
                dirty ? "bg-white text-[#09090B] hover:bg-zinc-200" : "bg-[#13251B] text-[#22C55E] border border-[#1F3D2B]"
              }`}
            >
              {busy ? "..." : "Сохранить"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

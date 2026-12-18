import { useCallback, useEffect, useRef, useState } from "react";
import {
  addAutoRefundBlacklist,
  clearAutoRefundHistory,
  fetchAutoRefundState,
  removeAutoRefundBlacklist,
  updateAutoRefundConfig,
} from "../../api/pluginsApi";
import { formatWorkerError } from "../../api/workerApi";
import NumberInput from "../NumberInput";

const TABS = [
  { id: "settings", label: "Оценки и ЧС", icon: "⚙️" },
  { id: "history", label: "История и логи", icon: "📜" },
  { id: "guide", label: "Инструкция", icon: "📖" },
];

const STAR_KEYS = ["1", "2", "3", "4", "5"];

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
      onClick={() => onChange(!checked)}
      className={`w-10 h-5 rounded-full transition-colors duration-300 relative shrink-0 disabled:opacity-40 disabled:cursor-not-allowed ${
        checked ? "bg-[#22C55E]" : "bg-zinc-700"
      }`}
    >
      <span
        className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition-all duration-300 ${
          checked ? "left-5" : "left-0.5"
        }`}
      />
    </button>
  );
}

const HISTORY_BADGE = {
  refunded: { label: "Возвращён", cls: "bg-[#22C55E]/15 text-[#22C55E] border-[#22C55E]/30" },
  skipped: { label: "Пропущен", cls: "bg-amber-500/15 text-amber-300 border-amber-500/30" },
  error: { label: "Ошибка", cls: "bg-rose-500/15 text-rose-300 border-rose-500/30" },
  msg_only: { label: "Сообщение", cls: "bg-sky-500/15 text-sky-300 border-sky-500/30" },
  bl_only: { label: "В ЧС", cls: "bg-zinc-700/40 text-zinc-200 border-zinc-600" },
};

export default function AutoRefundView({ onBack, onPluginToggled } = {}) {
  const [tab, setTab] = useState("settings");
  const [state, setState] = useState(null);
  const [draft, setDraft] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState(null);
  const [activeStar, setActiveStar] = useState("1");
  const [newBlUser, setNewBlUser] = useState("");
  const [newBlReason, setNewBlReason] = useState("");
  const [newKwInput, setNewKwInput] = useState("");
  const [showProtection, setShowProtection] = useState(true);
  const stateGenRef = useRef(0);

  const setBanner = (text, type = "success") => {
    if (!text) {
      setNotice(null);
      return;
    }
    setNotice(typeof text === "string" ? { type, text } : text);
  };

  const applyState = useCallback(
    (next, msg = "", type = "success") => {
      if (next) {
        stateGenRef.current += 1;
        setState(next);
        setDraft(JSON.parse(JSON.stringify(next.config || {})));
        if (typeof next?.config?.enabled === "boolean") {
          onPluginToggled?.(next.config.enabled);
        }
      }
      if (msg) setBanner(msg, type);
    },
    [onPluginToggled]
  );

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    const gen = stateGenRef.current;
    try {
      const data = await fetchAutoRefundState();
      if (silent && gen !== stateGenRef.current) return;
      setState(data);
      setDraft((prev) => (silent && prev ? prev : JSON.parse(JSON.stringify(data.config || {}))));
    } catch (e) {
      if (!silent) setBanner(formatWorkerError(e, "Не удалось загрузить AutoRefund"), "error");
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    load(false);
    const t = setInterval(() => load(true), 12000);
    return () => clearInterval(t);
  }, [load]);

  const cfg = draft || state?.config || {};
  const enabled = Boolean(state?.config?.enabled ?? cfg.enabled);
  const stats = state?.stats || {};
  const blacklist = state?.blacklist || [];
  const history = state?.history || [];
  const logs = state?.logs || [];
  const starsConfigs = cfg.stars_configs || {};
  const curStarCfg = starsConfigs[activeStar] || {
    stars: Number(activeStar),
    refund: false,
    send_msg: false,
    text: "Вы добавлены в черный список нашего магазина!",
    add_bl: false,
    price_min: 1,
    price_max: 10,
  };

  const setField = (k, v) => setDraft((prev) => ({ ...(prev || cfg), [k]: v }));
  const setStarField = (starKey, k, v) =>
    setDraft((prev) => {
      const base = prev || cfg;
      const sc = base.stars_configs || {};
      return {
        ...base,
        stars_configs: {
          ...sc,
          [starKey]: {
            ...(sc[starKey] || curStarCfg),
            [k]: v,
          },
        },
      };
    });

  const saveConfig = async (patch = null, okMsg = "Настройки AutoRefund сохранены") => {
    setBusy(true);
    try {
      let payload = patch;
      if (!payload) {
        const { enabled: _omit, ...rest } = cfg;
        payload = rest;
      }
      const next = await updateAutoRefundConfig(payload);
      applyState(next, okMsg, "success");
    } catch (e) {
      setBanner(formatWorkerError(e, "Не удалось сохранить настройки AutoRefund"), "error");
    } finally {
      setBusy(false);
    }
  };

  const handleAddBlacklist = async () => {
    const clean = newBlUser.trim();
    if (!clean) return;
    setBusy(true);
    try {
      const next = await addAutoRefundBlacklist(clean, newBlReason.trim() || "Добавлен вручную");
      setNewBlUser("");
      setNewBlReason("");
      applyState(next, `Покупатель ${clean} добавлен в ЧС`, "success");
    } catch (e) {
      setBanner(formatWorkerError(e, "Не удалось добавить в ЧС"), "error");
    } finally {
      setBusy(false);
    }
  };

  const handleRemoveBlacklist = async (uname) => {
    setBusy(true);
    try {
      const next = await removeAutoRefundBlacklist(uname);
      applyState(next, `Покупатель ${uname} удалён из ЧС`, "info");
    } catch (e) {
      setBanner(formatWorkerError(e, "Не удалось удалить из ЧС"), "error");
    } finally {
      setBusy(false);
    }
  };

  const addKeyword = () => {
    const kw = newKwInput.trim();
    if (!kw) return;
    const list = cfg.excluded_keywords || [];
    if (!list.some((x) => x.toLowerCase() === kw.toLowerCase())) {
      setField("excluded_keywords", [...list, kw]);
    }
    setNewKwInput("");
  };

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={onBack}
            className="w-8 h-8 rounded-xl bg-[#111114] border border-[#1F1F24] text-zinc-300 hover:text-white flex items-center justify-center text-sm"
          >
            ←
          </button>
          <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-rose-500/20 to-amber-500/20 border border-rose-400/35 flex items-center justify-center text-lg">
            💸
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-base font-bold text-white">AutoRefund</h2>
              <span
                className={`text-[10px] px-2 py-0.5 rounded-full border ${
                  enabled
                    ? "bg-[#22C55E]/10 text-[#22C55E] border-[#22C55E]/30"
                    : "bg-zinc-800 text-zinc-400 border-zinc-700"
                }`}
              >
                {enabled ? "Активен" : "Остановлен"}
              </span>
            </div>
            <p className="text-[11px] text-zinc-400">
              Авто-возврат за отзывы (1★–5★) и покупателям из ЧС с защитой автовыдачи
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-2 bg-[#111114] border border-[#1F1F24] rounded-xl px-3 py-1.5">
            <span className="text-xs text-zinc-300">Авто-возвраты</span>
            <Switch
              checked={enabled}
              disabled={busy}
              onChange={(val) => saveConfig({ enabled: val }, val ? "AutoRefund включён" : "AutoRefund остановлен")}
            />
          </div>
          <button
            type="button"
            disabled={busy}
            onClick={() => saveConfig()}
            className="px-4 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 disabled:opacity-45"
          >
            💾 Сохранить настройки
          </button>
        </div>
      </div>

      {notice && (
        <div
          className={`rounded-xl border px-3.5 py-2 text-xs flex items-center justify-between gap-2 ${
            notice.type === "error"
              ? "border-rose-500/40 bg-rose-500/10 text-rose-300"
              : notice.type === "warn"
              ? "border-amber-500/40 bg-amber-500/10 text-amber-300"
              : notice.type === "info"
              ? "border-sky-500/40 bg-sky-500/10 text-sky-300"
              : "border-[#22C55E]/35 bg-[#22C55E]/10 text-[#22C55E]"
          }`}
        >
          <span>{notice.text}</span>
          <button type="button" onClick={() => setNotice(null)} className="text-zinc-400 hover:text-white">
            ✕
          </button>
        </div>
      )}

      {/* KPIs */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <div className={cardCls}>
          <div className="text-[11px] text-zinc-400">Всего возвратов</div>
          <div className="text-2xl font-bold text-rose-300 mt-1 tabular-nums">{stats.refunded_count ?? 0}</div>
          <div className="text-[10px] text-zinc-500 mt-0.5 tabular-nums">
            На сумму: {Number(stats.refunded_amount || 0).toFixed(2)} ₽
          </div>
        </div>
        <div className={cardCls}>
          <div className="text-[11px] text-zinc-400">По Чёрному списку</div>
          <div className="text-2xl font-bold text-amber-300 mt-1 tabular-nums">{stats.bl_refunds ?? 0}</div>
          <div className="text-[10px] text-zinc-500 mt-0.5">Ников в ЧС: {stats.blacklist_count ?? blacklist.length}</div>
        </div>
        <div className={cardCls}>
          <div className="text-[11px] text-zinc-400">По отзывам (★)</div>
          <div className="text-2xl font-bold text-sky-300 mt-1 tabular-nums">{stats.review_refunds ?? 0}</div>
          <div className="text-[10px] text-zinc-500 mt-0.5">Добавлено в ЧС за отзывы: {stats.bl_added ?? 0}</div>
        </div>
        <div className={cardCls}>
          <div className="text-[11px] text-zinc-400">Защищено / пропущено</div>
          <div className="text-2xl font-bold text-[#22C55E] mt-1 tabular-nums">{stats.skipped_count ?? 0}</div>
          <div className="text-[10px] text-zinc-500 mt-0.5">Автовыдача и исключения</div>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex flex-wrap items-center gap-1.5 border-b border-[#1F1F24] pb-2">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setTab(t.id)}
            className={`px-3.5 py-1.5 rounded-xl text-xs font-medium border transition flex items-center gap-1.5 ${
              tab === t.id
                ? "bg-[#18181B] text-white border-[#22C55E]/50"
                : "bg-transparent text-zinc-400 border-transparent hover:text-zinc-200 hover:bg-[#111114]"
            }`}
          >
            <span>{t.icon}</span>
            <span>{t.label}</span>
          </button>
        ))}
      </div>

      {loading && !state ? (
        <div className={`${cardCls} text-xs text-zinc-400 py-10 text-center`}>Загрузка настроек AutoRefund...</div>
      ) : tab === "settings" ? (
        <div className="space-y-4">
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
            {/* Left: Blacklist Refund */}
            <div className={`${cardCls} space-y-3`}>
              <div className="text-sm font-semibold text-white">🚫 Возврат, если покупатель в ЧС</div>

              <div className="flex items-center justify-between gap-3 rounded-xl bg-[#0C0C0E] border border-[#1F1F24] px-3.5 py-2.5">
                <div>
                  <div className="text-xs font-medium text-white">Авто-возврат по ЧС</div>
                  <div className="text-[10px] text-zinc-500">Сразу возвращать деньги при новом заказе</div>
                </div>
                <Switch
                  checked={Boolean(cfg.refund_bl)}
                  onChange={(v) => setField("refund_bl", v)}
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-[11px] text-zinc-400">Мин. цена (₽)</label>
                  <NumberInput
                    value={cfg.refund_bl_price_min ?? 1}
                    min={0}
                    fallback={0}
                    onChange={(v) => setField("refund_bl_price_min", v)}
                    className={`${inputCls} mt-1`}
                  />
                </div>
                <div>
                  <label className="text-[11px] text-zinc-400">Макс. цена (₽)</label>
                  <NumberInput
                    value={cfg.refund_bl_price_max ?? 10}
                    min={0}
                    fallback={10}
                    onChange={(v) => setField("refund_bl_price_max", v)}
                    className={`${inputCls} mt-1`}
                  />
                </div>
              </div>

              <div className="flex items-center justify-between gap-3 rounded-xl bg-[#0C0C0E] border border-[#1F1F24] px-3.5 py-2.5">
                <div>
                  <div className="text-xs font-medium text-white">Отправлять сообщение в чат</div>
                  <div className="text-[10px] text-zinc-500">После срабатывания правила ЧС</div>
                </div>
                <Switch checked={Boolean(cfg.send_msg)} onChange={(v) => setField("send_msg", v)} />
              </div>

              {cfg.send_msg && (
                <div>
                  <label className="text-[11px] text-zinc-400">Текст сообщения при заказе из ЧС</label>
                  <textarea
                    rows={2}
                    value={cfg.text || ""}
                    onChange={(e) => setField("text", e.target.value)}
                    className={`${inputCls} mt-1`}
                    placeholder="Вы в чёрном списке нашего магазина!"
                  />
                </div>
              )}

              {/* Plugin Blacklist */}
              <div className="pt-2 border-t border-[#1F1F24] space-y-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-white">Чёрный список плагина ({blacklist.length})</span>
                </div>
                <div className="flex gap-2">
                  <input
                    value={newBlUser}
                    onChange={(e) => setNewBlUser(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault();
                        handleAddBlacklist();
                      }
                    }}
                    placeholder="Ник покупателя на FunPay"
                    className={inputCls}
                  />
                  <input
                    value={newBlReason}
                    onChange={(e) => setNewBlReason(e.target.value)}
                    placeholder="Причина (необязат.)"
                    className={inputCls}
                  />
                  <button
                    type="button"
                    disabled={busy || !newBlUser.trim()}
                    onClick={handleAddBlacklist}
                    className="px-3 py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-white hover:border-[#22C55E]/50 shrink-0 disabled:opacity-45"
                  >
                    + В ЧС
                  </button>
                </div>
                {blacklist.length === 0 ? (
                  <div className="text-[11px] text-zinc-500">Список пуст — покупатели попадают сюда вручную или за отзывы.</div>
                ) : (
                  <div className="max-h-40 overflow-y-auto space-y-1.5 pr-1">
                    {blacklist.map((entry) => (
                      <div
                        key={entry.username}
                        className="flex items-center justify-between gap-2 rounded-xl bg-[#0C0C0E] border border-[#1F1F24] px-3 py-1.5 text-xs"
                      >
                        <div className="min-w-0">
                          <span className="font-medium text-white">{entry.username}</span>
                          {entry.reason && <span className="text-[10px] text-zinc-500 ml-2">• {entry.reason}</span>}
                        </div>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => handleRemoveBlacklist(entry.username)}
                          className="text-zinc-500 hover:text-rose-400 text-xs shrink-0"
                        >
                          ✕
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>

            {/* Right: Per-Star Settings (1..5) */}
            <div className={`${cardCls} space-y-3`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-sm font-semibold text-white">⭐ Настройки для каждой оценки</div>
                <div className="flex items-center gap-1">
                  {STAR_KEYS.map((sk) => {
                    const sc = starsConfigs[sk] || {};
                    const isConfigured = Boolean(sc.refund || sc.send_msg || sc.add_bl);
                    const isSel = activeStar === sk;
                    return (
                      <button
                        key={sk}
                        type="button"
                        onClick={() => setActiveStar(sk)}
                        className={`px-2.5 py-1 rounded-xl text-xs font-semibold border transition flex items-center gap-1 ${
                          isSel
                            ? "bg-[#22C55E]/15 text-[#22C55E] border-[#22C55E]/40"
                            : "bg-[#0C0C0E] text-zinc-300 border-[#23232A] hover:border-zinc-500"
                        }`}
                      >
                        <span>{sk}★</span>
                        {isConfigured && <span className="w-1.5 h-1.5 rounded-full bg-[#22C55E]" />}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="flex items-center justify-between gap-3 rounded-xl bg-[#0C0C0E] border border-[#1F1F24] px-3.5 py-2.5">
                <div>
                  <div className="text-xs font-medium text-white">Авто-возврат за {activeStar}★</div>
                  <div className="text-[10px] text-zinc-500">Возвращать деньги при отзыве на {activeStar} звёзд</div>
                </div>
                <Switch
                  checked={Boolean(curStarCfg.refund)}
                  onChange={(v) => setStarField(activeStar, "refund", v)}
                />
              </div>

              <div className="flex items-center justify-between gap-3 rounded-xl bg-[#0C0C0E] border border-[#1F1F24] px-3.5 py-2.5">
                <div>
                  <div className="text-xs font-medium text-white">Добавлять в чёрный список</div>
                  <div className="text-[10px] text-zinc-500">Автоматически вносить покупателя в ЧС за {activeStar}★</div>
                </div>
                <Switch
                  checked={Boolean(curStarCfg.add_bl)}
                  onChange={(v) => setStarField(activeStar, "add_bl", v)}
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-[11px] text-zinc-400">Мин. цена для {activeStar}★ (₽)</label>
                  <NumberInput
                    value={curStarCfg.price_min ?? 1}
                    min={0}
                    fallback={0}
                    onChange={(v) => setStarField(activeStar, "price_min", v)}
                    className={`${inputCls} mt-1`}
                  />
                </div>
                <div>
                  <label className="text-[11px] text-zinc-400">Макс. цена для {activeStar}★ (₽)</label>
                  <NumberInput
                    value={curStarCfg.price_max ?? 10}
                    min={0}
                    fallback={10}
                    onChange={(v) => setStarField(activeStar, "price_max", v)}
                    className={`${inputCls} mt-1`}
                  />
                </div>
              </div>

              <div className="flex items-center justify-between gap-3 rounded-xl bg-[#0C0C0E] border border-[#1F1F24] px-3.5 py-2.5">
                <div>
                  <div className="text-xs font-medium text-white">Отправлять сообщение в чат</div>
                  <div className="text-[10px] text-zinc-500">После отзыва на {activeStar}★</div>
                </div>
                <Switch
                  checked={Boolean(curStarCfg.send_msg)}
                  onChange={(v) => setStarField(activeStar, "send_msg", v)}
                />
              </div>

              {curStarCfg.send_msg && (
                <div>
                  <label className="text-[11px] text-zinc-400">Текст сообщения для {activeStar}★</label>
                  <textarea
                    rows={3}
                    value={curStarCfg.text || ""}
                    onChange={(e) => setStarField(activeStar, "text", e.target.value)}
                    className={`${inputCls} mt-1`}
                    placeholder="Вы добавлены в черный список нашего магазина!"
                  />
                </div>
              )}
            </div>
          </div>

          {/* Protection & Lot Keyword Exclusions */}
          <div className={`${cardCls} space-y-3`}>
            <button
              type="button"
              onClick={() => setShowProtection((v) => !v)}
              className="w-full flex items-center justify-between gap-2 text-left"
            >
              <div>
                <div className="text-sm font-semibold text-white">🛡️ Защита и исключения по лотам</div>
                <div className="text-[11px] text-zinc-400">
                  Защита от возврата после автовыдачи, защита от своих покупок/дублей и стоп-слова по товарам
                </div>
              </div>
              <span className="text-xs text-zinc-400">{showProtection ? "▲ Свернуть" : "▼ Развернуть"}</span>
            </button>

            {showProtection && (
              <div className="pt-2 border-t border-[#1F1F24] grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
                <div className="space-y-2.5">
                  <div className="flex items-center justify-between gap-3 rounded-xl bg-[#0C0C0E] border border-[#1F1F24] px-3.5 py-2.5">
                    <div>
                      <div className="text-xs font-medium text-white">Защита автовыдачи</div>
                      <div className="text-[10px] text-zinc-500">
                        Не возвращать деньги, если по заказу уже выдался товар (секреты FunPay / правила автовыдачи)
                      </div>
                    </div>
                    <Switch
                      checked={cfg.skip_autodelivery !== false}
                      onChange={(v) => setField("skip_autodelivery", v)}
                    />
                  </div>
                  <div className="flex items-center justify-between gap-3 rounded-xl bg-[#0C0C0E] border border-[#1F1F24] px-3.5 py-2.5">
                    <div>
                      <div className="text-xs font-medium text-white">Защита от своих покупок и дублей</div>
                      <div className="text-[10px] text-zinc-500">
                        Игнорировать собственные покупки и повторные события по одному и тому же #ID
                      </div>
                    </div>
                    <Switch
                      checked={cfg.skip_self_purchases !== false}
                      onChange={(v) => setField("skip_self_purchases", v)}
                    />
                  </div>
                </div>

                <div className="space-y-2">
                  <label className="text-[11px] text-zinc-400">Исключения по ключевым словам в названии лота</label>
                  <div className="flex gap-2">
                    <input
                      value={newKwInput}
                      onChange={(e) => setNewKwInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          addKeyword();
                        }
                      }}
                      placeholder="Напр.: аренда или ключ"
                      className={inputCls}
                    />
                    <button
                      type="button"
                      onClick={addKeyword}
                      className="px-3 py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-white hover:border-[#22C55E]/50 shrink-0"
                    >
                      + Добавить
                    </button>
                  </div>
                  {(cfg.excluded_keywords || []).length === 0 ? (
                    <div className="text-[11px] text-zinc-500">Исключений нет — правила действуют на все лоты.</div>
                  ) : (
                    <div className="flex flex-wrap gap-1.5">
                      {(cfg.excluded_keywords || []).map((kw) => (
                        <span
                          key={kw}
                          className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[#18181B] border border-[#27272A] text-xs text-zinc-200"
                        >
                          {kw}
                          <button
                            type="button"
                            onClick={() =>
                              setField(
                                "excluded_keywords",
                                (cfg.excluded_keywords || []).filter((x) => x !== kw)
                              )
                            }
                            className="text-zinc-500 hover:text-rose-400"
                          >
                            ✕
                          </button>
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      ) : tab === "history" ? (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
          <div className={`${cardCls} space-y-3`}>
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-white">📜 История срабатываний ({history.length})</h3>
              {history.length > 0 && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      const next = await clearAutoRefundHistory();
                      applyState(next, "История очищена", "info");
                    } finally {
                      setBusy(false);
                    }
                  }}
                  className="text-[11px] text-zinc-400 hover:text-rose-300"
                >
                  Очистить
                </button>
              )}
            </div>
            {history.length === 0 ? (
              <div className="py-8 text-center text-xs text-zinc-500">Срабатываний пока нет.</div>
            ) : (
              <div className="space-y-2 max-h-[420px] overflow-y-auto pr-1">
                {history.map((h, i) => {
                  const badge = HISTORY_BADGE[h.status] || HISTORY_BADGE.skipped;
                  return (
                    <div key={`${h.order_id}_${i}`} className="rounded-xl bg-[#0C0C0E] border border-[#1F1F24] px-3 py-2 text-xs">
                      <div className="flex items-center justify-between gap-2">
                        <div className="font-medium text-white">
                          #{h.order_id} • {h.buyer || "Покупатель"} ({Number(h.price || 0).toFixed(2)} ₽)
                        </div>
                        <span className={`px-2 py-0.5 rounded-full border text-[10px] ${badge.cls}`}>{badge.label}</span>
                      </div>
                      <div className="text-[11px] text-zinc-400 mt-1 flex items-center justify-between gap-2">
                        <span className="truncate">{h.reason}{h.detail ? ` — ${h.detail}` : ""}</span>
                        <span className="text-zinc-500 shrink-0">{h.ts}</span>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          <div className={`${cardCls} space-y-3`}>
            <h3 className="text-sm font-semibold text-white">🪵 Журнал работы AutoRefund</h3>
            {logs.length === 0 ? (
              <div className="py-8 text-center text-xs text-zinc-500">Логов пока нет.</div>
            ) : (
              <div className="space-y-1.5 max-h-[420px] overflow-y-auto pr-1 font-mono text-[11px]">
                {logs.map((l, i) => (
                  <div key={i} className="rounded-lg bg-[#0C0C0E] border border-[#1F1F24] px-2.5 py-1.5">
                    <span className="text-zinc-500 mr-2">{l.ts}</span>
                    <span
                      className={
                        l.level === "ERROR"
                          ? "text-rose-400"
                          : l.level === "WARN"
                          ? "text-amber-300"
                          : "text-zinc-200"
                      }
                    >
                      {l.message}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="rounded-2xl border border-[#1F1F24] bg-[#111114] p-5 space-y-3">
            <h3 className="text-sm font-semibold text-white">🚀 Быстрый старт (4 шага)</h3>
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
                <div className="text-[#22C55E] font-semibold">Шаг 1 · Чёрный список</div>
                <div className="text-zinc-400">
                  Во вкладке «Оценки и ЧС» добавьте ники нежелательных покупателей и при необходимости включите{" "}
                  <span className="text-zinc-200">Авто-возврат по ЧС</span> с диапазоном цены в ₽.
                </div>
              </div>
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
                <div className="text-[#22C55E] font-semibold">Шаг 2 · Правила по оценкам</div>
                <div className="text-zinc-400">
                  Выберите оценки (<code className="text-amber-300">1★</code>–<code className="text-amber-300">5★</code>), на которые
                  нужно реагировать: возврат денег, сообщение в чат и/или автодобавление в ЧС.
                </div>
              </div>
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
                <div className="text-[#22C55E] font-semibold">Шаг 3 · Защита и исключения</div>
                <div className="text-zinc-400">
                  Проверьте, что включена <span className="text-zinc-200">Защита автовыдачи</span>, и при необходимости укажите
                  ключевые слова лотов (например, <code className="text-white">аренда</code>), где возврат запрещён.
                </div>
              </div>
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
                <div className="text-[#22C55E] font-semibold">Шаг 4 · Сохранение и запуск</div>
                <div className="text-zinc-400">
                  Нажмите <span className="text-zinc-200">💾 Сохранить настройки</span> и включите тумблер{" "}
                  <span className="text-zinc-200">Авто-возвраты</span> вверху страницы.
                </div>
              </div>
            </div>
          </div>

          <div className="rounded-2xl border border-[#22C55E]/30 bg-[#111114] p-5 space-y-3 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-white">⚙️ Логика срабатывания по заказам и отзывам</h3>
              <span className="px-2 py-0.5 rounded-full bg-[#22C55E]/15 text-[#22C55E] border border-[#22C55E]/30 text-[10px]">
                Приоритет защит
              </span>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3 space-y-1">
                <div className="text-white font-semibold">1. Заказы от покупателей из ЧС</div>
                <div className="text-zinc-400">
                  При появлении нового оплаченного заказа плагин проверяет ник покупателя (без учёта регистра). Если сумма попадает в{" "}
                  <code className="text-emerald-300">Мин.–Макс. ₽</code>, выполняется возврат через FunPay и при включении — отправка сообщения.
                </div>
              </div>
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3 space-y-1">
                <div className="text-white font-semibold">2. Реакция на отзывы (1★–5★)</div>
                <div className="text-zinc-400">
                  Для каждой оценки действуют свой диапазон цены, свой флаг возврата, своё сообщение в чат и опция{" "}
                  <span className="text-zinc-200">Добавлять в ЧС</span> — если покупатель оставил негативный отзыв, он больше не сможет закупаться повторно.
                </div>
              </div>
            </div>
            <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3 text-[11px] text-zinc-400">
              <span className="text-white font-medium">Пример:</span> для <code className="text-amber-300">1★</code> и{" "}
              <code className="text-amber-300">2★</code> задан диапазон <b className="text-zinc-200">1–100 ₽</b>, включён авто-возврат и добавление в ЧС. На мелком заказе за 30 ₽ деньги вернутся автоматически, а покупатель попадёт в ЧС; на дорогом заказе (например, 1500 ₽) авто-возврат не сработает.
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="rounded-2xl border border-[#1F1F24] bg-[#111114] p-5 space-y-2.5 text-xs">
              <h3 className="text-sm font-semibold text-white">🛡️ Встроенные защиты</h3>
              <ul className="space-y-1.5 text-zinc-400">
                <li>
                  • <b className="text-zinc-200">Защита автовыдачи:</b> если по заказу уже выданы секреты FunPay или сработала автовыдача Target, плагин пропускает возврат, чтобы не потерять и товар, и деньги.
                </li>
                <li>
                  • <b className="text-zinc-200">Защита от своих покупок:</b> заказы, где вы сами выступаете покупателем, полностью игнорируются.
                </li>
                <li>
                  • <b className="text-zinc-200">Антидубль:</b> по каждому <code className="text-cyan-300">#order_id</code> действие выполняется строго один раз; повторные события и уже закрытые/возвращённые сделки пропускаются.
                </li>
              </ul>
            </div>

            <div className="rounded-2xl border border-[#1F1F24] bg-[#111114] p-5 space-y-2.5 text-xs">
              <h3 className="text-sm font-semibold text-white">🏷️ Исключения и контроль</h3>
              <ul className="space-y-1.5 text-zinc-400">
                <li>
                  • <b className="text-zinc-200">Ключевые слова-исключения:</b> заказы, в названии лота которых есть указанные слова (например, <code className="text-white">аренда</code> или <code className="text-white">услуга</code>), никогда не возвращаются автоматически.
                </li>
                <li>
                  • <b className="text-zinc-200">Взаимодействие с автовыдачей:</b> при срабатывании авто-возврата по ЧС статус заказа сразу обновляется в БД, чтобы встроенная автовыдача не отправила товар вслед за возвратом.
                </li>
                <li>
                  • <b className="text-zinc-200">Прозрачный журнал:</b> во вкладке «История и логи» видно каждый возврат, пропуск по защите и точную причину.
                </li>
              </ul>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

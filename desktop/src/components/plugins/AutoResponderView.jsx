import { useEffect, useState } from "react";
import {
  fetchAutoResponderState,
  simulateAutoResponder,
  testAutoResponder,
  updateAutoResponderConfig,
} from "../../api/pluginsApi";
import { formatWorkerError } from "../../api/workerApi";
import { TemplateVarsModalList, TemplateVarsPills } from "../TemplateVarsHelp";

const TABS = [
  { id: "commands", label: "Команды", icon: "⌨️" },
  { id: "keywords", label: "Ключевые слова", icon: "🔑" },
  { id: "greeting", label: "Приветствия", icon: "👋" },
  { id: "reviews", label: "Отзывы", icon: "⭐" },
  { id: "test", label: "Симулятор и тест", icon: "🧪" },
  { id: "logs", label: "Логи", icon: "📜" },
  { id: "guide", label: "Инструкция", icon: "📖" },
];

const MODES = [
  { id: "contains", label: "содержит" },
  { id: "exact", label: "точно" },
  { id: "starts_with", label: "начинается с" },
  { id: "regex", label: "regex" },
];

const CMD_PRESETS = [
  {
    label: "+ !help (список команд)",
    command: "help",
    aliases: ["помощь", "команды"],
    description: "показать список доступных команд",
    reply: "📋 Привет, {buyer_name}! Доступные команды:\n{commands}",
  },
  {
    label: "+ !гарантия",
    command: "гарантия",
    aliases: ["warranty"],
    description: "условия гарантии и замены",
    reply: "🛡 На все товары действует гарантия. Если возникнет вопрос по заказу — напишите в этот чат.",
  },
  {
    label: "+ !график",
    command: "график",
    aliases: ["время", "онлайн"],
    description: "время работы и скорость выдачи",
    reply: "⏰ Заказы с автовыдачей приходят 24/7, сейчас на сервере {time} ({date}).",
  },
];

const uid = () => Math.random().toString(36).slice(2, 10);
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

function isValidRegex(pattern) {
  try {
    new RegExp(pattern, "i");
    return true;
  } catch {
    return false;
  }
}

export default function AutoResponderView({ onBack, onPluginToggled } = {}) {
  const [tab, setTab] = useState("commands");
  const [state, setState] = useState(null);
  const [draft, setDraft] = useState(null);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  // Симулятор и тест
  const [simText, setSimText] = useState("!help");
  const [simBuyer, setSimBuyer] = useState("Покупатель");
  const [simResult, setSimResult] = useState(null);
  const [testChat, setTestChat] = useState("");
  const [testRating, setTestRating] = useState(5);

  const load = async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const data = await fetchAutoResponderState();
      setState(data);
      setDraft((prev) => (silent && prev ? prev : JSON.parse(JSON.stringify(data.config || {}))));
      setNotice((prev) => (prev && prev.includes("связи") ? "" : prev));
    } catch (e) {
      setNotice(formatWorkerError(e, "Не удалось загрузить AutoResponder"));
    } finally {
      if (!silent) setLoading(false);
    }
  };

  useEffect(() => {
    load();
    const id = setInterval(() => load(true), 8000);
    return () => clearInterval(id);
  }, []);

  const cfg = draft || state?.config || {};
  const setField = (k, v) => setDraft((p) => ({ ...(p || {}), [k]: v }));

  const save = async (patch, okMsg = "Настройки сохранены") => {
    setBusy(true);
    setNotice("");
    try {
      const res = await updateAutoResponderConfig(patch || cfg);
      setState(res);
      setDraft(JSON.parse(JSON.stringify(res.config || {})));
      if (patch && "enabled" in patch) {
        onPluginToggled?.(Boolean(res.config?.enabled));
      }
      setNotice(okMsg);
      setTimeout(() => setNotice(""), 2500);
    } catch (e) {
      setNotice(formatWorkerError(e, "Ошибка сохранения"));
    } finally {
      setBusy(false);
    }
  };

  const stats = state?.stats || {};
  const enabled = Boolean(cfg.enabled);

  const renderTab = () => {
    if (tab === "commands") {
      const rules = cfg.command_rules || [];
      const upd = (id, patch) =>
        setField("command_rules", rules.map((r) => (r.id === id ? { ...r, ...patch } : r)));
      const add = (preset = null) =>
        setField("command_rules", [
          ...rules,
          preset
            ? { id: uid(), command: preset.command, aliases: preset.aliases, description: preset.description, reply: preset.reply, cooldown_sec: 2, enabled: true }
            : { id: uid(), command: "", aliases: [], reply: "", description: "", cooldown_sec: 2, enabled: true },
        ]);
      const del = (id) => setField("command_rules", rules.filter((r) => r.id !== id));

      return (
        <div className={`${cardCls} space-y-4`}>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-semibold text-white">Пользовательские команды</h3>
              <p className="text-[11px] text-zinc-400">
                Команды с префиксом (допускается пробел, например <code className="text-zinc-200">{cfg.command_prefix || "!"}help</code> или{" "}
                <code className="text-zinc-200">{cfg.command_prefix || "!"} help</code>)
              </p>
            </div>
            <div className="flex items-center gap-3">
              <div className="flex items-center gap-2 text-xs text-zinc-300">
                <span>Активно</span>
                <Switch
                  disabled={!enabled}
                  checked={cfg.commands_enabled !== false}
                  onChange={(v) => setField("commands_enabled", v)}
                />
              </div>
              <input
                value={cfg.command_prefix ?? "!"}
                onChange={(e) => setField("command_prefix", e.target.value.slice(0, 2) || "!")}
                className="w-12 bg-[#09090B] border border-[#23232A] rounded-xl px-2 py-1.5 text-xs text-white text-center font-mono"
                title="Префикс команд"
              />
              <button
                type="button"
                onClick={() => add(null)}
                className="px-3.5 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold"
              >
                + Команда
              </button>
            </div>
          </div>

          {/* Быстрое добавление готовых команд */}
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] text-zinc-500 mr-1">Шаблоны:</span>
            {CMD_PRESETS.map((pr) => (
              <button
                key={pr.command}
                type="button"
                onClick={() => add(pr)}
                className="px-2.5 py-1 rounded-lg bg-[#0C0C0E] border border-[#23232A] text-[11px] text-zinc-300 hover:text-white hover:border-[#22C55E]/40"
              >
                {pr.label}
              </button>
            ))}
          </div>

          {rules.length === 0 && (
            <div className="text-xs text-zinc-500 py-8 text-center border border-dashed border-[#23232A] rounded-xl">
              Команд пока нет. Нажмите «+ Команда» или выберите готовый шаблон выше, затем сохраните настройки.
            </div>
          )}

          {rules.map((r) => (
            <div key={r.id} className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3.5 space-y-2.5">
              <div className="grid grid-cols-12 gap-2">
                <div className="col-span-12 sm:col-span-3 flex items-center bg-[#09090B] border border-[#23232A] rounded-xl px-3">
                  <span className="text-xs text-cyan-400 font-mono mr-0.5">{cfg.command_prefix || "!"}</span>
                  <input
                    value={r.command || ""}
                    onChange={(e) => upd(r.id, { command: e.target.value.replace(/\s/g, "") })}
                    placeholder="help"
                    className="flex-1 bg-transparent py-2 text-xs text-white outline-none font-mono"
                  />
                </div>
                <input
                  value={(r.aliases || []).join(", ")}
                  onChange={(e) =>
                    upd(r.id, {
                      aliases: e.target.value.split(",").map((s) => s.trim()).filter(Boolean),
                    })
                  }
                  placeholder="Алиасы (через запятую: помощь, меню)"
                  className={`${inputCls} col-span-12 sm:col-span-4`}
                />
                <input
                  value={r.description || ""}
                  onChange={(e) => upd(r.id, { description: e.target.value })}
                  placeholder="Описание (показывается в {commands})"
                  className={`${inputCls} col-span-8 sm:col-span-3`}
                />
                <input
                  type="number"
                  min="0"
                  value={r.cooldown_sec ?? 2}
                  onChange={(e) => upd(r.id, { cooldown_sec: Number(e.target.value) })}
                  title="Кулдаун на покупателя (сек)"
                  placeholder="сек"
                  className={`${inputCls} col-span-4 sm:col-span-2 text-center`}
                />
              </div>
              <textarea
                rows={2}
                value={r.reply || ""}
                onChange={(e) => upd(r.id, { reply: e.target.value })}
                placeholder="Ответ покупателю. Переменные: {buyer_name}, {args}, {time}, {date}; для help — {commands}"
                className={`${inputCls} font-mono`}
              />
              <div className="flex items-center justify-between text-[11px]">
                <div className="flex items-center gap-2 text-zinc-400">
                  <Switch checked={r.enabled !== false} onChange={(v) => upd(r.id, { enabled: v })} />
                  <span>{r.enabled !== false ? "Команда включена" : "Отключена"}</span>
                </div>
                <button type="button" onClick={() => del(r.id)} className="text-rose-400 hover:underline">
                  Удалить
                </button>
              </div>
            </div>
          ))}
          <TemplateVarsPills kind="commands" allowPhotoUpload />
        </div>
      );
    }

    if (tab === "keywords") {
      const rules = cfg.keyword_rules || [];
      const upd = (id, patch) =>
        setField("keyword_rules", rules.map((r) => (r.id === id ? { ...r, ...patch } : r)));
      const add = () =>
        setField("keyword_rules", [
          ...rules,
          { id: uid(), pattern: "", mode: "contains", reply: "", cooldown_sec: 60, enabled: true },
        ]);
      const del = (id) => setField("keyword_rules", rules.filter((r) => r.id !== id));

      return (
        <div className={`${cardCls} space-y-4`}>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-semibold text-white">Триггеры по ключевым словам</h3>
              <p className="text-[11px] text-zinc-400">Автоответ при совпадении текста покупателя (4 режима поиска + кулдаун)</p>
            </div>
            <div className="flex items-center gap-3">
              <div className="flex items-center gap-2 text-xs text-zinc-300">
                <span>Активно</span>
                <Switch
                  disabled={!enabled}
                  checked={cfg.keywords_enabled !== false}
                  onChange={(v) => setField("keywords_enabled", v)}
                />
              </div>
              <button
                type="button"
                onClick={add}
                className="px-3.5 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold"
              >
                + Правило
              </button>
            </div>
          </div>

          {rules.length === 0 && (
            <div className="text-xs text-zinc-500 py-8 text-center border border-dashed border-[#23232A] rounded-xl">
              Правил пока нет. Добавьте ключевое слово, фразу или regex-шаблон.
            </div>
          )}

          {rules.map((r) => {
            const badRegex = r.mode === "regex" && r.pattern && !isValidRegex(r.pattern);
            return (
              <div key={r.id} className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3.5 space-y-2.5">
                <div className="grid grid-cols-12 gap-2">
                  <input
                    value={r.pattern || ""}
                    onChange={(e) => upd(r.id, { pattern: e.target.value })}
                    placeholder="слово, фраза или regex"
                    className={`${inputCls} col-span-12 sm:col-span-6 font-mono ${badRegex ? "!border-rose-500" : ""}`}
                  />
                  <select
                    value={r.mode || "contains"}
                    onChange={(e) => upd(r.id, { mode: e.target.value })}
                    className={`${inputCls} col-span-6 sm:col-span-3 [color-scheme:dark]`}
                  >
                    {MODES.map((mo) => (
                      <option key={mo.id} value={mo.id}>
                        {mo.label}
                      </option>
                    ))}
                  </select>
                  <input
                    type="number"
                    min="0"
                    value={r.cooldown_sec ?? 60}
                    onChange={(e) => upd(r.id, { cooldown_sec: Number(e.target.value) })}
                    title="Пауза между повторными срабатываниями в одном чате (сек)"
                    placeholder="кулдаун, сек"
                    className={`${inputCls} col-span-6 sm:col-span-3`}
                  />
                </div>
                {badRegex && <div className="text-[11px] text-rose-400">⚠️ Некорректное регулярное выражение (RegEx)</div>}
                <textarea
                  rows={2}
                  value={r.reply || ""}
                  onChange={(e) => upd(r.id, { reply: e.target.value })}
                  placeholder="Ответ покупателю. Переменные: {buyer_name}, {time}, {date}"
                  className={`${inputCls} font-mono`}
                />
                <div className="flex items-center justify-between text-[11px]">
                  <div className="flex items-center gap-2 text-zinc-400">
                    <Switch checked={r.enabled !== false} onChange={(v) => upd(r.id, { enabled: v })} />
                    <span>{r.enabled !== false ? "Правило активно" : "Выключено"}</span>
                  </div>
                  <button type="button" onClick={() => del(r.id)} className="text-rose-400 hover:underline">
                    Удалить
                  </button>
                </div>
              </div>
            );
          })}
          <TemplateVarsPills kind="keywords" allowPhotoUpload />
        </div>
      );
    }

    if (tab === "greeting") {
      return (
        <div className={`${cardCls} space-y-4`}>
          <div className="flex items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-semibold text-white">Приветствие покупателя</h3>
              <p className="text-[11px] text-zinc-400">
                Отправляется при первом сообщении, если не сработали команды и ключевые слова (и не включено приветствие в Cardinal)
              </p>
            </div>
            <div className="flex items-center gap-2 text-xs text-zinc-300">
              <span>Включено</span>
              <Switch
                disabled={!enabled}
                checked={Boolean(cfg.greeting_enabled)}
                onChange={(v) => setField("greeting_enabled", v)}
              />
            </div>
          </div>

          <div className="grid sm:grid-cols-3 gap-3">
            <label className="text-[11px] text-zinc-400">
              Задержка перед ответом, сек
              <input
                type="number"
                min="0"
                value={cfg.greeting_delay_sec ?? 2}
                onChange={(e) => setField("greeting_delay_sec", Number(e.target.value))}
                className={`${inputCls} mt-1`}
              />
            </label>
            <label className="text-[11px] text-zinc-400">
              Кулдаун повтора, дней (0 = 1 раз)
              <input
                type="number"
                min="0"
                value={cfg.greeting_cooldown_days ?? 0}
                onChange={(e) => setField("greeting_cooldown_days", Number(e.target.value))}
                className={`${inputCls} mt-1`}
              />
            </label>
            <div className={`flex items-end gap-2.5 pb-1.5 text-xs text-zinc-300 ${!enabled || !cfg.greeting_enabled ? "opacity-55" : ""}`}>
              <Switch
                disabled={!enabled || !cfg.greeting_enabled}
                checked={cfg.greeting_only_new !== false}
                onChange={(v) => setField("greeting_only_new", v)}
              />
              <span>Только новым покупателям</span>
            </div>
          </div>

          <label className="text-[11px] text-zinc-400 block">
            Текст приветствия
            <textarea
              rows={5}
              value={cfg.greeting_template ?? ""}
              onChange={(e) => setField("greeting_template", e.target.value)}
              className={`${inputCls} mt-1 font-mono`}
            />
          </label>
          <TemplateVarsPills
            kind="greeting"
            allowPhotoUpload
            onInsert={(tok) =>
              setField("greeting_template", cfg.greeting_template ? `${cfg.greeting_template} ${tok}` : tok)
            }
          />
        </div>
      );
    }

    if (tab === "reviews") {
      const rTpl = cfg.review_templates || {};
      const rStars = cfg.review_enabled_stars || { "1": true, "2": true, "3": true, "4": true, "5": true };
      const setRev = (stars, val) => setField("review_templates", { ...rTpl, [String(stars)]: val });
      const setStarOn = (stars, val) => setField("review_enabled_stars", { ...rStars, [String(stars)]: val });
      const revMaster = Boolean(enabled && cfg.reviews_enabled);
      return (
        <div className={`${cardCls} space-y-4`}>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-semibold text-white">Автоответы на отзывы (1★–5★)</h3>
              <p className="text-[11px] text-zinc-400">
                Синхронизировано с разделом «Ответ на отзывы» в настройках аккаунта FunPay
              </p>
            </div>
            <div className="flex items-center gap-2 text-xs text-zinc-300">
              <span>Включено</span>
              <Switch
                disabled={!enabled}
                checked={Boolean(cfg.reviews_enabled)}
                onChange={(v) => setField("reviews_enabled", v)}
              />
            </div>
          </div>

          <div className="grid sm:grid-cols-2 gap-3">
            <label className="text-[11px] text-zinc-400">
              Задержка ответа, сек
              <input
                type="number"
                min="0"
                value={cfg.review_delay_sec ?? 5}
                onChange={(e) => setField("review_delay_sec", Number(e.target.value))}
                className={`${inputCls} mt-1`}
              />
            </label>
            <div className={`flex items-end gap-2.5 pb-1.5 text-xs text-zinc-300 ${!revMaster ? "opacity-55" : ""}`}>
              <Switch
                disabled={!revMaster}
                checked={cfg.review_skip_empty !== false}
                onChange={(v) => setField("review_skip_empty", v)}
              />
              <span>Пропускать пустые отзывы без текста</span>
            </div>
          </div>

          <div className="space-y-2.5">
            {[5, 4, 3, 2, 1].map((stars) => {
              const starOn = rStars[String(stars)] !== false;
              return (
                <div
                  key={stars}
                  className={`bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3 space-y-2 ${
                    !revMaster ? "opacity-60" : ""
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="text-xs font-medium text-amber-300">
                      {"★".repeat(stars)}
                      {"☆".repeat(5 - stars)} ({stars}★)
                    </div>
                    <Switch
                      disabled={!revMaster}
                      checked={starOn}
                      onChange={(v) => setStarOn(stars, v)}
                    />
                  </div>
                  <textarea
                    rows={2}
                    disabled={!revMaster || !starOn}
                    value={rTpl[String(stars)] ?? ""}
                    onChange={(e) => setRev(stars, e.target.value)}
                    placeholder="Текст ответа (оставьте пустым, чтобы не отвечать на эту оценку)"
                    className={`${inputCls} font-mono disabled:opacity-50`}
                  />
                </div>
              );
            })}
          </div>
          <TemplateVarsPills kind="reviews" />
        </div>
      );
    }

    if (tab === "test") {
      return (
        <div className="space-y-4">
          <div className={`${cardCls} space-y-3`}>
            <div>
              <h3 className="text-sm font-semibold text-white">Симулятор правил (без отправки покупателю)</h3>
              <p className="text-[11px] text-zinc-400">
                Сохраните настройки и проверьте, какая команда или ключевое слово сработает на текст сообщения
              </p>
            </div>
            <div className="grid sm:grid-cols-12 gap-2">
              <input
                value={simText}
                onChange={(e) => setSimText(e.target.value)}
                placeholder="Например: !help или сколько ждать?"
                className={`${inputCls} sm:col-span-7`}
              />
              <input
                value={simBuyer}
                onChange={(e) => setSimBuyer(e.target.value)}
                placeholder="Ник покупателя"
                className={`${inputCls} sm:col-span-3`}
              />
              <button
                type="button"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    const res = await simulateAutoResponder(simText, simBuyer);
                    setSimResult(res);
                  } catch (e) {
                    setNotice(formatWorkerError(e, "Ошибка симуляции"));
                  } finally {
                    setBusy(false);
                  }
                }}
                className="sm:col-span-2 px-3 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold"
              >
                Проверить
              </button>
            </div>
            {simResult && (
              <div className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3 space-y-1.5 text-xs">
                <div className="flex items-center justify-between">
                  <span className={simResult.matched ? "text-[#22C55E] font-semibold" : "text-zinc-400"}>
                    {simResult.matched
                      ? `✓ Сработало (${simResult.kind}: ${simResult.rule_label})`
                      : "Ни одно правило не подошло"}
                  </span>
                </div>
                {simResult.reply && (
                  <pre className="whitespace-pre-wrap text-[11px] text-zinc-200 bg-[#09090B] border border-[#1F1F24] rounded-lg p-2.5 font-sans">
                    {simResult.reply}
                  </pre>
                )}
              </div>
            )}
          </div>

          <div className={`${cardCls} space-y-3`}>
            <div>
              <h3 className="text-sm font-semibold text-white">Реальная тестовая отправка в чат FunPay</h3>
              <p className="text-[11px] text-zinc-400">Укажите числовой ID чата (из URL funpay.com/chat/?node=...)</p>
            </div>
            <div className="flex flex-wrap gap-2">
              <input
                value={testChat}
                onChange={(e) => setTestChat(e.target.value)}
                placeholder="chat_id для теста"
                className="flex-1 min-w-[200px] bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white"
              />
              <button
                type="button"
                disabled={!testChat.trim() || busy}
                onClick={async () => {
                  setBusy(true);
                  setNotice("");
                  try {
                    const r = await testAutoResponder(testChat.trim(), "greeting");
                    setNotice(r?.ok ? "Тестовое приветствие отправлено" : r?.error || "Не отправлено");
                  } catch (e) {
                    setNotice(formatWorkerError(e, "Ошибка отправки"));
                  } finally {
                    setBusy(false);
                  }
                }}
                className="px-3.5 py-2 rounded-xl bg-[#18181D] border border-[#23232A] text-xs text-zinc-200 disabled:opacity-50"
              >
                Тест приветствия
              </button>
              <select
                value={testRating}
                onChange={(e) => setTestRating(Number(e.target.value))}
                className="bg-[#09090B] border border-[#23232A] rounded-xl px-2.5 py-2 text-xs text-white [color-scheme:dark]"
              >
                {[5, 4, 3, 2, 1].map((s) => (
                  <option key={s} value={s}>
                    {s}★
                  </option>
                ))}
              </select>
              <button
                type="button"
                disabled={!testChat.trim() || busy}
                onClick={async () => {
                  setBusy(true);
                  setNotice("");
                  try {
                    const r = await testAutoResponder(testChat.trim(), "review", testRating);
                    setNotice(r?.ok ? `Тестовый ответ (${testRating}★) отправлен` : r?.error || "Не отправлено");
                  } catch (e) {
                    setNotice(formatWorkerError(e, "Ошибка отправки"));
                  } finally {
                    setBusy(false);
                  }
                }}
                className="px-3.5 py-2 rounded-xl bg-[#18181D] border border-[#23232A] text-xs text-zinc-200 disabled:opacity-50"
              >
                Тест отзыва
              </button>
            </div>
          </div>
        </div>
      );
    }

    if (tab === "guide") {
      return (
        <div className="space-y-4">
          <div className="rounded-2xl border border-[#1F1F24] bg-[#111114] p-5 space-y-3">
            <h3 className="text-sm font-semibold text-white">🚀 Быстрый старт (4 шага)</h3>
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
                <div className="text-[#22C55E] font-semibold">Шаг 1 · Команды</div>
                <div className="text-zinc-400">
                  Во вкладке «Команды» добавьте нужные команды (<code className="text-white">!help</code>,{" "}
                  <code className="text-white">!гарантия</code>) — готовые шаблоны добавляются в 1 клик.
                </div>
              </div>
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
                <div className="text-[#22C55E] font-semibold">Шаг 2 · Ключевые слова</div>
                <div className="text-zinc-400">
                  В «Ключевые слова» настройте автоответы на частые вопросы покупателей в 4 режимах поиска с кулдауном.
                </div>
              </div>
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
                <div className="text-[#22C55E] font-semibold">Шаг 3 · Приветствия и отзывы</div>
                <div className="text-zinc-400">
                  При необходимости включите приветствие новых чатов и автоответы на отзывы 1★–5★ (можно проверить в «Симуляторе»).
                </div>
              </div>
              <div className="rounded-xl border border-[#1F1F24] bg-[#09090B] p-3.5 space-y-1">
                <div className="text-[#22C55E] font-semibold">Шаг 4 · Запуск</div>
                <div className="text-zinc-400">
                  Нажмите <span className="text-zinc-200">💾 Сохранить</span> и запустите плагин кнопкой в шапке.
                </div>
              </div>
            </div>
          </div>

          <div className={`${cardCls} space-y-4 text-xs text-zinc-300 leading-relaxed`}>
            <div>
              <h3 className="text-sm font-bold text-white">📖 Подробная справка по AutoResponder</h3>
              <p className="text-[11px] text-zinc-400 mt-0.5">
                Совместим с форматом правил FunPay Pulse AutoResponder и работает поверх 24/7 воркера.
              </p>
            </div>
          <div className="grid sm:grid-cols-2 gap-3">
            <div className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3.5 space-y-1.5">
              <div className="font-semibold text-white">1. Порядок приоритета</div>
              <p className="text-[11px] text-zinc-400">
                На каждое сообщение проверяется строго сверху вниз: сначала <b>Команды</b>, затем <b>Ключевые слова</b>, и
                только если ничего не совпало — <b>Приветствие</b> (если оно включено в AutoResponder и выключено в Cardinal).
              </p>
            </div>
            <div className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3.5 space-y-1.5">
              <div className="font-semibold text-white">2. Команды и аргументы</div>
              <p className="text-[11px] text-zinc-400">
                Команды работают с выбранным префиксом (<code className="text-zinc-200">!</code> или <code className="text-zinc-200">/</code>),
                допускают пробел после префикса (<code className="text-zinc-200">! help</code>) и поддерживают алиасы. В команде{" "}
                <code className="text-zinc-200">!help</code> / <code className="text-zinc-200">!помощь</code> переменная{" "}
                <code className="text-zinc-200">{"{commands}"}</code> автоматически выведет все активные команды.
              </p>
            </div>
            <div className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3.5 space-y-2 sm:col-span-2">
              <div className="font-semibold text-white">3. Доступные переменные (поддерживаются $переменные и {"{переменные}"})</div>
              <div className="grid sm:grid-cols-2 gap-3 text-[11px]">
                <div>
                  <div className="text-zinc-300 font-medium mb-1">Для приветствий, команд и ключевых слов:</div>
                  <TemplateVarsModalList kind="commands" allowPhotoUpload />
                </div>
                <div>
                  <div className="text-zinc-300 font-medium mb-1">Для ответов на отзывы:</div>
                  <TemplateVarsModalList kind="reviews" />
                  <div className="mt-1.5 text-zinc-400">
                    Дополнительно: <code className="text-cyan-300">{"{rating}"}</code>, <code className="text-cyan-300">{"{review_text}"}</code>, <code className="text-cyan-300">{"{buyer_name}"}</code>
                  </div>
                </div>
              </div>
            </div>
              <div className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3.5 space-y-1.5">
                <div className="font-semibold text-white">4. Антиспам и совместимость</div>
                <p className="text-[11px] text-zinc-400">
                  Каждое правило имеет свой кулдаун, чтобы бот не повторялся в одном диалоге. Статистика и список уже
                  поприветствованных чатов сохраняются на диск и не сбрасываются при перезапуске Worker.
                </p>
              </div>
            </div>
          </div>
        </div>
      );
    }

    const logs = state?.logs || [];
    return (
      <div className={`${cardCls} space-y-2`}>
        <h3 className="text-sm font-semibold text-white">Логи AutoResponder</h3>
        {logs.length === 0 && <div className="text-xs text-zinc-500">Пока пусто</div>}
        <div className="max-h-96 overflow-y-auto divide-y divide-[#1A1A20]">
          {logs.map((l, i) => (
            <div key={i} className="py-1.5 flex gap-2 text-[11px]">
              <span className="text-zinc-500 shrink-0">{l.ts}</span>
              <span className={l.level === "ERROR" ? "text-rose-400" : l.level === "WARN" ? "text-amber-300" : "text-zinc-300"}>
                {l.message}
              </span>
            </div>
          ))}
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-4">
      {onBack && (
        <button type="button" onClick={onBack} className="text-xs text-zinc-400 hover:text-white transition">
          ← Все плагины
        </button>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="w-11 h-11 rounded-xl bg-gradient-to-br from-cyan-500/20 to-violet-500/25 border border-cyan-400/35 flex items-center justify-center text-lg shadow-[0_0_18px_-6px_rgba(34,211,238,0.65)]">
            💬
          </div>
          <div>
            <h2 className="text-base font-bold text-white flex items-center gap-2">
              AutoResponder
              <span
                className={`text-[10px] px-2 py-0.5 rounded-full border ${
                  enabled
                    ? "text-[#22C55E] border-[#22C55E]/40 bg-[#22C55E]/10"
                    : "text-zinc-400 border-[#23232A]"
                }`}
              >
                {enabled ? "Запущен" : "Остановлен"}
              </span>
            </h2>
            <p className="text-[11px] text-zinc-400">
              Команды для покупателей, ключевые слова, приветствия и ответы на отзывы
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={() => save({ enabled: !enabled }, !enabled ? "AutoResponder запущен" : "AutoResponder остановлен")}
            className={`px-3.5 py-1.5 rounded-xl text-xs font-semibold disabled:opacity-50 ${
              enabled ? "bg-[#111114] border border-rose-500/40 text-rose-400" : "bg-white text-[#09090B]"
            }`}
          >
            {enabled ? "⏹ Остановить" : "▶ Запустить"}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              const { enabled: _omit, ...rest } = cfg;
              save(rest);
            }}
            className="px-3.5 py-1.5 rounded-xl bg-[#111114] border border-[#23232A] text-xs text-zinc-200 hover:border-[#22C55E]/40 disabled:opacity-50"
          >
            {busy ? "Сохранение..." : "💾 Сохранить"}
          </button>
        </div>
      </div>

      {notice && (
        <div className="text-xs px-3 py-2 rounded-xl bg-[#0C0C0E] border border-[#1F1F24] text-zinc-200">{notice}</div>
      )}

      {/* Статистика */}
      <div className="grid grid-cols-2 sm:grid-cols-4 border border-[#1F1F24] rounded-2xl divide-x divide-[#1F1F24] bg-[#111114] overflow-hidden">
        {[
          { label: "Команд", val: stats.commands || 0, icon: "⌨️", color: "text-violet-400" },
          { label: "По ключевым", val: stats.keywords || 0, icon: "🔑", color: "text-sky-400" },
          { label: "Приветствий", val: stats.greetings || 0, icon: "👋", color: "text-[#22C55E]" },
          { label: "На отзывы", val: stats.reviews || 0, icon: "⭐", color: "text-amber-300" },
        ].map((c) => (
          <div key={c.label} className="px-4 py-3">
            <div className="flex items-center gap-1.5 text-[11px] text-zinc-400">
              <span>{c.icon}</span>
              {c.label}
            </div>
            <div className={`text-2xl font-bold mt-1 ${c.color}`}>{c.val}</div>
          </div>
        ))}
      </div>

      {/* Табы */}
      <div className="flex flex-wrap gap-1 bg-[#111114] border border-[#1F1F24] rounded-2xl p-1.5">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setTab(t.id)}
            className={`px-3.5 py-2 rounded-xl text-xs font-medium transition flex items-center gap-1.5 ${
              tab === t.id
                ? "bg-[#22C55E]/15 text-[#22C55E] border border-[#22C55E]/30"
                : "text-zinc-400 hover:text-zinc-200 border border-transparent"
            }`}
          >
            <span>{t.icon}</span>
            {t.label}
          </button>
        ))}
      </div>

      {loading && !state ? (
        <div className="p-8 text-xs text-zinc-400">Загрузка AutoResponder...</div>
      ) : (
        renderTab()
      )}
    </div>
  );
}

import { useEffect, useMemo, useState } from "react";
import {
  fetchAutoResponderState,
  testAutoResponder,
  updateAutoResponderConfig,
} from "../../api/pluginsApi";

const TABS = [
  { id: "greeting", label: "Приветствия" },
  { id: "keywords", label: "Ключевые слова" },
  { id: "commands", label: "Команды" },
  { id: "reviews", label: "Отзывы" },
  { id: "logs", label: "Логи" },
];
const MODES = [
  { id: "exact", label: "точно" },
  { id: "contains", label: "содержит" },
  { id: "starts_with", label: "начинается с" },
  { id: "regex", label: "regex" },
];

const uid = () => Math.random().toString(36).slice(2, 10);

const inputCls =
  "w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white outline-none";
const cardCls = "bg-[#111114] border border-[#1F1F24] rounded-2xl p-4";

export default function AutoResponderView({ onToggleStart, onToggleStop } = {}) {
  const [tab, setTab] = useState("greeting");
  const [state, setState] = useState(null);
  const [draft, setDraft] = useState(null);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState("");
  const [testChat, setTestChat] = useState("");
  const [busy, setBusy] = useState(false);

  const load = async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const data = await fetchAutoResponderState();
      setState(data);
      setDraft((prev) => (silent && prev ? prev : JSON.parse(JSON.stringify(data.config || {}))));
    } catch (e) {
      setNotice(e?.response?.data?.detail || e?.message || "Не удалось загрузить плагин");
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

  const save = async (patch) => {
    setBusy(true);
    setNotice("");
    try {
      const res = await updateAutoResponderConfig(patch || cfg);
      setState(res);
      setDraft(JSON.parse(JSON.stringify(res.config || {})));
      setNotice("Сохранено");
      setTimeout(() => setNotice(""), 2000);
    } catch (e) {
      setNotice(e?.response?.data?.detail || e?.message || "Ошибка сохранения");
    } finally {
      setBusy(false);
    }
  };

  const stats = state?.stats || {};
  const enabled = Boolean(cfg.enabled);

  const renderTab = () => {
    if (tab === "greeting") {
      return (
        <div className={`${cardCls} space-y-3`}>
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-sm font-semibold text-white">Приветствие</h3>
              <p className="text-[11px] text-zinc-400">Ответ на первое сообщение нового покупателя</p>
            </div>
            <label className="flex items-center gap-2 text-xs text-zinc-300">
              <input
                type="checkbox"
                checked={Boolean(cfg.greeting_enabled)}
                onChange={(e) => setField("greeting_enabled", e.target.checked)}
                className="accent-[#22C55E]"
              />
              Включено
            </label>
          </div>

          <div className="grid sm:grid-cols-3 gap-2">
            <label className="text-[11px] text-zinc-400">
              Задержка, сек
              <input
                type="number"
                min="0"
                value={cfg.greeting_delay_sec ?? 2}
                onChange={(e) => setField("greeting_delay_sec", Number(e.target.value))}
                className={`${inputCls} mt-1`}
              />
            </label>
            <label className="text-[11px] text-zinc-400">
              Кулдаун, дней
              <input
                type="number"
                min="0"
                value={cfg.greeting_cooldown_days ?? 0}
                onChange={(e) => setField("greeting_cooldown_days", Number(e.target.value))}
                className={`${inputCls} mt-1`}
              />
            </label>
            <label className="flex items-end gap-2 text-[11px] text-zinc-400 pb-2">
              <input
                type="checkbox"
                checked={Boolean(cfg.greeting_only_new)}
                onChange={(e) => setField("greeting_only_new", e.target.checked)}
                className="accent-[#22C55E]"
              />
              Только новым покупателям
            </label>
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
          <div className="text-[11px] text-zinc-500">
            Переменные: <code className="text-zinc-300">{"{buyer_name}"}</code>{" "}
            <code className="text-zinc-300">{"{time}"}</code>{" "}
            <code className="text-zinc-300">{"{date}"}</code>
          </div>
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
        <div className={`${cardCls} space-y-3`}>
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-sm font-semibold text-white">Ключевые слова</h3>
              <p className="text-[11px] text-zinc-400">Ответ при совпадении в сообщении покупателя</p>
            </div>
            <button
              type="button"
              onClick={add}
              className="px-3 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold"
            >
              + Правило
            </button>
          </div>

          {rules.length === 0 && (
            <div className="text-xs text-zinc-500 py-6 text-center border border-dashed border-[#23232A] rounded-xl">
              Правил пока нет
            </div>
          )}

          {rules.map((r) => (
            <div key={r.id} className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3 space-y-2">
              <div className="grid grid-cols-12 gap-2">
                <input
                  value={r.pattern || ""}
                  onChange={(e) => upd(r.id, { pattern: e.target.value })}
                  placeholder="ключевое слово или regex"
                  className={`${inputCls} col-span-6 font-mono`}
                />
                <select
                  value={r.mode || "contains"}
                  onChange={(e) => upd(r.id, { mode: e.target.value })}
                  className={`${inputCls} col-span-3`}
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
                  placeholder="кулдаун"
                  className={`${inputCls} col-span-3`}
                />
              </div>
              <textarea
                rows={2}
                value={r.reply || ""}
                onChange={(e) => upd(r.id, { reply: e.target.value })}
                placeholder="Ответ покупателю. Переменные: {buyer_name}, {time}"
                className={`${inputCls} font-mono`}
              />
              <div className="flex items-center justify-between text-[11px]">
                <label className="flex items-center gap-2 text-zinc-400">
                  <input
                    type="checkbox"
                    checked={r.enabled !== false}
                    onChange={(e) => upd(r.id, { enabled: e.target.checked })}
                    className="accent-[#22C55E]"
                  />
                  активно
                </label>
                <button type="button" onClick={() => del(r.id)} className="text-rose-400 hover:underline">
                  Удалить
                </button>
              </div>
            </div>
          ))}
        </div>
      );
    }

    if (tab === "commands") {
      const rules = cfg.command_rules || [];
      const upd = (id, patch) =>
        setField("command_rules", rules.map((r) => (r.id === id ? { ...r, ...patch } : r)));
      const add = () =>
        setField("command_rules", [
          ...rules,
          { id: uid(), command: "", aliases: [], reply: "", description: "", enabled: true },
        ]);
      const del = (id) => setField("command_rules", rules.filter((r) => r.id !== id));

      return (
        <div className={`${cardCls} space-y-3`}>
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-sm font-semibold text-white">Команды</h3>
              <p className="text-[11px] text-zinc-400">
                Команды с префиксом и алиасами, например{" "}
                <code className="text-zinc-300">{cfg.command_prefix || "!"}help</code>
              </p>
            </div>
            <div className="flex items-center gap-2">
              <input
                value={cfg.command_prefix ?? "!"}
                onChange={(e) => setField("command_prefix", e.target.value.slice(0, 2) || "!")}
                className="w-14 bg-[#09090B] border border-[#23232A] rounded-xl px-2 py-1.5 text-xs text-white text-center font-mono"
                title="Префикс команд"
              />
              <button
                type="button"
                onClick={add}
                className="px-3 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold"
              >
                + Команда
              </button>
            </div>
          </div>

          {rules.length === 0 && (
            <div className="text-xs text-zinc-500 py-6 text-center border border-dashed border-[#23232A] rounded-xl">
              Команд пока нет
            </div>
          )}

          {rules.map((r) => (
            <div key={r.id} className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3 space-y-2">
              <div className="grid grid-cols-12 gap-2">
                <div className="col-span-4 flex items-center bg-[#09090B] border border-[#23232A] rounded-xl px-3">
                  <span className="text-xs text-zinc-500 font-mono">{cfg.command_prefix || "!"}</span>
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
                  placeholder="алиасы через запятую"
                  className={`${inputCls} col-span-4`}
                />
                <input
                  value={r.description || ""}
                  onChange={(e) => upd(r.id, { description: e.target.value })}
                  placeholder="описание (для !help)"
                  className={`${inputCls} col-span-4`}
                />
              </div>
              <textarea
                rows={2}
                value={r.reply || ""}
                onChange={(e) => upd(r.id, { reply: e.target.value })}
                placeholder="Ответ. {buyer_name}, {time}, {date}; для help — {commands}"
                className={`${inputCls} font-mono`}
              />
              <div className="flex items-center justify-between text-[11px]">
                <label className="flex items-center gap-2 text-zinc-400">
                  <input
                    type="checkbox"
                    checked={r.enabled !== false}
                    onChange={(e) => upd(r.id, { enabled: e.target.checked })}
                    className="accent-[#22C55E]"
                  />
                  активна
                </label>
                <button type="button" onClick={() => del(r.id)} className="text-rose-400 hover:underline">
                  Удалить
                </button>
              </div>
            </div>
          ))}
        </div>
      );
    }

    if (tab === "reviews") {
      const rt = cfg.review_templates || {};
      const setReview = (star, val) =>
        setField("review_templates", { ...rt, [String(star)]: val });
      return (
        <div className={`${cardCls} space-y-3`}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-white">Ответы на отзывы</h3>
              <p className="text-[11px] text-zinc-400">Отдельный текст для каждой оценки 1–5★</p>
            </div>
            <label className="flex items-center gap-2 text-xs text-zinc-300">
              <input
                type="checkbox"
                checked={Boolean(cfg.reviews_enabled)}
                onChange={(e) => setField("reviews_enabled", e.target.checked)}
                className="accent-[#22C55E]"
              />
              Включено
            </label>
          </div>

          <div className="grid sm:grid-cols-2 gap-2">
            <label className="text-[11px] text-zinc-400">
              Задержка, сек
              <input
                type="number"
                min="0"
                value={cfg.review_delay_sec ?? 5}
                onChange={(e) => setField("review_delay_sec", Number(e.target.value))}
                className={`${inputCls} mt-1`}
              />
            </label>
            <label className="flex items-end gap-2 text-[11px] text-zinc-400 pb-2">
              <input
                type="checkbox"
                checked={Boolean(cfg.review_skip_empty)}
                onChange={(e) => setField("review_skip_empty", e.target.checked)}
                className="accent-[#22C55E]"
              />
              Пропускать пустые отзывы
            </label>
          </div>

          {[5, 4, 3, 2, 1].map((star) => (
            <label key={star} className="block text-[11px] text-zinc-400">
              <span className="text-amber-400">{"★".repeat(star)}</span>{" "}
              <span className="text-zinc-500">({star})</span>
              <textarea
                rows={2}
                value={rt[String(star)] ?? ""}
                onChange={(e) => setReview(star, e.target.value)}
                placeholder={`Ответ на ${star}★`}
                className={`${inputCls} mt-1 font-mono`}
              />
            </label>
          ))}
          <div className="text-[11px] text-zinc-500">
            Переменные: <code className="text-zinc-300">{"{buyer_name}"}</code>{" "}
            <code className="text-zinc-300">{"{rating}"}</code>{" "}
            <code className="text-zinc-300">{"{review_text}"}</code>{" "}
            <code className="text-zinc-300">{"{order_title}"}</code>
          </div>
        </div>
      );
    }

    const logs = state?.logs || [];
    return (
      <div className={`${cardCls} space-y-2`}>
        <h3 className="text-sm font-semibold text-white">Логи</h3>
        {logs.length === 0 && <div className="text-xs text-zinc-500">Пока пусто</div>}
        <div className="max-h-96 overflow-y-auto divide-y divide-[#1A1A20]">
          {logs.map((l, i) => (
            <div key={i} className="py-1.5 flex gap-2 text-[11px]">
              <span className="text-zinc-500 shrink-0">{l.ts}</span>
              <span className={l.level === "ERROR" ? "text-rose-400" : "text-zinc-300"}>{l.message}</span>
            </div>
          ))}
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-[#18181D] flex items-center justify-center text-lg">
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
              Приветствия, ключевые слова, команды и ответы на отзывы
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={async () => {
              if (enabled) {
                onToggleStop?.();
                await save({ enabled: false });
              } else {
                onToggleStart?.();
                await save({ enabled: true });
              }
            }}
            className={`px-3.5 py-1.5 rounded-xl text-xs font-semibold disabled:opacity-50 ${
              enabled
                ? "bg-[#111114] border border-rose-500/40 text-rose-400"
                : "bg-white text-[#09090B]"
            }`}
          >
            {enabled ? "⏹ Остановить" : "▶ Запустить"}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => save(cfg)}
            className="px-3.5 py-1.5 rounded-xl bg-[#111114] border border-[#23232A] text-xs text-zinc-200 disabled:opacity-50"
          >
            {busy ? "Сохранение..." : "💾 Сохранить"}
          </button>
        </div>
      </div>

      {notice && (
        <div className="text-xs px-3 py-2 rounded-xl bg-[#0C0C0E] border border-[#1F1F24] text-zinc-300">
          {notice}
        </div>
      )}

      <div className="grid grid-cols-2 sm:grid-cols-4 border border-[#1F1F24] rounded-2xl divide-x divide-[#1F1F24] bg-[#111114]">
        {[
          { label: "Приветствий", val: stats.greetings || 0 },
          { label: "По ключевым", val: stats.keywords || 0 },
          { label: "Команд", val: stats.commands || 0 },
          { label: "На отзывы", val: stats.reviews || 0 },
        ].map((c) => (
          <div key={c.label} className="p-4">
            <div className="text-[11px] text-zinc-400">{c.label}</div>
            <div className="text-lg font-bold text-white mt-1">{c.val}</div>
          </div>
        ))}
      </div>

      <div className="flex flex-wrap gap-1 bg-[#111114] border border-[#1F1F24] rounded-2xl p-1">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setTab(t.id)}
            className={`px-3 py-1.5 rounded-xl text-xs transition ${
              tab === t.id ? "bg-[#1C1C22] text-white" : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {loading && !state ? (
        <div className="p-8 text-xs text-zinc-400">Загрузка AutoResponder...</div>
      ) : (
        renderTab()
      )}

      <div className={`${cardCls} space-y-2`}>
        <h3 className="text-sm font-semibold text-white">Проверка</h3>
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
                setNotice(e?.response?.data?.detail || e?.message || "Ошибка");
              } finally {
                setBusy(false);
              }
            }}
            className="px-3.5 py-2 rounded-xl bg-[#111114] border border-[#23232A] text-xs text-zinc-200 disabled:opacity-50"
          >
            Тест приветствия
          </button>
        </div>
      </div>
    </div>
  );
}

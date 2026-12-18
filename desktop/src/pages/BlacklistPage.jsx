import { useEffect, useState } from "react";
import { DarkSwitch } from "../components/DarkControls";
import { usePulse } from "../context/PulseContext";

const CLOUD_API = "https://proc-springfield-eagle-justin.trycloudflare.com";

export default function BlacklistPage() {
  const { profile } = usePulse();
  const [tab, setTab] = useState("mine"); // mine | cloud | appeals | autoban
  const [items, setItems] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem("target_blacklist") || "[]");
    } catch {
      return [];
    }
  });
  const [cloudItems, setCloudItems] = useState([]);
  const [appeals, setAppeals] = useState([]);
  const [applyCloud, setApplyCloud] = useState(() => localStorage.getItem("target_apply_cloud_bl") === "true");
  const [selectedCloud, setSelectedCloud] = useState(null);
  const [search, setSearch] = useState("");
  const [username, setUsername] = useState("");
  const [reason, setReason] = useState("");

  // Appeal modal
  const [appealOpen, setAppealOpen] = useState(false);
  const [apNick, setApNick] = useState("");
  const [apLink, setApLink] = useState("");
  const [apReason, setApReason] = useState("");
  const [apEvidence, setApEvidence] = useState("");
  const [apConsent, setApConsent] = useState(false);
  const [apBusy, setApBusy] = useState(false);
  const [apMsg, setApMsg] = useState("");

  // Autoban rules (1-to-1 with Pulse)
  const DEFAULT_AUTOBAN = {
    refunds: { enabled: false, threshold: 3, blockMessages: true, blockDelivery: true, blockReviews: true, blockNotify: false },
    reviews: { enabled: false, threshold: 2, blockMessages: true, blockDelivery: true, blockReviews: true, blockNotify: false },
    spam: { enabled: false, threshold: 10, blockMessages: true, blockDelivery: true, blockReviews: true, blockNotify: false },
  };
  const [autoRules, setAutoRules] = useState(() => {
    try {
      const saved = JSON.parse(localStorage.getItem("target_autoban_rules") || "null");
      if (saved && saved.refunds && typeof saved.refunds === "object") return { ...DEFAULT_AUTOBAN, ...saved };
    } catch {}
    return DEFAULT_AUTOBAN;
  });
  const [draftRules, setDraftRules] = useState(autoRules);
  const [activeRule, setActiveRule] = useState("refunds");

  const saveLocal = (next) => {
    setItems(next);
    try {
      localStorage.setItem("target_blacklist", JSON.stringify(next));
    } catch {}
  };

  const loadCloud = async () => {
    try {
      const r = await fetch(`${CLOUD_API}/api/blacklist/cloud`);
      const d = await r.json();
      if (Array.isArray(d.items)) {
        setCloudItems(d.items);
        if (!selectedCloud && d.items.length) setSelectedCloud(d.items[0]);
      }
    } catch {}
  };

  const loadAppeals = async () => {
    try {
      const author = encodeURIComponent(profile?.funpay_username || "");
      const r = await fetch(`${CLOUD_API}/api/blacklist/appeals?author=${author}`);
      const d = await r.json();
      if (Array.isArray(d.items)) setAppeals(d.items);
    } catch {}
  };

  useEffect(() => {
    loadCloud();
    loadAppeals();
  }, [profile?.funpay_username]);

  const handleAddLocal = (e) => {
    e.preventDefault();
    const u = username.trim();
    if (!u) return;
    if (items.some((x) => x.username.toLowerCase() === u.toLowerCase())) return;
    saveLocal([
      { username: u, reason: reason.trim() || "Без причины", addedAt: new Date().toLocaleDateString("ru-RU") },
      ...items,
    ]);
    setUsername("");
    setReason("");
  };

  const handleSubmitAppeal = async (e) => {
    e.preventDefault();
    if (!apNick.trim() || !apReason.trim() || !apConsent) return;
    setApBusy(true);
    setApMsg("");
    try {
      const r = await fetch(`${CLOUD_API}/api/blacklist/appeal`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          username: apNick.trim(),
          fp_id: apLink.trim(),
          reason: apReason.trim(),
          evidence: apEvidence.trim(),
          author: profile?.funpay_username || "Пользователь Target",
        }),
      });
      if (!r.ok) throw new Error("Ошибка отправки");
      setApNick("");
      setApLink("");
      setApReason("");
      setApEvidence("");
      setApConsent(false);
      setAppealOpen(false);
      setTab("appeals");
      await loadAppeals();
    } catch (err) {
      setApMsg(err.message || "Не удалось отправить заявку");
    } finally {
      setApBusy(false);
    }
  };

  const patchDraftRule = (key, patch) => {
    setDraftRules((prev) => ({ ...prev, [key]: { ...prev[key], ...patch } }));
  };
  const hasRuleChanges = JSON.stringify(draftRules) !== JSON.stringify(autoRules);
  const saveRules = () => {
    setAutoRules(draftRules);
    try {
      localStorage.setItem("target_autoban_rules", JSON.stringify(draftRules));
    } catch {}
  };

  const q = search.trim().toLowerCase();
  const filteredCloud = cloudItems.filter(
    (x) => !q || x.username.toLowerCase().includes(q) || (x.fp_id || "").toLowerCase().includes(q)
  );
  const filteredMine = items.filter((x) => !q || x.username.toLowerCase().includes(q));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">Чёрный список</h1>
          <p className="text-xs text-zinc-400 mt-0.5">Ограничения автоматизации для покупателей FunPay</p>
        </div>
        <button
          type="button"
          onClick={() => setAppealOpen(true)}
          className="px-4 py-2 rounded-xl bg-white text-black text-xs font-semibold hover:bg-zinc-200 transition"
        >
          ✈ Подать заявку
        </button>
      </div>

      {/* Tabs */}
      <div className="flex flex-wrap items-center gap-4 border-b border-[#1F1F24] text-xs">
        {[
          ["mine", `Мой список (${items.length})`],
          ["cloud", `Облачный список (${cloudItems.length})`],
          ["appeals", `Мои заявки (${appeals.length})`],
          ["autoban", `Правила автобана (${Object.values(autoRules).filter((r) => r?.enabled).length}/3)`],
        ].map(([id, label]) => (
          <button
            key={id}
            type="button"
            onClick={() => setTab(id)}
            className={`pb-2.5 font-medium border-b-2 transition ${
              tab === id ? "border-[#22C55E] text-white" : "border-transparent text-zinc-400 hover:text-zinc-200"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {/* TAB 1: MY LIST */}
      {tab === "mine" && (
        <div className="space-y-4">
          <form onSubmit={handleAddLocal} className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4 flex flex-wrap gap-2.5">
            <input
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="Никнейм покупателя на FunPay"
              className="flex-1 min-w-[200px] bg-[#09090B] border border-[#23232A] rounded-xl px-3.5 py-2 text-xs text-white outline-none focus:border-[#22C55E]"
            />
            <input
              type="text"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="Причина (необязательно)"
              className="flex-1 min-w-[200px] bg-[#09090B] border border-[#23232A] rounded-xl px-3.5 py-2 text-xs text-white outline-none focus:border-[#22C55E]"
            />
            <button type="submit" className="px-4 py-2 rounded-xl bg-white text-black text-xs font-semibold hover:bg-zinc-200">
              + Добавить покупателя
            </button>
          </form>

          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4">
            {filteredMine.length === 0 ? (
              <div className="py-10 text-center text-xs text-zinc-500">Личный список пуст</div>
            ) : (
              <div className="divide-y divide-[#1A1A20]">
                {filteredMine.map((item) => (
                  <div key={item.username} className="py-2.5 flex items-center justify-between gap-3 text-xs">
                    <div>
                      <span className="font-semibold text-white">{item.username}</span>
                      <span className="text-zinc-500 ml-2">• {item.reason}</span>
                    </div>
                    <div className="flex items-center gap-3">
                      <span className="text-[11px] text-zinc-500">{item.addedAt}</span>
                      <button
                        type="button"
                        onClick={() => saveLocal(items.filter((x) => x.username !== item.username))}
                        className="text-zinc-400 hover:text-rose-400"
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
      )}

      {/* TAB 2: CLOUD LIST */}
      {tab === "cloud" && (
        <div className="space-y-4">
          <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="text-sm font-semibold text-white">☁️ Общий список Target</div>
              <div className="text-xs text-zinc-400">
                Покупатели, на которых пожаловались другие продавцы. Каждую запись проверяет поддержка.
              </div>
            </div>
            <div className="flex items-center gap-3">
              <span className="text-xs text-zinc-300">Применять к моим аккаунтам</span>
              <button
                type="button"
                onClick={() => {
                  const next = !applyCloud;
                  setApplyCloud(next);
                  localStorage.setItem("target_apply_cloud_bl", String(next));
                }}
                className={`w-10 h-5 rounded-full transition relative ${applyCloud ? "bg-[#22C55E]" : "bg-zinc-700"}`}
              >
                <span className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition ${applyCloud ? "left-5" : "left-0.5"}`} />
              </button>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="🔍 Ник или ID покупателя"
              className="flex-1 bg-[#111114] border border-[#1F1F24] rounded-xl px-3.5 py-2 text-xs text-white outline-none focus:border-[#22C55E]"
            />
            <button
              type="button"
              onClick={loadCloud}
              className="px-3 py-2 rounded-xl bg-[#111114] border border-[#1F1F24] text-xs text-zinc-300 hover:text-white"
            >
              🔄
            </button>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
            <div className="lg:col-span-8 bg-[#111114] border border-[#1F1F24] rounded-2xl divide-y divide-[#1A1A20]">
              {filteredCloud.length === 0 ? (
                <div className="py-10 text-center text-xs text-zinc-500">В облачном списке пока нет записей</div>
              ) : (
                filteredCloud.map((c) => (
                  <div
                    key={c.id}
                    onClick={() => setSelectedCloud(c)}
                    className={`cursor-pointer p-3.5 flex items-center justify-between gap-3 text-xs transition ${
                      selectedCloud?.id === c.id ? "bg-[#121C15]" : "hover:bg-[#18181B]/60"
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="font-semibold text-white">{c.username}</div>
                      <div className="text-[11px] text-zinc-400 truncate">{c.reason}</div>
                    </div>
                    <span className="px-2 py-0.5 rounded-full bg-[#22C55E]/10 text-[#22C55E] border border-[#22C55E]/25 text-[10px] shrink-0">
                      • Одобрено
                    </span>
                  </div>
                ))
              )}
            </div>

            <div className="lg:col-span-4 bg-[#111114] border border-[#1F1F24] rounded-2xl p-4 space-y-3">
              {!selectedCloud ? (
                <div className="py-8 text-center text-xs text-zinc-500">Выберите запись слева</div>
              ) : (
                <>
                  <div className="text-sm font-bold text-white">{selectedCloud.username}</div>
                  {selectedCloud.fp_id && <div className="text-[11px] text-zinc-400">{selectedCloud.fp_id}</div>}
                  <div className="bg-[#18181B] border border-[#27272A] rounded-xl p-3 text-xs text-zinc-300">
                    {selectedCloud.reason}
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      if (!items.some((x) => x.username.toLowerCase() === selectedCloud.username.toLowerCase())) {
                        saveLocal([
                          { username: selectedCloud.username, reason: selectedCloud.reason, addedAt: selectedCloud.created_at },
                          ...items,
                        ]);
                      }
                      setTab("mine");
                    }}
                    className="w-full py-2 rounded-xl bg-white text-black text-xs font-semibold hover:bg-zinc-200"
                  >
                    Добавить в мой список
                  </button>
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {/* TAB 3: MY APPEALS */}
      {tab === "appeals" && (
        <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-4">
          {appeals.length === 0 ? (
            <div className="py-12 text-center text-xs text-zinc-500">
              У вас пока нет заявок. Отправьте покупателя на проверку через «Подать заявку».
            </div>
          ) : (
            <div className="divide-y divide-[#1A1A20]">
              {appeals.map((a) => (
                <div key={a.id} className="py-3 flex items-center justify-between gap-3 text-xs">
                  <div>
                    <div className="font-semibold text-white">{a.username}</div>
                    <div className="text-[11px] text-zinc-400">{a.reason}</div>
                  </div>
                  <span
                    className={`px-2 py-0.5 rounded-full text-[10px] font-medium ${
                      a.status === "approved"
                        ? "bg-[#22C55E]/15 text-[#22C55E]"
                        : a.status === "rejected"
                        ? "bg-rose-500/15 text-rose-400"
                        : "bg-amber-500/15 text-amber-400"
                    }`}
                  >
                    {a.status === "approved" ? "Одобрено" : a.status === "rejected" ? "Отклонено" : "На проверке"}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* TAB 4: AUTOBAN RULES (1-to-1 Pulse) */}
      {tab === "autoban" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
          <div className="lg:col-span-4 space-y-2.5">
            {[
              ["refunds", "🔄 Частые возвраты", "Возвраты заказов"],
              ["reviews", "⭐ Низкие оценки", "Отзывы на 1–2 звезды"],
              ["spam", "💬 Спам в чате", "Много сообщений за минуту"],
            ].map(([id, title, sub]) => (
              <div
                key={id}
                onClick={() => setActiveRule(id)}
                className={`cursor-pointer rounded-2xl border p-3.5 flex items-center justify-between transition ${
                  activeRule === id ? "bg-[#121C15] border-[#22C55E]" : "bg-[#111114] border-[#1F1F24]"
                }`}
              >
                <div>
                  <div className="text-xs font-semibold text-white">{title}</div>
                  <div className="text-[11px] text-zinc-400">{sub}</div>
                </div>
                <span className={`text-[11px] ${draftRules[id]?.enabled ? "text-[#22C55E]" : "text-zinc-500"}`}>
                  • {draftRules[id]?.enabled ? "Вкл" : "Выкл"}
                </span>
              </div>
            ))}
            <div className="rounded-2xl bg-[#111114] border border-[#1F1F24] p-3.5 text-[11px] text-zinc-400 leading-relaxed">
              Включено правил: <b className="text-zinc-200">{Object.values(draftRules).filter((r) => r?.enabled).length} из 3</b>.
              Автобан добавляет покупателя в ваш личный список на всех аккаунтах и присылает уведомление в Telegram, если он подключён. В облачный список ничего не публикуется.
            </div>
          </div>

          {(() => {
            const cur = draftRules[activeRule] || DEFAULT_AUTOBAN[activeRule];
            const meta = {
              refunds: {
                title: "Частые возвраты",
                sub: "Добавляет покупателя в мой список, когда его заказы возвращаются слишком часто.",
                label: "Количество возвратов",
                hint: `После ${cur.threshold}-го возврата покупатель попадёт в ваш список.`,
              },
              reviews: {
                title: "Низкие оценки",
                sub: "Добавляет покупателя после отзывов с оценкой 1 или 2 звезды.",
                label: "Количество низких оценок",
                hint: `После ${cur.threshold} отзывов на 1–2 звезды покупатель попадёт в ваш список.`,
              },
              spam: {
                title: "Спам в чате",
                sub: "Добавляет покупателя, который присылает слишком много сообщений подряд.",
                label: "Сообщений за 60 секунд",
                hint: `${cur.threshold} сообщений за 60 секунд, и покупатель попадёт в ваш список.`,
              },
            }[activeRule];

            return (
              <div className="lg:col-span-8 space-y-3">
                <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-5">
                  <div className="flex items-start justify-between gap-4">
                    <div>
                      <div className="text-sm font-bold text-white">{meta.title}</div>
                      <div className="text-xs text-zinc-400 mt-0.5">{meta.sub}</div>
                    </div>
                    <button
                      type="button"
                      onClick={() => patchDraftRule(activeRule, { enabled: !cur.enabled })}
                      className={`w-10 h-5 rounded-full transition relative shrink-0 ${cur.enabled ? "bg-[#22C55E]" : "bg-zinc-700"}`}
                    >
                      <span
                        className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition ${cur.enabled ? "left-5" : "left-0.5"}`}
                      />
                    </button>
                  </div>

                  <div className="space-y-2">
                    <div className="text-xs font-medium text-zinc-200">{meta.label}</div>
                    <div className="inline-flex items-center bg-[#09090B] border border-[#23232A] rounded-xl overflow-hidden">
                      <button
                        type="button"
                        onClick={() => patchDraftRule(activeRule, { threshold: Math.max(1, cur.threshold - 1) })}
                        className="px-3 py-1.5 text-sm text-zinc-400 hover:text-white hover:bg-[#18181B]"
                      >
                        −
                      </button>
                      <span className="px-4 py-1.5 text-xs font-bold text-white min-w-[40px] text-center">{cur.threshold}</span>
                      <button
                        type="button"
                        onClick={() => patchDraftRule(activeRule, { threshold: cur.threshold + 1 })}
                        className="px-3 py-1.5 text-sm text-zinc-400 hover:text-white hover:bg-[#18181B]"
                      >
                        +
                      </button>
                    </div>
                    <div className="bg-[#09090B] border border-[#1F1F24] rounded-xl px-3.5 py-2 text-xs text-zinc-400">
                      {meta.hint}
                    </div>
                  </div>

                  <div className="space-y-2">
                    <div className="text-xs font-medium text-zinc-200">Что ограничивать после автобана</div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                      {[
                        ["blockMessages", "💬 Ответы на сообщения"],
                        ["blockDelivery", "⚡ Автовыдача"],
                        ["blockReviews", "⭐ Ответы на отзывы"],
                        ["blockNotify", "🔔 Уведомления"],
                      ].map(([k, lbl]) => (
                        <div
                          key={k}
                          className="bg-[#09090B] border border-[#1F1F24] rounded-xl px-3.5 py-2.5 flex items-center justify-between text-xs text-zinc-300"
                        >
                          <span>{lbl}</span>
                          <button
                            type="button"
                            onClick={() => patchDraftRule(activeRule, { [k]: !cur[k] })}
                            className={`w-9 h-5 rounded-full transition relative ${cur[k] ? "bg-[#22C55E]" : "bg-zinc-700"}`}
                          >
                            <span
                              className={`absolute top-0.5 w-3.5 h-3.5 rounded-full bg-white transition ${cur[k] ? "left-5" : "left-0.5"}`}
                            />
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>

                <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl px-4 py-3 flex items-center justify-between text-xs">
                  <span className="text-zinc-400">
                    {hasRuleChanges ? "• Есть несохранённые изменения" : "• Изменений нет"}
                  </span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={!hasRuleChanges}
                      onClick={() => setDraftRules(autoRules)}
                      className="px-3 py-1.5 rounded-xl bg-[#18181B] text-zinc-300 disabled:opacity-40"
                    >
                      Отменить изменения
                    </button>
                    <button
                      type="button"
                      disabled={!hasRuleChanges}
                      onClick={saveRules}
                      className="px-3.5 py-1.5 rounded-xl bg-white text-black font-semibold disabled:opacity-40"
                    >
                      Сохранить правила
                    </button>
                  </div>
                </div>
              </div>
            );
          })()}
        </div>
      )}

      {/* APPEAL MODAL */}
      {appealOpen && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4">
          <form
            onSubmit={handleSubmitAppeal}
            className="w-full max-w-lg bg-[#111114] border border-[#27272A] rounded-2xl p-5 space-y-3.5"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold text-white">Заявка в облачный список</h3>
              <button type="button" onClick={() => setAppealOpen(false)} className="text-zinc-400 hover:text-white">
                ✕
              </button>
            </div>
            <p className="text-xs text-zinc-400">
              Поддержка проверит профиль и доказательства. До одобрения запись не видна другим продавцам.
            </p>
            <div className="grid grid-cols-2 gap-3">
              <input
                type="text"
                required
                value={apNick}
                onChange={(e) => setApNick(e.target.value)}
                placeholder="Ник покупателя"
                className="bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white outline-none focus:border-[#22C55E]"
              />
              <input
                type="text"
                value={apLink}
                onChange={(e) => setApLink(e.target.value)}
                placeholder="https://funpay.com/users/..."
                className="bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white outline-none focus:border-[#22C55E]"
              />
            </div>
            <input
              type="text"
              required
              value={apReason}
              onChange={(e) => setApReason(e.target.value)}
              placeholder="Причина для общего списка (кратко)"
              className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white outline-none focus:border-[#22C55E]"
            />
            <textarea
              rows={3}
              value={apEvidence}
              onChange={(e) => setApEvidence(e.target.value)}
              placeholder="Доказательства для поддержки (номер заказа, описание, ссылки)"
              className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white outline-none focus:border-[#22C55E]"
            />
            <div
              onClick={() => setApConsent(!apConsent)}
              className="flex items-center justify-between gap-3 rounded-xl border border-[#23232A] bg-[#0C0C0E] px-3 py-2 text-xs text-zinc-300 cursor-pointer select-none hover:border-zinc-600"
            >
              <span>Отправить материалы поддержке и после одобрения добавить профиль в общий список Target</span>
              <DarkSwitch checked={apConsent} onChange={setApConsent} />
            </div>
            {apMsg && <div className="text-xs text-rose-400">{apMsg}</div>}
            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setAppealOpen(false)}
                className="px-4 py-2 rounded-xl bg-[#18181B] text-xs text-zinc-300"
              >
                Отмена
              </button>
              <button
                type="submit"
                disabled={apBusy || !apConsent}
                className="px-4 py-2 rounded-xl bg-white text-black text-xs font-semibold disabled:opacity-50"
              >
                {apBusy ? "Отправка..." : "Отправить на проверку"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}

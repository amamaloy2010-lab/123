import { useEffect, useRef, useState } from "react";
import {
  createAutoReplyRule,
  createClient,
  deleteAutoReplyRule,
  deliverOrder,
  getChatMessages,
  sendChatMessage,
} from "../api/workerApi";
import { usePulse } from "../context/PulseContext";

const _imgBlobCache = new Map();

function ChatImage({ url }) {
  const [src, setSrc] = useState(() => _imgBlobCache.get(url) || "");
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!url) return undefined;
    if (_imgBlobCache.has(url)) {
      setSrc(_imgBlobCache.get(url));
      return undefined;
    }
    let cancelled = false;
    createClient()
      .get("/api/chats/image-proxy", { params: { url }, responseType: "blob" })
      .then((res) => {
        if (cancelled) return;
        const blobUrl = URL.createObjectURL(res.data);
        _imgBlobCache.set(url, blobUrl);
        setSrc(blobUrl);
      })
      .catch(() => {
        if (!cancelled) setSrc(url);
      });
    return () => {
      cancelled = true;
    };
  }, [url]);

  if (failed) {
    return (
      <button
        type="button"
        onClick={() => window.electronAPI?.openExternal?.(url)}
        className="text-[11px] text-sky-400 underline mb-1.5 block"
      >
        Открыть изображение в браузере ↗
      </button>
    );
  }
  if (!src) {
    return <div className="w-40 h-24 rounded-lg bg-[#141418] border border-[#27272E] animate-pulse mb-1.5" />;
  }
  return (
    <img
      src={src}
      alt="Вложение"
      referrerPolicy="no-referrer"
      onError={() => setFailed(true)}
      onClick={() => window.electronAPI?.openExternal?.(url)}
      className="max-w-xs max-h-64 object-contain rounded-lg mb-1.5 cursor-pointer border border-[#27272E]"
    />
  );
}

export default function InboxPage({ initialChatId }) {
  const { chats, orders, profile, syncAll, autoReplyRules, setAutoReplyRules, chatMsgsCacheRef } = usePulse();
  const [viewMode, setViewMode] = useState("chats"); // chats | autoreply
  const [chatFilter, setChatFilter] = useState("all"); // all | unread
  const [selectedChatId, setSelectedChatId] = useState(() => initialChatId || null);
  const [messages, setMessages] = useState([]);
  const [loadingMsgs, setLoadingMsgs] = useState(false);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [search, setSearch] = useState("");
  const [keyword, setKeyword] = useState("");
  const [replyText, setReplyText] = useState("");
  const localFallbackRef = useRef({});
  const msgCacheRef = chatMsgsCacheRef || localFallbackRef;
  const bottomRef = useRef(null);

  useEffect(() => {
    if (initialChatId) {
      setSelectedChatId(initialChatId);
      setViewMode("chats");
    }
  }, [initialChatId]);

  useEffect(() => {
    if (!selectedChatId && chats.length > 0) {
      setSelectedChatId(chats[0].chat_id);
    }
  }, [chats, selectedChatId]);

  const activeChat = chats.find((c) => c.chat_id === selectedChatId) || null;
  const unreadTotal = chats.filter((c) => c.unread).length;

  useEffect(() => {
    if (!selectedChatId) return undefined;
    let cancelled = false;
    let inFlight = false;
    const cached = msgCacheRef.current[selectedChatId];
    if (cached) {
      setMessages(cached);
      setLoadingMsgs(false);
    }

    const mergePending = (serverMsgs, prevMsgs) => {
      const now = Date.now();
      const recentTail = serverMsgs.slice(-8);
      const pending = (prevMsgs || []).filter((m) => {
        if (!String(m.id || "").startsWith("opt-")) return false;
        const ts = Number(String(m.id).slice(4)) || 0;
        if (now - ts > 25000) return false;
        return !recentTail.some((s) => s.by_bot && String(s.text || "").trim() === String(m.text || "").trim());
      });
      return pending.length > 0 ? [...serverMsgs, ...pending] : serverMsgs;
    };

    const load = async (initial) => {
      if (inFlight) return;
      inFlight = true;
      if (initial && !msgCacheRef.current[selectedChatId]) setLoadingMsgs(true);
      try {
        const res = await getChatMessages(selectedChatId);
        if (!cancelled && Array.isArray(res)) {
          setMessages((prev) => {
            const merged = mergePending(res, prev);
            msgCacheRef.current[selectedChatId] = merged;
            return merged;
          });
          if (initial) {
            setTimeout(() => bottomRef.current?.scrollIntoView({ behavior: "auto" }), 30);
          }
        }
      } catch {
        // keep current messages on transient poll failure
      } finally {
        inFlight = false;
        if (!cancelled && initial) setLoadingMsgs(false);
      }
    };

    load(true);
    const id = setInterval(() => load(false), 2500);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [selectedChatId]);

  const handleSend = async (e) => {
    e?.preventDefault();
    if (!selectedChatId || !text.trim() || sending) return;
    setSending(true);
    const val = text.trim();
    const nowTime = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    const optimistic = {
      id: `opt-${Date.now()}`,
      author: profile?.funpay_username || "Вы",
      text: val,
      image_link: null,
      by_bot: true,
      date_label: messages[messages.length - 1]?.date_label || "",
      time: nowTime,
    };
    setText("");
    setMessages((prev) => {
      const next = [...prev, optimistic];
      msgCacheRef.current[selectedChatId] = next;
      return next;
    });
    setTimeout(() => bottomRef.current?.scrollIntoView({ behavior: "smooth" }), 20);
    try {
      await sendChatMessage(selectedChatId, val);
      const updated = await getChatMessages(selectedChatId);
      if (Array.isArray(updated)) {
        setMessages((prev) => {
          const recentTail = updated.slice(-8);
          const stillPending = prev.filter((m) => {
            if (!String(m.id || "").startsWith("opt-")) return false;
            return !recentTail.some((s) => s.by_bot && String(s.text || "").trim() === String(m.text || "").trim());
          });
          const merged = stillPending.length > 0 ? [...updated, ...stillPending] : updated;
          msgCacheRef.current[selectedChatId] = merged;
          return merged;
        });
      }
      syncAll(false);
    } catch {
      setText(val);
    } finally {
      setSending(false);
    }
  };

  const handleAddRule = async (e) => {
    e.preventDefault();
    if (!keyword.trim() || !replyText.trim()) return;
    const created = await createAutoReplyRule(keyword.trim(), replyText.trim());
    setAutoReplyRules((prev) => [...prev, created]);
    setKeyword("");
    setReplyText("");
  };

  const filteredChats = chats.filter((c) => {
    if (chatFilter === "unread" && !c.unread) return false;
    const q = search.trim().toLowerCase();
    if (!q) return true;
    return (c.name || "").toLowerCase().includes(q) || (c.last_message || "").toLowerCase().includes(q);
  });

  const buyerOrders = activeChat
    ? orders.filter((o) => String(o.buyer || "").toLowerCase() === String(activeChat.name || "").toLowerCase())
    : [];

  if (viewMode === "autoreply") {
    return (
      <div className="space-y-4 max-w-3xl">
        <div className="flex items-center justify-between">
          <h1 className="text-lg font-bold text-white">Автоответчик в чатах</h1>
          <button
            type="button"
            onClick={() => setViewMode("chats")}
            className="px-3 py-1.5 rounded-lg bg-[#18181D] border border-[#27272E] text-xs text-white"
          >
            ← Назад к чатам
          </button>
        </div>

        <form onSubmit={handleAddRule} className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
          <input
            type="text"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            placeholder="Ключевое слово (например: привет / цена / гарантия)"
            className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3.5 py-2 text-xs text-white"
          />
          <textarea
            rows={3}
            value={replyText}
            onChange={(e) => setReplyText(e.target.value)}
            placeholder="Текст автоответа покупателю..."
            className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3.5 py-2 text-xs text-white"
          />
          <button
            type="submit"
            disabled={!keyword.trim() || !replyText.trim()}
            className="px-4 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 disabled:opacity-50"
          >
            Добавить правило
          </button>
        </form>

        <div className="space-y-2">
          {autoReplyRules.map((r) => (
            <div key={r.id} className="bg-[#111114] border border-[#1F1F24] rounded-xl p-4 flex justify-between gap-4">
              <div>
                <div className="text-xs font-semibold text-[#22C55E]">Ключ: {r.keyword}</div>
                <div className="text-xs text-zinc-300 mt-1 whitespace-pre-wrap">{r.response_text}</div>
              </div>
              <button
                type="button"
                onClick={async () => {
                  await deleteAutoReplyRule(r.id);
                  setAutoReplyRules((prev) => prev.filter((item) => item.id !== r.id));
                }}
                className="text-xs text-rose-400 hover:underline shrink-0"
              >
                Удалить
              </button>
            </div>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-3 h-[calc(100vh-92px)] flex flex-col">
      {/* Header matching Pulse Image 2 */}
      <div className="flex items-center justify-between shrink-0">
        <div className="flex items-center gap-4">
          <h1 className="text-lg font-bold text-white">Переписка</h1>
          <div className="flex items-center gap-1 border-b border-[#1F1F24]">
            <span className="px-2.5 py-1 text-xs font-medium text-white border-b-2 border-[#22C55E]">
              Диалоги {unreadTotal > 0 && <span className="ml-1 px-1.5 py-0.5 rounded bg-[#13251B] text-[#22C55E] text-[10px]">{unreadTotal}</span>}
            </span>
            <button
              type="button"
              onClick={() => setViewMode("autoreply")}
              className="px-2.5 py-1 text-xs text-zinc-400 hover:text-white"
            >
              ⚡ Автоответчик ({autoReplyRules.length})
            </button>
          </div>
        </div>
        <div className="text-[11px] text-zinc-400">
          Непрочитанных: {unreadTotal}
        </div>
      </div>

      {/* 3-Column Pulse Chat Layout */}
      <div className="flex-1 flex gap-3 min-h-0">
        {/* Left Chat List */}
        <div className="w-72 shrink-0 bg-[#111114] border border-[#1F1F24] rounded-2xl flex flex-col overflow-hidden">
          <div className="p-3 border-b border-[#1F1F24] space-y-2">
            <div className="flex items-center gap-1.5">
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Покупатель или сообщение..."
                className="flex-1 bg-[#09090B] border border-[#23232A] rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-[#22C55E]"
              />
              <button
                type="button"
                onClick={() => syncAll(true)}
                className="px-2 py-1.5 rounded-lg bg-[#18181D] border border-[#27272E] text-xs text-zinc-300 hover:text-white"
              >
                ↻
              </button>
            </div>
            <div className="flex gap-1.5">
              <button
                type="button"
                onClick={() => setChatFilter("all")}
                className={`px-2.5 py-1 rounded-lg text-[11px] border ${
                  chatFilter === "all" ? "bg-[#18181D] border-[#2E2E38] text-white" : "border-transparent text-zinc-400"
                }`}
              >
                Все
              </button>
              <button
                type="button"
                onClick={() => setChatFilter("unread")}
                className={`px-2.5 py-1 rounded-lg text-[11px] border ${
                  chatFilter === "unread" ? "bg-[#18181D] border-[#2E2E38] text-white" : "border-transparent text-zinc-400"
                }`}
              >
                Непрочитанные ({unreadTotal})
              </button>
            </div>
          </div>

          <div className="flex-1 overflow-y-auto divide-y divide-[#1A1A20]">
            {filteredChats.length === 0 ? (
              <div className="p-4 text-xs text-zinc-500">Чатов пока нет.</div>
            ) : (
              filteredChats.map((ch) => {
                const isSelected = ch.chat_id === selectedChatId;
                return (
                  <button
                    key={ch.chat_id}
                    type="button"
                    onClick={() => setSelectedChatId(ch.chat_id)}
                    className={`w-full text-left px-3 py-2.5 transition flex items-center gap-2.5 border-l-2 ${
                      isSelected ? "bg-[#13251B]/50 border-[#22C55E]" : "border-transparent hover:bg-[#16161B]"
                    }`}
                  >
                    <div className="w-8 h-8 rounded-full bg-[#1C1C22] border border-[#2A2A32] flex items-center justify-center text-xs font-bold text-white shrink-0">
                      {(ch.name || "?")[0].toUpperCase()}
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-1.5">
                        <span className="text-xs font-semibold text-white truncate">{ch.name || `Чат #${ch.chat_id}`}</span>
                        {ch.unread ? (
                          <span className="w-2 h-2 rounded-full bg-[#22C55E] shrink-0" />
                        ) : (
                          <span className="text-[10px] text-zinc-500 shrink-0">{profile?.funpay_username || ""}</span>
                        )}
                      </div>
                      <div className="text-[11px] text-zinc-400 truncate mt-0.5">{ch.last_message || "—"}</div>
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </div>

        {/* Center Message Thread with Date Dividers & Timestamps */}
        <div className="flex-1 bg-[#111114] border border-[#1F1F24] rounded-2xl flex flex-col overflow-hidden min-w-0">
          {!activeChat ? (
            <div className="flex-1 flex items-center justify-center text-xs text-zinc-500">Выберите чат</div>
          ) : (
            <>
              <div className="px-4 py-3 border-b border-[#1F1F24] flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <div className="w-8 h-8 rounded-full bg-[#1C1C22] flex items-center justify-center text-xs font-bold text-white">
                    {(activeChat.name || "?")[0].toUpperCase()}
                  </div>
                  <div>
                    <div className="text-xs font-semibold text-white">{activeChat.name}</div>
                    <div className="text-[10px] text-zinc-500">
                      Аккаунт {profile?.funpay_username || "FunPay"} • #{activeChat.chat_id}
                    </div>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => window.electronAPI?.openExternal?.(`https://funpay.com/chat/?node=${activeChat.chat_id}`)}
                  className="px-2.5 py-1 rounded-lg bg-[#18181D] border border-[#27272E] text-[11px] text-zinc-300 hover:text-white"
                >
                  Открыть на FunPay ↗
                </button>
              </div>

              <div className="flex-1 overflow-y-auto p-4 space-y-2.5">
                {loadingMsgs ? (
                  <div className="text-xs text-zinc-500">Загрузка сообщений...</div>
                ) : messages.length === 0 ? (
                  <div className="text-xs text-zinc-500">Сообщений нет.</div>
                ) : (
                  messages.map((m, idx) => {
                    const prevLabel = idx > 0 ? messages[idx - 1].date_label : "";
                    const showDate = Boolean(m.date_label && m.date_label !== prevLabel);
                    const authorLow = String(m.author || "").toLowerCase();
                    const isSystem =
                      m.is_system ||
                      authorLow.includes("funpay") ||
                      authorLow === "система" ||
                      (!m.by_bot &&
                        /^(покупатель\s+\S+\s+(оплатил|подтвердил)|заказ\s+#[a-z0-9]+\s+(возвращён|отменён)|открыт\s+спор)/i.test(
                          String(m.text || "").trim()
                        ));
                    return (
                      <div key={m.id} className="space-y-2">
                        {showDate && (
                          <div className="flex justify-center my-2">
                            <span className="px-3 py-0.5 rounded-full bg-[#16161B] border border-[#23232A] text-[10px] text-zinc-400">
                              {m.date_label}
                            </span>
                          </div>
                        )}
                        {isSystem ? (
                          <div className="flex justify-center my-1.5">
                            <div className="max-w-[85%] rounded-xl px-3.5 py-2 bg-[#141824] border border-[#24304D] text-[11px] text-sky-200/90 text-center space-y-0.5">
                              <div className="flex items-center justify-center gap-1.5 text-[10px] font-semibold text-sky-400">
                                <span>🔔 FunPay · Оповещение</span>
                                {m.time && <span className="text-sky-400/70">· {m.time}</span>}
                              </div>
                              {m.text && <div className="whitespace-pre-wrap break-words leading-relaxed select-text cursor-text">{m.text}</div>}
                            </div>
                          </div>
                        ) : (
                          <div className={`flex ${m.by_bot ? "justify-end" : "justify-start"}`}>
                            <div
                              className={`max-w-[75%] rounded-2xl px-3.5 py-2 text-xs ${
                                m.by_bot
                                  ? "bg-[#13251B] border border-[#1F3D2B] text-zinc-100"
                                  : "bg-[#18181D] border border-[#23232A] text-zinc-200"
                              }`}
                            >
                              {m.image_link && <ChatImage url={m.image_link} />}
                              {m.text && <div className="whitespace-pre-wrap break-words select-text cursor-text">{m.text}</div>}
                              <div className="flex items-center justify-end gap-1.5 mt-1 text-[10px] text-zinc-400">
                                <span>{`${m.author} · ${m.time || ""}`}</span>
                                {m.by_bot && <span className="text-[#22C55E]">✓</span>}
                              </div>
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })
                )}
                <div ref={bottomRef} />
              </div>

              <form onSubmit={handleSend} className="p-3 border-t border-[#1F1F24] space-y-1">
                <div className="flex items-end gap-2">
                  <textarea
                    rows={1}
                    value={text}
                    onChange={(e) => {
                      setText(e.target.value);
                      e.target.style.height = "auto";
                      e.target.style.height = `${Math.min(e.target.scrollHeight, 140)}px`;
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && !e.shiftKey) {
                        e.preventDefault();
                        if (text.trim() && !sending) {
                          e.currentTarget.style.height = "auto";
                          handleSend(e);
                        }
                      }
                    }}
                    placeholder={`Написать как ${profile?.funpay_username || "продавец"}...`}
                    className="flex-1 bg-[#09090B] border border-[#23232A] rounded-xl px-3.5 py-2 text-xs text-white focus:outline-none focus:border-[#22C55E] resize-none overflow-y-auto max-h-[140px] leading-relaxed"
                  />
                  <button
                    type="submit"
                    disabled={sending || !text.trim()}
                    className="px-4 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 disabled:opacity-50 shrink-0"
                  >
                    ✈ Отправить
                  </button>
                </div>
                <div className="text-[10px] text-zinc-500">
                  Enter — отправить, Shift+Enter — новая строка. Сообщение уйдёт от аккаунта {profile?.funpay_username || "FunPay"}.
                </div>
              </form>
            </>
          )}
        </div>

        {/* Right Buyer Orders Sidebar (matching Pulse Image 2) */}
        <div className="w-64 shrink-0 bg-[#111114] border border-[#1F1F24] rounded-2xl p-3.5 flex flex-col overflow-y-auto">
          <div className="text-xs font-semibold text-white mb-3">🧾 Заказы диалога</div>
          {buyerOrders.length === 0 ? (
            <div className="text-[11px] text-zinc-500">В загруженной истории нет заказов для этого покупателя.</div>
          ) : (
            <div className="space-y-2">
              {buyerOrders.map((o) => (
                <div key={o.order_id} className="bg-[#0B0B0D] border border-[#1F1F24] rounded-xl p-2.5 space-y-1.5">
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="font-mono text-zinc-400">#{o.order_id}</span>
                    <span className="text-[#22C55E] font-semibold">{Number(o.price || 0).toFixed(2)} ₽</span>
                  </div>
                  <div className="text-[11px] text-zinc-200 line-clamp-2">{o.description}</div>
                  <div className="flex items-center justify-between text-[10px] text-zinc-500">
                    <span>{o.status}</span>
                    <button
                      type="button"
                      onClick={async () => {
                        const txt = window.prompt(`Выдать товар по #${o.order_id}:`);
                        if (txt) await deliverOrder(o.order_id, txt);
                      }}
                      className="text-[#22C55E] hover:underline"
                    >
                      Выдать
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

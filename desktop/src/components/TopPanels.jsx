import { useEffect, useMemo, useState } from "react";
import { fetchRemotePackageJson } from "../utils/updater";
import appPkg from "../../package.json";

const APP_VERSION = appPkg.version || "1.0.0";

function fmtTime(ts) {
  try {
    const d = new Date(ts);
    return d.toLocaleString("ru-RU", {
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return "";
  }
}

export function NotificationsPanel({ open, onClose, onNavigate, orders, chats, profile }) {
  const items = useMemo(() => {
    const list = [];

    (chats || [])
      .filter((c) => c.unread)
      .slice(0, 10)
      .forEach((c) =>
        list.push({
          id: `chat-${c.chat_id}`,
          icon: "💬",
          title: `Новое сообщение от ${c.name || "покупателя"}`,
          text: c.last_message || "",
          action: () => onNavigate?.("chats"),
        })
      );

    (orders || [])
      .filter((o) => ["paid", "pending", "open"].includes(String(o.status || "").toLowerCase()))
      .slice(0, 10)
      .forEach((o) =>
        list.push({
          id: `order-${o.order_id}`,
          icon: "📦",
          title: `Заказ #${o.order_id} ждёт выдачи`,
          text: o.description || "",
          action: () => onNavigate?.("orders"),
        })
      );

    if (!profile) {
      list.push({
        id: "no-account",
        icon: "🔑",
        title: "Аккаунт FunPay не подключён",
        text: "Добавьте golden_key, чтобы начать работу",
        action: () => onNavigate?.("accounts"),
      });
    }

    return list;
  }, [chats, orders, profile, onNavigate]);

  if (!open) return null;

  return (
    <div className="fixed sm:absolute right-3 sm:right-0 top-14 sm:top-auto sm:mt-2 w-[min(360px,calc(100vw-24px))] max-h-[70vh] overflow-y-auto bg-[#111114] border border-[#27272E] rounded-xl shadow-2xl z-50">
      <div className="px-4 py-3 border-b border-[#1F1F24] flex items-center justify-between sticky top-0 bg-[#111114]">
        <div className="text-sm font-semibold text-white">Уведомления</div>
        <button type="button" onClick={onClose} className="text-zinc-500 hover:text-white text-xs">
          ✕
        </button>
      </div>
      {items.length === 0 ? (
        <div className="px-4 py-8 text-center text-xs text-zinc-500">Новых уведомлений нет</div>
      ) : (
        <div className="divide-y divide-[#1A1A20]">
          {items.map((n) => (
            <button
              key={n.id}
              type="button"
              onClick={() => {
                n.action?.();
                onClose?.();
              }}
              className="w-full text-left px-4 py-3 hover:bg-[#16161A] transition flex gap-3"
            >
              <div className="text-base shrink-0">{n.icon}</div>
              <div className="min-w-0">
                <div className="text-xs font-medium text-white truncate">{n.title}</div>
                {n.text && <div className="text-[11px] text-zinc-400 truncate mt-0.5">{n.text}</div>}
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export default function NewsPanel({ open, onClose, onNavigate }) {
  const [items, setItems] = useState([]);
  const [active, setActive] = useState(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setLoading(true);
    fetchRemotePackageJson()
      .then((pkg) => {
        if (cancelled) return;
        const releases = Array.isArray(pkg?.releases) ? pkg.releases : [];
        let list = releases;
        if (!list.length && Array.isArray(pkg?.changelog) && pkg.changelog.length) {
          list = [
            {
              version: pkg.version || APP_VERSION,
              date: new Date().toISOString(),
              channel: "Stable",
              title: `Обновление Desktop и Worker v${pkg.version || APP_VERSION}`,
              changelog: pkg.changelog,
            },
          ];
        }
        setItems(list);
        setActive(list[0] || null);
      })
      .catch(() => setItems([]))
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open]);

  if (!open) return null;

  return (
    <div className="fixed sm:absolute right-3 sm:right-0 top-14 sm:top-auto sm:mt-2 w-[min(820px,calc(100vw-24px))] max-h-[78vh] bg-[#0B0B0D] border border-[#27272E] rounded-2xl shadow-2xl z-50 overflow-hidden flex flex-col md:flex-row">
      <div className="w-full md:w-[300px] max-h-[34vh] md:max-h-none shrink-0 border-b md:border-b-0 md:border-r border-[#1F1F24] overflow-y-auto">
        <div className="px-4 py-3 border-b border-[#1F1F24] flex items-center justify-between sticky top-0 bg-[#0B0B0D]">
          <div className="text-sm font-semibold text-white">Новости</div>
          <button type="button" onClick={onClose} className="text-zinc-500 hover:text-white text-xs">
            ✕
          </button>
        </div>
        {loading && <div className="p-4 text-xs text-zinc-500">Загрузка...</div>}
        {!loading && items.length === 0 && <div className="p-4 text-xs text-zinc-500">Новостей пока нет</div>}
        {items.map((r, i) => (
          <button
            key={`${r.version}-${i}`}
            type="button"
            onClick={() => setActive(r)}
            className={`w-full text-left px-4 py-3 border-b border-[#16161A] transition ${
              active?.version === r.version ? "bg-[#16161A]" : "hover:bg-[#121216]"
            }`}
          >
            <div className="flex gap-2">
              <div className="text-sm shrink-0">🚀</div>
              <div className="min-w-0">
                <div className="text-[11px] font-semibold text-white line-clamp-2">
                  {r.title || `Обновление v${r.version}`}
                </div>
                <div className="text-[10px] text-zinc-500 mt-0.5">
                  <span className="text-[#22C55E]">●</span> {r.channel || "Stable"}
                  {r.date ? ` · ${fmtTime(r.date)}` : ""}
                </div>
              </div>
            </div>
          </button>
        ))}
      </div>

      <div className="flex-1 overflow-y-auto p-6">
        {active ? (
          <div className="space-y-4">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="px-2 py-0.5 rounded-full text-[10px] bg-[#22C55E]/15 text-[#22C55E] border border-[#22C55E]/30">
                ● {active.channel || "Stable"}
              </span>
              <span className="text-[11px] text-zinc-400">{active.title || "Обновление"}</span>
              {active.date && <span className="text-[11px] text-zinc-500">· {fmtTime(active.date)}</span>}
            </div>
            <h3 className="text-xl font-bold text-white leading-snug">
              {active.heading || active.title || `Обновление v${active.version}`}
            </h3>
            {(active.changelog || []).length > 0 && (
              <ul className="space-y-2">
                {active.changelog.map((line, i) => (
                  <li key={i} className="text-[12px] text-zinc-300 flex gap-2">
                    <span className="text-[#22C55E] shrink-0">●</span>
                    <span>{line}</span>
                  </li>
                ))}
              </ul>
            )}
            <div className="pt-3 flex gap-2">
              <button
                type="button"
                onClick={() => {
                  onNavigate?.("settings");
                  onClose?.();
                }}
                className="px-3.5 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200"
              >
                Открыть настройки
              </button>
              <button
                type="button"
                onClick={onClose}
                className="px-3.5 py-1.5 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-zinc-300"
              >
                Далее
              </button>
            </div>
          </div>
        ) : (
          <div className="text-xs text-zinc-500">Выберите новость</div>
        )}
      </div>
    </div>
  );
}

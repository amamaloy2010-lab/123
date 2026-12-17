import { useMemo, useState } from "react";
import { startPlugin, stopPlugin } from "../api/workerApi";
import AutoRobuxView from "../components/plugins/AutoRobuxView";
import AutoResponderView from "../components/plugins/AutoResponderView";
import AutoTicketView from "../components/plugins/AutoTicketView";
import RentSteamView from "../components/plugins/RentSteamView";
import { usePulse } from "../context/PulseContext";

const CATEGORIES = [
  { id: "all", label: "Все задачи" },
  { id: "chat", label: "Чаты и поддержка" },
  { id: "delivery", label: "Выдача товаров" },
  { id: "rent", label: "Аренда" },
  { id: "lots", label: "Лоты и цены" },
  { id: "analytics", label: "Аналитика и торговля" },
];

const PLUGIN_META = {
  AutoResponder: {
    cat: "chat",
    icon: "💬",
    badge: "Чаты и команды",
    shortDesc: "Команды, ключевые слова и приветствия в чате",
    subtitle: "Умный автоответчик для чатов FunPay по документации Pulse",
    description:
      "Автоматические приветствия новых покупателей, триггеры по ключевым словам (4 режима поиска), пользовательские команды с префиксом (!help, !команды и свои) с аргументами, антиспам-кулдауны и шаблоны ответов на отзывы.",
    features: [
      { title: "⌨️ Пользовательские команды", desc: "Префикс (! или /), алиасы, автогенерация списка {commands} для !help и аргументы {args}." },
      { title: "🔑 Ключевые слова (4 режима)", desc: "Точное совпадение, содержит, начинается с и регулярные выражения (regex) + кулдаун." },
      { title: "👋 Приветствия с задержкой", desc: "Ответ первому сообщению с таймером задержки и защитой от дублей с Cardinal." },
      { title: "⭐ Ответы на отзывы и переменные", desc: "Шаблоны 1★–5★ и подстановки {buyer_name}, {time}, {date}, {rating}." },
    ],
  },
  "AutoRobux API": {
    cat: "delivery",
    icon: "🎮",
    badge: "Автовыдача",
    shortDesc: "Автовыдача Robux через GamePass и RBXCRATE",
    subtitle: "Автоматическая выдача Robux через RBXCRATE (GamePass)",
    description:
      "Принимает оплаченные заказы на робуксы, проверяет ник и Place ID/GamePass, подбирает минимальный курс по мульти-мерчантам и контролирует выдачу.",
    features: [
      { title: "🎮 Диалог в чате", desc: "Запрос ника, плейса и подтверждения + поддержка ссылок на GamePass." },
      { title: "📊 Мульти-мерчанты", desc: "Перебор ключей RBXCRATE от самого дешёвого курса до порога." },
    ],
  },
  AutoTicket: {
    cat: "chat",
    icon: "🎫",
    badge: "Поддержка • Тикеты",
    shortDesc: "Автоматические тикеты в поддержку по просроченным заказам (>24ч)",
    subtitle: "Автоматическое создание обращений в support.funpay.com по зависшим заказам",
    description:
      "Находит оплаченные заказы старше 24 часов, которые покупатель забыл подтвердить, и автоматически (или вручную) отправляет тикет в поддержку FunPay с прокси, защитой от дублей и уведомлениями в Telegram.",
    features: [
      { title: "📦 Поиск зависших заказов", desc: "Автоматический сбор неодобренных сделок старше заданного порога (от 24ч)." },
      { title: "🛡️ Антидубль и исключения", desc: "Кулдаун на уже отправленные заказы + фильтр по категориям и ключевым словам." },
      { title: "🎫 Работает через прокси и SSO", desc: "Вход в support.funpay.com по golden_key и автоматическая подача до 100 заказов в тикете." },
      { title: "📜 История и ручной режим", desc: "Журнал отправленных тикетов со ссылками и ручная отправка выбранных заказов." },
    ],
  },
  RentSteam: {
    cat: "rent",
    icon: "🔑",
    badge: "Steam • Аренда",
    shortDesc: "Аренда Steam-аккаунтов: группы лотов и Steam Guard",
    subtitle: "Сдача собственных Steam-аккаунтов в аренду на FunPay",
    description:
      "Сдаёт собственные Steam-аккаунты в аренду: выдаёт реквизиты и коды Steam Guard (.maFile), учитывает время и продления, поддерживает несколько аккаунтов у покупателя и возвращает аккаунт в продажу после проверки.",
    features: [
      { title: "📦 Группы лотов", desc: "Привязка лотов FunPay к тарифам со сроком аренды, лимитом кодов и авто-скрытием при 0 свободных." },
      { title: "🔐 Steam Guard из .maFile", desc: "Покупатель запрашивает код в любой момент до конца срока командой !код (или !код 1 / !код логин)." },
      { title: "⏱ Таймеры и продления", desc: "Напоминание до окончания срока, автопродление повторным заказом и контроль возвратов." },
      { title: "🔓 Возврат в продажу", desc: "После аренды статус «Нужна проверка доступа», генератор нового пароля и возврат в 1 клик." },
    ],
  },
  steam_rental: {
    cat: "rent",
    icon: "🔑",
    badge: "Аренда",
    shortDesc: "Автоответы в чатах по аренде Steam",
    subtitle: "Базовый модуль автоответа для аренды Steam",
    description: "Реагирует на запросы аренды в чатах FunPay и отправляет ссылку покупателю.",
    features: [],
  },
};

function getPluginMeta(p) {
  const m = PLUGIN_META[p?.name] || {};
  const rawCat = String(p?.category || m.cat || "delivery").toLowerCase();
  const cat = rawCat === "messaging" ? "chat" : rawCat;
  const fullDesc = p?.description || m.description || "Модуль автоматизации FunPay Target";
  return {
    cat,
    icon: m.icon || "🔌",
    badge: m.badge || "",
    shortDesc: m.shortDesc || (fullDesc.length > 64 ? `${fullDesc.slice(0, 61)}…` : fullDesc),
    subtitle: m.subtitle || p?.description || "Модуль автоматизации FunPay Target",
    description: fullDesc,
    features: m.features || [],
  };
}

export default function PluginsPage({ workspaceMode = "target", onSelectAccountMode }) {
  const { plugins, setPlugins, syncAll, profile } = usePulse();
  const [busyName, setBusyName] = useState("");
  const [tabMode, setTabMode] = useState("catalog");
  const [category, setCategory] = useState("all");
  const [query, setQuery] = useState("");
  const [selectedName, setSelectedName] = useState("");
  const [openedPlugin, setOpenedPlugin] = useState(null);
  const [targetConfigPlugin, setTargetConfigPlugin] = useState(null);
  const [targetSubTab, setTargetSubTab] = useState("overview");
  const [pickedAccount, setPickedAccount] = useState(false);

  const toggle = async (p) => {
    if (busyName === p.name) return;
    const running = Boolean(p.running || p.enabled || p.status === "running");
    setBusyName(p.name);
    try {
      const res = running ? await stopPlugin(p.name) : await startPlugin(p.name);
      const isNowRunning = res?.status ? res.status === "running" : !running;
      setPlugins((prev) => {
        const next = prev.map((item) =>
          item.name === p.name
            ? { ...item, running: isNowRunning, enabled: isNowRunning, status: isNowRunning ? "running" : "stopped" }
            : item
        );
        try {
          localStorage.setItem("cache_fp_plugins", JSON.stringify(next));
        } catch {}
        return next;
      });
    } finally {
      setBusyName("");
    }
  };

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return plugins.filter((p) => {
      if (tabMode === "custom" && !p.custom) return false;
      const meta = getPluginMeta(p);
      if (category !== "all" && meta.cat !== category) return false;
      if (q) {
        const hay = `${p.name} ${meta.description} ${meta.subtitle} ${meta.badge}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [plugins, tabMode, category, query]);

  const selected = useMemo(() => {
    if (!filtered.length) return null;
    return filtered.find((p) => p.name === selectedName) || filtered[0];
  }, [filtered, selectedName]);

  // Плагины, у которых есть собственный экран настроек (только внутри вкладки аккаунта FunPay)
  if (workspaceMode === "funpay" && openedPlugin?.name === "AutoResponder") {
    const p = openedPlugin;
    if (openedPlugin && openedPlugin.name === "AutoTicket") {
    return (
      <AutoTicketView
        plugin={openedPlugin}
        onBack={() => setOpenedPlugin(null)}
        onPluginToggled={(nextRunning) =>
          setPlugins((prev) =>
            prev.map((item) =>
              item.name === "AutoTicket"
                ? { ...item, running: nextRunning, enabled: nextRunning, status: nextRunning ? "running" : "stopped" }
                : item
            )
          )
        }
      />
    );
  }

  return (
      <AutoResponderView
        plugin={p}
        onBack={() => {
          setTargetConfigPlugin(null);
          setOpenedPlugin(null);
        }}
        onToggleStart={async () => {
          try {
            await startPlugin("AutoResponder");
            setPlugins((prev) =>
              prev.map((item) =>
                item.name === "AutoResponder"
                  ? { ...item, running: true, enabled: true, status: "running" }
                  : item
              )
            );
          } catch {
            /* ignore */
          }
        }}
        onToggleStop={async () => {
          try {
            await stopPlugin("AutoResponder");
            setPlugins((prev) =>
              prev.map((item) =>
                item.name === "AutoResponder"
                  ? { ...item, running: false, enabled: false, status: "stopped" }
                  : item
              )
            );
          } catch {
            /* ignore */
          }
        }}
      />
    );
  }

  if (workspaceMode === "target" && targetConfigPlugin) {
    const openAccountPlugin = async () => {
      const p = targetConfigPlugin;
      const isRun = Boolean(p.running || p.enabled || p.status === "running");
      if (!isRun) {
        try {
          const res = await startPlugin(p.name);
          const nowRun = res?.status ? res.status === "running" : true;
          setPlugins((prev) => {
            const next = prev.map((item) =>
              item.name === p.name
                ? { ...item, running: nowRun, enabled: nowRun, status: nowRun ? "running" : "stopped" }
                : item
            );
            try {
              localStorage.setItem("cache_fp_plugins", JSON.stringify(next));
            } catch {}
            return next;
          });
        } catch {}
      }
      setTargetConfigPlugin(null);
      setTargetSubTab("overview");
      setPickedAccount(false);
      onSelectAccountMode?.();
      setOpenedPlugin(p);
    };

    if (openedPlugin && openedPlugin.name === "AutoTicket") {
    return (
      <AutoTicketView
        plugin={openedPlugin}
        onBack={() => setOpenedPlugin(null)}
        onPluginToggled={(nextRunning) =>
          setPlugins((prev) =>
            prev.map((item) =>
              item.name === "AutoTicket"
                ? { ...item, running: nextRunning, enabled: nextRunning, status: nextRunning ? "running" : "stopped" }
                : item
            )
          )
        }
      />
    );
  }

  return (
      <div className="space-y-4">
        <button
          type="button"
          onClick={() => {
            setTargetConfigPlugin(null);
            setTargetSubTab("overview");
            setPickedAccount(false);
          }}
          className="text-xs text-zinc-400 hover:text-white transition"
        >
          ← Все плагины
        </button>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-[#18181B] border border-[#27272A] flex items-center justify-center text-lg">
              {targetConfigPlugin.name === "AutoRobux API" ? "🎮" : targetConfigPlugin.name === "AutoResponder" ? "💬" : targetConfigPlugin.name === "AutoTicket" ? "🎫" : targetConfigPlugin.name === "RentSteam" ? "🔑" : "🔌"}
            </div>
            <div>
              <h1 className="text-lg font-bold text-white">{targetConfigPlugin.name}</h1>
              <p className="text-xs text-zinc-400">{targetConfigPlugin.description || "Модуль автоматизации FunPay Target"}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={openAccountPlugin}
            className="px-3.5 py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-xs font-medium text-white hover:border-[#22C55E]/50 transition"
          >
            Отдельные настройки FunPay ↗
          </button>
        </div>

        <div className="flex items-center gap-4 border-b border-[#1F1F24] text-xs">
          <button
            type="button"
            onClick={() => setTargetSubTab("overview")}
            className={`pb-2.5 font-medium border-b-2 transition ${
              targetSubTab === "overview" ? "border-[#22C55E] text-white" : "border-transparent text-zinc-400 hover:text-zinc-200"
            }`}
          >
            Обзор
          </button>
          <button
            type="button"
            onClick={() => setTargetSubTab("accounts")}
            className={`pb-2.5 font-medium border-b-2 transition flex items-center gap-1.5 ${
              targetSubTab === "accounts" ? "border-[#22C55E] text-white" : "border-transparent text-zinc-400 hover:text-zinc-200"
            }`}
          >
            <span>Аккаунты</span>
            <span className="px-1.5 py-0.5 rounded bg-[#18181B] text-[10px] text-zinc-300">{profile ? 1 : 0}</span>
          </button>
        </div>

        {targetSubTab === "overview" && (
          <div className="bg-[#111114] border border-[#1E2E24] rounded-2xl p-6 space-y-4">
            <div className="text-[11px] text-zinc-400">Инструменты FunPay • {getPluginMeta(targetConfigPlugin).badge || "Модуль"}</div>
            <h2 className="text-xl font-bold text-white">{targetConfigPlugin.name}</h2>
            <p className="text-xs text-zinc-300 max-w-2xl leading-relaxed">
              {getPluginMeta(targetConfigPlugin).description}
            </p>
            {getPluginMeta(targetConfigPlugin).features.length > 0 && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pt-1">
                {getPluginMeta(targetConfigPlugin).features.map((f) => (
                  <div key={f.title} className="rounded-xl bg-[#0C0C0E] border border-[#1F1F24] p-3">
                    <div className="text-xs font-semibold text-white">{f.title}</div>
                    <div className="text-[11px] text-zinc-400 mt-0.5 leading-relaxed">{f.desc}</div>
                  </div>
                ))}
              </div>
            )}
            <button
              type="button"
              onClick={() => setTargetSubTab("accounts")}
              className="px-4 py-2.5 rounded-xl bg-white text-black text-xs font-semibold hover:bg-zinc-200 transition"
            >
              Выбрать аккаунт →
            </button>
          </div>
        )}

        {targetSubTab === "accounts" && (
          <div className="space-y-4">
            <div>
              <div className="text-[11px] text-zinc-500">Отдельные настройки</div>
              <h3 className="text-base font-bold text-white mt-0.5">Выберите аккаунт</h3>
              <p className="text-xs text-zinc-400">
                Выбор здесь открывает настройки аккаунта. Параметры плагина сохраняются при переключении.
              </p>
            </div>

            {!profile ? (
              <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-6 text-xs text-zinc-400">
                Нет привязанных аккаунтов FunPay. Добавьте аккаунт в разделе «Аккаунты».
              </div>
            ) : (
              <div
                onClick={() => setPickedAccount(true)}
                className={`cursor-pointer max-w-md rounded-2xl border p-4 flex items-center justify-between transition bg-[#111114] ${
                  pickedAccount ? "border-[#22C55E] bg-[#121A15]" : "border-[#1F1F24] hover:border-[#2E2E38]"
                }`}
              >
                <div className="flex items-center gap-3">
                  {profile.avatar_url ? (
                    <img src={profile.avatar_url} alt="" className="w-9 h-9 rounded-lg object-cover" />
                  ) : (
                    <div className="w-9 h-9 rounded-lg bg-[#18181B] flex items-center justify-center text-sm font-bold text-white">
                      F
                    </div>
                  )}
                  <div>
                    <div className="text-xs font-semibold text-white">{profile.funpay_username || "FunPay"}</div>
                    <div className="text-[11px] text-zinc-400">FunPay</div>
                  </div>
                </div>
                <span className="text-xs text-zinc-300">{pickedAccount ? "Выбран ›" : "Настроить ›"}</span>
              </div>
            )}

            {pickedAccount && profile && (
              <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-6 text-center space-y-3">
                <div className="text-xs font-semibold text-white">Настройки FunPay</div>
                <p className="text-[11px] text-zinc-400">
                  Настройки аккаунта <b className="text-zinc-200">{profile.funpay_username}</b> и включение плагина доступны на отдельной странице.
                </p>
                <button
                  type="button"
                  onClick={openAccountPlugin}
                  className="px-4 py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-xs font-semibold text-white hover:border-[#22C55E]/50 transition"
                >
                  Открыть настройки FunPay ↗
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    );
  }

  if (openedPlugin && (openedPlugin.name === "RentSteam" || openedPlugin.name === "steam_rental")) {
    if (openedPlugin && openedPlugin.name === "AutoTicket") {
    return (
      <AutoTicketView
        plugin={openedPlugin}
        onBack={() => setOpenedPlugin(null)}
        onPluginToggled={(nextRunning) =>
          setPlugins((prev) =>
            prev.map((item) =>
              item.name === "AutoTicket"
                ? { ...item, running: nextRunning, enabled: nextRunning, status: nextRunning ? "running" : "stopped" }
                : item
            )
          )
        }
      />
    );
  }

  return (
      <RentSteamView
        plugin={openedPlugin}
        onBack={() => setOpenedPlugin(null)}
        onPluginToggled={(nextRunning) =>
          setPlugins((prev) =>
            prev.map((item) =>
              item.name === openedPlugin.name
                ? { ...item, running: nextRunning, enabled: nextRunning, status: nextRunning ? "running" : "stopped" }
                : item
            )
          )
        }
      />
    );
  }

  if (openedPlugin && openedPlugin.name === "AutoRobux API") {
    if (openedPlugin && openedPlugin.name === "AutoTicket") {
    return (
      <AutoTicketView
        plugin={openedPlugin}
        onBack={() => setOpenedPlugin(null)}
        onPluginToggled={(nextRunning) =>
          setPlugins((prev) =>
            prev.map((item) =>
              item.name === "AutoTicket"
                ? { ...item, running: nextRunning, enabled: nextRunning, status: nextRunning ? "running" : "stopped" }
                : item
            )
          )
        }
      />
    );
  }

  return (
      <AutoRobuxView
        plugin={openedPlugin}
        onBack={() => setOpenedPlugin(null)}
        onPluginToggled={(nextRunning) =>
          setPlugins((prev) =>
            prev.map((item) =>
              item.name === openedPlugin.name
                ? { ...item, running: nextRunning, enabled: nextRunning, status: nextRunning ? "running" : "stopped" }
                : item
            )
          )
        }
      />
    );
  }

  if (openedPlugin && openedPlugin.name === "AutoResponder") {
    if (openedPlugin && openedPlugin.name === "AutoTicket") {
    return (
      <AutoTicketView
        plugin={openedPlugin}
        onBack={() => setOpenedPlugin(null)}
        onPluginToggled={(nextRunning) =>
          setPlugins((prev) =>
            prev.map((item) =>
              item.name === "AutoTicket"
                ? { ...item, running: nextRunning, enabled: nextRunning, status: nextRunning ? "running" : "stopped" }
                : item
            )
          )
        }
      />
    );
  }

  return (
      <AutoResponderView
        plugin={openedPlugin}
        onBack={() => setOpenedPlugin(null)}
        onPluginToggled={(nextRunning) =>
          setPlugins((prev) =>
            prev.map((item) =>
              item.name === "AutoResponder"
                ? { ...item, running: nextRunning, enabled: nextRunning, status: nextRunning ? "running" : "stopped" }
                : item
            )
          )
        }
        onToggleStart={async () => {
          try {
            await startPlugin("AutoResponder");
            setPlugins((prev) =>
              prev.map((item) =>
                item.name === "AutoResponder"
                  ? { ...item, running: true, enabled: true, status: "running" }
                  : item
              )
            );
          } catch {
            /* ignore */
          }
        }}
        onToggleStop={async () => {
          try {
            await stopPlugin("AutoResponder");
            setPlugins((prev) =>
              prev.map((item) =>
                item.name === "AutoResponder"
                  ? { ...item, running: false, enabled: false, status: "stopped" }
                  : item
              )
            );
          } catch {
            /* ignore */
          }
        }}
      />
    );
  }

  if (openedPlugin && openedPlugin.name === "AutoTicket") {
    return (
      <AutoTicketView
        plugin={openedPlugin}
        onBack={() => setOpenedPlugin(null)}
        onPluginToggled={(nextRunning) =>
          setPlugins((prev) =>
            prev.map((item) =>
              item.name === "AutoTicket"
                ? { ...item, running: nextRunning, enabled: nextRunning, status: nextRunning ? "running" : "stopped" }
                : item
            )
          )
        }
      />
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">Общие плагины</h1>
          <p className="text-xs text-zinc-400 mt-0.5">
            Модули автоматизации FunPay Target: автовыдача, чаты, аренда и управление лотами.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="flex items-center bg-[#111114] border border-[#1F1F24] rounded-xl p-1">
            <button
              type="button"
              onClick={() => setTabMode("catalog")}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                tabMode === "catalog" ? "bg-[#18181B] text-white border border-[#27272A]" : "text-zinc-400"
              }`}
            >
              Каталог
            </button>
            <button
              type="button"
              onClick={() => setTabMode("custom")}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                tabMode === "custom" ? "bg-[#18181B] text-white border border-[#27272A]" : "text-zinc-400"
              }`}
            >
              Свои плагины
            </button>
          </div>
          <button
            type="button"
            onClick={() => syncAll?.(true)}
            className="px-3 py-2 rounded-xl bg-[#111114] border border-[#1F1F24] text-xs text-zinc-200 hover:border-zinc-500 transition"
          >
            🔄 Обновить
          </button>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="🔍 Название или задача"
          className="w-full sm:w-80 bg-[#111114] border border-[#1F1F24] focus:border-[#22C55E]/50 rounded-xl px-3.5 py-2 text-xs text-white placeholder-zinc-500 outline-none"
        />
        <span className="text-xs text-zinc-500">{filtered.length} плагинов</span>
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        {CATEGORIES.map((c) => (
          <button
            key={c.id}
            type="button"
            onClick={() => setCategory(c.id)}
            className={`px-3 py-1.5 rounded-xl text-xs font-medium transition border ${
              category === c.id
                ? "bg-[#22C55E]/15 text-[#22C55E] border-[#22C55E]/35"
                : "bg-[#111114] text-zinc-400 border-[#1F1F24] hover:text-zinc-200"
            }`}
          >
            {c.label}
          </button>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
        <div className="lg:col-span-8">
          {filtered.length === 0 ? (
            <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-8 text-center text-xs text-zinc-500">
              Плагины не найдены. Подключите или загрузите модули в папку воркера.
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 2xl:grid-cols-3 gap-3">
              {filtered.map((p) => {
                const active = Boolean(p.running || p.enabled || p.status === "running");
                const isSelected = selected?.name === p.name;
                const meta = getPluginMeta(p);
                if (openedPlugin && openedPlugin.name === "AutoTicket") {
    return (
      <AutoTicketView
        plugin={openedPlugin}
        onBack={() => setOpenedPlugin(null)}
        onPluginToggled={(nextRunning) =>
          setPlugins((prev) =>
            prev.map((item) =>
              item.name === "AutoTicket"
                ? { ...item, running: nextRunning, enabled: nextRunning, status: nextRunning ? "running" : "stopped" }
                : item
            )
          )
        }
      />
    );
  }

  return (
                  <div
                    key={p.name}
                    onClick={() => setSelectedName(p.name)}
                    className={`cursor-pointer rounded-2xl border p-4 h-full flex flex-col justify-between gap-3 transition bg-[#111114] ${
                      isSelected ? "border-[#22C55E]/60 bg-[#121A15]" : "border-[#1F1F24] hover:border-[#2E2E38]"
                    }`}
                  >
                    <div className="space-y-2.5">
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-center gap-2.5 min-w-0">
                          <div
                            className={`w-9 h-9 rounded-xl border flex items-center justify-center text-base shrink-0 ${
                              p.name === "AutoResponder"
                                ? "bg-gradient-to-br from-cyan-500/20 to-violet-500/25 border-cyan-400/35 shadow-[0_0_16px_-6px_rgba(34,211,238,0.6)]"
                                : p.name === "RentSteam" || p.name === "steam_rental"
                                ? "bg-gradient-to-br from-sky-500/20 to-indigo-500/25 border-sky-400/35 shadow-[0_0_16px_-6px_rgba(56,189,248,0.5)]"
                                : p.name === "AutoRobux API"
                                ? "bg-gradient-to-br from-blue-500/20 to-indigo-500/25 border-blue-400/35"
                                : "bg-[#18181B] border-[#27272A]"
                            }`}
                          >
                            {p.name === "AutoRobux API" ? (
                              <svg viewBox="0 0 24 24" className="w-4 h-4 fill-white">
                                <path d="M5.164 0L.16 18.928L18.836 24L23.84 5.072L5.164 0ZM14.057 14.375L9.625 13.18L10.82 8.748L15.252 9.943L14.057 14.375Z" />
                              </svg>
                            ) : (
                              meta.icon
                            )}
                          </div>
                          <div className="min-w-0">
                            <div className="text-sm font-semibold text-white truncate">{p.name}</div>
                            {meta.badge && (
                              <div className="text-[10px] text-cyan-300/80 truncate">{meta.badge}</div>
                            )}
                          </div>
                        </div>
                        {workspaceMode === "funpay" && (
                          <button
                            type="button"
                            disabled={busyName === p.name}
                            onClick={(e) => {
                              e.stopPropagation();
                              toggle(p);
                            }}
                            className={`w-9 h-5 rounded-full transition-colors duration-300 ease-out relative shrink-0 ${
                              active ? "bg-[#22C55E]" : "bg-[#27272A]"
                            } ${busyName === p.name ? "opacity-50 cursor-wait" : ""}`}
                          >
                            <span
                              className={`absolute top-0.5 left-0.5 w-4 h-4 rounded-full bg-white transition-transform duration-300 ease-out ${
                                active ? "translate-x-4" : "translate-x-0"
                              }`}
                            />
                          </button>
                        )}
                      </div>
                      <p className="text-[11px] text-zinc-400 line-clamp-2 leading-relaxed min-h-[34px]">
                        {meta.shortDesc}
                      </p>
                    </div>

                    <div className="flex items-center justify-between gap-2 pt-2.5 border-t border-[#1A1A20]">
                      <div className="flex items-center gap-1.5 min-w-0 text-[11px]">
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-[#22C55E]/10 text-[#22C55E] border border-[#22C55E]/25 shrink-0 whitespace-nowrap">
                          {p.access || "Бесплатно"}
                        </span>
                        {workspaceMode === "funpay" && (
                          <span className={`inline-flex items-center gap-1 whitespace-nowrap truncate ${active ? "text-[#22C55E]" : "text-zinc-400"}`}>
                            <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${active ? "bg-[#22C55E]" : "bg-zinc-500"}`} />
                            {active ? "Вкл" : "Выкл"}
                          </span>
                        )}
                      </div>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          if (workspaceMode === "target") {
                            setTargetConfigPlugin(p);
                            setTargetSubTab("overview");
                            setPickedAccount(false);
                          } else if (p.name === "AutoRobux API" || p.name === "AutoResponder" || p.name === "AutoTicket" || p.name === "RentSteam" || p.name === "steam_rental") {
                            setOpenedPlugin(p);
                          } else {
                            setSelectedName(p.name);
                          }
                        }}
                        className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] font-medium text-white hover:border-[#22C55E]/50 transition shrink-0 whitespace-nowrap"
                      >
                        Настроить
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <div className="lg:col-span-4 bg-[#111114] border border-[#1F1F24] rounded-2xl p-4 space-y-4">
          {!selected ? (
            <div className="py-10 text-center text-xs text-zinc-500">
              Выберите плагин слева для просмотра деталей и управления
            </div>
          ) : (
            <>
              <div className="flex items-center gap-3">
                <div
                  className={`w-11 h-11 rounded-xl border flex items-center justify-center text-lg shrink-0 ${
                    selected.name === "AutoResponder"
                      ? "bg-gradient-to-br from-cyan-500/20 to-violet-500/25 border-cyan-400/35"
                      : selected.name === "RentSteam" || selected.name === "steam_rental"
                      ? "bg-gradient-to-br from-sky-500/20 to-indigo-500/25 border-sky-400/35"
                      : "bg-[#18181B] border-[#27272A]"
                  }`}
                >
                  {getPluginMeta(selected).icon}
                </div>
                <div className="min-w-0">
                  <h3 className="text-sm font-bold text-white truncate">{selected.name}</h3>
                  <p className="text-[11px] text-zinc-400">
                    v{selected.version || "1.0.0"} {getPluginMeta(selected).badge ? `• ${getPluginMeta(selected).badge}` : ""}
                  </p>
                </div>
              </div>

              <p className="text-xs text-zinc-300 leading-relaxed">
                {getPluginMeta(selected).description}
              </p>

              {getPluginMeta(selected).features.length > 0 && (
                <div className="space-y-1.5">
                  <div className="text-[10px] uppercase tracking-wider text-zinc-500 font-semibold">
                    Возможности плагина
                  </div>
                  {getPluginMeta(selected).features.map((f) => (
                    <div key={f.title} className="rounded-xl bg-[#0C0C0E] border border-[#1F1F24] px-3 py-2">
                      <div className="text-[11px] font-semibold text-white">{f.title}</div>
                      <div className="text-[10px] text-zinc-400 mt-0.5">{f.desc}</div>
                    </div>
                  ))}
                </div>
              )}

              <div className="bg-[#18181B] border border-[#27272A] rounded-xl p-3 space-y-2 text-xs">
                <div className="flex items-center justify-between">
                  <span className="text-zinc-400">Доступ</span>
                  <span className="px-2 py-0.5 rounded-full text-[10px] bg-[#22C55E]/10 text-[#22C55E] border border-[#22C55E]/25">
                    {selected.access || "Бесплатно"}
                  </span>
                </div>
                {workspaceMode === "funpay" && (
                  <div className="flex items-center justify-between">
                    <span className="text-zinc-400">Состояние</span>
                    <span className={selected.running || selected.enabled || selected.status === "running" ? "text-[#22C55E]" : "text-zinc-400"}>
                      • {selected.running || selected.enabled || selected.status === "running" ? "Подключён" : "Выключен"}
                    </span>
                  </div>
                )}
              </div>

              {workspaceMode === "target" ? (
                <div className="space-y-2.5">
                  <div className="rounded-xl bg-[#18181B] border border-[#27272A] p-3 text-[11px] text-zinc-400">
                    В общей панели Target плагины не включаются. Перейдите во вкладку аккаунта{" "}
                    <b className="text-zinc-200">{profile?.funpay_username || "FunPay"}</b>, чтобы включить и настроить плагин.
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setTargetConfigPlugin(selected);
                      setTargetSubTab("accounts");
                      setPickedAccount(false);
                    }}
                    className="w-full py-2.5 rounded-xl text-xs font-semibold bg-white text-black hover:bg-zinc-200 transition"
                  >
                    Выбрать аккаунт ({profile?.funpay_username || "FunPay"}) →
                  </button>
                </div>
              ) : selected.name === "AutoRobux API" || selected.name === "AutoResponder" || selected.name === "AutoTicket" || selected.name === "RentSteam" || selected.name === "steam_rental" ? (
                <button
                  type="button"
                  onClick={() => setOpenedPlugin(selected)}
                  className="w-full py-2.5 rounded-xl text-xs font-semibold bg-white text-black hover:bg-zinc-200 transition"
                >
                  Открыть настройки плагина ↗
                </button>
              ) : (
                <button
                  type="button"
                  disabled={busyName === selected.name}
                  onClick={() => toggle(selected)}
                  className={`w-full py-2.5 rounded-xl text-xs font-semibold transition ${
                    selected.running || selected.enabled || selected.status === "running"
                      ? "bg-[#18181B] border border-[#27272A] text-white hover:border-red-500/50"
                      : "bg-white text-black hover:bg-zinc-200"
                  }`}
                >
                  {selected.running || selected.enabled || selected.status === "running" ? "Остановить плагин" : "Запустить плагин"}
                </button>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}

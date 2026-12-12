import { useMemo, useState } from "react";
import { startPlugin, stopPlugin } from "../api/workerApi";
import AutoRobuxView from "../components/plugins/AutoRobuxView";
import AutoResponderView from "../components/plugins/AutoResponderView";
import { usePulse } from "../context/PulseContext";

const CATEGORIES = [
  { id: "all", label: "Все задачи" },
  { id: "chat", label: "Чаты и поддержка" },
  { id: "delivery", label: "Выдача товаров" },
  { id: "rent", label: "Аренда" },
  { id: "lots", label: "Лоты и цены" },
  { id: "analytics", label: "Аналитика и торговля" },
];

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
      const defaultCat = p.name === "AutoRobux API" ? "delivery" : "delivery";
      if (category !== "all" && (p.category || defaultCat) !== category) return false;
      if (q) {
        const hay = `${p.name} ${p.description || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [plugins, tabMode, category, query]);

  const selected = useMemo(() => {
    if (!filtered.length) return null;
    return filtered.find((p) => p.name === selectedName) || filtered[0];
  }, [filtered, selectedName]);

  // Плагины, у которых есть собственный экран настроек
  if (
    (workspaceMode === "target" && targetConfigPlugin?.name === "AutoResponder") ||
    (workspaceMode === "funpay" && openedPlugin?.name === "AutoResponder")
  ) {
    const p = targetConfigPlugin || openedPlugin;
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
              {targetConfigPlugin.name === "AutoRobux API" ? "🎮" : targetConfigPlugin.name === "AutoResponder" ? "💬" : "🔌"}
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
            <div className="text-[11px] text-zinc-400">Инструменты FunPay</div>
            <h2 className="text-xl font-bold text-white">Параметры плагина</h2>
            <p className="text-xs text-zinc-400 max-w-xl">
              На отдельной странице доступны инструменты FunPay. Настройки отдельных аккаунтов задаются в разделе «Аккаунты».
            </p>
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

  if (openedPlugin && openedPlugin.name === "AutoRobux API") {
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
    return (
      <AutoResponderView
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
            <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-3">
              {filtered.map((p) => {
                const active = Boolean(p.running || p.enabled || p.status === "running");
                const isSelected = selected?.name === p.name;
                return (
                  <div
                    key={p.name}
                    onClick={() => setSelectedName(p.name)}
                    className={`cursor-pointer rounded-2xl border p-4 flex flex-col justify-between gap-4 transition bg-[#111114] ${
                      isSelected ? "border-[#22C55E]/60 bg-[#121A15]" : "border-[#1F1F24] hover:border-[#2E2E38]"
                    }`}
                  >
                    <div className="space-y-2">
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-center gap-2.5 min-w-0">
                          <div className="w-8 h-8 rounded-xl bg-[#18181B] border border-[#27272A] flex items-center justify-center text-sm shrink-0">
                            {p.name === "AutoRobux API" ? (
                              <svg viewBox="0 0 24 24" className="w-4 h-4 fill-white">
                                <path d="M5.164 0L.16 18.928L18.836 24L23.84 5.072L5.164 0ZM14.057 14.375L9.625 13.18L10.82 8.748L15.252 9.943L14.057 14.375Z" />
                              </svg>
                            ) : (
                              "🔌"
                            )}
                          </div>
                          <div className="text-sm font-semibold text-white truncate">{p.name}</div>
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
                      <p className="text-[11px] text-zinc-400 line-clamp-2">
                        {p.description || "Модуль автоматизации FunPay Target"}
                      </p>
                    </div>

                    <div className="flex items-center justify-between pt-2 border-t border-[#1A1A20]">
                      <div className="flex items-center gap-1.5 text-[11px]">
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-[#22C55E]/10 text-[#22C55E] border border-[#22C55E]/25">
                          {p.name === "AutoRobux API" ? "PRO" : "Бесплатно"}
                        </span>
                        <span className={active ? "text-[#22C55E]" : "text-zinc-400"}>
                          • {active ? "Подключён" : "Выключен"}
                        </span>
                      </div>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          if (workspaceMode === "target") {
                            setTargetConfigPlugin(p);
                            setTargetSubTab("overview");
                            setPickedAccount(false);
                          } else if (p.name === "AutoRobux API" || p.name === "AutoResponder") {
                            setOpenedPlugin(p);
                          } else {
                            setSelected(p);
                          }
                        }}
                        className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] font-medium text-white hover:border-[#22C55E]/50 transition"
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
                <div className="w-10 h-10 rounded-xl bg-[#18181B] border border-[#27272A] flex items-center justify-center text-lg">
                  {selected.name === "AutoRobux API" ? "🎮" : "🔌"}
                </div>
                <div className="min-w-0">
                  <h3 className="text-sm font-bold text-white truncate">{selected.name}</h3>
                  <p className="text-[11px] text-zinc-400">v{selected.version || "1.0.0"}</p>
                </div>
              </div>

              <p className="text-xs text-zinc-300 leading-relaxed">
                {selected.description || "Модуль автоматизации FunPay Target."}
              </p>

              <div className="bg-[#18181B] border border-[#27272A] rounded-xl p-3 space-y-2 text-xs">
                <div className="flex items-center justify-between">
                  <span className="text-zinc-400">Доступ</span>
                  <span className="px-2 py-0.5 rounded-full text-[10px] bg-[#22C55E]/10 text-[#22C55E] border border-[#22C55E]/25">
                    {selected.name === "AutoRobux API" ? "PRO" : "Бесплатно"}
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-zinc-400">Состояние</span>
                  <span className={selected.running || selected.enabled || selected.status === "running" ? "text-[#22C55E]" : "text-zinc-400"}>
                    • {selected.running || selected.enabled || selected.status === "running" ? "Подключён" : "Выключен"}
                  </span>
                </div>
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
              ) : selected.name === "AutoRobux API" ? (
                <button
                  type="button"
                  onClick={() => setOpenedPlugin(selected)}
                  className="w-full py-2.5 rounded-xl text-xs font-semibold bg-white text-black hover:bg-zinc-200 transition"
                >
                  Открыть плагин ↗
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

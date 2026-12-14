import { useEffect, useRef, useState } from "react";
import { usePulse } from "../context/PulseContext";
import NewsPanel, { NotificationsPanel } from "../components/TopPanels";

export default function DashboardLayout({
  activeTab,
  onTabChange,
  workspaceMode = "target",
  onWorkspaceModeChange,
  onLogout,
  children,
}) {
  const { profile, chats, plugins, logs, socketConnected, workerUrl, syncAll, syncing, appPrefs, updateAppPrefs, orders } =
    usePulse();
  const [avatarMenuOpen, setAvatarMenuOpen] = useState(false);
  const [helpMenuOpen, setHelpMenuOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const [newsOpen, setNewsOpen] = useState(false);
  const [newsUnread, setNewsUnread] = useState(true);
  const [toolsOpen, setToolsOpen] = useState(true);
  const [diagOpen, setDiagOpen] = useState(false);
  const [docNote, setDocNote] = useState(false);

  const [diagPlugin, setDiagPlugin] = useState("");
  const [diagOrder, setDiagOrder] = useState("");
  const [diagDesc, setDiagDesc] = useState("");
  const [diagWhen, setDiagWhen] = useState("");
  const [diagDoneMsg, setDiagDoneMsg] = useState("");
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  const menuRef = useRef(null);
  const helpRef = useRef(null);
  const notifRef = useRef(null);
  const newsRef = useRef(null);

  const unreadCount = chats.filter((c) => c.unread).length;
  const isLocal = workerUrl.includes("127.0.0.1") || workerUrl.includes("localhost");
  const collapsed = Boolean(appPrefs?.sidebarCollapsed);
  const hiddenNav = appPrefs?.hiddenNavItems || [];
  const accentMap = { emerald: "#22C55E", blue: "#3B82F6", violet: "#8B5CF6", amber: "#F59E0B" };
  const accentHex = accentMap[appPrefs?.accentColor] || "#22C55E";

  useEffect(() => {
    const onDocClick = (e) => {
      if (menuRef.current && !menuRef.current.contains(e.target)) {
        setAvatarMenuOpen(false);
      }
      if (helpRef.current && !helpRef.current.contains(e.target)) {
        setHelpMenuOpen(false);
        setDocNote(false);
      }
      if (notifRef.current && !notifRef.current.contains(e.target)) {
        setNotifOpen(false);
      }
      if (newsRef.current && !newsRef.current.contains(e.target)) {
        setNewsOpen(false);
      }
    };
    const onKeyDown = (e) => {
      if (e.key === "F1") {
        e.preventDefault();
        setHelpMenuOpen((v) => !v);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, []);

  const handleCollectDiagnostics = (e) => {
    e.preventDefault();
    const report = {
      app_version: "1.0.0",
      worker_url: workerUrl,
      mode: isLocal ? "local" : "vps",
      socket_connected: socketConnected,
      funpay_user: profile?.funpay_username || null,
      funpay_id: profile?.funpay_id || null,
      active_plugins: plugins.filter((p) => p.running || p.enabled).map((p) => p.name),
      user_report: {
        plugin: diagPlugin.trim(),
        order_or_op: diagOrder.trim(),
        description: diagDesc.trim(),
        occurred_at: diagWhen.trim(),
      },
      recent_logs: logs.slice(-50),
      collected_at: new Date().toISOString(),
    };
    const text = JSON.stringify(report, null, 2);
    const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `target-diagnostics-${new Date().toISOString().slice(0, 16).replace(/[:T]/g, "-")}.txt`;
    a.click();
    URL.revokeObjectURL(url);
    navigator.clipboard?.writeText?.(text).catch(() => {});
    setDiagDoneMsg("Файл диагностики сохранён и скопирован! Приложите его к обращению в Telegram.");
  };

  const mainNav = [
    ["home", "Главная", "⌂"],
    ["orders", "Заказы", "🧾"],
    ["inbox", "Сообщения", "💬", unreadCount > 0 ? unreadCount : null],
    ["plugins", "Плагины", "🧩"],
    ["accounts", "Аккаунты", "👤"],
    ["settings", "Настройки", "⚙"],
  ].filter(([id]) => !hiddenNav.includes(id));

  const allToolsNav = [
    ["lots", "Лоты", "📦"],
    ["financials", "Финансы", "📊"],
    ["autodelivery", "Автовыдача", "⚡"],
    ["operations", "Операции", "⇄"],
    ["blacklist", "Чёрный список", "🛡"],
    ["proxies", "Прокси", "🌐"],
    ["diagnostics", "Диагностика", "🩺"],
    ["subscription", "Подписка", "👑"],
  ];
  const toolsNav = allToolsNav
    .filter(([id]) => {
      if (hiddenNav.includes(id)) return false;
      if (workspaceMode === "funpay" && ["proxies", "diagnostics", "subscription"].includes(id)) {
        return false;
      }
      return true;
    });

  const renderNavBtn = ([id, label, icon, badge]) => {
    const active = activeTab === id;
    return (
      <button
        key={id}
        type="button"
        onClick={() => {
          onTabChange(id);
          setMobileNavOpen(false);
        }}
        title={collapsed ? label : undefined}
        className={`w-full flex items-center justify-between px-3 py-2.5 rounded-xl text-[13px] font-medium border ${
          active
            ? "ft-nav-active"
            : "border-transparent text-zinc-400 hover:text-white hover:bg-white/[0.04] hover:translate-x-0.5"
        }`}
      >
        <span className="flex items-center gap-2.5 min-w-0">
          <span className="text-sm leading-none shrink-0">{icon}</span>
          {!collapsed && <span className="truncate">{label}</span>}
        </span>
        {!collapsed && badge ? (
          <span className="px-2 py-0.5 rounded-full bg-violet-500/25 border border-violet-400/40 text-violet-200 text-[10px] font-bold">{badge}</span>
        ) : null}
      </button>
    );
  };

  return (
    <div className="h-screen flex bg-[#09090B] text-zinc-100 overflow-hidden">
      {/* Mobile Slide-Over Drawer */}
      {mobileNavOpen && (
        <div
          className="fixed inset-0 z-50 md:hidden bg-black/70 backdrop-blur-sm flex"
          onClick={() => setMobileNavOpen(false)}
        >
          <aside
            className="w-64 h-full bg-[#0C0E22] border-r border-[rgba(129,140,248,0.2)] flex flex-col justify-between p-3"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between px-1.5 pt-1 pb-3 shrink-0">
              <div className="flex items-center gap-2.5">
                <div className="ft-logo-tile w-8 h-8 rounded-xl flex items-center justify-center text-white font-black italic text-base shrink-0">
                  F
                </div>
                <div>
                  <div className="text-sm font-bold text-white leading-tight">FunPay Target</div>
                  <div className="text-[10px] text-zinc-400">{socketConnected ? "● Онлайн" : "Подключение..."}</div>
                </div>
              </div>
              <button type="button" onClick={() => setMobileNavOpen(false)} className="text-zinc-400 hover:text-white px-2 py-1">
                ✕
              </button>
            </div>
            <div className="flex-1 min-h-0 space-y-4 overflow-y-auto pr-0.5">
              <div className="space-y-1">{mainNav.map(renderNavBtn)}</div>
              <div className="space-y-1">
                <div className="px-3 py-1 text-[10px] uppercase tracking-wider text-zinc-500 font-semibold">
                  Инструменты ({toolsNav.length})
                </div>
                {toolsNav.map(renderNavBtn)}
              </div>
            </div>
            <button
              type="button"
              onClick={() => {
                setMobileNavOpen(false);
                onLogout();
              }}
              className="w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs text-rose-400 hover:bg-rose-950/30 mt-2"
            >
              <span>↪</span>
              <span>Выход</span>
            </button>
          </aside>
        </div>
      )}

      {/* Left Sidebar (Desktop) */}
      <aside
        className={`hidden md:flex ${
          collapsed ? "w-16" : "w-56"
        } shrink-0 m-2 mr-0 rounded-2xl bg-[rgba(12,14,34,0.72)] backdrop-blur-xl border border-[rgba(129,140,248,0.14)] flex-col justify-between p-3 transition-all duration-300`}
      >
        <div className="flex items-center gap-2.5 px-1.5 pt-1 pb-4 shrink-0">
          <div className="ft-logo-tile w-9 h-9 rounded-xl flex items-center justify-center text-white font-black italic text-lg shrink-0">
            F
          </div>
          {!collapsed && (
            <div>
              <div className="text-sm font-bold text-white leading-tight">FunPay Target</div>
              <div className="text-[11px] text-zinc-400 flex items-center gap-1.5">
                <span className={`w-1.5 h-1.5 rounded-full ${socketConnected ? "bg-cyan-400 ft-live-dot" : "bg-amber-400"}`} />
                {socketConnected ? "Онлайн" : "Подключение..."}
              </div>
            </div>
          )}
        </div>

        <div className="flex-1 min-h-0 space-y-5 overflow-y-auto pr-0.5">
          <div className="space-y-1">{mainNav.map(renderNavBtn)}</div>

          <div className="space-y-1">
            {!collapsed && (
              <button
                type="button"
                onClick={() => setToolsOpen((v) => !v)}
                className="w-full px-3 py-1 flex items-center justify-between text-[10px] uppercase tracking-wider text-zinc-500 hover:text-zinc-300 font-semibold transition"
              >
                <span>Инструменты ({toolsNav.length})</span>
                <span>{toolsOpen ? "▾" : "▸"}</span>
              </button>
            )}
            {(collapsed || toolsOpen) && toolsNav.map(renderNavBtn)}
          </div>
        </div>

        <div className="space-y-1.5 pt-3 border-t border-[#1F1F24]">
          {!collapsed && (
            <div className="ft-pro-card rounded-2xl px-3.5 py-3 mb-2 cursor-pointer hover:brightness-110" onClick={() => onTabChange("subscription")}>
              <div className="text-base leading-none mb-1">👑</div>
              <div className="text-sm font-bold text-white">Бесплатный план</div>
              <div className="text-[10px] text-pink-100/80">{isLocal ? "Локальный Worker" : "Worker на VPS"}</div>
            </div>
          )}

          <button
            type="button"
            onClick={() => updateAppPrefs({ sidebarCollapsed: !collapsed })}
            className="w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs text-zinc-400 hover:text-zinc-200 hover:bg-[#141418] transition"
          >
            <span>{collapsed ? "»" : "«"}</span>
            {!collapsed && <span>Свернуть меню</span>}
          </button>

          <button
            type="button"
            onClick={onLogout}
            className="w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs text-rose-400 hover:bg-rose-950/30 transition"
          >
            <span>↪</span>
            {!collapsed && <span>Выход</span>}
          </button>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0 overflow-hidden">
        <header className="shrink-0 bg-transparent px-3 md:px-6 pt-2 pb-1.5 sm:py-0 sm:h-14 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-1.5 sm:gap-2">
          <div className="flex items-center justify-between gap-2 w-full sm:w-auto sm:flex-1 min-w-0">
            <div className="flex items-center gap-1.5 sm:gap-2 min-w-0 flex-1">
              <button
                type="button"
                onClick={() => setMobileNavOpen(true)}
                className="md:hidden w-8 h-8 rounded-lg bg-[#141418] border border-[#23232A] flex items-center justify-center text-sm text-zinc-200 shrink-0"
                aria-label="Меню"
              >
                ☰
              </button>
              <button
                type="button"
                onClick={() => onWorkspaceModeChange?.("target")}
                title="Target (общая панель)"
                className={`inline-flex items-center justify-center h-8 sm:h-auto px-2.5 sm:px-3 py-1 rounded-lg text-xs font-semibold transition border shrink-0 ${
                  workspaceMode === "target"
                    ? "bg-[#13251B] border-[#22C55E]/50 text-[#22C55E]"
                    : "bg-[#141418] border-[#23232A] text-zinc-400 hover:text-white"
                }`}
              >
                <span className="sm:hidden font-bold">T</span>
                <span className="hidden sm:inline">Target</span>
              </button>

              <button
                type="button"
                onClick={() => onWorkspaceModeChange?.("funpay")}
                title={profile?.funpay_username || "Аккаунт FunPay"}
                className={`inline-flex items-center gap-1.5 sm:gap-2 h-8 sm:h-auto px-2 sm:px-3 py-1 rounded-lg text-xs font-medium transition border min-w-0 max-w-[155px] sm:max-w-none ${
                  workspaceMode === "funpay"
                    ? "bg-[#141D2E] border-blue-500/50 text-white"
                    : "bg-[#141418] border-[#23232A] text-zinc-400 hover:text-white"
                }`}
              >
                {profile?.avatar_url ? (
                  <img src={profile.avatar_url} alt="" className="w-4 h-4 rounded-full object-cover shrink-0" />
                ) : (
                  <span className="w-4 h-4 rounded bg-blue-600/25 text-blue-400 text-[10px] font-bold flex items-center justify-center shrink-0">
                    F
                  </span>
                )}
                <span className="truncate">{profile?.funpay_username || "Аккаунт"}</span>
                <span className="hidden sm:inline text-[10px] px-1.5 py-0.2 rounded bg-blue-600/20 text-blue-400 font-semibold shrink-0">
                  FunPay
                </span>
              </button>
            </div>

            <div className="flex items-center gap-1.5 sm:gap-2.5 shrink-0">
              {(appPrefs?.showHeaderBalance ?? true) && profile && (
                <div className="hidden sm:block px-2.5 py-1 rounded-lg bg-[#141418] border border-[#23232A] text-[11px] font-semibold text-zinc-200 whitespace-nowrap">
                  {Number(profile.balance || 0).toFixed(2)} ₽
                </div>
              )}

              <div className="hidden sm:flex items-center gap-1.5 px-2 text-[11px] text-zinc-400">
                <span className={`w-2 h-2 rounded-full ${socketConnected ? "bg-[#22C55E]" : "bg-amber-400"}`} />
                <span>{isLocal ? "Local" : "VPS"}</span>
              </div>

            {/* Help (?) Dropdown Menu (Image 1) */}
            <div className="relative hidden sm:block" ref={helpRef}>
              <button
                type="button"
                onClick={() => {
                  setHelpMenuOpen((v) => !v);
                  setAvatarMenuOpen(false);
                }}
                className={`w-8 h-8 rounded-lg border flex items-center justify-center text-xs font-semibold transition ${
                  helpMenuOpen
                    ? "bg-[#18181D] border-[#2E2E38] text-white"
                    : "bg-[#141418] border-[#23232A] text-zinc-300 hover:text-white"
                }`}
                title="Справка (F1)"
              >
                ?
              </button>

              {helpMenuOpen && (
                <div className="absolute right-0 mt-2 w-64 bg-[#111114] border border-[#27272E] rounded-xl shadow-2xl py-2 z-50">
                  <div className="px-4 py-1.5 text-xs font-semibold text-white">Справка</div>

                  <button
                    type="button"
                    onClick={() => {
                      setHelpMenuOpen(false);
                      setDiagDoneMsg("");
                      setDiagOpen(true);
                    }}
                    className="w-full text-left px-4 py-2 text-xs text-zinc-200 hover:bg-[#18181D] flex items-center gap-2.5"
                  >
                    <span>📄</span>
                    <span>Диагностика для поддержки</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => setDocNote(true)}
                    className="w-full text-left px-4 py-2 text-xs text-zinc-300 hover:bg-[#18181D] flex items-center justify-between"
                  >
                    <span className="flex items-center gap-2.5">
                      <span>📖</span>
                      <span>Документация</span>
                    </span>
                    {docNote && <span className="text-[10px] text-zinc-500">Скоро</span>}
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      setHelpMenuOpen(false);
                      window.electronAPI?.openExternal?.("https://t.me/help_targetbot");
                    }}
                    className="w-full text-left px-4 py-2 text-xs text-zinc-200 hover:bg-[#18181D] flex items-center gap-2.5"
                  >
                    <span>✈</span>
                    <span>Поддержка в Telegram</span>
                  </button>

                  <div className="mt-1.5 pt-2 px-4 border-t border-[#1F1F24] text-[10px] text-zinc-500">
                    App: 1.0.0 • Worker: 2.6 • Hotkey: F1
                  </div>
                </div>
              )}
            </div>

            {/* Notification Bell */}
            <div className="relative" ref={notifRef}>
              <button
                type="button"
                onClick={() => {
                  setNotifOpen((v) => !v);
                  setNewsOpen(false);
                  setHelpMenuOpen(false);
                  setAvatarMenuOpen(false);
                }}
                className="relative w-8 h-8 rounded-lg bg-[#141418] border border-[#23232A] flex items-center justify-center text-xs text-zinc-300 hover:text-white"
                title="Уведомления"
              >
                🔔
                {unreadCount > 0 && (
                  <span className="absolute -top-1 -right-1 min-w-[14px] h-[14px] px-1 rounded-full bg-[#22C55E] text-[9px] font-bold text-black flex items-center justify-center">
                    {unreadCount > 9 ? "9+" : unreadCount}
                  </span>
                )}
              </button>
              <NotificationsPanel
                open={notifOpen}
                onClose={() => setNotifOpen(false)}
                onNavigate={onTabChange}
                orders={orders}
                chats={chats}
                profile={profile}
              />
            </div>

            {/* News (газета) */}
            <div className="relative" ref={newsRef}>
              <button
                type="button"
                onClick={() => {
                  setNewsOpen((v) => !v);
                  setNewsUnread(false);
                  setNotifOpen(false);
                  setHelpMenuOpen(false);
                  setAvatarMenuOpen(false);
                }}
                className="relative w-8 h-8 rounded-lg bg-[#141418] border border-[#23232A] flex items-center justify-center text-zinc-300 hover:text-white"
                title="Новости и обновления"
              >
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
                  <path d="M4 5h13a2 2 0 0 1 2 2v10a2 2 0 0 0 2 2H6a2 2 0 0 1-2-2V5Z" />
                  <path d="M4 5a2 2 0 0 0-2 2v1h2" />
                  <path d="M8 9h7M8 12.5h7M8 16h4" />
                </svg>
                {newsUnread && (
                  <span className="absolute -top-1 -right-1 w-[8px] h-[8px] rounded-full bg-[#22C55E]" />
                )}
              </button>
              <NewsPanel open={newsOpen} onClose={() => setNewsOpen(false)} onNavigate={onTabChange} />
            </div>

            {/* Top-right Avatar + Dropdown Menu */}
            <div className="relative" ref={menuRef}>
              <button
                type="button"
                onClick={() => {
                  setAvatarMenuOpen((v) => !v);
                  setHelpMenuOpen(false);
                }}
                className="w-8 h-8 rounded-full bg-[#13251B] border border-[#1F3D2B] flex items-center justify-center text-xs font-bold text-[#22C55E] overflow-hidden hover:border-[#22C55E] transition"
                title={profile?.funpay_username || "Мой аккаунт"}
              >
                {profile?.avatar_url ? (
                  <img src={profile.avatar_url} alt="" className="w-full h-full object-cover" />
                ) : (
                  (profile?.funpay_username || "FP").slice(0, 2).toUpperCase()
                )}
              </button>

              {avatarMenuOpen && (
                <div className="absolute right-0 mt-2 w-48 bg-[#111114] border border-[#27272E] rounded-xl shadow-2xl py-1.5 z-50">
                  <div className="px-3.5 py-2 text-xs font-semibold text-white border-b border-[#1F1F24]">
                    Мой аккаунт
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setAvatarMenuOpen(false);
                      onTabChange("accounts");
                    }}
                    className="w-full text-left px-3.5 py-2 text-xs text-zinc-300 hover:bg-[#18181D] hover:text-white flex items-center gap-2.5"
                  >
                    <span>👤</span>
                    <span>Профиль</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setAvatarMenuOpen(false);
                      onTabChange("settings");
                    }}
                    className="w-full text-left px-3.5 py-2 text-xs text-zinc-300 hover:bg-[#18181D] hover:text-white flex items-center gap-2.5"
                  >
                    <span>⚙</span>
                    <span>Настройки</span>
                  </button>
                  <div className="my-1 border-t border-[#1F1F24]" />
                  <button
                    type="button"
                    onClick={() => {
                      setAvatarMenuOpen(false);
                      onLogout();
                    }}
                    className="w-full text-left px-3.5 py-2 text-xs text-rose-400 hover:bg-rose-950/30 flex items-center gap-2.5"
                  >
                    <span>↪</span>
                    <span>Выход</span>
                  </button>
                </div>
              )}
            </div>
            </div>
          </div>

          <div className="flex sm:hidden items-center justify-between gap-2 w-full text-[11px]">
            {(appPrefs?.showHeaderBalance ?? true) && profile ? (
              <div className="px-2.5 py-0.5 rounded-lg bg-[#141418] border border-[#23232A] font-semibold text-zinc-200">
                Баланс: {Number(profile.balance || 0).toFixed(2)} ₽
              </div>
            ) : (
              <div />
            )}
            <div className="flex items-center gap-1.5 text-zinc-400">
              <span className={`w-1.5 h-1.5 rounded-full ${socketConnected ? "bg-[#22C55E]" : "bg-amber-400"}`} />
              <span>{isLocal ? "Local" : "VPS"} {socketConnected ? "онлайн" : "подключение"}</span>
            </div>
          </div>
        </header>

        <main key={activeTab} className="flex-1 overflow-y-auto px-3 sm:px-6 pb-20 md:pb-6 pt-1">{children}</main>

        {/* Mobile Bottom Navigation (Telegram Mini App / Phone) */}
        <nav className="md:hidden fixed bottom-0 inset-x-0 z-40 bg-[#0C0E22]/95 backdrop-blur-xl border-t border-[rgba(129,140,248,0.18)] px-2 py-1.5 flex items-center justify-around">
          {[
            ["home", "Главная", "⌂"],
            ["orders", "Заказы", "🧾"],
            ["inbox", "Чаты", "💬", unreadCount > 0 ? unreadCount : null],
            ["plugins", "Плагины", "🧩"],
          ].map(([id, label, icon, badge]) => {
            const act = activeTab === id;
            return (
              <button
                key={id}
                type="button"
                onClick={() => onTabChange(id)}
                className={`relative flex flex-col items-center gap-0.5 px-3 py-1 rounded-xl text-[10px] font-medium transition ${
                  act ? "text-[#22C55E] bg-[#22C55E]/10" : "text-zinc-400"
                }`}
              >
                <span className="text-sm leading-none">{icon}</span>
                <span>{label}</span>
                {badge ? (
                  <span className="absolute top-0.5 right-1.5 min-w-[14px] h-[14px] px-1 rounded-full bg-violet-500 text-white text-[9px] font-bold flex items-center justify-center">
                    {badge > 9 ? "9+" : badge}
                  </span>
                ) : null}
              </button>
            );
          })}
          <button
            type="button"
            onClick={() => setMobileNavOpen(true)}
            className="flex flex-col items-center gap-0.5 px-3 py-1 rounded-xl text-[10px] font-medium text-zinc-400"
          >
            <span className="text-sm leading-none">☰</span>
            <span>Меню</span>
          </button>
        </nav>
      </div>

      {/* Diagnostics Modal (Image 2) */}
      {diagOpen && (
        <div className="fixed inset-0 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4 z-50">
          <form
            onSubmit={handleCollectDiagnostics}
            className="w-full max-w-lg bg-[#111114] border border-[#27272E] rounded-2xl p-6 space-y-4 shadow-2xl"
          >
            <div className="flex items-start justify-between gap-4">
              <div>
                <h2 className="text-base font-bold text-white">Диагностика для поддержки</h2>
                <p className="text-xs text-zinc-400 mt-0.5">
                  Соберите сведения об ошибке, проверьте файл и приложите его к обращению в Telegram.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setDiagOpen(false)}
                className="text-zinc-400 hover:text-white text-sm"
              >
                ✕
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div className="space-y-1">
                <label className="text-xs font-medium text-zinc-200">Плагин, если вопрос о нём</label>
                <input
                  type="text"
                  value={diagPlugin}
                  onChange={(e) => setDiagPlugin(e.target.value)}
                  placeholder="Например, AutoStars"
                  className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-[#22C55E]"
                />
              </div>
              <div className="space-y-1">
                <label className="text-xs font-medium text-zinc-200">Номер заказа или операции</label>
                <input
                  type="text"
                  value={diagOrder}
                  onChange={(e) => setDiagOrder(e.target.value)}
                  className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-[#22C55E]"
                />
              </div>
            </div>

            <div className="space-y-1">
              <label className="text-xs font-medium text-zinc-200">Что произошло</label>
              <textarea
                rows={3}
                value={diagDesc}
                onChange={(e) => setDiagDesc(e.target.value)}
                placeholder="Ожидаемый результат и текст ошибки без паролей"
                className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-[#22C55E]"
              />
            </div>

            <div className="space-y-1">
              <label className="text-xs font-medium text-zinc-200">Когда возникла ошибка</label>
              <input
                type="text"
                value={diagWhen}
                onChange={(e) => setDiagWhen(e.target.value)}
                placeholder="Например, сегодня в 14:30 МСК"
                className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-[#22C55E]"
              />
            </div>

            {diagDoneMsg && <div className="text-xs text-[#22C55E]">{diagDoneMsg}</div>}

            <div className="flex items-center justify-between gap-2 pt-1">
              <button
                type="submit"
                className="px-4 py-2.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200"
              >
                Собрать диагностику
              </button>
              <button
                type="button"
                onClick={() => window.electronAPI?.openExternal?.("https://t.me/help_targetbot")}
                className="px-3.5 py-2.5 rounded-xl bg-[#13251B] border border-[#1F3D2B] text-xs text-[#22C55E] hover:bg-[#193325]"
              >
                Открыть @help_targetbot ↗
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}

import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import appPkg from "../../package.json";
import { createClient, DEFAULT_REMOTE_URL, formatWorkerError, getWorkerBaseUrl } from "../api/workerApi";
import ProxiesTab from "../components/settings/ProxiesTab";
import { usePulse } from "../context/PulseContext";
import { fetchRemotePackageJson, isNewerVersion, runFullSystemUpdate } from "../utils/updater";
import DashboardLayout from "../layouts/DashboardLayout";
import AccountsPage from "./AccountsPage";
import AutoDeliveryPage from "./AutoDeliveryPage";
import BlacklistPage from "./BlacklistPage";
import DiagnosticsPage from "./DiagnosticsPage";
import FinancialsPage from "./FinancialsPage";
import HomePage from "./HomePage";
import InboxPage from "./InboxPage";
import LotsPage from "./LotsPage";
import OperationsPage from "./OperationsPage";
import OrdersPage from "./OrdersPage";
import PluginsPage from "./PluginsPage";
import SettingsPage from "./SettingsPage";
import SubscriptionPage from "./SubscriptionPage";

const APP_VERSION = appPkg.version || "1.0.0";

export default function Dashboard() {
  const navigate = useNavigate();
  const { token, workerUrl, logout, appPrefs, workerOnline, workerError, syncAll } = usePulse();
  const [activeTab, setActiveTab] = useState(() => appPrefs?.startPage || "home");
  const [workspaceMode, setWorkspaceMode] = useState("target");
  const [activeChatId, setActiveChatId] = useState(null);
  const [updateVersion, setUpdateVersion] = useState("");
  const [updateNeedsWorker, setUpdateNeedsWorker] = useState(false);
  const [updateNeedsUi, setUpdateNeedsUi] = useState(false);
  const [updateNotes, setUpdateNotes] = useState([]);
  const [updateDismissed, setUpdateDismissed] = useState(false);

  // Запоминаем, что эту версию пользователь уже видел/закрыл,
  // чтобы окно не всплывало каждую минуту.
  const dismissUpdate = () => {
    setUpdateDismissed(true);
    try {
      if (updateVersion) localStorage.setItem("update_dismissed_for", updateVersion);
    } catch {
      /* ignore */
    }
  };
  const [updating, setUpdating] = useState(false);
  const [updateMsg, setUpdateMsg] = useState("");

  useEffect(() => {
    let cancelled = false;
    const checkVersion = async () => {
      try {
        const curVer = (await window.electronAPI?.getUiVersion?.()) || APP_VERSION;
        const pkg = await fetchRemotePackageJson();
        if (cancelled || !pkg?.version) return;

        // Проверяем ОТСТАВАНИЕ любого компонента: UI или Worker.
        // Иначе при обновлении только Worker (или только UI) напоминание не появлялось.
        const uiNeeds = isNewerVersion(pkg.version, curVer);
        let workerNeeds = false;
        try {
          const base = (workerUrl || getWorkerBaseUrl() || "").replace(/\/+$/, "");
          if (base) {
            const h = await createClient(base).get("/health", { timeout: 8000 });
            const wVer = h?.data?.version || "";
            workerNeeds = Boolean(pkg.version && (!wVer || isNewerVersion(pkg.version, wVer)));
          }
        } catch {
          /* worker недоступен — не блокируем уведомление об UI */
        }

        // Отдельно запоминаем «эту версию уже видел», чтобы не спамить бесконечно
        const isWeb = !window.electronAPI?.updateDesktopUI;
        const reloadedFor = (() => {
          try {
            return sessionStorage.getItem("miniapp_reloaded_for") || "";
          } catch {
            return "";
          }
        })();
        // В Mini App после одной cache-bust перезагрузки больше не спамим модалкой из-за uiNeeds, если Worker уже обновлён
        const effectiveUiNeeds = isWeb && reloadedFor === pkg.version ? false : uiNeeds;
        const dismissedFor = localStorage.getItem("update_dismissed_for");
        if ((effectiveUiNeeds || workerNeeds) && dismissedFor !== pkg.version) {
          const latestRel = Array.isArray(pkg?.releases) ? pkg.releases[0] : null;
          const notes =
            Array.isArray(latestRel?.changelog) && latestRel.changelog.length
              ? latestRel.changelog
              : Array.isArray(pkg?.changelog)
              ? pkg.changelog
              : [];
          setUpdateVersion(pkg.version);
          setUpdateNeedsWorker(workerNeeds);
          setUpdateNeedsUi(effectiveUiNeeds);
          setUpdateNotes(notes);
        } else if (!effectiveUiNeeds && !workerNeeds) {
          setUpdateVersion("");
        }
      } catch {
        // ignore network errors
      }
    };
    checkVersion();
    const timer = setInterval(checkVersion, 10 * 60 * 1000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    if (!token || !workerUrl) {
      navigate("/", { replace: true });
    }
  }, [token, workerUrl, navigate]);

  // Авто-поддержка привязки Telegram + VPS на Render (на free-плане Render база сбрасывается при редеплое)
  useEffect(() => {
    if (!token || !workerUrl || workerUrl.includes("/api/vps-proxy/")) return undefined;
    const syncTgLink = () => {
      const tgId = Number(localStorage.getItem("tg_user_id") || 0);
      if (!tgId) return;
      const tgUser = localStorage.getItem("tg_username") || "";
      const rawTok = localStorage.getItem("worker_raw_token") || "";
      const isLocal = workerUrl.includes("127.0.0.1") || workerUrl.includes("localhost");
      if (!isLocal && rawTok && !workerUrl.includes("onrender.com")) {
        createClient(DEFAULT_REMOTE_URL, "")
          .post("/api/auth/link-vps", { telegram_id: tgId, vps_url: workerUrl, worker_token: rawTok }, { timeout: 10000 })
          .catch(() => {});
      } else {
        createClient(DEFAULT_REMOTE_URL, "")
          .post("/api/auth/link-tg", { telegram_id: tgId, telegram_username: tgUser }, { timeout: 10000 })
          .catch(() => {});
      }
    };
    syncTgLink();
    const timer = setInterval(syncTgLink, 5 * 60 * 1000);
    return () => clearInterval(timer);
  }, [token, workerUrl]);

  const handleLogout = () => {
    logout();
    navigate("/", { replace: true });
  };

  const openChat = (chatId) => {
    const id = Number(chatId) || null;
    // Сбрасываем и заново ставим — чтобы повторное нажатие на тот же чат
    // тоже срабатывало (useEffect в InboxPage зависит от initialChatId).
    setActiveChatId(null);
    setActiveTab("inbox");
    setTimeout(() => setActiveChatId(id), 0);
  };

  const renderPage = () => {
    switch (activeTab) {
      case "home":
        return <HomePage onNavigate={setActiveTab} workspaceMode={workspaceMode} />;
      case "orders":
        return <OrdersPage onOpenChat={openChat} />;
      case "inbox":
        return <InboxPage initialChatId={activeChatId} />;
      case "plugins":
        return (
          <PluginsPage
            workspaceMode={workspaceMode}
            onSelectAccountMode={() => setWorkspaceMode("funpay")}
          />
        );
      case "accounts":
        return (
          <AccountsPage
            onOpenChat={openChat}
            workspaceMode={workspaceMode}
            onOpenAccountMode={() => setWorkspaceMode("funpay")}
          />
        );
      case "lots":
        return <LotsPage />;
      case "financials":
        return (
          <FinancialsPage
            workspaceMode={workspaceMode}
            onOpenAccountMode={() => setWorkspaceMode("funpay")}
            onNavigate={setActiveTab}
          />
        );
      case "autodelivery":
        return <AutoDeliveryPage />;
      case "operations":
        return <OperationsPage />;
      case "blacklist":
        return <BlacklistPage />;
      case "proxies":
        return (
          <div className="space-y-4">
            <div>
              <h1 className="text-xl font-bold text-white">Прокси</h1>
              <p className="text-xs text-zinc-400 mt-0.5">Управление российскими IPv4-прокси для стабильной работы FunPay.</p>
            </div>
            <ProxiesTab />
          </div>
        );
      case "diagnostics":
        return <DiagnosticsPage onNavigate={setActiveTab} />;
      case "subscription":
        return <SubscriptionPage />;
      case "settings":
        return <SettingsPage />;
      default:
        return <HomePage onNavigate={setActiveTab} workspaceMode={workspaceMode} />;
    }
  };

  return (
    <DashboardLayout
      activeTab={activeTab}
      onTabChange={setActiveTab}
      workspaceMode={workspaceMode}
      onWorkspaceModeChange={setWorkspaceMode}
      onLogout={handleLogout}
    >
      {!workerOnline && (
        <div className="mb-4 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-2.5 flex flex-wrap items-center justify-between gap-2">
          <div className="text-xs text-rose-200">
            <span className="font-semibold">Нет связи с Worker ({workerUrl}):</span>{" "}
            {workerError || "Сервер перезапускается или остановлен. При запуске бота убедитесь, что служба funpay-worker работает на VPS."}
          </div>
          <button
            type="button"
            onClick={() => syncAll(true)}
            className="px-3 py-1 rounded-lg bg-rose-500/20 border border-rose-400/40 text-[11px] font-medium text-white hover:bg-rose-500/30"
          >
            Проверить связь
          </button>
        </div>
      )}
      {updateVersion && !updateDismissed && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="w-full max-w-md bg-[#111114] border border-[#27272A] rounded-2xl p-6 space-y-4 shadow-2xl">
            <div className="flex items-start justify-between gap-3">
              <div>
                <div className="text-base font-semibold text-white">🚀 Доступно обновление • v{updateVersion}</div>
                <div className="text-xs text-zinc-400 mt-0.5">Текущая версия: v{APP_VERSION}</div>
              </div>
              <button
                type="button"
                disabled={updating}
                onClick={dismissUpdate}
                className="w-7 h-7 rounded-lg text-zinc-400 hover:text-white hover:bg-[#1C1C22] flex items-center justify-center text-xs"
                title="Закрыть"
              >
                ✕
              </button>
            </div>
            <div className="bg-[#0C0C0E] border border-[#1F1F24] rounded-xl p-3.5 space-y-1.5">
              <div className="text-xs font-medium text-zinc-300">Что нового:</div>
              {updateNotes.length > 0 ? (
                <ul className="space-y-1 text-xs text-zinc-400 list-disc list-inside">
                  {updateNotes.map((note, idx) => (
                    <li key={idx}>{note}</li>
                  ))}
                </ul>
              ) : (
                <div className="text-xs text-zinc-400">Исправления ошибок и улучшения стабильности.</div>
              )}
            </div>
            {updateMsg && (
              <div className="text-xs text-zinc-300 bg-[#18181B] border border-[#27272A] rounded-xl px-3 py-2">
                {updateMsg}
              </div>
            )}
            <div className="flex items-center justify-end gap-2 pt-1">
              <button
                type="button"
                disabled={updating}
                onClick={dismissUpdate}
                className="px-3.5 py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-zinc-300 hover:text-white transition disabled:opacity-50"
              >
                Позже
              </button>
              <button
                type="button"
                disabled={updating}
                onClick={async () => {
                  setUpdating(true);
                  setUpdateMsg("Запуск обновления...");
                  try {
                    const res = await runFullSystemUpdate({
                      workerUrl,
                      targetVersion: updateVersion,
                      updateWorker: updateNeedsWorker,
                      updateUi: updateNeedsUi,
                      onStatus: setUpdateMsg,
                    });
                    if (res?.noReloadNeeded) {
                      setUpdateVersion("");
                      setUpdating(false);
                    }
                  } catch (e) {
                    setUpdateMsg(formatWorkerError(e, "Не удалось запустить обновление"));
                    setUpdating(false);
                  }
                }}
                className="px-4 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 transition disabled:opacity-60"
              >
                {updating ? "Обновление..." : "Обновить сейчас"}
              </button>
            </div>
          </div>
        </div>
      )}
      {renderPage()}
    </DashboardLayout>
  );
}

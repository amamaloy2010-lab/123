import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import appPkg from "../../package.json";
import ProxiesTab from "../components/settings/ProxiesTab";
import { usePulse } from "../context/PulseContext";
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

function isNewerVersion(remote, current) {
  const r = String(remote || "").replace(/^v/i, "").split(".").map(Number);
  const c = String(current || "").replace(/^v/i, "").split(".").map(Number);
  for (let i = 0; i < Math.max(r.length, c.length); i += 1) {
    const rv = r[i] || 0;
    const cv = c[i] || 0;
    if (rv > cv) return true;
    if (rv < cv) return false;
  }
  return false;
}

export default function Dashboard() {
  const navigate = useNavigate();
  const { token, workerUrl, logout, appPrefs } = usePulse();
  const [activeTab, setActiveTab] = useState(() => appPrefs?.startPage || "home");
  const [workspaceMode, setWorkspaceMode] = useState("target");
  const [activeChatId, setActiveChatId] = useState(null);
  const [updateVersion, setUpdateVersion] = useState("");
  const [updateNotes, setUpdateNotes] = useState([]);
  const [updateDismissed, setUpdateDismissed] = useState(false);
  const [updating, setUpdating] = useState(false);
  const [updateMsg, setUpdateMsg] = useState("");

  useEffect(() => {
    let cancelled = false;
    const checkVersion = async () => {
      try {
        const res = await fetch(
          `https://raw.githubusercontent.com/amamaloy2010-lab/123/main/desktop/package.json?t=${Date.now()}`
        );
        if (!res.ok) return;
        const pkg = await res.json();
        if (!cancelled && pkg?.version && isNewerVersion(pkg.version, APP_VERSION)) {
          if (localStorage.getItem("updated_to_version") !== pkg.version) {
            setUpdateVersion(pkg.version);
            setUpdateNotes(Array.isArray(pkg.changelog) ? pkg.changelog : []);
          }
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

  const handleLogout = () => {
    logout();
    navigate("/", { replace: true });
  };

  const openChat = (chatId) => {
    setActiveChatId(chatId);
    setActiveTab("inbox");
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
                onClick={() => setUpdateDismissed(true)}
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
                onClick={() => setUpdateDismissed(true)}
                className="px-3.5 py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-xs text-zinc-300 hover:text-white transition disabled:opacity-50"
              >
                Позже
              </button>
              <button
                type="button"
                disabled={updating}
                onClick={async () => {
                  setUpdating(true);
                  setUpdateMsg("Скачиваем обновление и перезапускаем Worker...");
                  try {
                    const { createClient } = await import("../api/workerApi");
                    const { data } = await createClient().post("/api/system/update");
                    localStorage.setItem("updated_to_version", updateVersion);
                    if (data?.status === "updated" && window.electronAPI?.stopLocalWorker && window.electronAPI?.startLocalWorker) {
                      setUpdateMsg("Обновление скачано, перезапуск локального Worker...");
                      await window.electronAPI.stopLocalWorker();
                      await window.electronAPI.startLocalWorker();
                    } else {
                      setUpdateMsg(data?.message || "Обновление запущено. Перезапуск...");
                    }
                    setTimeout(() => window.location.reload(), 2000);
                  } catch (e) {
                    setUpdateMsg(e?.response?.data?.detail || "Не удалось запустить обновление");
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

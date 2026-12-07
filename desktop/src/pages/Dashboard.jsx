import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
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

const APP_VERSION = "1.0.0";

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
        <div className="mb-4 bg-[#111114] border border-[#1F1F24] rounded-2xl px-4 py-3 flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-xs font-semibold text-white">Доступно обновление • v{updateVersion}</div>
            <div className="text-[11px] text-zinc-400 mt-0.5">
              {updateMsg || "Обновление готово к установке. Нажмите «Обновить сейчас» для перезапуска."}
            </div>
          </div>
          <div className="flex items-center gap-2">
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
                  setUpdateMsg(data?.message || "Обновление запущено. Перезапуск...");
                  setTimeout(() => window.location.reload(), 4000);
                } catch (e) {
                  setUpdateMsg(e?.response?.data?.detail || "Не удалось запустить обновление");
                  setUpdating(false);
                }
              }}
              className="px-3.5 py-1.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 transition disabled:opacity-60"
            >
              {updating ? "Обновление..." : "Обновить сейчас"}
            </button>
            <button
              type="button"
              onClick={() => setUpdateDismissed(true)}
              className="w-7 h-7 rounded-lg text-zinc-400 hover:text-white hover:bg-[#1C1C22] flex items-center justify-center text-xs"
              title="Скрыть"
            >
              ✕
            </button>
          </div>
        </div>
      )}
      {renderPage()}
    </DashboardLayout>
  );
}

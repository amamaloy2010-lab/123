import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { io } from "socket.io-client";
import {
  clearSystemLogs,
  connectFunPay,
  formatWorkerError,
  getAutoDeliveryRules,
  getAutoReplyRules,
  getChats,
  getFunPayProfile,
  getLicenseStatus,
  getLots,
  getOrders,
  getPlugins,
  getSetting,
  getStatsSummary,
  getSystemLogs,
  getWorkerBaseUrl,
  getWorkerToken,
} from "../api/workerApi";

const PulseContext = createContext(null);

function readJson(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}

function writeJson(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // ignore quota errors
  }
}

export function PulseProvider({ children }) {
  const [workerUrl, setWorkerUrlState] = useState(() => getWorkerBaseUrl());
  const [token, setTokenState] = useState(() => getWorkerToken());
  const [socketConnected, setSocketConnected] = useState(false);

  const [profile, setProfile] = useState(() => readJson("cache_fp_profile", null));
  const [lotsData, setLotsData] = useState(() => readJson("cache_fp_lots", { lots: [], total_lots_count: 0, active_lots_count: 0, global_hidden: false }));
  const [chats, setChats] = useState(() => readJson("cache_fp_chats", []));
  const [orders, setOrders] = useState(() => readJson("cache_fp_orders", []));
  const [stats, setStats] = useState(() => readJson("cache_fp_stats", { total_revenue: 0, total_orders: 0, average_check: 0, revenue_chart: [], top_products: [] }));
  const [plugins, setPlugins] = useState(() => readJson("cache_fp_plugins", []));
  const [autoBump, setAutoBump] = useState(() => localStorage.getItem("cache_auto_bump") === "true");
  const [autoDeliveryRules, setAutoDeliveryRules] = useState(() => readJson("cache_autodelivery", []));
  const [autoReplyRules, setAutoReplyRules] = useState(() => readJson("cache_autoreply", []));
  const [licenseInfo, setLicenseInfo] = useState(() => readJson("cache_license", { active: true, plan: "Бесплатный план" }));
  const [appPrefs, setAppPrefs] = useState(() =>
    readJson("target_app_prefs", {
      notifyEnabled: true,
      notifyMessages: true,
      notifyOrders: true,
      notifyReviews: true,
      notifyOrderConfirmed: false,
      notifyOrderRefund: false,
      notifyLotsRaised: false,
      notifyErrors: false,
      notifySound: "system",
      notifyPrivacy: "event_only",
      notifyQuietEnabled: false,
      notifyQuietFrom: "23",
      notifyQuietTo: "08",
      accentColor: "emerald",
      compactMode: false,
      startPage: "home",
      sidebarCollapsed: false,
    })
  );
  const [logs, setLogs] = useState([]);
  const [syncing, setSyncing] = useState(false);
  const [workerOnline, setWorkerOnline] = useState(true);
  const [workerError, setWorkerError] = useState("");

  const socketRef = useRef(null);
  const rebindingRef = useRef(false);
  const chatMsgsCacheRef = useRef({});

  const updateAppPrefs = useCallback((patch) => {
    setAppPrefs((prev) => {
      const next = { ...prev, ...patch };
      writeJson("target_app_prefs", next);
      return next;
    });
  }, []);

  const canSendDesktopNotify = useCallback(
    (kind) => {
      const p = readJson("target_app_prefs", {
        notifyEnabled: true,
        notifyMessages: true,
        notifyOrders: true,
        notifyReviews: true,
        notifyOrderConfirmed: false,
        notifyOrderRefund: false,
        notifyLotsRaised: false,
        notifyErrors: false,
        notifyQuietEnabled: false,
        notifyQuietFrom: "23",
        notifyQuietTo: "08",
      });
      if (!p.notifyEnabled) return false;
      if (kind === "message" && p.notifyMessages === false) return false;
      if (kind === "order" && p.notifyOrders === false) return false;
      if (kind === "review" && p.notifyReviews === false) return false;
      if (kind === "order_confirmed" && !p.notifyOrderConfirmed) return false;
      if (kind === "refund" && !p.notifyOrderRefund) return false;
      if (kind === "raise" && !p.notifyLotsRaised) return false;
      if (kind === "error" && !p.notifyErrors) return false;
      if (p.notifyQuietEnabled) {
        const h = new Date().getHours();
        const f = Number(p.notifyQuietFrom || 23);
        const t = Number(p.notifyQuietTo || 8);
        if (f > t ? h >= f || h < t : h >= f && h < t) return false;
      }
      return true;
    },
    []
  );
  const updateAuth = useCallback((newUrl, newToken) => {
    const cleanUrl = (newUrl || "").replace(/\/+$/, "");
    if (cleanUrl) {
      localStorage.setItem("worker_url", cleanUrl);
      setWorkerUrlState(cleanUrl);
    }
    if (newToken !== undefined) {
      localStorage.setItem("worker_token", newToken);
      setTokenState(newToken);
    }
  }, []);

  const syncAll = useCallback(async (forceRefresh = false) => {
    const curToken = getWorkerToken();
    const curUrl = getWorkerBaseUrl();
    if (!curUrl || !curToken) return;

    if (forceRefresh) setSyncing(true);
    try {
      const tasks = [
        getLicenseStatus()
          .then((d) => {
            setLicenseInfo(d);
            writeJson("cache_license", d);
            setWorkerOnline(true);
            setWorkerError("");
            if (curUrl.includes("/api/vps-proxy/")) setSocketConnected(true);
          })
          .catch((err) => {
          if (err?.response) {
              setWorkerOnline(true);
              setWorkerError("");
              if (curUrl.includes("/api/vps-proxy/")) setSocketConnected(true);
            } else {
              setWorkerOnline(false);
              setWorkerError(formatWorkerError(err));
              if (curUrl.includes("/api/vps-proxy/")) setSocketConnected(false);
            }
          }),
        getSetting("auto_bump").then((d) => {
          const val = d?.value === "true";
          setAutoBump(val);
          localStorage.setItem("cache_auto_bump", String(val));
        }),
        getPlugins().then((d) => {
          if (Array.isArray(d)) {
            setPlugins(d);
            writeJson("cache_fp_plugins", d);
          }
        }),
        getFunPayProfile(forceRefresh)
          .then((d) => {
            setProfile((prev) => {
              const merged = {
                ...(prev || {}),
                ...d,
                balance: d?.balance > 0 ? d.balance : (prev?.balance ?? d?.balance ?? 0),
                rating: d?.rating || prev?.rating || "",
                reviews_count: d?.reviews_count || prev?.reviews_count || 0,
                avatar_url: d?.avatar_url || prev?.avatar_url || "",
                total_lots_count: d?.total_lots_count || prev?.total_lots_count || 0,
              };
              writeJson("cache_fp_profile", merged);
              return merged;
            });
          })
          .catch(async (err) => {
            const savedKey = localStorage.getItem("funpay_golden_key");
            if (err?.response?.status === 404 && savedKey && !rebindingRef.current) {
              rebindingRef.current = true;
              try {
                const reconnected = await connectFunPay(savedKey);
                setProfile(reconnected);
                writeJson("cache_fp_profile", reconnected);
              } catch {
                setProfile(null);
                localStorage.removeItem("cache_fp_profile");
              } finally {
                rebindingRef.current = false;
              }
            } else if (err?.response?.status === 404) {
              setProfile(null);
              localStorage.removeItem("cache_fp_profile");
            }
          }),
        getLots(forceRefresh).then((d) => {
          if (d && Array.isArray(d.lots)) {
            setLotsData(d);
            writeJson("cache_fp_lots", d);
          }
        }),
        getChats(forceRefresh).then((d) => {
          if (Array.isArray(d)) {
            setChats(d);
            writeJson("cache_fp_chats", d);
          }
        }),
        getOrders(forceRefresh).then((d) => {
          if (Array.isArray(d)) {
            setOrders(d);
            writeJson("cache_fp_orders", d);
          }
        }),
        getStatsSummary("week").then((d) => {
          if (d) {
            setStats(d);
            writeJson("cache_fp_stats", d);
          }
        }),
        getAutoDeliveryRules().then((d) => {
          if (Array.isArray(d)) {
            setAutoDeliveryRules(d);
            writeJson("cache_autodelivery", d);
          }
        }),
        getAutoReplyRules().then((d) => {
          if (Array.isArray(d)) {
            setAutoReplyRules(d);
            writeJson("cache_autoreply", d);
          }
        }),
        getSystemLogs({ limit: 300 }).then((d) => {
          if (Array.isArray(d)) {
            setLogs(d);
          }
        }),
      ];

      await Promise.allSettled(tasks);
    } finally {
      setSyncing(false);
    }
  }, []);

  useEffect(() => {
    if (!workerUrl || !token) return undefined;

    let cancelled = false;
    let intervalId = null;
    let socket = null;

    const init = async () => {
      const isLocal = workerUrl.includes("127.0.0.1") || workerUrl.includes("localhost");
      if (isLocal && window.electronAPI?.startLocalWorker) {
        await window.electronAPI.startLocalWorker();
      }
      if (cancelled) return;

      let activeToken = token;
      const rawKey = localStorage.getItem("worker_raw_token") || (token.startsWith("ft_") ? token : "");
      const candidates = [rawKey, ...(isLocal ? ["ft_local_dev_token", "dev_worker_key_change_me"] : [])].filter(Boolean);
      if (isLocal || token.startsWith("ft_")) {
        for (const wk of candidates) {
          try {
            const { createClient } = await import("../api/workerApi");
            const authRes = await createClient(workerUrl, "").post("/api/auth", { worker_key: wk });
            if (authRes.data?.access_token) {
              activeToken = authRes.data.access_token;
              localStorage.setItem("worker_token", activeToken);
              localStorage.setItem("worker_raw_token", wk);
              setTokenState(activeToken);
              break;
            }
          } catch {
            // try next candidate
          }
        }
      }
      if (cancelled) return;

      syncAll(false);
      intervalId = setInterval(() => syncAll(false), 4000);

      if (workerUrl.includes("/api/vps-proxy/")) {
        setSocketConnected(true);
        return () => {
          clearInterval(intervalId);
        };
      }

      const wsUrl = workerUrl.replace(/^http/i, "ws");
      socket = io(wsUrl, {
        auth: { token: activeToken },
        transports: ["websocket", "polling"],
      });
      socketRef.current = socket;

      socket.on("connect", () => {
        setSocketConnected(true);
        setWorkerOnline(true);
        setWorkerError("");
      });
      socket.on("disconnect", () => setSocketConnected(false));

      const mergeProfile = (prev, data) => {
        const merged = {
          ...(prev || {}),
          ...data,
          balance: data?.balance > 0 ? data.balance : (prev?.balance ?? data?.balance ?? 0),
          rating: data?.rating || prev?.rating || "",
          reviews_count: data?.reviews_count || prev?.reviews_count || 0,
          avatar_url: data?.avatar_url || prev?.avatar_url || "",
          total_lots_count: data?.total_lots_count || prev?.total_lots_count || 0,
        };
        writeJson("cache_fp_profile", merged);
        return merged;
      };

      socket.on("funpay_update", (data) => {
        if (data) setProfile((prev) => mergeProfile(prev, data));
      });

      socket.on("funpay_profile_update", (data) => {
        if (data) setProfile((prev) => mergeProfile(prev, data));
      });

      socket.on("lots_update", (data) => {
        if (data && Array.isArray(data.lots)) {
          setLotsData(data);
          writeJson("cache_fp_lots", data);
        } else if (data?.action === "toggle" && data.lot_id !== undefined) {
          setLotsData((prev) => {
            if (!prev || !Array.isArray(prev.lots)) return prev;
            const targetId = String(data.lot_id);
            const nextLots = prev.lots.map((l) =>
              String(l.id) === targetId ? { ...l, active: Boolean(data.active) } : l
            );
            const next = {
              ...prev,
              lots: nextLots,
              active_lots_count: nextLots.filter((l) => l.active).length,
            };
            writeJson("cache_fp_lots", next);
            return next;
          });
        } else if (data?.action === "bulk" && Array.isArray(data.updated)) {
          setLotsData((prev) => {
            if (!prev || !Array.isArray(prev.lots)) return prev;
            const map = new Map(data.updated.map((u) => [String(u.lot_id), u]));
            const nextLots = prev.lots.map((l) => {
              const u = map.get(String(l.id));
              return u ? { ...l, active: Boolean(u.active) } : l;
            });
            const next = {
              ...prev,
              lots: nextLots,
              active_lots_count: nextLots.filter((l) => l.active).length,
            };
            writeJson("cache_fp_lots", next);
            return next;
          });
        } else if (["discover", "discover_done", "import"].includes(data?.action)) {
          getLots(false)
            .then((fresh) => {
              if (fresh && Array.isArray(fresh.lots)) {
                setLotsData(fresh);
                writeJson("cache_fp_lots", fresh);
              }
            })
            .catch(() => {});
        }
      });

      socket.on("chats_update", (data) => {
        const list = Array.isArray(data) ? data : data?.chats;
        if (Array.isArray(list)) {
          setChats(list);
          writeJson("cache_fp_chats", list);
        }
      });

      socket.on("chat_message", (msg) => {
        if (msg?.name && msg?.last_message && canSendDesktopNotify("message")) {
          const p = readJson("target_app_prefs", { notifyPrivacy: "event_only", notifySound: "system" });
          window.electronAPI?.notify?.({
            title: p.notifyPrivacy === "event_only" ? "Новое сообщение от покупателя" : `Сообщение от ${msg.name}`,
            body: p.notifyPrivacy === "event_only" ? "Откройте Target, чтобы прочитать" : msg.last_message,
            silent: p.notifySound === "mute",
          });
        }
      });

      socket.on("orders_update", (data) => {
        const list = Array.isArray(data) ? data : data?.orders;
        if (Array.isArray(list)) {
          setOrders(list);
          writeJson("cache_fp_orders", list);
        }
      });

      socket.on("new_order", (order) => {
        if (order?.order_id && canSendDesktopNotify("order")) {
          const p = readJson("target_app_prefs", { notifyPrivacy: "event_only", notifySound: "system" });
          window.electronAPI?.notify?.({
            title: p.notifyPrivacy === "event_only" ? "Новый оплаченный заказ" : `Новый заказ #${order.order_id}`,
            body: p.notifyPrivacy === "event_only" ? "Покупатель оплатил заказ" : `${order.description || ""} • ${order.price || 0} ₽`,
            silent: p.notifySound === "mute",
          });
        }
      });

      socket.on("new_review", (rev) => {
        if (rev?.order_id && canSendDesktopNotify("review")) {
          const p = readJson("target_app_prefs", { notifyPrivacy: "event_only", notifySound: "system" });
          window.electronAPI?.notify?.({
            title: p.notifyPrivacy === "event_only" ? "Оставлен отзыв" : `Отзыв ${rev.rating || 5}★ по заказу #${rev.order_id}`,
            body: p.notifyPrivacy === "event_only" ? "Покупатель оставил отзыв" : `${rev.buyer || "Покупатель"}: ${rev.order_title || ""}`,
            silent: p.notifySound === "mute",
          });
        }
      });

      socket.on("order_confirmed", (ev) => {
        if (ev?.order_id && canSendDesktopNotify("order_confirmed")) {
          const p = readJson("target_app_prefs", { notifyPrivacy: "event_only", notifySound: "system" });
          window.electronAPI?.notify?.({
            title: p.notifyPrivacy === "event_only" ? "Заказ подтверждён" : `Заказ #${ev.order_id} подтверждён`,
            body: p.notifyPrivacy === "event_only" ? "Покупатель подтвердил выполнение" : `Покупатель: ${ev.buyer || "Покупатель"}`,
            silent: p.notifySound === "mute",
          });
        }
      });

      socket.on("order_refunded", (ev) => {
        if (ev?.order_id && canSendDesktopNotify("refund")) {
          const p = readJson("target_app_prefs", { notifyPrivacy: "event_only", notifySound: "system" });
          window.electronAPI?.notify?.({
            title: p.notifyPrivacy === "event_only" ? "Возврат средств" : `Возврат по заказу #${ev.order_id}`,
            body: p.notifyPrivacy === "event_only" ? "Средства возвращены покупателю" : `${ev.description || ""} • ${ev.price || 0} ₽`,
            silent: p.notifySound === "mute",
          });
        }
      });

      socket.on("lots_raised", (ev) => {
        if (Array.isArray(ev?.raised) && ev.raised.length && canSendDesktopNotify("raise")) {
          const p = readJson("target_app_prefs", { notifyPrivacy: "event_only", notifySound: "system" });
          window.electronAPI?.notify?.({
            title: "Поднятие лотов",
            body: p.notifyPrivacy === "event_only" ? `Поднято категорий: ${ev.raised.length}` : ev.raised.join(", "),
            silent: p.notifySound === "mute",
          });
        }
      });

      socket.on("stats_update", (data) => {
        if (data) {
          setStats(data);
          writeJson("cache_fp_stats", data);
        }
      });

      const onLog = (entry) => {
        const normalized = typeof entry === "string" ? { level: "info", message: entry } : entry || {};
        const item = {
          id: normalized.id || `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          timestamp: normalized.timestamp || new Date().toLocaleTimeString(),
          ts: normalized.ts || Date.now() / 1000,
          level: String(normalized.level || "info").toLowerCase(),
          plugin: normalized.plugin || "Worker",
          category: normalized.category || "services",
          account: normalized.account || "",
          message: normalized.message || JSON.stringify(normalized),
        };
        setLogs((prev) => {
          if (prev.some((x) => x.id === item.id)) return prev;
          return [...prev.slice(-399), item];
        });
        if (item.level === "error" && canSendDesktopNotify("error")) {
          const p = readJson("target_app_prefs", { notifySound: "system" });
          window.electronAPI?.notify?.({
            title: `Ошибка • ${item.plugin}`,
            body: String(item.message || "").slice(0, 140),
            silent: p.notifySound === "mute",
          });
        }
      };

      socket.on("log", onLog);
      socket.on("plugin_log", onLog);
    };

    init();

    return () => {
      cancelled = true;
      if (intervalId) clearInterval(intervalId);
      if (socket) socket.disconnect();
      socketRef.current = null;
    };
  }, [workerUrl, token, syncAll]);

  const disconnectWorker = useCallback(() => {
    localStorage.removeItem("worker_token");
    localStorage.removeItem("worker_url");
    localStorage.removeItem("worker_raw_token");
    localStorage.removeItem("funpay_golden_key");
    localStorage.removeItem("cache_fp_profile");
    localStorage.removeItem("cache_fp_lots");
    localStorage.removeItem("cache_fp_chats");
    localStorage.removeItem("cache_fp_orders");
    setWorkerUrlState("");
    setTokenState("");
    setProfile(null);
    setLotsData({ lots: [], total_lots_count: 0, active_lots_count: 0, global_hidden: false });
    setChats([]);
    setOrders([]);
  }, []);

  const logout = useCallback(() => {
    localStorage.removeItem("tg_verified");
    disconnectWorker();
  }, [disconnectWorker]);

  return (
    <PulseContext.Provider
      value={{
        workerUrl,
        token,
        socketConnected,
        workerOnline,
        workerError,
        syncing,
        profile,
        setProfile,
        lotsData,
        setLotsData,
        chats,
        setChats,
        orders,
        setOrders,
        stats,
        plugins,
        setPlugins,
        autoBump,
        setAutoBump,
        autoDeliveryRules,
        setAutoDeliveryRules,
        autoReplyRules,
        setAutoReplyRules,
        licenseInfo,
        appPrefs,
        updateAppPrefs,
        canSendDesktopNotify,
        logs,
        clearLogs: async () => {
          setLogs([]);
          try {
            await clearSystemLogs();
          } catch {
            // ignore
          }
        },
        chatMsgsCacheRef,
        updateAuth,
        syncAll,
        disconnectWorker,
        logout,
      }}
    >
      {children}
    </PulseContext.Provider>
  );
}

export function usePulse() {
  const ctx = useContext(PulseContext);
  if (!ctx) throw new Error("usePulse must be used within PulseProvider");
  return ctx;
}

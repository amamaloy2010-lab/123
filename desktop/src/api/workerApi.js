import axios from "axios";

export const DEFAULT_REMOTE_URL = "https://funpay-target-api.onrender.com";
export const DEFAULT_LOCAL_URL = "http://127.0.0.1:8000";

export function getWorkerBaseUrl() {
  return (localStorage.getItem("worker_url") || DEFAULT_LOCAL_URL).replace(/\/+$/, "");
}

export function getWorkerToken() {
  return localStorage.getItem("worker_token") || "";
}

export function formatWorkerError(err, fallback = "Ошибка запроса к Worker") {
  const detail = err?.response?.data?.detail || err?.response?.data?.error;
  if (detail) return String(detail);
  const msg = String(err?.message || "");
  if (
    msg === "Network Error" ||
    err?.code === "ERR_NETWORK" ||
    err?.code === "ECONNREFUSED"
  ) {
    return "Нет связи с VPS Worker (сервер перезапускается или остановлен)";
  }
  if (err?.code === "ECONNABORTED" || msg.toLowerCase().includes("timeout")) {
    return "Превышено время ожидания ответа от Worker";
  }
  return msg || fallback;
}

export function createClient(customBaseUrl, customToken) {
  const baseURL = (customBaseUrl || getWorkerBaseUrl()).replace(/\/+$/, "");
  const token = customToken ?? getWorkerToken();
  const client = axios.create({
    baseURL,
    timeout: 45000,
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });

  client.interceptors.response.use(
    (resp) => resp,
    async (error) => {
      const cfg = error?.config;
      const detail = String(error?.response?.data?.detail || "");
      const isWorkerAuthErr =
        detail === "Invalid or expired token" ||
        detail === "Missing bearer token" ||
        !String(cfg?.url || "").includes("/api/funpay/connect");
      if (
        error?.response?.status === 401 &&
        cfg &&
        !cfg._retriedAuth &&
        isWorkerAuthErr &&
        !String(cfg.url || "").includes("/api/auth") &&
        !String(cfg.url || "").includes("/api/vps/connect")
      ) {
        cfg._retriedAuth = true;
        const isLocal = baseURL.includes("127.0.0.1") || baseURL.includes("localhost");
        const candidates = [
          localStorage.getItem("worker_raw_token"),
          ...(isLocal ? ["ft_local_dev_token", "dev_worker_key_change_me"] : []),
        ].filter(Boolean);

        for (const wk of candidates) {
          try {
            const authResp = await axios.post(`${baseURL}/api/auth`, { worker_key: wk }, { timeout: 5000 });
            const newJwt = authResp?.data?.access_token;
            if (newJwt) {
              localStorage.setItem("worker_token", newJwt);
              localStorage.setItem("worker_raw_token", wk);
              cfg.headers = cfg.headers || {};
              cfg.headers.Authorization = `Bearer ${newJwt}`;
              return client.request(cfg);
            }
          } catch {
            // try next key candidate
          }
        }
      }
      return Promise.reject(error);
    }
  );

  return client;
}

// Auth
export async function getBotInfo(baseUrl) {
  const { data } = await createClient(baseUrl, "").get("/api/auth/bot-info");
  return data;
}

export async function miniappLogin(initData, baseUrl) {
  const { data } = await createClient(baseUrl, "").post("/api/auth/miniapp-login", { init_data: initData }, { timeout: 15000 });
  return data;
}

export async function requestTelegramCode(baseUrl) {
  const { data } = await createClient(baseUrl, "").post("/api/auth/generate-code");
  return data;
}

export async function checkTelegramStatus(baseUrl, code) {
  const { data } = await createClient(baseUrl, "").get(`/api/auth/check-status/${encodeURIComponent(code)}`);
  return data;
}

// Worker & License
export async function checkWorkerHealth(baseUrl) {
  const { data } = await createClient(baseUrl, "").get("/health", { timeout: 25000 });
  return data;
}

export async function connectWorker(baseUrl, token) {
  const { data } = await createClient(baseUrl, token).post("/api/vps/connect", { worker_token: token });
  return data;
}

export async function getLicenseStatus() {
  const { data } = await createClient().get("/api/license/check");
  return data;
}

// FunPay Profile
export async function connectFunPay(golden_key) {
  const { data } = await createClient().post("/api/funpay/connect", { golden_key }, { timeout: 45000 });
  return data;
}

export async function getFunPayProfile(refresh = false) {
  const { data } = await createClient().get("/api/funpay/profile", {
    params: refresh ? { refresh: true } : undefined,
    // Не даём UI висеть вечно, если FunPay недоступен с сервера
    timeout: refresh ? 30000 : 20000,
  });
  return data;
}

// Lots
export async function getLots(refresh = false) {
  const { data } = await createClient().get("/api/lots", {
    params: refresh ? { refresh: true } : undefined,
  });
  return data;
}

export async function toggleLot(lotId, active) {
  const { data } = await createClient().post(`/api/lots/${lotId}/toggle`, { active });
  return data;
}

export async function updateLotPrice(lotId, price) {
  const { data } = await createClient().patch(`/api/lots/${lotId}/price`, { price: Number(price) });
  return data;
}

export async function bulkUpdateLots(lotIds, active) {
  const { data } = await createClient().post(
    "/api/lots/bulk",
    { lot_ids: lotIds, active },
    { timeout: 180000 }
  );
  return data;
}

export async function raiseLots(categoryIds = null, categoryNames = null) {
  const { data } = await createClient().post("/api/lots/raise", {
    category_ids: categoryIds,
    category_names: categoryNames,
  });
  return data;
}

export async function setGlobalHide(hidden) {
  const { data } = await createClient().post("/api/lots/global-hide", { hidden });
  return data;
}

export async function discoverAllLots(mode = "all", onlyUnscanned = false, stop = false) {
  const { data } = await createClient().post("/api/lots/discover", {
    mode,
    only_unscanned: onlyUnscanned,
    stop,
  });
  return data;
}

export async function getLotsDiscoverStatus() {
  const { data } = await createClient().get("/api/lots/discover-status");
  return data;
}

export async function importLotSource(source) {
  const { data } = await createClient().post(
    "/api/lots/import-source",
    { source },
    { timeout: 30000 }
  );
  return data;
}

// Chats
export async function getChats(refresh = false) {
  const { data } = await createClient().get("/api/chats", {
    params: refresh ? { refresh: true } : undefined,
  });
  return data;
}

export async function getChatMessages(chatId) {
  const { data } = await createClient().get(`/api/chats/${chatId}/messages`);
  return data;
}

export async function getChatByUsername(username) {
  const { data } = await createClient().get(`/api/chats/by-user/${encodeURIComponent(username)}`);
  return data;
}

export async function sendChatMessage(chatId, text) {
  const { data } = await createClient().post(`/api/chats/${chatId}/send`, { text });
  return data;
}

export async function getAutoReplyRules() {
  const { data } = await createClient().get("/api/chats/autoreply/rules");
  return data;
}

export async function createAutoReplyRule(keyword, response_text) {
  const { data } = await createClient().post("/api/chats/autoreply/rules", {
    keyword,
    response_text,
    is_active: true,
  });
  return data;
}

export async function deleteAutoReplyRule(id) {
  const { data } = await createClient().delete(`/api/chats/autoreply/rules/${id}`);
  return data;
}

// Orders & AutoDelivery
export async function getOrders(refresh = false) {
  const { data } = await createClient().get("/api/orders", {
    params: refresh ? { refresh: true } : undefined,
  });
  return data;
}

export async function deliverOrder(orderId, text) {
  const { data } = await createClient().post(`/api/orders/${encodeURIComponent(orderId)}/deliver`, { text });
  return data;
}

export async function changeOrderStatus(orderId, action) {
  const { data } = await createClient().post(`/api/orders/${encodeURIComponent(orderId)}/status`, { action });
  return data;
}

export async function getAutoDeliveryRules() {
  const { data } = await createClient().get("/api/orders/autodelivery/rules");
  return data;
}

export async function createAutoDeliveryRule(lot_keyword, delivery_text) {
  const { data } = await createClient().post("/api/orders/autodelivery/rules", {
    lot_keyword,
    delivery_text,
    is_active: true,
  });
  return data;
}

export async function deleteAutoDeliveryRule(id) {
  const { data } = await createClient().delete(`/api/orders/autodelivery/rules/${id}`);
  return data;
}

// Stats, Plugins, Settings
export async function getFinanceOverview({ period = "week", start, end } = {}) {
  const params = start ? { start, end: end || start } : { period };
  const { data } = await createClient().get("/api/stats/finance", { params, timeout: 30000 });
  return data;
}

export async function syncAllFinanceHistory(force = false) {
  const { data } = await createClient().post("/api/stats/sync-all", null, {
    params: force ? { force: true } : undefined,
    timeout: 15000,
  });
  return data;
}

export async function getFinanceSyncStatus() {
  const { data } = await createClient().get("/api/stats/sync-status", { timeout: 10000 });
  return data;
}

export async function getStatsSummary(period = "week") {
  const { data } = await createClient().get("/api/stats/summary", { params: { period } });
  return data;
}

export async function getPlugins() {
  const { data } = await createClient().get("/api/plugins");
  return data;
}

export async function startPlugin(name) {
  const { data } = await createClient().post(`/api/plugins/${encodeURIComponent(name)}/start`);
  return data;
}

export async function stopPlugin(name) {
  const { data } = await createClient().post(`/api/plugins/${encodeURIComponent(name)}/stop`);
  return data;
}

export async function getSetting(key) {
  const { data } = await createClient().get(`/api/settings/${encodeURIComponent(key)}`);
  return data;
}

export async function setSetting(key, value) {
  const { data } = await createClient().put(`/api/settings/${encodeURIComponent(key)}`, { value: String(value) });
  return data;
}

// Proxies
export async function getProxies() {
  const { data } = await createClient().get("/api/proxies");
  return data;
}

export async function addProxy(address) {
  const { data } = await createClient().post("/api/proxies", { address });
  return data;
}

export async function importProxies(text) {
  const { data } = await createClient().post("/api/proxies/import", { text });
  return data;
}

export async function checkAllProxies() {
  const { data } = await createClient().post("/api/proxies/check-all", {}, { timeout: 30000 });
  return data;
}

export async function deleteProxy(id) {
  const { data } = await createClient().delete(`/api/proxies/${encodeURIComponent(id)}`);
  return data;
}

// Прокси для FunPay (настройка пользователя в приложении)
export async function getFunpayProxy() {
  const { data } = await createClient().get("/api/funpay-proxy");
  return data;
}

export async function testFunpayProxy(address) {
  const { data } = await createClient().post(
    "/api/funpay-proxy/test",
    { address },
    { timeout: 45000 }
  );
  return data;
}

export async function saveFunpayProxy(address) {
  const { data } = await createClient().put(
    "/api/funpay-proxy",
    { address },
    { timeout: 45000 }
  );
  return data;
}

export async function disableFunpayProxy() {
  const { data } = await createClient().post("/api/funpay-proxy/disable");
  return data;
}

export async function toggleFunpayProxy(enabled, address = "") {
  const { data } = await createClient().post(
    "/api/funpay-proxy/toggle",
    { enabled: Boolean(enabled), address },
    { timeout: 45000 }
  );
  return data;
}

export async function clearFunpayProxy() {
  const { data } = await createClient().delete("/api/funpay-proxy");
  return data;
}

// VPS Transfer
export async function exportVpsBackup(sections, password) {
  const { data } = await createClient().post("/api/transfer/export", { sections, password });
  return data;
}

export async function importVpsBackup(blob, password) {
  const { data } = await createClient().post("/api/transfer/import", { blob, password });
  return data;
}

// Telegram Notifications
export async function getTgNotifyConfig() {
  const { data } = await createClient().get("/api/telegram-notify");
  return data;
}

export async function saveTgNotifyConfig(cfg) {
  const { data } = await createClient().put("/api/telegram-notify", cfg);
  return data;
}

export async function testTgNotify() {
  const { data } = await createClient().post("/api/telegram-notify/test");
  return data;
}

export async function getSystemLogs(params = {}) {
  const { data } = await createClient().get("/api/logs", { params });
  return data;
}

export async function clearSystemLogs() {
  const { data } = await createClient().delete("/api/logs");
  return data;
}

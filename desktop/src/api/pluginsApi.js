import axios from "axios";

function getClient() {
  const baseURL = localStorage.getItem("worker_url");
  const token = localStorage.getItem("worker_token");

  if (!baseURL) {
    throw new Error("Адрес воркера не задан");
  }

  return axios.create({
    baseURL,
    timeout: 45000,
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
}

export async function fetchPlugins() {
  const { data } = await getClient().get("/api/plugins");
  return data;
}

export async function startPlugin(name) {
  const { data } = await getClient().post(
    `/api/plugins/${encodeURIComponent(name)}/start`
  );
  return data;
}

export async function stopPlugin(name) {
  const { data } = await getClient().post(
    `/api/plugins/${encodeURIComponent(name)}/stop`
  );
  return data;
}

export async function fetchAutoRobuxState(refresh = false) {
  const { data } = await getClient().get("/api/autorobux/state", {
    params: refresh ? { refresh: true } : {},
    // Обычный опрос должен быть быстрым: state не ходит в FunPay.
    // Refresh может дёрнуть историю заказов — даём больше времени.
    timeout: refresh ? 60000 : 20000,
  });
  return data;
}

export async function updateAutoRobuxConfig(patch) {
  const { data } = await getClient().post("/api/autorobux/config", { patch });
  return data;
}

export async function deleteAutoRobuxKey() {
  const { data } = await getClient().delete("/api/autorobux/key");
  return data;
}

export async function checkAutoRobuxConnection() {
  const { data } = await getClient().post("/api/autorobux/check-rbx");
  return data;
}

export async function syncAutoRobuxOrder(orderId) {
  const { data } = await getClient().post(`/api/autorobux/orders/${encodeURIComponent(orderId)}/sync`);
  return data;
}

export async function forceAutoRobuxOrder(orderId) {
  const { data } = await getClient().post(`/api/autorobux/orders/${encodeURIComponent(orderId)}/force`);
  return data;
}

export async function cancelAutoRobuxOrder(orderId) {
  const { data } = await getClient().post(`/api/autorobux/orders/${encodeURIComponent(orderId)}/cancel`);
  return data;
}

export async function greetAutoRobuxOrder(orderId) {
  const { data } = await getClient().post(`/api/autorobux/orders/${encodeURIComponent(orderId)}/greet`);
  return data;
}

export async function resumeAutoRobuxOrders(orderIds = null, force = false) {
  const payload = orderIds ? { order_ids: orderIds, force } : {};
  const { data } = await getClient().post("/api/autorobux/resume-orders", payload);
  return data;
}

export async function clearAutoRobuxOrders(mode = "selected", orderIds = []) {
  const { data } = await getClient().post("/api/autorobux/orders/clear", {
    mode,
    order_ids: orderIds,
  });
  return data;
}

export async function inspectAutoRobuxTarget(target) {
  const { data } = await getClient().get("/api/autorobux/inspect-roblox", {
    params: { target },
    timeout: 15000,
  });
  return data;
}

export async function createAutoRobuxTestSale(robux = 30) {
  const { data } = await getClient().post("/api/autorobux/test-sale", { robux });
  return data;
}

export async function upsertAutoRobuxMerchant(payload) {
  const { data } = await getClient().post("/api/autorobux/merchants", payload);
  return data;
}

export async function deleteAutoRobuxMerchant(merchantId) {
  const { data } = await getClient().delete(`/api/autorobux/merchants/${encodeURIComponent(merchantId)}`);
  return data;
}

export async function checkAutoRobuxMerchant(merchantId) {
  const { data } = await getClient().post(`/api/autorobux/merchants/${encodeURIComponent(merchantId)}/check`);
  return data;
}

export async function manualDeliverAutoRobuxOrder(orderId, payload) {
  const { data } = await getClient().post(
    `/api/autorobux/orders/${encodeURIComponent(orderId)}/manual-deliver`,
    payload,
    { timeout: 30000 }
  );
  return data;
}

// --- AutoResponder ---
export async function fetchAutoResponderState() {
  const { data } = await getClient().get("/api/autoresponder/state", { timeout: 20000 });
  return data;
}

export async function updateAutoResponderConfig(patch) {
  const { data } = await getClient().post("/api/autoresponder/config", { patch });
  return data;
}

export async function testAutoResponder(chatId, kind = "greeting", rating = 5) {
  const { data } = await getClient().post(
    "/api/autoresponder/test",
    { chat_id: Number(chatId), kind, rating: Number(rating) },
    { timeout: 20000 }
  );
  return data;
}

export async function simulateAutoResponder(text, buyerName = "Покупатель") {
  const { data } = await getClient().post("/api/autoresponder/simulate", {
    text: String(text || ""),
    buyer_name: String(buyerName || "Покупатель"),
  });
  return data;
}

// --- RentSteam ---
export async function fetchRentSteamState() {
  const { data } = await getClient().get("/api/rentsteam/state", { timeout: 20000 });
  return data;
}

export async function updateRentSteamConfig(patch) {
  const { data } = await getClient().post("/api/rentsteam/config", { patch });
  return data;
}

export async function createRentSteamGroup(payload) {
  const { data } = await getClient().post("/api/rentsteam/groups", payload);
  return data;
}

export async function updateRentSteamGroup(groupId, payload) {
  const { data } = await getClient().put(`/api/rentsteam/groups/${encodeURIComponent(groupId)}`, payload);
  return data;
}

export async function deleteRentSteamGroup(groupId) {
  const { data } = await getClient().delete(`/api/rentsteam/groups/${encodeURIComponent(groupId)}`);
  return data;
}

export async function inspectRentSteamGroupLots(groupId) {
  const { data } = await getClient().post(`/api/rentsteam/groups/${encodeURIComponent(groupId)}/inspect-lots`);
  return data;
}

export async function parseRentSteamMaFile(raw) {
  const { data } = await getClient().post("/api/rentsteam/parse-mafile", { raw });
  return data;
}

export async function createRentSteamAccount(payload) {
  const { data } = await getClient().post("/api/rentsteam/accounts", payload);
  return data;
}

export async function updateRentSteamAccount(accountId, payload) {
  const { data } = await getClient().put(`/api/rentsteam/accounts/${encodeURIComponent(accountId)}`, payload);
  return data;
}

export async function deleteRentSteamAccount(accountId) {
  const { data } = await getClient().delete(`/api/rentsteam/accounts/${encodeURIComponent(accountId)}`);
  return data;
}

export async function fetchRentSteamCode(accountId) {
  const { data } = await getClient().post(`/api/rentsteam/accounts/${encodeURIComponent(accountId)}/code`);
  return data;
}

export async function releaseRentSteamAccount(accountId, payload = {}) {
  const { data } = await getClient().post(`/api/rentsteam/accounts/${encodeURIComponent(accountId)}/release`, payload, { timeout: 60000 });
  return data;
}

export async function changeRentSteamPassword(accountId, payload = {}) {
  const { data } = await getClient().post(`/api/rentsteam/accounts/${encodeURIComponent(accountId)}/change-password`, payload, { timeout: 60000 });
  return data;
}

export async function issueManualRentSteam(payload) {
  const { data } = await getClient().post("/api/rentsteam/rentals/manual", payload);
  return data;
}

export async function extendRentSteamRental(rentalId, addMinutes = 60, notifyChat = true) {
  const { data } = await getClient().post(`/api/rentsteam/rentals/${encodeURIComponent(rentalId)}/extend`, {
    add_minutes: Number(addMinutes),
    notify_chat: notifyChat,
  });
  return data;
}

export async function finishRentSteamRental(rentalId, notifyChat = true) {
  const { data } = await getClient().post(`/api/rentsteam/rentals/${encodeURIComponent(rentalId)}/finish`, {
    notify_chat: notifyChat,
  }, { timeout: 60000 });
  return data;
}

export async function sendRentSteamRentalCode(rentalId) {
  const { data } = await getClient().post(`/api/rentsteam/rentals/${encodeURIComponent(rentalId)}/send-code`);
  return data;
}

export async function simulateRentSteamCommand(text, chatId = "", buyer = "Покупатель") {
  const { data } = await getClient().post("/api/rentsteam/simulate", { text, chat_id: String(chatId || ""), buyer });
  return data;
}

export async function resetRentSteamTemplates() {
  const { data } = await getClient().post("/api/rentsteam/config/reset-templates");
  return data;
}

export async function bulkImportRentSteamAccounts(payload) {
  const { data } = await getClient().post("/api/rentsteam/accounts/bulk", payload);
  return data;
}

export async function grantRentSteamReviewBonus(rentalId, payload = {}) {
  const { data } = await getClient().post(`/api/rentsteam/rentals/${encodeURIComponent(rentalId)}/grant-bonus`, payload);
  return data;
}

export async function addRentSteamBlacklist(payload) {
  const { data } = await getClient().post("/api/rentsteam/blacklist", payload);
  return data;
}

export async function removeRentSteamBlacklist(entryId) {
  const { data } = await getClient().delete(`/api/rentsteam/blacklist/${encodeURIComponent(entryId)}`);
  return data;
}

export async function applyRentSteamPendingExtension(pendingId, selector, notifyChat = true) {
  const { data } = await getClient().post(`/api/rentsteam/pending-extensions/${encodeURIComponent(pendingId)}/apply`, {
    selector: String(selector || ""),
    notify_chat: notifyChat,
  });
  return data;
}

export async function syncRentSteamOrders() {
  const { data } = await getClient().post("/api/rentsteam/sync-orders", {}, { timeout: 35000 });
  return data;
}

export async function syncRentSteamLots() {
  const { data } = await getClient().post("/api/rentsteam/sync-lots", {}, { timeout: 45000 });
  return data;
}

export async function resendRentSteamCredentials(rentalId) {
  const { data } = await getClient().post(`/api/rentsteam/rentals/${encodeURIComponent(rentalId)}/resend`);
  return data;
}

export async function editRentSteamRental(rentalId, payload) {
  const { data } = await getClient().post(`/api/rentsteam/rentals/${encodeURIComponent(rentalId)}/edit`, payload);
  return data;
}

export async function pauseRentSteamRental(rentalId, paused = null) {
  const { data } = await getClient().post(`/api/rentsteam/rentals/${encodeURIComponent(rentalId)}/pause`, { paused });
  return data;
}

export async function resetRentSteamRental(rentalId, minutes = null, notifyChat = true, options = {}) {
  const { data } = await getClient().post(`/api/rentsteam/rentals/${encodeURIComponent(rentalId)}/reset`, {
    minutes,
    notify_chat: notifyChat,
    new_account: Boolean(options?.newAccount),
    account_id: String(options?.accountId || ""),
  });
  return data;
}

export async function fulfillWaitingRentSteam(rentalId, accountId = "", minutes = null, notifyChat = true) {
  const { data } = await getClient().post(`/api/rentsteam/rentals/${encodeURIComponent(rentalId)}/fulfill`, {
    account_id: accountId,
    minutes,
    notify_chat: notifyChat,
  });
  return data;
}

export async function sendCustomRentSteamMessage(rentalId, text) {
  const { data } = await getClient().post(`/api/rentsteam/rentals/${encodeURIComponent(rentalId)}/message`, { text });
  return data;
}

export async function clearRentSteamRentals(mode = "finished", rentalIds = []) {
  const { data } = await getClient().post("/api/rentsteam/rentals/clear", { mode, rental_ids: rentalIds });
  return data;
}

// --- AutoTicket ---
export async function fetchAutoTicketState() {
  const { data } = await getClient().get("/api/autoticket/state", { timeout: 20000 });
  return data;
}

export async function updateAutoTicketConfig(patch) {
  const { data } = await getClient().post("/api/autoticket/config", { patch }, { timeout: 20000 });
  return data;
}

export async function testAutoTicketConnection() {
  const { data } = await getClient().post("/api/autoticket/test-connection", null, { timeout: 30000 });
  return data;
}

export async function scanAutoTicketOverdue() {
  const { data } = await getClient().post("/api/autoticket/scan", null, { timeout: 60000 });
  return data;
}

export async function sendAutoTicket(orderIds = null, { respectCooldown = false, messageOverride = "" } = {}) {
  const { data } = await getClient().post(
    "/api/autoticket/send",
    {
      order_ids: orderIds,
      respect_cooldown: Boolean(respectCooldown),
      message_override: String(messageOverride || ""),
    },
    { timeout: 35000 }
  );
  return data;
}

export async function clearAutoTicketCooldown(orderId = null) {
  const { data } = await getClient().post("/api/autoticket/cooldown/clear", { order_id: orderId });
  return data;
}

export async function clearAutoTicketHistory() {
  const { data } = await getClient().post("/api/autoticket/history/clear");
  return data;
}

// --- AutoRefund ---
export async function fetchAutoRefundState() {
  const { data } = await getClient().get("/api/autorefund/state", { timeout: 20000 });
  return data;
}

export async function updateAutoRefundConfig(patch) {
  const { data } = await getClient().post("/api/autorefund/config", { patch }, { timeout: 20000 });
  return data;
}

export async function addAutoRefundBlacklist(username, reason = "Добавлен вручную") {
  const { data } = await getClient().post("/api/autorefund/blacklist", { username, reason });
  return data;
}

export async function removeAutoRefundBlacklist(username) {
  const { data } = await getClient().delete(`/api/autorefund/blacklist/${encodeURIComponent(username)}`);
  return data;
}

export async function clearAutoRefundHistory() {
  const { data } = await getClient().post("/api/autorefund/history/clear");
  return data;
}

// --- AutoStars ---
export async function fetchAutoStarsState() {
  const { data } = await getClient().get("/api/autostars/state", { timeout: 20000 });
  return data;
}

export async function updateAutoStarsConfig(patch) {
  const { data } = await getClient().post("/api/autostars/config", { patch }, { timeout: 25000 });
  return data;
}

export async function clearAutoStarsSecret(kind) {
  const { data } = await getClient().delete(`/api/autostars/secrets/${encodeURIComponent(kind)}`);
  return data;
}

export async function preflightAutoStars(testUsername = "") {
  const { data } = await getClient().post(
    "/api/autostars/preflight",
    { test_username: testUsername },
    { timeout: 35000 }
  );
  return data;
}

export async function manualDeliverAutoStars(username, quantity, orderId = "") {
  const { data } = await getClient().post(
    "/api/autostars/manual-deliver",
    { username, quantity: Number(quantity), order_id: orderId },
    { timeout: 120000 }
  );
  return data;
}

export async function recheckAutoStarsOrder(orderId) {
  const { data } = await getClient().post(`/api/autostars/orders/${encodeURIComponent(orderId)}/recheck`, null, {
    timeout: 35000,
  });
  return data;
}

export async function retryAutoStarsOrder(orderId) {
  const { data } = await getClient().post(`/api/autostars/orders/${encodeURIComponent(orderId)}/retry`, null, {
    timeout: 120000,
  });
  return data;
}

export async function resolveAutoStarsUsername(orderId, username) {
  const { data } = await getClient().post(
    `/api/autostars/orders/${encodeURIComponent(orderId)}/resolve-username`,
    { username },
    { timeout: 120000 }
  );
  return data;
}

export async function clearAutoStarsOrders(mode = "done") {
  const { data } = await getClient().post("/api/autostars/orders/clear", { mode });
  return data;
}

export async function installAutoStarsTonutils() {
  const { data } = await getClient().post("/api/autostars/install-tonutils", null, { timeout: 130000 });
  return data;
}

export async function refreshAutoStarsLots() {
  const { data } = await getClient().post("/api/autostars/lots/refresh", null, { timeout: 45000 });
  return data;
}

export async function inspectAutoStarsLotsTags() {
  const { data } = await getClient().post("/api/autostars/lots/inspect-tags", null, { timeout: 30000 });
  return data;
}

// --- AutoSMM ---
export async function fetchAutoSmmState() {
  const { data } = await getClient().get("/api/autosmm/state", { timeout: 20000 });
  return data;
}

export async function updateAutoSmmConfig(patch) {
  const { data } = await getClient().post("/api/autosmm/config", { patch }, { timeout: 25000 });
  return data;
}

export async function clearAutoSmmSecret(kind) {
  const { data } = await getClient().delete(`/api/autosmm/secrets/${encodeURIComponent(kind)}`);
  return data;
}

export async function checkAutoSmmBalances() {
  const { data } = await getClient().post("/api/autosmm/balances", null, { timeout: 25000 });
  return data;
}

export async function fetchAutoSmmServices(slot = "api1") {
  const { data } = await getClient().get(`/api/autosmm/services/${encodeURIComponent(slot)}`, { timeout: 35000 });
  return data;
}

export async function manualCreateAutoSmmOrder(serviceId, link, quantity, apiSlot = "api1") {
  const { data } = await getClient().post(
    "/api/autosmm/manual-order",
    { service_id: Number(serviceId), link, quantity: Number(quantity), api_slot: apiSlot },
    { timeout: 30000 }
  );
  return data;
}

export async function submitAutoSmmOrderLink(orderId, link, autoStart = true) {
  const { data } = await getClient().post(
    `/api/autosmm/orders/${encodeURIComponent(orderId)}/submit-link`,
    { link, auto_start: autoStart },
    { timeout: 30000 }
  );
  return data;
}

export async function retryAutoSmmOrder(orderId) {
  const { data } = await getClient().post(`/api/autosmm/orders/${encodeURIComponent(orderId)}/retry`, null, { timeout: 30000 });
  return data;
}

export async function checkAutoSmmOrder(orderId) {
  const { data } = await getClient().post(`/api/autosmm/orders/${encodeURIComponent(orderId)}/check`, null, { timeout: 25000 });
  return data;
}

export async function refillAutoSmmOrder(orderId) {
  const { data } = await getClient().post(`/api/autosmm/orders/${encodeURIComponent(orderId)}/refill`, null, { timeout: 25000 });
  return data;
}

export async function cancelAutoSmmOrder(orderId) {
  const { data } = await getClient().post(`/api/autosmm/orders/${encodeURIComponent(orderId)}/cancel`, null, { timeout: 25000 });
  return data;
}

export async function clearAutoSmmOrders(mode = "done") {
  const { data } = await getClient().post("/api/autosmm/orders/clear", { mode });
  return data;
}

export async function refreshAutoSmmLots() {
  const { data } = await getClient().post("/api/autosmm/lots/refresh", null, { timeout: 45000 });
  return data;
}

export async function inspectAutoSmmLotsTags() {
  const { data } = await getClient().post("/api/autosmm/lots/inspect-tags", null, { timeout: 30000 });
  return data;
}

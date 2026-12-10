import { useEffect, useState } from "react";
import { manualDeliverAutoRobuxOrder } from "../api/pluginsApi";

function guessOrderedRobux(description = "") {
  const m = String(description || "").match(
    /(\d[\d\s]{0,8})\s*(?:ед\.?\s*)?(?:robux|rbx|r\$|робукс\w*|рб)/i
  );
  if (!m) return 0;
  const val = parseInt(m[1].replace(/\s+/g, ""), 10);
  return Number.isFinite(val) && val > 0 ? val : 0;
}

function calcPassRobux(ordered, cfg) {
  if (!ordered || ordered <= 0) return "";
  const mode = cfg?.calc_mode || "after_fee";
  if (mode === "exact") return String(ordered);
  if (mode === "add_percent") {
    const pct = Math.max(0, Number(cfg?.calc_percent || 0));
    return String(Math.ceil(ordered * (1 + pct / 100)));
  }
  return String(Math.ceil(ordered / 0.7));
}

export default function ManualRobuxDeliverForm({
  order,
  autoOrder = null,
  autoCfg = null,
  onSuccess,
  onCancel,
}) {
  const oid = order?.order_id || autoOrder?.order_id || "";
  const [username, setUsername] = useState(
    autoOrder?.roblox_username || order?.roblox_username || ""
  );
  const [placeInput, setPlaceInput] = useState(
    autoOrder?.place_id ? String(autoOrder.place_id) : order?.place_id ? String(order.place_id) : ""
  );
  const [provRobux, setProvRobux] = useState(() => {
    if (autoOrder?.provider_robux) return String(autoOrder.provider_robux);
    if (order?.provider_robux) return String(order.provider_robux);
    const guessed = guessOrderedRobux(order?.description || "");
    return guessed > 0 ? calcPassRobux(guessed, autoCfg) : "";
  });
  const [notifyBuyer, setNotifyBuyer] = useState(true);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    setUsername(autoOrder?.roblox_username || order?.roblox_username || "");
    setPlaceInput(
      autoOrder?.place_id ? String(autoOrder.place_id) : order?.place_id ? String(order.place_id) : ""
    );
    if (autoOrder?.provider_robux) {
      setProvRobux(String(autoOrder.provider_robux));
    } else if (order?.provider_robux) {
      setProvRobux(String(order.provider_robux));
    } else {
      const guessed = guessOrderedRobux(order?.description || "");
      setProvRobux(guessed > 0 ? calcPassRobux(guessed, autoCfg) : "");
    }
    setErr("");
  }, [oid]);

  const handleSubmit = async (e) => {
    e?.preventDefault?.();
    if (!username.trim() || !placeInput.trim()) {
      setErr("Заполните ник Roblox и ссылку на плейс (или Place ID)");
      return;
    }
    setBusy(true);
    setErr("");
    try {
      const provNum = parseInt(String(provRobux || "").trim(), 10);
      const ordGuess =
        autoOrder?.ordered_robux ||
        order?.ordered_robux ||
        guessOrderedRobux(order?.description || "");
      const res = await manualDeliverAutoRobuxOrder(oid, {
        roblox_username: username.trim(),
        place_input: placeInput.trim(),
        provider_robux: Number.isFinite(provNum) && provNum > 0 ? provNum : null,
        ordered_robux: ordGuess > 0 ? ordGuess : null,
        buyer_username: order?.buyer || order?.buyer_username || autoOrder?.buyer_username || "",
        buyer_chat_id: Number(order?.buyer_chat_id || autoOrder?.buyer_chat_id || 0),
        description: String(order?.description || ""),
        notify_buyer: Boolean(notifyBuyer),
      });
      if (!res?.ok) {
        setErr(res?.error || res?.detail || "Не удалось отправить заказ в RBXCRATE");
        return;
      }
      onSuccess?.(res);
    } catch (ex) {
      setErr(ex?.response?.data?.detail || ex?.message || "Ошибка отправки заказа");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form
      onSubmit={handleSubmit}
      className="bg-[#0B0B0D] border border-[#22C55E]/30 rounded-xl p-3.5 space-y-3 text-xs"
    >
      <div className="flex items-center justify-between gap-2">
        <div className="font-semibold text-white">
          💎 Ручная выдача R$ по оплаченному заказу #{oid}
        </div>
        <span className="text-[11px] text-zinc-400">
          {autoOrder?.ordered_robux
            ? `Заказано: ${autoOrder.ordered_robux} R$`
            : order?.description
            ? order.description
            : ""}
        </span>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
        <div>
          <div className="text-[10px] text-zinc-400 mb-1">Ник Roblox</div>
          <input
            type="text"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            placeholder="Напр. Builderman"
            className="w-full bg-[#111114] border border-[#27272A] rounded-lg px-2.5 py-1.5 text-xs text-white outline-none focus:border-[#22C55E]"
          />
        </div>
        <div>
          <div className="text-[10px] text-zinc-400 mb-1">Ссылка на игру или Place ID</div>
          <input
            type="text"
            value={placeInput}
            onChange={(e) => setPlaceInput(e.target.value)}
            placeholder="roblox.com/games/... или ID"
            className="w-full bg-[#111114] border border-[#27272A] rounded-lg px-2.5 py-1.5 text-xs text-white outline-none focus:border-[#22C55E]"
          />
        </div>
        <div>
          <div className="text-[10px] text-zinc-400 mb-1">Сумма пасса (R$)</div>
          <input
            type="number"
            min="1"
            value={provRobux}
            onChange={(e) => setProvRobux(e.target.value)}
            placeholder="Авто по лоту"
            className="w-full bg-[#111114] border border-[#27272A] rounded-lg px-2.5 py-1.5 text-xs text-white outline-none focus:border-[#22C55E]"
          />
        </div>
      </div>

      <label className="flex items-center gap-2 text-[11px] text-zinc-300 cursor-pointer select-none">
        <input
          type="checkbox"
          checked={notifyBuyer}
          onChange={(e) => setNotifyBuyer(e.target.checked)}
          className="accent-[#22C55E] w-3.5 h-3.5"
        />
        Оповестить покупателя в чате о постановке в очередь и о поступлении робуксов
      </label>

      {err && (
        <div className="rounded-lg bg-red-500/10 border border-red-500/30 px-2.5 py-1.5 text-[11px] text-red-400">
          ⚠️ {err}
        </div>
      )}

      <div className="flex justify-end gap-2">
        {onCancel && (
          <button
            type="button"
            disabled={busy}
            onClick={onCancel}
            className="px-3 py-1.5 rounded-lg bg-[#18181B] border border-[#27272A] text-xs text-zinc-400 hover:text-white"
          >
            Отмена
          </button>
        )}
        <button
          type="submit"
          disabled={busy}
          className="px-3.5 py-1.5 rounded-lg bg-[#22C55E] text-black text-xs font-semibold hover:brightness-110 disabled:opacity-50"
        >
          {busy ? "Отправка..." : "🚀 Сохранить и выдать через RBXCRATE"}
        </button>
      </div>
    </form>
  );
}

import { useEffect, useMemo, useState } from "react";
import { inspectAutoRobuxTarget, manualDeliverAutoRobuxOrder } from "../api/pluginsApi";
import { DarkSwitch } from "./DarkControls";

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
  const [skipOwnership, setSkipOwnership] = useState(true);
  const [allowAmbiguous, setAllowAmbiguous] = useState(false);
  const [inspectBusy, setInspectBusy] = useState(false);
  const [inspectData, setInspectData] = useState(null);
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
    setInspectData(null);
    setAllowAmbiguous(false);
    setErr("");
  }, [oid]);

  const handleInspect = async (overrideTarget = null) => {
    const target = String(overrideTarget ?? placeInput ?? "").trim();
    if (!target) {
      setErr("Сначала введите ссылку на плейс/геймпасс или Place ID");
      return;
    }
    setInspectBusy(true);
    setErr("");
    try {
      const res = await inspectAutoRobuxTarget(target);
      setInspectData(res);
      if (res?.target_pass_price && !provRobux) {
        setProvRobux(String(res.target_pass_price));
      }
      if (res?.ok === false) {
        setErr(res.error || "Не удалось загрузить пассы с Roblox");
      }
    } catch (ex) {
      setErr(ex?.response?.data?.detail || ex?.message || "Ошибка проверки пассов Roblox");
    } finally {
      setInspectBusy(false);
    }
  };

  const onSalePasses = useMemo(() => {
    return (inspectData?.passes || []).filter((p) => p.is_for_sale && p.price > 0);
  }, [inspectData]);

  const exactMatches = useMemo(() => {
    const val = parseInt(String(provRobux || "").trim(), 10);
    if (!Number.isFinite(val) || val <= 0) return [];
    return onSalePasses.filter((p) => Number(p.price) === val);
  }, [onSalePasses, provRobux]);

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
        check_ownership: !skipOwnership,
        allow_ambiguous_price: Boolean(allowAmbiguous),
      });
      if (!res?.ok) {
        if (res?.passes && !inspectData?.passes?.length) {
          setInspectData({
            ok: true,
            place_id: res.order?.place_id,
            passes: res.passes,
          });
        }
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

      <div className="grid grid-cols-1 md:grid-cols-12 gap-2">
        <div className="md:col-span-3">
          <div className="text-[10px] text-zinc-400 mb-1">Ник Roblox</div>
          <input
            type="text"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            placeholder="Напр. Builderman"
            className="w-full bg-[#111114] border border-[#27272A] rounded-lg px-2.5 py-1.5 text-xs text-white outline-none focus:border-[#22C55E]"
          />
        </div>
        <div className="md:col-span-6">
          <div className="text-[10px] text-zinc-400 mb-1">Ссылка на игру/пасс или Place ID</div>
          <div className="flex gap-1.5">
            <input
              type="text"
              value={placeInput}
              onChange={(e) => setPlaceInput(e.target.value)}
              placeholder="roblox.com/games/... или ID"
              className="flex-1 bg-[#111114] border border-[#27272A] rounded-lg px-2.5 py-1.5 text-xs text-white outline-none focus:border-[#22C55E]"
            />
            <button
              type="button"
              disabled={inspectBusy || !placeInput.trim()}
              onClick={() => handleInspect()}
              title="Загрузить список GamePass этой игры и проверить цену"
              className="px-2.5 py-1.5 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-zinc-200 hover:border-[#22C55E]/60 shrink-0 disabled:opacity-40"
            >
              {inspectBusy ? "..." : "🔍 Пассы"}
            </button>
          </div>
        </div>
        <div className="md:col-span-3">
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

      {onSalePasses.length > 0 && (
        <div className="bg-[#111114] border border-[#1F1F24] rounded-lg p-2.5 space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
            <span className="text-zinc-400">
              Пассы на плейсе {inspectData?.place_id ? `#${inspectData.place_id}` : ""} (кликните для выбора суммы):
            </span>
            {exactMatches.length === 1 && (
              <span className="text-[#22C55E] font-medium">
                ✅ Уникальный пасс «{exactMatches[0].name}» ({exactMatches[0].price} R$) — купится именно он
              </span>
            )}
            {exactMatches.length > 1 && (
              <span className="text-amber-400 font-medium">
                ⚠️ Найдено {exactMatches.length} пасса за {exactMatches[0].price} R$ — RBXCRATE выбирает по сумме!
              </span>
            )}
          </div>
          <div className="flex flex-wrap gap-1.5 max-h-28 overflow-y-auto">
            {onSalePasses.map((p) => {
              const selected = Number(provRobux) === Number(p.price);
              return (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => setProvRobux(String(p.price))}
                  className={`px-2 py-1 rounded-md border text-[11px] transition ${
                    selected
                      ? "bg-[#22C55E]/15 border-[#22C55E] text-[#22C55E]"
                      : "bg-[#18181B] border-[#27272A] text-zinc-300 hover:border-zinc-500"
                  }`}
                >
                  {p.name} · <b>{p.price} R$</b>
                </button>
              );
            })}
          </div>
        </div>
      )}

      <div className="space-y-2">
        <div
          onClick={() => setSkipOwnership(!skipOwnership)}
          className="flex items-center justify-between gap-3 rounded-xl border border-[#1F1F24] bg-[#0C0C0E] px-3 py-2 text-[11px] text-zinc-300 cursor-pointer select-none hover:border-zinc-700"
        >
          <span>Не проверять владельца пасса (для чужих игр, напр. Sakadung, и групповых пассов)</span>
          <DarkSwitch checked={skipOwnership} onChange={setSkipOwnership} />
        </div>

        <div
          onClick={() => setNotifyBuyer(!notifyBuyer)}
          className="flex items-center justify-between gap-3 rounded-xl border border-[#1F1F24] bg-[#0C0C0E] px-3 py-2 text-[11px] text-zinc-300 cursor-pointer select-none hover:border-zinc-700"
        >
          <span>Оповестить покупателя в чате о постановке в очередь и о поступлении робуксов</span>
          <DarkSwitch checked={notifyBuyer} onChange={setNotifyBuyer} />
        </div>

        {exactMatches.length > 1 && (
          <div
            onClick={() => setAllowAmbiguous(!allowAmbiguous)}
            className="flex items-center justify-between gap-3 rounded-xl border border-amber-500/30 bg-amber-500/[0.06] px-3 py-2 text-[11px] text-amber-300 cursor-pointer select-none hover:border-amber-400/50"
          >
            <span>Разрешить покупку при совпадении цен нескольких пассов на этом плейсе</span>
            <DarkSwitch checked={allowAmbiguous} onChange={setAllowAmbiguous} tone="amber" />
          </div>
        )}
      </div>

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

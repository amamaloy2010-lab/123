import { useEffect, useState } from "react";
import {
  bulkUpdateLots,
  getSetting,
  raiseLots,
  setGlobalHide,
  setSetting,
  toggleLot,
  updateLotPrice,
} from "../api/workerApi";
import { usePulse } from "../context/PulseContext";
import FunPayLotDiscoveryBar from "../components/plugins/FunPayLotDiscoveryBar";

export default function LotsPage() {
  const { lotsData, setLotsData, profile, setProfile, autoBump, setAutoBump, syncAll, syncing } = usePulse();
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState("all"); // all | active | inactive
  const [selectedCat, setSelectedCat] = useState("ALL");
  const [autoFilter, setAutoFilter] = useState("all"); // all | auto | manual
  const [msg, setMsg] = useState("");
  const [togglingIds, setTogglingIds] = useState({});
  const [bumpModalOpen, setBumpModalOpen] = useState(false);
  const [bumpCats, setBumpCats] = useState(() => {
    try {
      const saved = JSON.parse(localStorage.getItem("cache_auto_bump_cats") || "[]");
      return Array.isArray(saved) ? saved : [];
    } catch {
      return [];
    }
  });
  const [raising, setRaising] = useState(false);
  const [raiseReport, setRaiseReport] = useState(null);

  useEffect(() => {
    getSetting("auto_bump_categories")
      .then((d) => {
        if (d?.value) {
          const parsed = JSON.parse(d.value);
          if (Array.isArray(parsed)) {
            setBumpCats(parsed);
            localStorage.setItem("cache_auto_bump_cats", JSON.stringify(parsed));
          }
        }
      })
      .catch(() => {});
  }, []);

  const saveBumpCats = async (nextList) => {
    setBumpCats(nextList);
    localStorage.setItem("cache_auto_bump_cats", JSON.stringify(nextList));
    try {
      await setSetting("auto_bump_categories", JSON.stringify(nextList));
    } catch {}
  };

  const handleRaiseNow = async (catsOverride = null) => {
    if (raising) return;
    setRaising(true);
    setMsg("Поднимаем лоты...");
    try {
      const targetCats = catsOverride !== null ? catsOverride : bumpCats.length > 0 ? bumpCats : null;
      const res = await raiseLots(null, targetCats);
      setRaiseReport(res);
      const rCnt = res?.raised?.length || 0;
      const cCnt = res?.cooldown?.length || 0;
      const eCnt = res?.errors?.length || 0;
      setMsg(`Поднято: ${rCnt} • На кд: ${cCnt}${eCnt ? ` • Ошибок: ${eCnt}` : ""}`);
      setTimeout(() => setMsg(""), 4000);
    } catch (err) {
      setMsg(err?.response?.data?.detail || err?.message || "Не удалось поднять лоты");
    } finally {
      setRaising(false);
    }
  };

  const allLots = lotsData?.lots || [];
  const activeCount = allLots.filter((l) => l.active).length;
  const inactiveCount = allLots.length - activeCount;

  // Build left category sidebar counts (Pulse style)
  const catCounts = {};
  for (const l of allLots) {
    const cat = l.subcategory || "FunPay";
    catCounts[cat] = (catCounts[cat] || 0) + 1;
  }
  const categories = Object.entries(catCounts).sort((a, b) => a[0].localeCompare(b[0]));

  const lots = allLots.filter((l) => {
    const cat = l.subcategory || "FunPay";
    if (selectedCat !== "ALL" && cat !== selectedCat) return false;
    if (filter === "active" && !l.active) return false;
    if (filter === "inactive" && l.active) return false;
    if (autoFilter === "auto" && !l.auto_delivery) return false;
    if (autoFilter === "manual" && l.auto_delivery) return false;
    const q = search.trim().toLowerCase();
    if (!q) return true;
    return (
      String(l.id).includes(q) ||
      (l.description || "").toLowerCase().includes(q) ||
      cat.toLowerCase().includes(q)
    );
  });

  // Group filtered lots by category
  const grouped = lots.reduce((acc, l) => {
    const cat = l.subcategory || "FunPay";
    if (!acc[cat]) acc[cat] = [];
    acc[cat].push(l);
    return acc;
  }, {});

  const handleToggle = async (lot) => {
    const lid = String(lot.id);
    if (togglingIds[lid]) return;
    const next = !lot.active;
    setTogglingIds((prev) => ({ ...prev, [lid]: true }));
    try {
      const res = await toggleLot(lot.id, next);
      const finalActive = res?.active !== undefined ? Boolean(res.active) : next;
      setLotsData((prev) => {
        const nextLots = (prev?.lots || []).map((item) =>
          String(item.id) === lid ? { ...item, active: finalActive } : item
        );
        return {
          ...(prev || {}),
          lots: nextLots,
          active_lots_count: nextLots.filter((l) => l.active).length,
        };
      });
    } catch (err) {
      setMsg(err?.response?.data?.detail || err?.message || "Не удалось изменить статус лота");
      setTimeout(() => setMsg(""), 4000);
    } finally {
      setTogglingIds((prev) => {
        const copy = { ...prev };
        delete copy[lid];
        return copy;
      });
    }
  };

  const handleBulk = async (active) => {
    const ids = lots
      .filter((l) => Boolean(l.active) !== active)
      .map((l) => l.id)
      .filter(Boolean);
    if (!ids.length) {
      setMsg(active ? "Все выбранные лоты уже включены" : "Все выбранные лоты уже выключены");
      setTimeout(() => setMsg(""), 2500);
      return;
    }
    const chunkSize = 5;
    let done = 0;
    try {
      for (let i = 0; i < ids.length; i += chunkSize) {
        const chunk = ids.slice(i, i + chunkSize);
        setMsg(`${active ? "Включаем" : "Выключаем"}: ${done} / ${ids.length}...`);
        const res = await bulkUpdateLots(chunk, active);
        const updatedSet = new Set(
          (res?.updated || []).map((u) => String(u?.lot_id || "")).filter(Boolean)
        );
        setLotsData((prev) => {
          if (!prev) return prev;
          const nextLots = (prev.lots || []).map((item) =>
            updatedSet.has(String(item.id)) ? { ...item, active } : item
          );
          return {
            ...prev,
            lots: nextLots,
            active_lots_count: nextLots.filter((l) => l.active).length,
          };
        });
        done += chunk.length;
      }
      setMsg(`${active ? "Включено" : "Выключено"} лотов: ${done}`);
      setTimeout(() => setMsg(""), 3000);
    } catch (err) {
      setMsg(err?.response?.data?.detail || err?.message || "Ошибка массового обновления");
    }
  };

  return (
    <div className="space-y-4">
      {/* Header matching Pulse Image 1 */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">Лоты</h1>
          <p className="text-xs text-zinc-400">Ваши предложения на FunPay</p>
        </div>

        <div className="flex items-center gap-2.5 flex-wrap">
          {msg && <span className="text-xs text-[#22C55E]">{msg}</span>}

          <div className="flex items-center gap-2 bg-[#111114] border border-[#1F1F24] rounded-xl px-3 py-1.5">
            <span className="text-xs text-zinc-300">↑ Автоподнятие</span>
            <button
              type="button"
              onClick={async () => {
                const next = !autoBump;
                try {
                  await setSetting("auto_bump", next ? "true" : "false");
                  setAutoBump(next);
                  localStorage.setItem("cache_auto_bump", String(next));
                } catch {}
              }}
              className={`w-9 h-5 rounded-full transition relative ${autoBump ? "bg-[#22C55E]" : "bg-zinc-700"}`}
            >
              <span
                className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition ${autoBump ? "left-4" : "left-0.5"}`}
              />
            </button>
            <button
              type="button"
              onClick={() => setBumpModalOpen(true)}
              className="ml-1 px-2 py-0.5 rounded-lg bg-[#18181D] border border-[#27272E] text-[11px] text-zinc-300 hover:text-white"
              title="Выбрать категории для автоподнятия"
            >
              ⚙ {bumpCats.length > 0 ? `(${bumpCats.length})` : "Все"}
            </button>
          </div>

          <button
            type="button"
            disabled={raising}
            onClick={() => handleRaiseNow(null)}
            className="px-3 py-1.5 rounded-xl bg-[#13251B] border border-[#22C55E]/50 text-xs font-medium text-[#22C55E] hover:bg-[#193525] disabled:opacity-50"
          >
            {raising ? "Поднятие..." : bumpCats.length > 0 ? `↑ Поднять (${bumpCats.length})` : "↑ Поднять все"}
          </button>

          <button
            type="button"
            onClick={async () => {
              const next = !profile?.global_hidden;
              await setGlobalHide(next);
              setProfile((p) => ({ ...(p || {}), global_hidden: next }));
            }}
            className="px-3 py-1.5 rounded-xl bg-[#111114] border border-[#23232A] text-xs text-zinc-300 hover:text-white"
          >
            {profile?.global_hidden ? "Показать на FunPay" : "Скрыть все"}
          </button>

          <button
            type="button"
            onClick={() => syncAll(true)}
            disabled={syncing}
            className="px-3 py-1.5 rounded-xl bg-[#111114] border border-[#23232A] text-xs text-white hover:bg-[#18181D]"
          >
            {syncing ? "Обновление..." : "↻ Обновить"}
          </button>
        </div>
      </div>

      {/* Top Filter Pills */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          {[
            ["all", "Все лоты", allLots.length],
            ["active", "В продаже", activeCount],
            ["inactive", "Выключенные", inactiveCount],
          ].map(([id, label, count]) => (
            <button
              key={id}
              type="button"
              onClick={() => setFilter(id)}
              className={`inline-flex items-center gap-2 px-3 py-1.5 rounded-xl text-xs font-medium border transition ${
                filter === id
                  ? "bg-[#13251B] border-[#22C55E] text-white"
                  : "bg-[#111114] border-[#1F1F24] text-zinc-400 hover:text-zinc-200"
              }`}
            >
              <span>{label}</span>
              <span className="px-1.5 py-0.5 rounded-md bg-[#09090B] text-[10px] text-zinc-300">{count}</span>
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => handleBulk(true)}
            className="px-3 py-1.5 rounded-xl bg-[#111114] border border-[#23232A] text-xs text-zinc-200 hover:bg-[#18181D]"
          >
            Включить все
          </button>
          <button
            type="button"
            onClick={() => handleBulk(false)}
            className="px-3 py-1.5 rounded-xl bg-[#111114] border border-orange-900/50 text-xs text-orange-300 hover:bg-orange-950/40"
          >
            Выключить все
          </button>
        </div>
      </div>

      <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl px-4 py-3">
        <FunPayLotDiscoveryBar
          onLotsUpdated={(m) => {
            if (m) {
              setMsg(m);
              setTimeout(() => setMsg(""), 4000);
            }
          }}
        />
      </div>

      {raiseReport && (
        <div className="bg-[#111114] border border-[#27272E] rounded-2xl p-4 space-y-2">
          <div className="flex items-center justify-between">
            <div className="text-xs font-semibold text-white">📈 Результат поднятия лотов</div>
            <button
              type="button"
              onClick={() => setRaiseReport(null)}
              className="text-xs text-zinc-400 hover:text-white"
            >
              ✕
            </button>
          </div>
          <div className="space-y-1 text-xs">
            {(raiseReport.raised || []).map((item, i) => (
              <div key={`r-${i}`} className="text-[#22C55E]">
                ✅ <b>{item.name}</b> — {item.message}
              </div>
            ))}
            {(raiseReport.cooldown || []).map((item, i) => (
              <div key={`c-${i}`} className="text-amber-300">
                ⏳ <b>{item.name}</b> — {item.message}
              </div>
            ))}
            {(raiseReport.errors || []).map((item, i) => (
              <div key={`e-${i}`} className="text-red-400">
                ❌ <b>{item.name}</b> — {item.message}
              </div>
            ))}
            {!(raiseReport.raised?.length || raiseReport.cooldown?.length || raiseReport.errors?.length) && (
              <div className="text-zinc-400">Нет активных лотов для выбранных категорий.</div>
            )}
          </div>
        </div>
      )}

      {/* Main Split: Left Categories + Right Lots List */}
      <div className="flex gap-4 items-start">
        {/* Left Category Sidebar */}
        <div className="w-56 shrink-0 bg-[#111114] border border-[#1F1F24] rounded-2xl p-2.5 space-y-1 max-h-[calc(100vh-250px)] overflow-y-auto">
          <div className="flex items-center justify-between px-2.5 py-1 text-[11px] text-zinc-500">
            <span>Категории</span>
            <span>{categories.length}</span>
          </div>

          <button
            type="button"
            onClick={() => setSelectedCat("ALL")}
            className={`w-full flex items-center justify-between px-2.5 py-2 rounded-xl text-xs transition border ${
              selectedCat === "ALL"
                ? "bg-[#13251B]/80 border-[#22C55E] text-white font-semibold"
                : "border-transparent text-zinc-400 hover:bg-[#16161B] hover:text-zinc-200"
            }`}
          >
            <span>Все категории</span>
            <span className="text-[11px] text-zinc-400">{allLots.length}</span>
          </button>

          {categories.map(([catName, count]) => (
            <button
              key={catName}
              type="button"
              onClick={() => setSelectedCat(catName)}
              className={`w-full flex items-center justify-between px-2.5 py-2 rounded-xl text-xs transition border text-left ${
                selectedCat === catName
                  ? "bg-[#13251B]/80 border-[#22C55E] text-white font-semibold"
                  : "border-transparent text-zinc-400 hover:bg-[#16161B] hover:text-zinc-200"
              }`}
            >
              <span className="truncate pr-2">{catName}</span>
              <span className="text-[11px] text-zinc-500 shrink-0">{count}</span>
            </button>
          ))}
        </div>

        {/* Right Lots Table */}
        <div className="flex-1 min-w-0 space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Название, категория или № лота"
              className="flex-1 min-w-[200px] bg-[#111114] border border-[#1F1F24] rounded-xl px-3.5 py-2 text-xs text-white focus:outline-none focus:border-[#22C55E]"
            />
            <select
              value={autoFilter}
              onChange={(e) => setAutoFilter(e.target.value)}
              className="bg-[#111114] border border-[#1F1F24] rounded-xl px-3 py-2 text-xs text-white"
            >
              <option value="all">Любая выдача</option>
              <option value="auto">Автовыдача</option>
              <option value="manual">Ручная</option>
            </select>
          </div>

          {Object.keys(grouped).length === 0 ? (
            <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-8 text-center text-xs text-zinc-400">
              Лоты не найдены.
            </div>
          ) : (
            <div className="space-y-4">
              {Object.entries(grouped).map(([catName, catLots]) => (
                <div key={catName} className="bg-[#111114] border border-[#1F1F24] rounded-2xl overflow-hidden">
                  <div className="px-4 py-2.5 bg-[#0D0D10] border-b border-[#1F1F24] flex items-center justify-between">
                    <div className="text-xs font-semibold text-white">
                      {catName} <span className="text-zinc-500 ml-1">{catLots.length}</span>
                    </div>
                    <button
                      type="button"
                      disabled={raising}
                      onClick={() => handleRaiseNow([catName])}
                      className="text-[11px] text-zinc-300 hover:text-[#22C55E] disabled:opacity-50"
                    >
                      ↑ Поднять
                    </button>
                  </div>

                  <div className="divide-y divide-[#1A1A20]">
                    {catLots.map((lot) => (
                      <div key={lot.id} className="px-4 py-3 flex items-center justify-between gap-4 hover:bg-[#141418]">
                        <div className="min-w-0 flex-1">
                          <div className="text-xs font-medium text-white truncate">
                            {lot.description || lot.title || `Лот #${lot.id}`}
                          </div>
                          <div className="flex items-center gap-2 text-[11px] text-zinc-500 mt-0.5">
                            <span>#{lot.id}</span>
                            {lot.auto_delivery && <span className="text-cyan-400">• Автовыдача</span>}
                          </div>
                        </div>

                        <div className="flex items-center gap-5 shrink-0">
                          <button
                            type="button"
                            onClick={async () => {
                              const val = window.prompt("Новая цена (₽):", String(lot.price || 0));
                              if (val && !Number.isNaN(Number(val))) {
                                await updateLotPrice(lot.id, Number(val));
                                syncAll(true);
                              }
                            }}
                            className="text-xs font-bold text-white hover:text-[#22C55E]"
                          >
                            {Number(lot.price || 0).toFixed(2)} ₽
                          </button>

                          <span className={`text-[11px] w-20 text-right ${lot.active ? "text-[#22C55E]" : "text-zinc-500"}`}>
                            {lot.active ? "В продаже" : "Выключен"}
                          </span>

                          <button
                            type="button"
                            disabled={Boolean(togglingIds[String(lot.id)])}
                            onClick={() => handleToggle(lot)}
                            className={`w-9 h-5 rounded-full transition-colors duration-300 ease-out relative ${lot.active ? "bg-[#22C55E]" : "bg-zinc-700"} ${togglingIds[String(lot.id)] ? "opacity-50 cursor-wait" : ""}`}
                          >
                            <span
                              className={`absolute top-0.5 left-0.5 w-4 h-4 rounded-full bg-white transition-transform duration-300 ease-out ${
                                lot.active ? "translate-x-4" : "translate-x-0"
                              }`}
                            />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {bumpModalOpen && (
        <div
          className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={() => setBumpModalOpen(false)}
        >
          <div
            className="w-full max-w-md bg-[#111114] border border-[#27272A] rounded-2xl p-5 space-y-4"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between">
              <div>
                <div className="text-sm font-semibold text-white">↑ Настройка автоподнятия лотов</div>
                <div className="text-[11px] text-zinc-400">Выберите категории (пусто = поднимать все)</div>
              </div>
              <button
                type="button"
                onClick={() => setBumpModalOpen(false)}
                className="text-xs text-zinc-400 hover:text-white"
              >
                ✕
              </button>
            </div>

            <div className="flex items-center justify-between bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2.5">
              <span className="text-xs text-zinc-200">Автоподнятие 24/7 на VPS</span>
              <button
                type="button"
                onClick={async () => {
                  const next = !autoBump;
                  try {
                    await setSetting("auto_bump", next ? "true" : "false");
                    setAutoBump(next);
                    localStorage.setItem("cache_auto_bump", String(next));
                  } catch {}
                }}
                className={`w-10 h-5 rounded-full transition relative ${autoBump ? "bg-[#22C55E]" : "bg-zinc-700"}`}
              >
                <span
                  className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition ${autoBump ? "left-5" : "left-0.5"}`}
                />
              </button>
            </div>

            <div className="flex items-center justify-between text-[11px]">
              <button
                type="button"
                onClick={() => saveBumpCats([])}
                className={`px-2.5 py-1 rounded-lg border ${
                  bumpCats.length === 0
                    ? "bg-[#13251B] border-[#22C55E] text-white"
                    : "bg-[#18181D] border-[#27272E] text-zinc-400"
                }`}
              >
                Поднимать все категории
              </button>
              <button
                type="button"
                onClick={() => saveBumpCats(categories.map(([name]) => name))}
                className="text-sky-400 hover:underline"
              >
                Выбрать все
              </button>
            </div>

            <div className="max-h-56 overflow-y-auto space-y-1.5 pr-1">
              {categories.map(([catName, count]) => {
                const checked = bumpCats.includes(catName);
                return (
                  <button
                    key={catName}
                    type="button"
                    onClick={() => {
                      const next = checked
                        ? bumpCats.filter((c) => c !== catName)
                        : [...bumpCats, catName];
                      saveBumpCats(next);
                    }}
                    className={`w-full flex items-center justify-between rounded-xl px-3 py-2 border text-xs transition text-left ${
                      checked
                        ? "bg-sky-500/10 border-sky-400/50 text-white"
                        : "bg-[#09090B] border-[#23232A] text-zinc-300 hover:border-zinc-600"
                    }`}
                  >
                    <span className="truncate pr-2">{catName}</span>
                    <div className="flex items-center gap-2 shrink-0">
                      {checked && (
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-sky-500/20 border border-sky-400/40 text-sky-200">
                          ✓ Выбрана
                        </span>
                      )}
                      <span className="text-[11px] text-zinc-500">{count}</span>
                    </div>
                  </button>
                );
              })}
            </div>

            <div className="flex items-center justify-end gap-2 pt-1">
              <button
                type="button"
                disabled={raising}
                onClick={() => {
                  setBumpModalOpen(false);
                  handleRaiseNow([]);
                }}
                className="px-3 py-1.5 rounded-xl bg-[#18181D] border border-[#27272E] text-xs text-zinc-200 hover:text-white"
              >
                ↑ Поднять все сейчас
              </button>
              <button
                type="button"
                disabled={raising}
                onClick={() => {
                  setBumpModalOpen(false);
                  handleRaiseNow(null);
                }}
                className="px-3.5 py-1.5 rounded-xl bg-[#22C55E] text-[#09090B] text-xs font-semibold hover:bg-[#16A34A]"
              >
                {bumpCats.length > 0 ? `↑ Поднять выбранные (${bumpCats.length})` : "Готово"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

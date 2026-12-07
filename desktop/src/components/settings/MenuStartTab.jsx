import { usePulse } from "../../context/PulseContext";

export default function MenuStartTab() {
  const { appPrefs, updateAppPrefs } = usePulse();
  const hiddenItems = appPrefs.hiddenNavItems || [];

  const pages = [
    ["home", "Главная"],
    ["orders", "Заказы"],
    ["inbox", "Сообщения"],
    ["accounts", "Аккаунты"],
    ["lots", "Лоты"],
    ["financials", "Финансы"],
  ];

  const toggleableNav = [
    ["plugins", "Плагины"],
    ["lots", "Лоты"],
    ["financials", "Финансы"],
    ["autodelivery", "Автовыдача"],
  ];

  const toggleHidden = (id) => {
    const next = hiddenItems.includes(id) ? hiddenItems.filter((x) => x !== id) : [...hiddenItems, id];
    updateAppPrefs({ hiddenNavItems: next });
  };

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-base font-bold text-white">Меню и старт</h2>
        <p className="text-xs text-zinc-400">Стартовый экран при запуске и видимость разделов бокового меню.</p>
      </div>

      <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
        <div className="text-xs font-semibold text-white">Стартовая страница при открытии</div>
        <select
          value={appPrefs.startPage || "home"}
          onChange={(e) => updateAppPrefs({ startPage: e.target.value })}
          className="w-full max-w-xs bg-[#09090B] border border-[#23232A] rounded-xl px-3 py-2 text-xs text-white"
        >
          {pages.map(([id, label]) => (
            <option key={id} value={id}>
              {label}
            </option>
          ))}
        </select>

        <div className="flex items-center justify-between pt-3 border-t border-[#1A1A20]">
          <div>
            <div className="text-xs font-medium text-white">Свернутое боковое меню</div>
            <div className="text-[11px] text-zinc-400">Оставлять только иконки для экономии места.</div>
          </div>
          <button
            type="button"
            onClick={() => updateAppPrefs({ sidebarCollapsed: !appPrefs.sidebarCollapsed })}
            className={`w-10 h-5 rounded-full transition relative ${appPrefs.sidebarCollapsed ? "bg-[#22C55E]" : "bg-zinc-700"}`}
          >
            <span
              className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition ${
                appPrefs.sidebarCollapsed ? "left-5" : "left-0.5"
              }`}
            />
          </button>
        </div>
      </div>

      <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
        <div className="text-xs font-semibold text-white">Видимость пунктов в меню</div>
        {toggleableNav.map(([id, label]) => {
          const visible = !hiddenItems.includes(id);
          return (
            <div key={id} className="flex items-center justify-between py-2 border-t border-[#1A1A20]">
              <span className="text-xs text-zinc-200">{label}</span>
              <button
                type="button"
                onClick={() => toggleHidden(id)}
                className={`w-10 h-5 rounded-full transition relative ${visible ? "bg-[#22C55E]" : "bg-zinc-700"}`}
              >
                <span className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition ${visible ? "left-5" : "left-0.5"}`} />
              </button>
            </div>
          );
        })}
      </div>
    </div>
  );
}

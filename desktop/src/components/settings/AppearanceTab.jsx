import { usePulse } from "../../context/PulseContext";

export default function AppearanceTab() {
  const { appPrefs, updateAppPrefs } = usePulse();

  const accents = [
    ["emerald", "Изумрудный (Pulse)", "#22C55E"],
    ["blue", "Неоновый синий", "#3B82F6"],
    ["violet", "Фиолетовый", "#8B5CF6"],
    ["amber", "Янтарный", "#F59E0B"],
  ];

  const Switch = ({ checked, onChange }) => (
    <button
      type="button"
      onClick={() => onChange(!checked)}
      className={`w-10 h-5 rounded-full transition relative shrink-0 ${checked ? "bg-[#22C55E]" : "bg-zinc-700"}`}
    >
      <span className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition ${checked ? "left-5" : "left-0.5"}`} />
    </button>
  );

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-base font-bold text-white">Оформление</h2>
        <p className="text-xs text-zinc-400">Внешний вид интерфейса Target, акцентный цвет и плотность элементов.</p>
      </div>

      <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
        <div className="text-xs font-semibold text-white">Акцентный цвет</div>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
          {accents.map(([id, label, hex]) => {
            const active = (appPrefs.accentColor || "emerald") === id;
            return (
              <button
                key={id}
                type="button"
                onClick={() => updateAppPrefs({ accentColor: id })}
                className={`p-3 rounded-xl border text-left transition flex items-center gap-2.5 ${
                  active ? "bg-[#18181D] border-white text-white" : "bg-[#0B0B0D] border-[#1F1F24] text-zinc-400 hover:text-white"
                }`}
              >
                <span className="w-3.5 h-3.5 rounded-full shrink-0" style={{ backgroundColor: hex }} />
                <span className="text-xs font-medium truncate">{label}</span>
              </button>
            );
          })}
        </div>
      </div>

      <div className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-4">
        <div className="text-xs font-semibold text-white">Интерфейс</div>
        <div className="flex items-center justify-between py-2 border-t border-[#1A1A20]">
          <div>
            <div className="text-xs font-medium text-white">Компактный режим</div>
            <div className="text-[11px] text-zinc-400">Уменьшенные отступы в таблицах и списках.</div>
          </div>
          <Switch checked={Boolean(appPrefs.compactMode)} onChange={(v) => updateAppPrefs({ compactMode: v })} />
        </div>
        <div className="flex items-center justify-between py-2 border-t border-[#1A1A20]">
          <div>
            <div className="text-xs font-medium text-white">Баланс в шапке</div>
            <div className="text-[11px] text-zinc-400">Показывать текущий баланс FunPay в верхней панели.</div>
          </div>
          <Switch checked={Boolean(appPrefs.showHeaderBalance ?? true)} onChange={(v) => updateAppPrefs({ showHeaderBalance: v })} />
        </div>
      </div>
    </div>
  );
}

import { usePulse } from "../context/PulseContext";

export default function SubscriptionPage() {
  const { licenseInfo } = usePulse();

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-bold text-white">Подписка</h1>
        <p className="text-xs text-zinc-400 mt-0.5">Управление тарифом и доступом к PRO-модулям FunPay Target.</p>
      </div>

      <div className="bg-[#111114] border border-[#1E2E24] rounded-2xl p-5 flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-1">
          <div className="text-xs text-zinc-400">Текущий план</div>
          <div className="text-lg font-bold text-[#22C55E]">{licenseInfo?.plan || "Бесплатный план"}</div>
          <div className="text-xs text-zinc-400">
            Базовые инструменты автоматизации, лоты, чаты и статистика доступны без ограничений.
          </div>
        </div>
        <button
          type="button"
          onClick={() => window.electronAPI?.openExternal?.("https://t.me/help_targetbot")}
          className="px-4 py-2.5 rounded-xl bg-white text-black text-xs font-semibold hover:bg-zinc-200 transition"
        >
          Оформить PRO в Telegram ↗
        </button>
      </div>
    </div>
  );
}

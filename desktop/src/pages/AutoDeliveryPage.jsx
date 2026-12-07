import { useState } from "react";
import { createAutoDeliveryRule, deleteAutoDeliveryRule } from "../api/workerApi";
import { usePulse } from "../context/PulseContext";

export default function AutoDeliveryPage() {
  const { autoDeliveryRules, setAutoDeliveryRules } = usePulse();
  const [keyword, setKeyword] = useState("");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);

  const handleAdd = async (e) => {
    e.preventDefault();
    if (!keyword.trim() || !text.trim()) return;
    setBusy(true);
    try {
      const created = await createAutoDeliveryRule(keyword.trim(), text.trim());
      setAutoDeliveryRules((prev) => [...prev, created]);
      setKeyword("");
      setText("");
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async (id) => {
    await deleteAutoDeliveryRule(id);
    setAutoDeliveryRules((prev) => prev.filter((r) => r.id !== id));
  };

  return (
    <div className="space-y-5 max-w-3xl">
      <h1 className="text-lg font-bold text-white">Автовыдача товаров</h1>

      <form onSubmit={handleAdd} className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-3">
        <div className="text-xs font-semibold text-zinc-200">Новое правило автовыдачи</div>
        <input
          type="text"
          value={keyword}
          onChange={(e) => setKeyword(e.target.value)}
          placeholder="Ключевое слово в названии лота (например: Telegram Premium)"
          className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3.5 py-2 text-xs text-white"
        />
        <textarea
          rows={3}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Текст или данные товара, которые отправятся покупателю сразу после оплаты..."
          className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3.5 py-2 text-xs text-white"
        />
        <button
          type="submit"
          disabled={busy || !keyword.trim() || !text.trim()}
          className="px-4 py-2 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 disabled:opacity-50"
        >
          Добавить правило
        </button>
      </form>

      <div className="space-y-2">
        {autoDeliveryRules.length === 0 ? (
          <div className="bg-[#111114] border border-[#1F1F24] rounded-xl p-6 text-xs text-zinc-400">
            Правил автовыдачи пока нет.
          </div>
        ) : (
          autoDeliveryRules.map((rule) => (
            <div
              key={rule.id}
              className="bg-[#111114] border border-[#1F1F24] rounded-xl p-4 flex items-start justify-between gap-4"
            >
              <div className="space-y-1 min-w-0">
                <div className="text-xs font-semibold text-[#22C55E]">Ключ: {rule.lot_keyword}</div>
                <div className="text-xs text-zinc-300 whitespace-pre-wrap">{rule.delivery_text}</div>
              </div>
              <button
                type="button"
                onClick={() => handleDelete(rule.id)}
                className="text-xs text-rose-400 hover:underline shrink-0"
              >
                Удалить
              </button>
            </div>
          ))
        )}
      </div>
    </div>
  );
}

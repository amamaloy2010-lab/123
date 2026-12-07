import { useEffect, useState } from "react";
import axios from "axios";

export default function Toggle({
  settingKey = "auto_bump",
  label = "Автоподнятие",
  description = "Автоматически поднимать лоты FunPay по расписанию",
}) {
  const [enabled, setEnabled] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const workerUrl = localStorage.getItem("worker_url");
    if (!workerUrl) return;

    axios
      .get(`${workerUrl}/api/settings/${settingKey}`)
      .then(({ data }) => setEnabled(data.value === "true"))
      .catch(() => {});
  }, [settingKey]);

  const handleToggle = async () => {
    const workerUrl = localStorage.getItem("worker_url");
    const token = localStorage.getItem("worker_token");
    if (!workerUrl) {
      setError("Нет подключения к серверу");
      return;
    }

    const nextValue = !enabled;
    setEnabled(nextValue);
    setError("");
    setLoading(true);

    try {
      await axios.post(
        `${workerUrl}/api/settings`,
        { key: settingKey, value: String(nextValue) },
        {
          headers: token ? { Authorization: `Bearer ${token}` } : {},
        }
      );
    } catch (err) {
      setEnabled(!nextValue);
      setError(err.response?.data?.detail || "Не удалось обновить настройку");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="bg-slate-800 border border-slate-700 rounded-xl p-4 flex items-center justify-between">
      <div>
        <p className="text-sm font-medium text-slate-100">{label}</p>
        <p className="text-xs text-slate-400">{description}</p>
        {error && <p className="text-xs text-red-400 mt-1">{error}</p>}
      </div>

      <button
        type="button"
        role="switch"
        aria-checked={enabled}
        disabled={loading}
        onClick={handleToggle}
        className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 focus:outline-none disabled:opacity-50 ${
          enabled ? "bg-indigo-600" : "bg-slate-600"
        }`}
      >
        <span
          className={`pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow transition duration-200 ${
            enabled ? "translate-x-5" : "translate-x-0"
          }`}
        />
      </button>
    </div>
  );
}

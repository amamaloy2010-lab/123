import { useState } from "react";
import { exportVpsBackup, importVpsBackup } from "../../api/workerApi";
import { usePulse } from "../../context/PulseContext";

export default function TransferTab() {
  const { syncAll } = usePulse();
  const [mode, setMode] = useState("export"); // export | import
  const [sections, setSections] = useState(["accounts", "proxies", "autodelivery", "templates", "telegram", "plugins"]);
  const [password, setPassword] = useState("");
  const [confirmPwd, setConfirmPwd] = useState("");
  const [showPwd, setShowPwd] = useState(false);
  const [restoreBlob, setRestoreBlob] = useState("");
  const [restorePwd, setRestorePwd] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const sectionItems = [
    ["accounts", "Аккаунты FunPay"],
    ["proxies", "Прокси"],
    ["autodelivery", "Автовыдача"],
    ["templates", "Шаблоны и автоответы"],
    ["telegram", "Уведомления Telegram"],
    ["plugins", "Настройки плагинов"],
  ];

  const toggleSec = (id) => {
    setSections((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const handleExport = async (e) => {
    e.preventDefault();
    setErr("");
    setMsg("");
    if (password.length < 8) {
      setErr("Пароль должен содержать минимум 8 символов");
      return;
    }
    if (password !== confirmPwd) {
      setErr("Пароли не совпадают");
      return;
    }
    setBusy(true);
    try {
      const res = await exportVpsBackup(sections, password);
      const blob = new Blob([res.blob], { type: "text/plain;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = res.filename || "target-vps-backup.ftbackup";
      a.click();
      URL.revokeObjectURL(url);
      setMsg(`Резервная копия создана: ${res.filename}`);
    } catch (e2) {
      setErr(e2?.response?.data?.detail || "Не удалось создать резервную копию");
    } finally {
      setBusy(false);
    }
  };

  const handleImport = async (e) => {
    e.preventDefault();
    setErr("");
    setMsg("");
    if (!restoreBlob.trim() || !restorePwd) {
      setErr("Выберите файл копии и введите пароль");
      return;
    }
    setBusy(true);
    try {
      const res = await importVpsBackup(restoreBlob, restorePwd);
      setMsg(`Восстановлено: ${(res.sections || []).join(", ")}`);
      syncAll(true);
    } catch (e2) {
      setErr(e2?.response?.data?.detail || "Ошибка расшифровки или неверный пароль");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-base font-bold text-white">Перенос на новый VPS</h2>
        <p className="text-xs text-zinc-400">
          Скачайте зашифрованную копию со старого VPS. Затем подключите новый VPS и восстановите настройки из файла.
        </p>
      </div>

      <div className="inline-flex bg-[#111114] border border-[#1F1F24] rounded-xl p-1 gap-1">
        <button
          type="button"
          onClick={() => setMode("export")}
          className={`px-4 py-2 rounded-lg text-xs font-medium transition ${
            mode === "export" ? "bg-[#13251B] border border-[#1F3D2B] text-[#22C55E]" : "text-zinc-400 hover:text-white"
          }`}
        >
          Создать копию
        </button>
        <button
          type="button"
          onClick={() => setMode("import")}
          className={`px-4 py-2 rounded-lg text-xs font-medium transition ${
            mode === "import" ? "bg-[#13251B] border border-[#1F3D2B] text-[#22C55E]" : "text-zinc-400 hover:text-white"
          }`}
        >
          Восстановить из копии
        </button>
      </div>

      {mode === "export" ? (
        <form onSubmit={handleExport} className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 grid grid-cols-1 md:grid-cols-2 gap-6">
          <div className="space-y-2">
            <div className="text-xs font-semibold text-white mb-2">Что включить в копию</div>
            {sectionItems.map(([id, label]) => {
              const checked = sections.includes(id);
              return (
                <button
                  key={id}
                  type="button"
                  onClick={() => toggleSec(id)}
                  className="w-full flex items-center gap-3 px-3.5 py-2 rounded-xl bg-[#0D0D10] border border-[#1F1F24] text-left text-xs text-zinc-200 hover:border-[#2E2E38]"
                >
                  <span
                    className={`w-4 h-4 rounded flex items-center justify-center text-[10px] font-bold ${
                      checked ? "bg-[#22C55E] text-[#09090B]" : "bg-[#18181D] border border-[#2A2A32]"
                    }`}
                  >
                    {checked ? "✓" : ""}
                  </span>
                  <span>{label}</span>
                </button>
              );
            })}
          </div>

          <div className="space-y-4">
            <div className="space-y-1.5">
              <label className="text-xs text-zinc-300 font-medium">Пароль копии</label>
              <div className="flex gap-2">
                <input
                  type={showPwd ? "text" : "password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="flex-1 bg-[#09090B] border border-[#23232A] rounded-xl px-3.5 py-2 text-xs text-white"
                />
                <button
                  type="button"
                  onClick={() => setShowPwd((v) => !v)}
                  className="px-3 rounded-xl bg-[#18181D] border border-[#27272E] text-xs text-zinc-300"
                >
                  {showPwd ? "Скрыть" : "Показать"}
                </button>
              </div>
              <div className="text-[10px] text-zinc-500">Минимум 8 символов. Используйте надёжный пароль.</div>
            </div>

            <div className="space-y-1.5">
              <label className="text-xs text-zinc-300 font-medium">Повторите пароль</label>
              <input
                type={showPwd ? "text" : "password"}
                value={confirmPwd}
                onChange={(e) => setConfirmPwd(e.target.value)}
                className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3.5 py-2 text-xs text-white"
              />
              <div className="text-[10px] text-zinc-500">
                Файл шифруется (PBKDF2 + HMAC-SHA256). Пароль не сохраняется на сервере.
              </div>
            </div>

            {err && <div className="text-xs text-rose-400">{err}</div>}
            {msg && <div className="text-xs text-[#22C55E]">{msg}</div>}

            <button
              type="submit"
              disabled={busy}
              className="px-4 py-2.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200 disabled:opacity-50"
            >
              {busy ? "Создание..." : "Создать резервную копию"}
            </button>
          </div>
        </form>
      ) : (
        <form onSubmit={handleImport} className="bg-[#111114] border border-[#1F1F24] rounded-2xl p-5 space-y-4 max-w-xl">
          <div className="space-y-1.5">
            <label className="text-xs text-zinc-300 font-medium">Файл резервной копии (.ftbackup)</label>
            <input
              type="file"
              accept=".ftbackup,.txt"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (!file) return;
                file.text().then(setRestoreBlob);
              }}
              className="w-full text-xs text-zinc-300"
            />
          </div>
          <div className="space-y-1.5">
            <label className="text-xs text-zinc-300 font-medium">Пароль от копии</label>
            <input
              type="password"
              value={restorePwd}
              onChange={(e) => setRestorePwd(e.target.value)}
              className="w-full bg-[#09090B] border border-[#23232A] rounded-xl px-3.5 py-2 text-xs text-white"
            />
          </div>
          {err && <div className="text-xs text-rose-400">{err}</div>}
          {msg && <div className="text-xs text-[#22C55E]">{msg}</div>}
          <button
            type="submit"
            disabled={busy}
            className="px-4 py-2.5 rounded-xl bg-white text-[#09090B] text-xs font-semibold hover:bg-zinc-200"
          >
            {busy ? "Восстановление..." : "Восстановить настройки"}
          </button>
        </form>
      )}
    </div>
  );
}

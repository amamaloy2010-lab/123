import { useEffect, useRef } from "react";

export default function LogConsole({ logs, onClear }) {
  const bottomRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [logs]);

  return (
    <div className="flex-1 min-h-[260px] flex flex-col bg-black border border-slate-800 rounded-xl overflow-hidden">
      <div className="flex items-center justify-between px-4 py-2 bg-slate-950 border-b border-slate-800">
        <span className="text-xs font-medium text-slate-400 uppercase tracking-wider">
          Логи воркера
        </span>
        <button
          type="button"
          onClick={onClear}
          className="text-xs text-slate-400 hover:text-slate-100 transition-colors"
        >
          Очистить
        </button>
      </div>

      <div className="flex-1 p-4 overflow-y-auto font-mono text-xs space-y-1.5">
        {logs.length === 0 ? (
          <p className="text-slate-600">Ожидание событий от сервера...</p>
        ) : (
          logs.map((log) => (
            <div key={log.id} className="flex gap-2 leading-relaxed">
              <span className="text-slate-500 shrink-0">[{log.timestamp}]</span>
              {log.plugin && (
                <span className="text-indigo-400 shrink-0">[{log.plugin}]</span>
              )}
              <span
                className={
                  log.level === "error" ? "text-red-400" : "text-slate-200"
                }
              >
                {log.message}
              </span>
            </div>
          ))
        )}
        <div ref={bottomRef} />
      </div>
    </div>
  );
}

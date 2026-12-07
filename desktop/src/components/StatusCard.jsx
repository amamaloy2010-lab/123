export default function StatusCard({ isConnected, workerUrl, error }) {
  return (
    <div className="bg-slate-800 border border-slate-700 rounded-xl p-4 flex items-center justify-between">
      <div className="flex items-center gap-3">
        <span className="relative flex h-3 w-3">
          {isConnected && (
            <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
          )}
          <span
            className={`relative inline-flex rounded-full h-3 w-3 ${
              isConnected ? "bg-emerald-500" : "bg-red-500"
            }`}
          />
        </span>

        <div>
          <p className="text-sm font-medium text-slate-100">
            {isConnected ? "Воркер подключен" : "Воркер отключен"}
          </p>
          <p className="text-xs text-slate-400">
            {workerUrl || "Адрес сервера не задан"}
          </p>
        </div>
      </div>

      {error && (
        <span className="text-xs text-red-400 bg-red-950/60 border border-red-800 px-2.5 py-1 rounded-md">
          {error}
        </span>
      )}
    </div>
  );
}

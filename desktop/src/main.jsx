import React, { Component } from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import "./index.css";

class RootErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  render() {
    if (this.state.error) {
      return (
        <div className="min-h-screen bg-[#09090B] text-white flex items-center justify-center p-6">
          <div className="max-w-lg w-full bg-[#111114] border border-rose-500/40 rounded-2xl p-6 space-y-4 text-xs">
            <div className="text-base font-bold text-rose-300">Ошибка запуска интерфейса FunPay Target</div>
            <div className="bg-[#09090B] border border-[#23232A] rounded-xl p-3 font-mono text-[11px] text-zinc-300 break-all max-h-48 overflow-auto">
              {String(this.state.error?.stack || this.state.error?.message || this.state.error)}
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => window.location.reload()}
                className="px-4 py-2 rounded-xl bg-white text-black font-semibold"
              >
                Перезагрузить
              </button>
              <button
                type="button"
                onClick={() => {
                  try {
                    localStorage.clear();
                    sessionStorage.clear();
                  } catch {}
                  window.location.hash = "#/";
                  window.location.reload();
                }}
                className="px-4 py-2 rounded-xl bg-[#18181B] border border-[#27272A] text-zinc-200"
              >
                Сбросить кэш интерфейса
              </button>
            </div>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <RootErrorBoundary>
      <App />
    </RootErrorBoundary>
  </React.StrictMode>
);

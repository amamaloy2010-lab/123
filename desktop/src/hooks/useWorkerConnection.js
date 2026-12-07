import { useCallback, useEffect, useRef, useState } from "react";
import { io } from "socket.io-client";

const MAX_LOGS = 500;

export function useWorkerConnection() {
  const [isConnected, setIsConnected] = useState(false);
  const [error, setError] = useState("");
  const [logs, setLogs] = useState([]);
  const socketRef = useRef(null);

  const appendLog = useCallback((entry) => {
    const normalized =
      typeof entry === "string"
        ? { level: "info", message: entry }
        : entry || {};

    setLogs((prev) => [
      ...prev.slice(-(MAX_LOGS - 1)),
      {
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        timestamp: new Date().toLocaleTimeString(),
        level: normalized.level || "info",
        plugin: normalized.plugin || null,
        message: normalized.message || JSON.stringify(normalized),
      },
    ]);
  }, []);

  const clearLogs = useCallback(() => setLogs([]), []);

  useEffect(() => {
    const workerUrl = localStorage.getItem("worker_url");
    const token = localStorage.getItem("worker_token");

    if (!workerUrl || !token) {
      setError("Отсутствуют данные подключения");
      return;
    }

    const wsUrl = workerUrl.replace(/^http/i, "ws");
    const socket = io(wsUrl, {
      auth: { token },
      transports: ["websocket"],
    });

    socketRef.current = socket;

    socket.on("connect", () => {
      setIsConnected(true);
      setError("");
    });

    socket.on("disconnect", () => {
      setIsConnected(false);
    });

    socket.on("connect_error", (err) => {
      setIsConnected(false);
      setError(err.message || "Ошибка WebSocket-подключения");
    });

    socket.on("log", appendLog);
    socket.on("plugin_log", appendLog);

    return () => {
      socket.off("log", appendLog);
      socket.off("plugin_log", appendLog);
      socket.disconnect();
      socketRef.current = null;
    };
  }, [appendLog]);

  return {
    isConnected,
    error,
    logs,
    clearLogs,
    socket: socketRef.current,
  };
}

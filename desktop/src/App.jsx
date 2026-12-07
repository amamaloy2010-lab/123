import { HashRouter, Navigate, Route, Routes } from "react-router-dom";
import { PulseProvider } from "./context/PulseContext";
import ConnectScreen from "./pages/ConnectScreen";
import Dashboard from "./pages/Dashboard";

export default function App() {
  return (
    <PulseProvider>
      <HashRouter>
        <Routes>
          <Route path="/" element={<ConnectScreen />} />
          <Route path="/dashboard" element={<Dashboard />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </HashRouter>
    </PulseProvider>
  );
}

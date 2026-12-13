import { useRef, useState } from "react";
import { createClient, formatWorkerError } from "../api/workerApi";

const DATE_TIME_VARS = [
  { token: "$date", desc: "текущая дата в формате ДД.ММ.ГГГГ" },
  { token: "$date_text", desc: "текущая дата в формате 1 января" },
  { token: "$full_date_text", desc: "текущая дата в формате 1 января 2001 года" },
  { token: "$time", desc: "текущее время в формате ЧЧ:ММ" },
  { token: "$full_time", desc: "текущее время в формате ЧЧ:ММ:СС" },
];

const CHAT_DIRECTIVE_VARS = [
  {
    token: "$photo=[PHOTO ID]",
    insert: "$photo=",
    desc: "фотография. Вместо [PHOTO ID] впиши ID фото на FunPay (можно загрузить кнопкой ниже)",
  },
  {
    token: "$sleep=[TIME]",
    insert: "$sleep=2",
    desc: "задержка перед следующим сообщением/фото в секундах (до 30 сек)",
  },
];

export const TEMPLATE_VAR_GROUPS = {
  reviews: [
    ...DATE_TIME_VARS,
    { token: "$username", desc: "никнейм собеседника" },
    { token: "$order_id", desc: "ID заказа (без #)" },
    { token: "$order_link", desc: "ссылка на заказ" },
    { token: "$order_title", desc: "название заказа" },
    { token: "$order_params", desc: "параметры заказа" },
    { token: "$order_desc_and_params", desc: "название заказа и/или параметры" },
    { token: "$order_desc_or_params", desc: "название заказа или параметры" },
    { token: "$game", desc: "название игры" },
    { token: "$category", desc: "название подкатегории" },
    { token: "$category_fullname", desc: "полное название подкатегории (подкатегория + игра)" },
  ],
  greeting: [
    ...DATE_TIME_VARS,
    { token: "$username", desc: "никнейм собеседника" },
    { token: "$message_text", desc: "текст сообщения собеседника" },
    { token: "$chat_id", desc: "ID чата" },
    { token: "$chat_name", desc: "название чата" },
    ...CHAT_DIRECTIVE_VARS,
  ],
  confirm: [
    ...DATE_TIME_VARS,
    { token: "$username", desc: "никнейм собеседника" },
    { token: "$order_id", desc: "ID заказа (без #)" },
    { token: "$order_link", desc: "ссылка на заказ" },
    { token: "$order_title", desc: "название заказа" },
    { token: "$game", desc: "название игры" },
    { token: "$category", desc: "название подкатегории" },
    { token: "$category_fullname", desc: "полное название подкатегории (подкатегория + игра)" },
    ...CHAT_DIRECTIVE_VARS,
  ],
  commands: [
    ...DATE_TIME_VARS,
    { token: "$username", desc: "никнейм собеседника" },
    { token: "$message_text", desc: "текст сообщения собеседника" },
    { token: "$chat_id", desc: "ID чата" },
    { token: "$chat_name", desc: "название чата" },
    { token: "{args}", desc: "аргументы после команды" },
    { token: "{commands}", desc: "авто-список команд (для !help)" },
    ...CHAT_DIRECTIVE_VARS,
  ],
  keywords: [
    ...DATE_TIME_VARS,
    { token: "$username", desc: "никнейм собеседника" },
    { token: "$message_text", desc: "текст сообщения собеседника" },
    { token: "$chat_id", desc: "ID чата" },
    { token: "$chat_name", desc: "название чата" },
    ...CHAT_DIRECTIVE_VARS,
  ],
};

export function UploadChatPhotoButton({ onUploaded }) {
  const inputRef = useRef(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

  const handleFile = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setBusy(true);
    setMsg("");
    try {
      const form = new FormData();
      form.append("file", file);
      const { data } = await createClient().post("/api/chats/upload-image", form, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      const token = data?.placeholder || `$photo=${data?.image_id}`;
      try {
        await navigator.clipboard?.writeText(token);
      } catch {
        // ignore clipboard failure
      }
      setMsg(`Загружено: ${token} (скопировано)`);
      onUploaded?.(token, data?.image_id);
    } catch (err) {
      setMsg(formatWorkerError(err, "Не удалось загрузить фото на FunPay"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-wrap items-center gap-2">
      <input
        ref={inputRef}
        type="file"
        accept="image/*"
        className="hidden"
        onChange={handleFile}
      />
      <button
        type="button"
        disabled={busy}
        onClick={() => inputRef.current?.click()}
        className="px-2.5 py-1 rounded-lg bg-[#18181B] border border-[#27272A] text-[11px] text-cyan-300 hover:border-cyan-400/50 transition disabled:opacity-50"
      >
        {busy ? "Загрузка фото..." : "📷 Загрузить фото → получить $photo=ID"}
      </button>
      {msg && <span className="text-[11px] text-[#22C55E]">{msg}</span>}
    </div>
  );
}

export function TemplateVarsPills({ kind, onInsert, allowPhotoUpload = false }) {
  const items = TEMPLATE_VAR_GROUPS[kind] || [];
  const [copied, setCopied] = useState("");

  const handleClick = async (item) => {
    const val = item.insert || item.token;
    if (onInsert) {
      onInsert(val);
    }
    try {
      await navigator.clipboard?.writeText(val);
    } catch {
      // ignore
    }
    setCopied(item.token);
    setTimeout(() => setCopied((cur) => (cur === item.token ? "" : cur)), 1400);
  };

  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-zinc-400">
        <span>Переменные{onInsert ? " (нажмите, чтобы вставить)" : " (нажмите, чтобы скопировать)"}:</span>
        {copied && <span className="text-[#22C55E]">✓ {copied}</span>}
      </div>
      <div className="flex flex-wrap gap-1.5">
        {items.map((item) => (
          <button
            key={item.token}
            type="button"
            title={item.desc}
            onClick={() => handleClick(item)}
            className="px-2 py-0.5 rounded-md bg-[#09090B] border border-[#23232A] hover:border-[#22C55E]/50 font-mono text-[11px] text-emerald-300 transition"
          >
            {item.token}
          </button>
        ))}
      </div>
      {allowPhotoUpload && (
        <div className="pt-0.5">
          <UploadChatPhotoButton onUploaded={(tok) => onInsert?.(tok)} />
        </div>
      )}
    </div>
  );
}

export function TemplateVarsModalList({ kind, allowPhotoUpload = false }) {
  const items = TEMPLATE_VAR_GROUPS[kind] || [];
  return (
    <div className="space-y-2">
      <p className="text-zinc-400">Список переменных:</p>
      <div className="bg-[#09090B] border border-[#23232A] rounded-xl p-2.5 text-[11px] space-y-1 max-h-72 overflow-y-auto">
        {items.map((item) => (
          <div key={item.token} className="leading-snug">
            <code className="font-mono text-[#22C55E]">{item.token}</code>
            <span className="text-zinc-300"> — {item.desc}.</span>
          </div>
        ))}
      </div>
      {allowPhotoUpload && <UploadChatPhotoButton />}
    </div>
  );
}

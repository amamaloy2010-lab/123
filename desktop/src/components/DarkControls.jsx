export function DarkSwitch({ checked, onChange, disabled = false, tone = "emerald" }) {
  const activeBg =
    tone === "amber"
      ? "bg-amber-400 shadow-[0_0_12px_rgba(251,191,36,0.45)]"
      : tone === "cyan"
      ? "bg-cyan-400 shadow-[0_0_12px_rgba(34,211,238,0.45)]"
      : "bg-[#22C55E] shadow-[0_0_12px_rgba(34,197,94,0.45)]";

  return (
    <button
      type="button"
      role="switch"
      aria-checked={Boolean(checked)}
      disabled={disabled}
      onClick={(e) => {
        e.stopPropagation();
        if (!disabled) onChange?.(!checked);
      }}
      className={`w-10 h-5 rounded-full transition-colors duration-300 relative shrink-0 ${
        checked ? activeBg : "bg-[#27272A]"
      } ${disabled ? "opacity-40 cursor-not-allowed" : "cursor-pointer"}`}
    >
      <span
        className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition-all duration-300 ${
          checked ? "left-5" : "left-0.5"
        }`}
      />
    </button>
  );
}

import { useEffect, useState } from "react";

/**
 * Smart numeric input that allows clearing "0" and replaces leading "0" when typing a digit.
 */
export default function NumberInput({
  value,
  onChange,
  min,
  max,
  step = "any",
  fallback = 0,
  className = "",
  ...rest
}) {
  const [text, setText] = useState(() => (value === undefined || value === null ? "" : String(value)));
  const [focused, setFocused] = useState(false);

  useEffect(() => {
    if (!focused) {
      setText(value === undefined || value === null ? "" : String(value));
    }
  }, [value, focused]);

  const handleChange = (e) => {
    let raw = e.target.value.replace(",", ".");
    // Replace leading "0" followed by a digit (e.g. "05" -> "5"), keep "0.5"
    if (/^0\d/.test(raw)) {
      raw = raw.replace(/^0+/, "") || "0";
    }
    setText(raw);
    if (raw === "" || raw === "-" || raw.endsWith(".")) {
      return;
    }
    const num = Number(raw);
    if (!Number.isNaN(num)) {
      onChange?.(num);
    }
  };

  const handleBlur = () => {
    setFocused(false);
    let num = text.trim() === "" ? fallback : Number(text);
    if (Number.isNaN(num)) num = fallback;
    if (typeof min === "number" && num < min) num = min;
    if (typeof max === "number" && num > max) num = max;
    setText(String(num));
    onChange?.(num);
  };

  return (
    <input
      {...rest}
      type="text"
      inputMode={step === "1" || step === 1 ? "numeric" : "decimal"}
      value={text}
      onFocus={() => setFocused(true)}
      onChange={handleChange}
      onBlur={handleBlur}
      className={className}
    />
  );
}

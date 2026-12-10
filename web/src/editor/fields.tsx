import { useEffect, useState } from "react";
import { fmtMs, parseTime } from "../api";

/** m:ss.mmm text input bound to integer ms. */
export function TimeInput({
  value,
  onChange,
  label,
  min = 0,
  max,
}: {
  value: number;
  onChange: (ms: number) => void;
  label?: string;
  min?: number;
  max?: number;
}) {
  const [text, setText] = useState(fmtMs(value));
  const [bad, setBad] = useState(false);
  useEffect(() => setText(fmtMs(value)), [value]);
  const commit = () => {
    const v = parseTime(text);
    if (v == null || v < min || (max != null && v > max)) {
      setBad(true);
      return;
    }
    setBad(false);
    if (v !== value) onChange(v);
  };
  return (
    <input
      className={`time ${bad ? "invalid" : ""}`}
      aria-label={label}
      value={text}
      onChange={(e) => setText(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => e.key === "Enter" && commit()}
      title="m:ss.mmm, seconds, or e.g. 12345ms"
    />
  );
}

export function Slider({
  label,
  value,
  min,
  max,
  step,
  onChange,
  fmt = (v: number) => v.toFixed(2),
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  onChange: (v: number) => void;
  fmt?: (v: number) => string;
}) {
  return (
    <label className="slider">
      <span>{label}</span>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(parseFloat(e.target.value))}
      />
      <span className="val">{fmt(value)}</span>
    </label>
  );
}

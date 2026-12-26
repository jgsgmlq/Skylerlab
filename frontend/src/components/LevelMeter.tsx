/** A 1–5 level shown as five segments. An unassessed dimension shows dashes, never a guessed value. */
export function LevelMeter({ kind, level, reason }: { kind: "tech" | "pop"; level: number | null | undefined; reason?: string | null }) {
  const assessed = typeof level === "number";
  const label = kind === "tech" ? "技术意义" : "社区关注";
  return (
    <span className={`meter mono ${kind}`} title={assessed ? reason || `${label} ${level}/5` : "尚未评估"}>
      <span className="meter-label">{label}</span>
      <span className="meter-dots">
        {[1, 2, 3, 4, 5].map((step) => (
          <i key={step} className={assessed && step <= (level ?? 0) ? "on" : ""} />
        ))}
      </span>
      <span className="meter-value">{assessed ? level : "—"}</span>
    </span>
  );
}

import type { CSSProperties, ReactNode } from "react";
import type {
  DeckFonts,
  DeckTheme,
  SlideChart,
  SlideSpec,
  SourceRef,
} from "../types";

/**
 * A page of a deck as the site shows it, drawn from the same content the PowerPoint writer draws from,
 * with the template's own colours and fonts. Everything inside is sized from the width of the box, so
 * the same page reads at the size of a strip and at the size of a sheet.
 */

const FALLBACK_THEME: Required<DeckTheme> = {
  text: "1F2933",
  background: "FFFFFF",
  accent1: "0A8A80",
  accent2: "3A72C4",
  accent3: "16976A",
  accent4: "A8680B",
  accent5: "585CC9",
  accent6: "C2453B",
};
const SYSTEM_FACE =
  '"PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif';
const FOOT_SOURCES = 4;

function hex(value: string | undefined, fallback: string): string {
  return value && /^[0-9A-Fa-f]{6}$/.test(value)
    ? `#${value.toUpperCase()}`
    : `#${fallback}`;
}

/** `first` stepped `weight` of the way towards `second`, as the writer mixes the template's colours. */
function mix(first: string, second: string, weight: number): string {
  const read = (value: string) =>
    [1, 3, 5].map((at) => parseInt(value.slice(at, at + 2), 16));
  const a = read(hex(first, "000000"));
  const b = read(hex(second, "FFFFFF"));
  return `#${a
    .map((channel, index) =>
      Math.round(channel + (b[index] - channel) * weight)
        .toString(16)
        .padStart(2, "0"),
    )
    .join("")}`;
}

/** The faces of the template in the order a browser tries them: its Latin face, its East Asian face, then the system's. */
function face(
  fonts: DeckFonts | undefined | null,
  role: "title" | "body",
): string {
  const named = fonts?.[role];
  return [named?.latin, named?.east_asian]
    .filter(Boolean)
    .map((name) => `"${name}"`)
    .concat(SYSTEM_FACE)
    .join(", ");
}

/** The width and height of a page from the template's ratio ("16:9"), the height as a share of the width. */
function slideSize(ratio: string | null | undefined): [number, number] {
  const [w, h] = (ratio || "16:9").split(":").map(Number);
  return w > 0 && h > 0 ? [w, h] : [16, 9];
}

/** The aspect of a page from the template's ratio ("16:9"), for CSS. */
export function slideRatio(ratio: string | null | undefined): string {
  const [w, h] = slideSize(ratio);
  return `${w} / ${h}`;
}

export function slideStyle(
  theme: DeckTheme | undefined | null,
  fonts: DeckFonts | undefined | null,
  ratio: string | null | undefined,
): CSSProperties {
  const t = theme || {};
  const background = hex(t.background, FALLBACK_THEME.background);
  const text = hex(t.text, FALLBACK_THEME.text);
  return {
    "--sv-text": text,
    "--sv-bg": background,
    "--sv-muted": mix(background.slice(1), text.slice(1), 0.46),
    "--sv-accent": hex(t.accent1, FALLBACK_THEME.accent1),
    "--sv-2": hex(t.accent2, FALLBACK_THEME.accent2),
    "--sv-3": hex(t.accent3, FALLBACK_THEME.accent3),
    "--sv-4": hex(t.accent4, FALLBACK_THEME.accent4),
    "--sv-5": hex(t.accent5, FALLBACK_THEME.accent5),
    "--sv-6": hex(t.accent6, FALLBACK_THEME.accent6),
    "--sv-font": face(fonts, "body"),
    "--sv-font-title": face(fonts, "title"),
    "--sv-ratio": slideRatio(ratio),
    "--sv-page-h": `${(100 * slideSize(ratio)[1]) / slideSize(ratio)[0]}cqw`,
  } as CSSProperties;
}

export const CHART_PALETTE = [
  "var(--sv-accent)",
  "var(--sv-2)",
  "var(--sv-3)",
  "var(--sv-4)",
  "var(--sv-5)",
  "var(--sv-6)",
];

/** A point with a bold lead-in, as the writer sets it: "标签：说明". */
function Lead({ text }: { text: string }) {
  const at = text.indexOf("：", 1);
  if (at < 0) return <>{text}</>;
  return (
    <>
      <b>{text.slice(0, at + 1)}</b>
      {text.slice(at + 1)}
    </>
  );
}

function formatValue(value: number): string {
  if (Number.isInteger(value)) return value.toLocaleString("en-US");
  return value.toLocaleString("en-US", { maximumFractionDigits: 2 });
}

export function SlideView({
  spec,
  sources = [],
  theme,
  fonts,
  ratio,
  asset,
  unsourced = false,
  className,
}: {
  spec: SlideSpec;
  sources?: SourceRef[];
  theme?: DeckTheme | null;
  fonts?: DeckFonts | null;
  ratio?: string | null;
  /** The address of a captured figure of this deck. */
  asset?: (file: string) => string;
  /** The page names no source: said on the page, as it is in the exported file. */
  unsourced?: boolean;
  className?: string;
}) {
  const kind = spec.kind;
  const split = kind === "figure" && spec.points.length > 0;
  const unit = spec.chart?.unit
    ? /%|％/.test(spec.chart.unit)
      ? ""
      : `单位：${spec.chart.unit} · `
    : "";
  const note = spec.chart?.source || spec.table?.source || "";
  const figure = spec.figure;
  const credit = figure?.cite
    ? sources.find((source) => source.n === figure.cite)
    : undefined;
  return (
    <div
      className={`slide-view ${className ?? ""}`}
      style={slideStyle(theme, fonts, ratio)}
      role="img"
      aria-label={`幻灯片预览：${spec.title}`}
    >
      <div className="sv-page">
        <h3 className="sv-title">{spec.title}</h3>
        {spec.takeaway && <p className="sv-takeaway">{spec.takeaway}</p>}
        <div className={`sv-body ${kind}${split ? " split" : ""}`}>
          {kind === "bullets" && (
            <ul className="sv-points">
              {spec.points.map((point, index) => (
                <li key={index}>
                  <Lead text={point} />
                </li>
              ))}
            </ul>
          )}
          {kind === "figure" && (
            <>
              {split && (
                <ul className="sv-points">
                  {spec.points.map((point, index) => (
                    <li key={index}>
                      <Lead text={point} />
                    </li>
                  ))}
                </ul>
              )}
              {figure && (
                <figure className="sv-figure">
                  {/* the frame takes the room the caption leaves and keeps the picture inside it */}
                  <div className="sv-figure-frame">
                    {asset && (
                      <img
                        src={asset(figure.file)}
                        alt={figure.caption || figure.page_caption}
                        loading="lazy"
                      />
                    )}
                  </div>
                  {(figure.caption || credit) && (
                    <figcaption>
                      {figure.caption && `图：${figure.caption}`}
                      {figure.caption && credit && "，"}
                      {credit && `来源：[${credit.n}] ${credit.title}`}
                    </figcaption>
                  )}
                </figure>
              )}
            </>
          )}
          {kind === "chart" && spec.chart && <SlideChart chart={spec.chart} />}
          {kind === "table" && spec.table && (
            <div className="sv-table-wrap">
              <table
                className="sv-table"
                style={
                  { "--sv-rows": spec.table.rows.length + 1 } as CSSProperties
                }
              >
                <thead>
                  <tr>
                    {spec.table.header.map((cell, index) => (
                      <th key={index}>{cell}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {spec.table.rows.map((row, index) => (
                    <tr key={index}>
                      {row.map((cell, at) => (
                        <td
                          key={at}
                          className={
                            at > 0 && /^[\d\s.,%％+\-≈~]/.test(cell)
                              ? "num"
                              : undefined
                          }
                        >
                          {cell}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {kind === "flow" && spec.flow && (
            <ol className="sv-flow">
              {spec.flow.steps.map((step, index) => (
                <li key={index}>
                  <b>{step.label}</b>
                  {step.note && <span>{step.note}</span>}
                </li>
              ))}
            </ol>
          )}
        </div>
        {note && (
          <p className="sv-note">
            {unit}数据来源：{note}
          </p>
        )}
        {sources.length > 0 && (
          <p className="sv-foot">
            来源：
            {sources
              .slice(0, FOOT_SOURCES)
              .map((source) => `[${source.n}] ${source.title}`)
              .join(" · ")}
            {sources.length > FOOT_SOURCES && ` 等 ${sources.length} 条`}
          </p>
        )}
        {sources.length === 0 && unsourced && (
          <p className="sv-foot">来源：未注明，讲之前请核对</p>
        )}
      </div>
    </div>
  );
}

const W = 640;
const H = 300;

/** The chart of a page, drawn to the same reading as the one in the file: no grid, no value axis, a label on each mark. */
function SlideChart({ chart }: { chart: SlideChart }) {
  const many = chart.series.length > 1;
  const legend = many || chart.type === "pie";
  if (chart.type === "pie") return <PieChart chart={chart} />;
  if (chart.type === "line") return <LineChart chart={chart} legend={legend} />;
  if (chart.type === "bar") return <BarChart chart={chart} legend={legend} />;
  return <ColumnChart chart={chart} legend={legend} />;
}

/** The names of what is drawn, in a row under the chart. */
function Legend({ chart, y }: { chart: SlideChart; y: number }) {
  const x = W / 2;
  const items =
    chart.type === "pie"
      ? chart.categories
      : chart.series.map((series) => series.name);
  const widths = items.map((item) => item.length * 13 + 30);
  const total = widths.reduce((sum, value) => sum + value, 0);
  let at = x - total / 2;
  return (
    <g className="sv-legend">
      {items.map((item, index) => {
        const left = at;
        at += widths[index];
        return (
          <g key={index}>
            <rect
              x={left}
              y={y - 9}
              width={10}
              height={10}
              rx={2}
              fill={CHART_PALETTE[index % CHART_PALETTE.length]}
            />
            <text x={left + 15} y={y}>
              {item}
            </text>
          </g>
        );
      })}
    </g>
  );
}

function Frame({ children }: { children: ReactNode }) {
  return (
    <svg
      className="sv-chart"
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label="图表"
    >
      {children}
    </svg>
  );
}

function ColumnChart({
  chart,
  legend,
}: {
  chart: SlideChart;
  legend: boolean;
}) {
  const top = 34;
  const bottom = legend ? 66 : 36;
  const plotH = H - top - bottom;
  const plotW = W - 24;
  const max =
    Math.max(0, ...chart.series.flatMap((series) => series.values)) * 1.14 || 1;
  const group = plotW / chart.categories.length;
  const bar = Math.min(46, (group * 0.6) / chart.series.length);
  const floor = top + plotH;
  return (
    <Frame>
      {chart.categories.map((category, index) => {
        const start =
          12 + index * group + (group - bar * chart.series.length) / 2;
        return (
          <g key={index}>
            {chart.series.map((series, at) => {
              const value = series.values[index] ?? 0;
              const height = (value / max) * plotH;
              return (
                <g key={at}>
                  <rect
                    x={start + at * bar}
                    y={floor - height}
                    width={bar - 3}
                    height={Math.max(height, 0)}
                    rx={2}
                    fill={CHART_PALETTE[at % CHART_PALETTE.length]}
                  />
                  <text
                    className="sv-value"
                    x={start + at * bar + (bar - 3) / 2}
                    y={floor - height - 6}
                  >
                    {formatValue(value)}
                  </text>
                </g>
              );
            })}
            <text
              className="sv-category"
              x={12 + index * group + group / 2}
              y={floor + 21}
            >
              {category}
            </text>
          </g>
        );
      })}
      <line x1={12} y1={floor} x2={W - 12} y2={floor} className="sv-axis" />
      {legend && <Legend chart={chart} y={H - 16} />}
    </Frame>
  );
}

function BarChart({ chart, legend }: { chart: SlideChart; legend: boolean }) {
  const left = Math.min(
    150,
    Math.max(...chart.categories.map((category) => category.length)) * 15 + 16,
  );
  const top = 18;
  const bottom = legend ? 56 : 20;
  const plotH = H - top - bottom;
  const plotW = W - left - 64;
  const max =
    Math.max(0, ...chart.series.flatMap((series) => series.values)) * 1.14 || 1;
  const group = plotH / chart.categories.length;
  const bar = Math.min(30, (group * 0.62) / chart.series.length);
  return (
    <Frame>
      {chart.categories.map((category, index) => {
        const start =
          top + index * group + (group - bar * chart.series.length) / 2;
        return (
          <g key={index}>
            {chart.series.map((series, at) => {
              const value = series.values[index] ?? 0;
              const width = (value / max) * plotW;
              return (
                <g key={at}>
                  <rect
                    x={left}
                    y={start + at * bar}
                    width={Math.max(width, 0)}
                    height={bar - 3}
                    rx={2}
                    fill={CHART_PALETTE[at % CHART_PALETTE.length]}
                  />
                  <text
                    className="sv-value"
                    x={left + width + 7}
                    y={start + at * bar + bar / 2 + 2}
                  >
                    {formatValue(value)}
                  </text>
                </g>
              );
            })}
            <text
              className="sv-category"
              x={left - 10}
              y={start + (bar * chart.series.length) / 2 + 2}
            >
              {category}
            </text>
          </g>
        );
      })}
      <line x1={left} y1={top} x2={left} y2={H - bottom} className="sv-axis" />
      {legend && <Legend chart={chart} y={H - 14} />}
    </Frame>
  );
}

function LineChart({ chart, legend }: { chart: SlideChart; legend: boolean }) {
  const top = 36;
  const bottom = legend ? 66 : 36;
  const plotH = H - top - bottom;
  const plotW = W - 60;
  const values = chart.series.flatMap((series) => series.values);
  const high = Math.max(...values);
  const low = Math.min(0, ...values);
  const span = high - low || 1;
  const x = (index: number) =>
    30 + (plotW * index) / Math.max(1, chart.categories.length - 1);
  const y = (value: number) => top + plotH - ((value - low) / span) * plotH;
  const floor =
    y(0) > top + plotH
      ? top + plotH
      : Math.min(Math.max(y(0), top), top + plotH);
  return (
    <Frame>
      <line x1={30} y1={floor} x2={W - 30} y2={floor} className="sv-axis" />
      {chart.series.map((series, at) => (
        <g key={at}>
          <polyline
            points={series.values
              .map((value, index) => `${x(index)},${y(value)}`)
              .join(" ")}
            fill="none"
            stroke={CHART_PALETTE[at % CHART_PALETTE.length]}
            strokeWidth={2.4}
            strokeLinejoin="round"
          />
          {series.values.map((value, index) => (
            <g key={index}>
              <circle
                cx={x(index)}
                cy={y(value)}
                r={4}
                fill={CHART_PALETTE[at % CHART_PALETTE.length]}
              />
              <text className="sv-value" x={x(index)} y={y(value) - 10}>
                {formatValue(value)}
              </text>
            </g>
          ))}
        </g>
      ))}
      {chart.categories.map((category, index) => (
        <text
          key={index}
          className="sv-category"
          x={x(index)}
          y={top + plotH + 21}
        >
          {category}
        </text>
      ))}
      {legend && <Legend chart={chart} y={H - 16} />}
    </Frame>
  );
}

function PieChart({ chart }: { chart: SlideChart }) {
  const values = chart.series[0]?.values ?? [];
  const total = values.reduce((sum, value) => sum + Math.max(value, 0), 0) || 1;
  const cx = 150;
  const cy = 150;
  const r = 104;
  let angle = -Math.PI / 2;
  const slices = values.map((value, index) => {
    const share = Math.max(value, 0) / total;
    const start = angle;
    angle += share * 2 * Math.PI;
    const large = share > 0.5 ? 1 : 0;
    const point = (at: number, radius: number) =>
      `${cx + radius * Math.cos(at)},${cy + radius * Math.sin(at)}`;
    const mid = start + share * Math.PI;
    return {
      index,
      share,
      path:
        share <= 0
          ? ""
          : `M${cx},${cy} L${point(start, r)} A${r},${r} 0 ${large} 1 ${point(start + share * 2 * Math.PI, r)} Z`,
      label: point(mid, r + 24),
    };
  });
  return (
    <Frame>
      {slices.map((slice) =>
        slice.path ? (
          <g key={slice.index}>
            <path
              d={slice.path}
              fill={CHART_PALETTE[slice.index % CHART_PALETTE.length]}
              stroke="var(--sv-bg)"
              strokeWidth={2}
            />
            <text
              className="sv-value"
              x={slice.label.split(",")[0]}
              y={Number(slice.label.split(",")[1]) + 4}
            >
              {`${(slice.share * 100).toFixed(0)}%`}
            </text>
          </g>
        ) : null,
      )}
      <g className="sv-legend">
        {chart.categories.map((category, index) => (
          <g key={index}>
            <rect
              x={330}
              y={98 + index * 30}
              width={12}
              height={12}
              rx={2}
              fill={CHART_PALETTE[index % CHART_PALETTE.length]}
            />
            <text x={350} y={108 + index * 30}>
              {category}
            </text>
          </g>
        ))}
      </g>
    </Frame>
  );
}

import { useState } from "react";
import { motion } from "motion/react";
import { truncate } from "../format";
import { SPRING } from "../motion/tokens";
import { useApp } from "../store";
import type { Item } from "../types";
import { Empty } from "./ui";

interface Tip {
  x: number;
  y: number;
  width: number;
  height: number;
  item: Item;
}

/**
 * Technical significance against community attention, as two independent axes.
 * The upper-left corner is the part worth deliberately looking at: important, but few people noticed.
 */
export function SignificanceMap({ items }: { items: Item[] }) {
  const { openItem } = useApp();
  const [tip, setTip] = useState<Tip | null>(null);
  const points = items.filter((item) => item.tech_level !== null && item.pop_level !== null);

  if (!points.length) {
    return (
      <Empty title="还没有可定位的条目">
        每个点需要「技术意义」和「社区关注」两个评估值。配置模型 API Key 并完成分析后，这里会显示技术价值与关注度的分布。
      </Empty>
    );
  }

  return (
    <div className="map" onMouseLeave={() => setTip(null)} role="group" aria-label="技术意义与社区关注分布图">
      <div className="map-gem-zone">
        <span className="mono">重要 · 少有人注意</span>
      </div>
      <span className="map-axis y mono">技术意义 ↑</span>
      <span className="map-axis x mono">社区关注 →</span>
      {points.map((item, index) => {
        const pop = item.pop_level ?? 3;
        const tech = item.tech_level ?? 3;
        return (
          <motion.button
            key={item.id}
            type="button"
            className={`map-point ${item.starred ? "starred" : ""} ${item.is_demo ? "demo" : ""}`}
            style={{ left: `${8 + ((pop - 0.5) / 5) * 84}%`, top: `${92 - ((tech - 0.5) / 5) * 84}%` }}
            aria-label={item.title}
            initial={{ scale: 0, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            transition={{ ...SPRING.bounce, delay: 0.25 + Math.min(index, 30) * 0.03 }}
            onClick={() => openItem(item.id)}
            onMouseMove={(event) => {
              const rect = event.currentTarget.closest(".map")?.getBoundingClientRect();
              if (!rect) return;
              setTip({ x: event.clientX - rect.left, y: event.clientY - rect.top, width: rect.width, height: rect.height, item });
            }}
          />
        );
      })}
      {tip && (
        <div className="map-tip" style={{ left: Math.max(8, Math.min(tip.x + 14, tip.width - 290)), top: Math.max(8, Math.min(tip.y + 14, tip.height - 64)) }}>
          <strong>{truncate(tip.item.title, 80)}</strong>
          <br />
          技术意义 {tip.item.tech_level}/5 · 社区关注 {tip.item.pop_level}/5
        </div>
      )}
    </div>
  );
}

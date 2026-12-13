"use client";

// Chart.js wrappers following the dataviz method: categorical slots in fixed order
// (validated: CVD ΔE 12.6, normal-vision ΔE 28.1 on white), thin marks, rounded bar ends
// on the baseline, 2px lines with 8px markers ringed in the surface color, solid hairline
// grid, one y-axis, legends for 2+ series, per-mark tooltips. Two slots are under 3:1
// contrast on white, so every chart ships with a table view next to it.

import {
  BarElement,
  CategoryScale,
  Chart as ChartJS,
  Legend,
  LinearScale,
  LineElement,
  PointElement,
  Tooltip,
  type ChartOptions,
} from "chart.js";
import { Bar, Line } from "react-chartjs-2";

ChartJS.register(CategoryScale, LinearScale, BarElement, LineElement, PointElement, Tooltip, Legend);

export const SERIES = ["#257de0", "#f47230", "#00b894"] as const;
const SURFACE = "#ffffff";
const GRID = "#ececec";
const TEXT_SECONDARY = "#666666";
const FONT = { family: "inherit", size: 11 };

export interface Series {
  label: string;
  values: (number | null)[];
}

function baseOptions(max?: number): ChartOptions<"bar" | "line"> {
  return {
    responsive: true,
    maintainAspectRatio: false,
    animation: { duration: 250 },
    plugins: {
      legend: {
        position: "top",
        align: "start",
        labels: { boxWidth: 10, boxHeight: 10, color: TEXT_SECONDARY, font: FONT },
      },
      tooltip: {
        backgroundColor: "#191919",
        titleFont: { ...FONT, weight: "bold" },
        bodyFont: FONT,
        padding: 8,
        callbacks: {
          label: (item) => ` ${item.dataset.label}: ${Number(item.raw).toFixed(3)}`,
        },
      },
    },
    scales: {
      x: {
        grid: { display: false },
        border: { color: GRID },
        ticks: { color: TEXT_SECONDARY, font: FONT, maxRotation: 0, autoSkip: true },
      },
      y: {
        min: 0,
        max,
        grid: { color: GRID },
        border: { display: false },
        ticks: { color: TEXT_SECONDARY, font: FONT, maxTicksLimit: 6 },
      },
    },
  };
}

/** Vertical bars: one color per series (max 3), categories on the x axis. */
export function BarChart({
  labels,
  series,
  max,
  height = 220,
  integer = false,
}: {
  labels: (string | string[])[]; // an array is drawn as a multi-line label
  series: Series[];
  max?: number;
  height?: number;
  integer?: boolean;
}) {
  const options = baseOptions(max) as ChartOptions<"bar">;
  options.plugins!.legend!.display = series.length > 1;
  if (integer) {
    options.plugins!.tooltip!.callbacks = { label: (item) => ` ${item.dataset.label}: ${item.raw}` };
    options.scales!.y!.ticks = { ...options.scales!.y!.ticks, precision: 0 };
  }
  return (
    <div style={{ height }}>
      <Bar
        options={options}
        data={{
          labels,
          datasets: series.map((s, i) => ({
            label: s.label,
            data: s.values,
            backgroundColor: SERIES[i],
            borderRadius: 4,
            borderSkipped: "start",
            borderColor: SURFACE,
            borderWidth: { left: 1, right: 1 }, // 2px surface gap between adjacent bars
            maxBarThickness: 28,
          })),
        }}
      />
    </div>
  );
}

/** Horizontal ranked bars, one series in one hue, value printed in the tooltip. */
export function RankedBars({
  labels,
  values,
  label,
  height,
}: {
  labels: string[];
  values: number[];
  label: string;
  height?: number;
}) {
  const options = baseOptions() as ChartOptions<"bar">;
  options.indexAxis = "y";
  options.plugins!.legend!.display = false;
  options.plugins!.tooltip!.callbacks = { label: (item) => ` ${label}: ${item.raw}` };
  options.scales = {
    x: {
      min: 0,
      grid: { color: GRID },
      border: { display: false },
      ticks: { color: TEXT_SECONDARY, font: FONT, precision: 0 },
    },
    y: { grid: { display: false }, ticks: { color: TEXT_SECONDARY, font: FONT } },
  };
  return (
    <div style={{ height: height ?? Math.max(80, labels.length * 30 + 40) }}>
      <Bar
        options={options}
        data={{
          labels,
          datasets: [
            {
              label,
              data: values,
              backgroundColor: SERIES[0],
              borderRadius: 4,
              borderSkipped: "start",
              maxBarThickness: 18,
            },
          ],
        }}
      />
    </div>
  );
}

/** Lines over time: max 3 series, crosshair-style tooltip showing every series. */
export function LineChart({
  labels,
  series,
  max = 1,
  height = 240,
}: {
  labels: string[];
  series: Series[];
  max?: number;
  height?: number;
}) {
  const options = baseOptions(max) as ChartOptions<"line">;
  options.interaction = { mode: "index", intersect: false };
  return (
    <div style={{ height }}>
      <Line
        options={options}
        data={{
          labels,
          datasets: series.map((s, i) => ({
            label: s.label,
            data: s.values,
            borderColor: SERIES[i],
            backgroundColor: SERIES[i],
            borderWidth: 2,
            pointRadius: 4,
            pointHoverRadius: 6,
            pointBorderColor: SURFACE,
            pointBorderWidth: 2,
            tension: 0.25,
            spanGaps: true,
          })),
        }}
      />
    </div>
  );
}

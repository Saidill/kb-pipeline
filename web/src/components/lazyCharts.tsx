"use client";

// Charts render only in the browser: they draw on <canvas> and need data fetched there.
import dynamic from "next/dynamic";

const placeholder = () => <div className="h-[220px] animate-pulse rounded-lg bg-slate-50" />;

export const BarChart = dynamic(() => import("./charts").then((m) => m.BarChart), {
  ssr: false,
  loading: placeholder,
});
export const RankedBars = dynamic(() => import("./charts").then((m) => m.RankedBars), {
  ssr: false,
  loading: placeholder,
});
export const LineChart = dynamic(() => import("./charts").then((m) => m.LineChart), {
  ssr: false,
  loading: placeholder,
});

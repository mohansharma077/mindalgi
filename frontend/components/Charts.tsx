"use client";

import { Area, AreaChart, Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

// Single-series charts: one validated hue (violet), recessive grid/axes, hover tooltips, no legend (title names the series).
const SERIES = "#7c5cff";
const AXIS = { stroke: "rgba(255,255,255,0.35)", fontSize: 11, tickLine: false, axisLine: false } as const;

function Tip({ active, payload, label, unit, fmt }: any) {
  if (!active || !payload?.length) return null;
  const v = payload[0].value;
  return (
    <div className="rounded-lg border border-line bg-panel/95 px-3 py-2 text-xs shadow-xl">
      <div className="text-muted">{label}</div>
      <div className="mt-0.5 font-semibold text-cream">{fmt ? fmt(v) : v}{unit ? ` ${unit}` : ""}</div>
    </div>
  );
}

export function AreaSeries({ data, x, y, height = 220, unit, fmt }: { data: any[]; x: string; y: string; height?: number; unit?: string; fmt?: (v: number) => string }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -12 }}>
        <defs>
          <linearGradient id={`g-${y}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={SERIES} stopOpacity={0.35} />
            <stop offset="100%" stopColor={SERIES} stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid stroke="rgba(255,255,255,0.05)" vertical={false} />
        <XAxis dataKey={x} {...AXIS} minTickGap={24} />
        <YAxis {...AXIS} width={52} tickFormatter={fmt} />
        <Tooltip content={<Tip unit={unit} fmt={fmt} />} cursor={{ stroke: "rgba(255,255,255,0.2)" }} />
        <Area type="monotone" dataKey={y} stroke={SERIES} strokeWidth={2} fill={`url(#g-${y})`} activeDot={{ r: 4, stroke: "#0e0e16", strokeWidth: 2 }} />
      </AreaChart>
    </ResponsiveContainer>
  );
}

export function BarSeries({ data, x, y, height = 220, unit, fmt, horizontal }: { data: any[]; x: string; y: string; height?: number; unit?: string; fmt?: (v: number) => string; horizontal?: boolean }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} layout={horizontal ? "vertical" : "horizontal"} margin={{ top: 8, right: 12, bottom: 0, left: horizontal ? 8 : -12 }} barCategoryGap={6}>
        <CartesianGrid stroke="rgba(255,255,255,0.05)" vertical={!!horizontal} horizontal={!horizontal} />
        {horizontal ? (
          <>
            <XAxis type="number" {...AXIS} tickFormatter={fmt} />
            <YAxis type="category" dataKey={x} {...AXIS} width={150} />
          </>
        ) : (
          <>
            <XAxis dataKey={x} {...AXIS} />
            <YAxis {...AXIS} width={52} tickFormatter={fmt} />
          </>
        )}
        <Tooltip content={<Tip unit={unit} fmt={fmt} />} cursor={{ fill: "rgba(255,255,255,0.04)" }} />
        <Bar dataKey={y} fill={SERIES} radius={horizontal ? [0, 4, 4, 0] : [4, 4, 0, 0]} maxBarSize={28} />
      </BarChart>
    </ResponsiveContainer>
  );
}

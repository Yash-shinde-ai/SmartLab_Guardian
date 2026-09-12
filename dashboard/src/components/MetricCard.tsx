import type { ReactNode } from 'react';

type MetricCardProps = {
    label: string;
    value: string;
    meta?: string;
    tone?: 'cyan' | 'green' | 'amber' | 'violet' | 'red';
    icon?: ReactNode;
};

const toneMap = {
    cyan: 'border-cyan-400/20 bg-slate-900/60 text-cyan-200',
    green: 'border-emerald-400/20 bg-slate-900/60 text-emerald-200',
    amber: 'border-amber-400/20 bg-slate-900/60 text-amber-200',
    violet: 'border-violet-400/20 bg-slate-900/60 text-violet-200',
    red: 'border-red-400/20 bg-slate-900/60 text-red-200',
};

export default function MetricCard({ label, value, meta, tone = 'cyan', icon }: MetricCardProps) {
    return (
        <div className={`rounded-2xl border p-4 shadow-[0_10px_30px_rgba(2,6,23,0.35)] backdrop-blur-sm ${toneMap[tone]}`}>
            <div className="mb-4 flex items-center justify-between">
                <span className="text-[10px] font-semibold uppercase tracking-[0.24em] text-slate-400">{label}</span>
                {icon && <div className="rounded-lg border border-white/10 bg-slate-950/60 p-2 text-current">{icon}</div>}
            </div>
            <div className="text-3xl font-black tracking-tight text-white">{value}</div>
            {meta && <div className="mt-2 text-xs uppercase tracking-[0.18em] text-slate-400">{meta}</div>}
        </div>
    );
}

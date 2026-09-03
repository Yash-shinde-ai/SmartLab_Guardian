type StatusBadgeProps = {
    label: string;
    tone?: 'cyan' | 'green' | 'amber' | 'violet' | 'red' | 'slate';
    small?: boolean;
};

const toneMap = {
    cyan: 'border-cyan-400/30 bg-cyan-500/10 text-cyan-200',
    green: 'border-emerald-400/30 bg-emerald-500/10 text-emerald-200',
    amber: 'border-amber-400/30 bg-amber-500/10 text-amber-200',
    violet: 'border-violet-400/30 bg-violet-500/10 text-violet-200',
    red: 'border-red-400/30 bg-red-500/10 text-red-200',
    slate: 'border-slate-500/30 bg-slate-500/10 text-slate-200',
};

export default function StatusBadge({ label, tone = 'cyan', small = false }: StatusBadgeProps) {
    return (
        <span className={`inline-flex items-center rounded-full border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.2em] ${toneMap[tone]} ${small ? 'text-[9px]' : ''}`}>
            {label}
        </span>
    );
}

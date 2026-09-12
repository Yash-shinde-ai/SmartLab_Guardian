type LabNodeProps = {
    id: string;
    label: string;
    state: 'ACTIVE' | 'IDLE' | 'BACKGROUND' | 'WARNING' | 'OFFLINE' | 'UNKNOWN';
    selected?: boolean;
};

const toneMap = {
    ACTIVE: 'border-emerald-400/60 bg-emerald-500/10 text-emerald-200',
    IDLE: 'border-slate-400/50 bg-slate-500/10 text-slate-200',
    BACKGROUND: 'border-violet-400/50 bg-violet-500/10 text-violet-200',
    WARNING: 'border-amber-400/50 bg-amber-500/10 text-amber-200',
    OFFLINE: 'border-slate-500/40 bg-slate-700/10 text-slate-400',
    UNKNOWN: 'border-cyan-400/40 bg-cyan-500/10 text-cyan-200',
};

export default function LabNode({ id, label, state, selected = false }: LabNodeProps) {
    return (
        <button
            className={`group relative flex h-28 w-28 flex-col items-center justify-center rounded-2xl border p-2 text-center transition duration-150 ${toneMap[state]} ${selected ? 'ring-2 ring-cyan-300/80 shadow-[0_0_24px_rgba(103,232,249,0.22)]' : 'hover:border-cyan-400/50'}`}
        >
            <div className="mb-2 h-2.5 w-2.5 rounded-full bg-current opacity-90" />
            <div className="text-[10px] font-black uppercase tracking-[0.26em]">{id}</div>
            <div className="mt-1 text-[9px] uppercase tracking-[0.24em] text-current/90">{label}</div>
        </button>
    );
}

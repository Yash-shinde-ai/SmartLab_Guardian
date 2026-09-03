export default function BrandMark({ compact = false }: { compact?: boolean }) {
    return (
        <div className="flex items-center gap-3">
            <div className="relative flex h-10 w-10 items-center justify-center overflow-hidden rounded-xl border border-cyan-400/40 bg-slate-950/60 shadow-[0_0_30px_rgba(103,232,249,0.14)]">
                <div className="absolute inset-2 rounded-lg border border-cyan-300/40" />
                <div className="absolute h-5 w-5 rounded-sm border border-cyan-300/80 bg-cyan-400/10" />
                <div className="absolute h-2.5 w-2.5 rounded-full bg-cyan-300 shadow-[0_0_18px_rgba(103,232,249,0.9)]" />
            </div>
            {!compact && (
                <div>
                    <div className="text-[10px] font-semibold tracking-[0.34em] text-cyan-300/80 uppercase">SmartLab</div>
                    <div className="text-base font-black tracking-[0.18em] text-slate-100 uppercase">Guardian</div>
                </div>
            )}
        </div>
    );
}

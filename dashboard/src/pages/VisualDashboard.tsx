import { Activity, AlertTriangle, Cpu, Gauge, MonitorSmartphone, ShieldCheck, TriangleAlert } from 'lucide-react';
import BrandMark from '../components/BrandMark';
import MetricCard from '../components/MetricCard';
import LabNode from '../components/LabNode';
import SectionHeader from '../components/SectionHeader';
import StatusBadge from '../components/StatusBadge';

const labNodes = [
    { id: '01', label: 'ACTIVE', state: 'ACTIVE' as const },
    { id: '02', label: 'IDLE', state: 'IDLE' as const },
    { id: '03', label: 'BACKGROUND', state: 'BACKGROUND' as const },
    { id: '04', label: 'WARNING', state: 'WARNING' as const },
    { id: '05', label: 'OFFLINE', state: 'OFFLINE' as const },
    { id: '06', label: 'UNKNOWN', state: 'UNKNOWN' as const },
];

export default function VisualDashboard() {
    return (
        <div className="min-h-screen bg-[#070b12] text-slate-100">
            <div className="mx-auto max-w-7xl px-6 py-8">
                <header className="mb-8 flex items-center justify-between rounded-2xl border border-slate-700/60 bg-slate-950/60 px-5 py-4 shadow-[0_20px_60px_rgba(2,6,23,0.5)] backdrop-blur-sm">
                    <div className="flex items-center gap-4">
                        <BrandMark compact />
                        <div>
                            <div className="text-[10px] font-semibold uppercase tracking-[0.35em] text-cyan-300/80">System status</div>
                            <div className="text-lg font-black tracking-tight text-white">SmartLab Command Center</div>
                        </div>
                    </div>
                    <div className="flex items-center gap-3">
                        <StatusBadge label="Operational" tone="green" />
                        <div className="rounded-full border border-slate-600 bg-slate-900 px-3 py-2 text-[10px] font-semibold uppercase tracking-[0.28em] text-slate-300">
                            AIML LAB 01
                        </div>
                    </div>
                </header>

                <div className="mb-8 grid gap-6 xl:grid-cols-[1.6fr_0.75fr]">
                    <div className="rounded-3xl border border-cyan-400/20 bg-[radial-gradient(circle_at_top_left,rgba(103,232,249,0.16),transparent_28%),linear-gradient(180deg,#0e1727,#0b1220)] p-6 shadow-[0_16px_50px_rgba(2,6,23,0.45)]">
                        <div className="mb-5 flex items-center justify-between">
                            <div>
                                <div className="text-[10px] font-semibold uppercase tracking-[0.36em] text-cyan-300/80">Mission overview</div>
                                <h1 className="mt-2 text-4xl font-black tracking-tight text-white">Laboratory Network</h1>
                            </div>
                            <StatusBadge label="Demo env" tone="violet" />
                        </div>

                        <div className="mb-6 grid gap-4 md:grid-cols-3">
                            <MetricCard label="Workstations" value="30" meta="Total fleet" tone="cyan" icon={<MonitorSmartphone size={18} />} />
                            <MetricCard label="Online" value="27" meta="Operational" tone="green" icon={<Gauge size={18} />} />
                            <MetricCard label="Warnings" value="02" meta="Active alerts" tone="amber" icon={<TriangleAlert size={18} />} />
                        </div>

                        <div className="rounded-2xl border border-slate-700/70 bg-slate-950/30 p-4">
                            <SectionHeader title="Live Lab Workstation Map" eyebrow="Topology" action={<button className="rounded-full border border-cyan-400/30 bg-cyan-500/10 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.24em] text-cyan-200">view lab</button>} />
                            <div className="grid grid-cols-3 gap-4 md:grid-cols-6">
                                {labNodes.map((node) => (
                                    <LabNode key={node.id} id={node.id} label={node.label} state={node.state} selected={node.id === '01'} />
                                ))}
                            </div>
                        </div>
                    </div>

                    <div className="space-y-6">
                        <div className="rounded-3xl border border-slate-700/60 bg-slate-900/80 p-5 shadow-[0_14px_40px_rgba(2,6,23,0.4)]">
                            <div className="mb-4 flex items-center justify-between">
                                <div className="text-[10px] font-semibold uppercase tracking-[0.3em] text-slate-400">Decision engine</div>
                                <StatusBadge label="Keep on" tone="green" />
                            </div>
                            <div className="mb-3 text-2xl font-black text-white">PC-07</div>
                            <div className="mb-2 text-[10px] font-semibold uppercase tracking-[0.28em] text-slate-400">AI prediction</div>
                            <div className="mb-4 flex items-center justify-between rounded-xl border border-violet-400/20 bg-violet-500/10 px-3 py-2 text-violet-200">
                                <span className="font-bold uppercase tracking-[0.2em]">Likely unused</span>
                                <span className="text-xs font-semibold">94%</span>
                            </div>
                            <div className="mb-2 text-[10px] font-semibold uppercase tracking-[0.28em] text-slate-400">Final decision</div>
                            <div className="flex items-center justify-between rounded-xl border border-emerald-400/20 bg-emerald-500/10 px-3 py-2 text-emerald-200">
                                <span className="font-bold uppercase tracking-[0.2em]">Keep on</span>
                                <ShieldCheck size={18} />
                            </div>
                            <div className="mt-4 rounded-xl border border-slate-700 bg-slate-950/60 p-3 text-sm text-slate-300">
                                Protected workload detected — Python process active.
                            </div>
                        </div>

                        <div className="rounded-3xl border border-slate-700/60 bg-slate-900/80 p-5 shadow-[0_14px_40px_rgba(2,6,23,0.4)]">
                            <div className="mb-4 flex items-center justify-between">
                                <div className="text-[10px] font-semibold uppercase tracking-[0.3em] text-slate-400">Telemetry</div>
                                <StatusBadge label="Live" tone="cyan" />
                            </div>
                            <div className="space-y-4 text-sm">
                                <div className="flex items-center justify-between rounded-xl border border-slate-700 bg-slate-950/60 px-3 py-2">
                                    <span className="text-slate-300">CPU</span>
                                    <span className="font-black text-white">91%</span>
                                </div>
                                <div className="flex items-center justify-between rounded-xl border border-slate-700 bg-slate-950/60 px-3 py-2">
                                    <span className="text-slate-300">RAM</span>
                                    <span className="font-black text-white">67%</span>
                                </div>
                                <div className="flex items-center justify-between rounded-xl border border-slate-700 bg-slate-950/60 px-3 py-2">
                                    <span className="text-slate-300">Idle</span>
                                    <span className="font-black text-white">42m</span>
                                </div>
                            </div>
                        </div>
                    </div>
                </div>

                <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-4">
                    <MetricCard label="Active workloads" value="05" meta="Live" tone="green" icon={<Activity size={18} />} />
                    <MetricCard label="Energy optimization" value="12" meta="Candidates" tone="cyan" icon={<Cpu size={18} />} />
                    <MetricCard label="Shutdown warnings" value="02" meta="Pending" tone="amber" icon={<AlertTriangle size={18} />} />
                    <MetricCard label="Protected workloads" value="07" meta="Auto-safe" tone="violet" icon={<ShieldCheck size={18} />} />
                </div>

                <div className="mt-8 grid gap-6 xl:grid-cols-[1.5fr_0.9fr]">
                    <div className="rounded-3xl border border-slate-700/60 bg-slate-900/80 p-5 shadow-[0_14px_40px_rgba(2,6,23,0.4)]">
                        <SectionHeader title="Decision Timeline" eyebrow="Event flow" action={<StatusBadge label="Audit" tone="slate" />} />
                        <div className="space-y-4">
                            {[
                                ['16:54', 'Active'],
                                ['16:58', 'Idle detected'],
                                ['17:00', 'Practical ended'],
                                ['17:04', 'Presence absent'],
                                ['17:05', 'Protected workload check'],
                                ['17:05', 'Shutdown candidate'],
                                ['17:05', 'Warning started'],
                            ].map(([time, event], index) => (
                                <div key={time + event} className="flex items-center gap-4">
                                    <div className="flex flex-col items-center">
                                        <div className="h-3 w-3 rounded-full border border-cyan-300 bg-cyan-300 shadow-[0_0_20px_rgba(103,232,249,0.75)]" />
                                        {index !== 6 && <div className="mt-2 h-10 w-px bg-slate-700" />}
                                    </div>
                                    <div className="rounded-xl border border-slate-700 bg-slate-950/60 px-3 py-2 text-sm text-slate-200">
                                        <span className="mr-3 text-cyan-300">{time}</span>
                                        <span>{event}</span>
                                    </div>
                                </div>
                            ))}
                        </div>
                    </div>

                    <div className="rounded-3xl border border-slate-700/60 bg-slate-900/80 p-5 shadow-[0_14px_40px_rgba(2,6,23,0.4)]">
                        <SectionHeader title="Shutdown alert" eyebrow="Intervention" />
                        <div className="mb-3 text-[10px] font-semibold uppercase tracking-[0.32em] text-slate-400">System notice</div>
                        <div className="text-3xl font-black text-white">PC-07</div>
                        <div className="mt-3 text-[10px] font-semibold uppercase tracking-[0.32em] text-amber-300">Automatic shutdown in</div>
                        <div className="mt-2 text-5xl font-black tracking-tight text-amber-200">42</div>
                        <div className="mt-4 rounded-xl border border-amber-400/20 bg-amber-500/10 p-3 text-sm text-amber-100">
                            No interaction, no presence, no protected workload, and the lab schedule has ended.
                        </div>
                        <div className="mt-5 flex gap-3">
                            <button className="flex-1 rounded-xl border border-cyan-400/30 bg-cyan-500/10 px-4 py-3 text-[10px] font-semibold uppercase tracking-[0.24em] text-cyan-100">Keep PC on</button>
                            <button className="flex-1 rounded-xl border border-slate-500 bg-slate-800 px-4 py-3 text-[10px] font-semibold uppercase tracking-[0.24em] text-slate-200">Cancel</button>
                        </div>
                    </div>
                </div>
            </div>
        </div>
    );
}

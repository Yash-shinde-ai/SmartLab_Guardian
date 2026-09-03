import { Activity, Bell, ChevronDown, Filter, Monitor, Search, ShieldCheck, Zap } from 'lucide-react';

const kpis = [
    { label: 'Total Workstations', value: '72', detail: 'Across 3 Laboratories', tone: 'blue' },
    { label: 'Active', value: '28', detail: '38.9% of total', tone: 'green' },
    { label: 'Idle', value: '24', detail: '33.3% of total', tone: 'amber' },
    { label: 'Absent / Off', value: '16', detail: '22.2% of total', tone: 'red' },
    { label: 'Protected', value: '4', detail: 'Policy Lock Enabled', tone: 'purple' },
    { label: 'Energy Saved Today', value: '18.72 kWh', detail: '≈ ₹130.04 saved', tone: 'cyan' },
];

const labList = [
    { name: 'Computer Laboratory 1', department: 'AI & ML Department', count: 24, active: true },
    { name: 'Computer Laboratory 2', department: 'Data Science Department', count: 24 },
    { name: 'Network Laboratory', department: 'Networking Department', count: 24 },
];

const workstations = [
    ['PC-01', 'ACTIVE', 65, 62, '05m', 'Presence Detected'],
    ['PC-02', 'ACTIVE', 72, 62, '05m', 'Presence Detected'],
    ['PC-03', 'ACTIVE', 28, 64, '15m', 'Presence Detected'],
    ['PC-04', 'ACTIVE', 52, 58, '09m', 'Presence Detected'],
    ['PC-05', 'ACTIVE', 62, 60, '07m', 'Presence Detected'],
    ['PC-06', 'IDLE', 18, 39, '09m', 'Presence Detected'],
    ['PC-07', 'IDLE', 19, 28, '12m', 'Presence Detected'],
    ['PC-08', 'ABSENT', 0, 0, '31m', 'Presence Missing'],
    ['PC-09', 'OFFLINE', 0, 0, '—', 'Unavailable'],
    ['PC-10', 'ACTIVE', 71, 69, '04m', 'Presence Detected'],
    { id: 'PC-11', state: 'IDLE', cpu: 21, ram: 30, idle: '19m', presence: 'Presence Detected' },
    ['PC-12', 'PROTECTED', 42, 51, '06m', 'Presence Detected'],
    ['PC-13', 'ACTIVE', 65, 64, '04m', 'Presence Detected'],
    ['PC-14', 'IDLE', 20, 41, '15m', 'Presence Detected'],
    ['PC-15', 'ABSENT', 0, 0, '26m', 'Presence Missing'],
    ['PC-16', 'OFFLINE', 0, 0, '—', 'Unavailable'],
    ['PC-17', 'IDLE', 17, 29, '11m', 'Presence Detected'],
    ['PC-18', 'ACTIVE', 59, 61, '05m', 'Presence Detected'],
] as Array<[string, string, number, number, string, string] | { id: string; state: string; cpu: number; ram: number; idle: string; presence: string; }>;

const stateClassMap: Record<string, string> = {
    ACTIVE: 'state-active',
    IDLE: 'state-idle',
    ABSENT: 'state-absent',
    OFFLINE: 'state-offline',
    PROTECTED: 'state-protected',
};

function KpiCard({ label, value, detail, tone }: { label: string; value: string; detail: string; tone: string }) {
    const icons: Record<string, React.ReactNode> = {
        blue: <Monitor size={16} />,
        green: <Activity size={16} />,
        amber: <Bell size={16} />,
        red: <ShieldCheck size={16} />,
        purple: <ShieldCheck size={16} />,
        cyan: <Zap size={16} />,
    };

    return (
        <div className={`kpi-card tone-${tone}`}>
            <div className="kpi-meta">
                <span>{label}</span>
                <span className="kpi-icon">{icons[tone]}</span>
            </div>
            <div className="kpi-value">{value}</div>
            <div className="kpi-detail">{detail}</div>
        </div>
    );
}

function WorkstationCard({ workstation }: { workstation: any }) {
    const isArray = Array.isArray(workstation);
    const id = isArray ? workstation[0] : workstation.id;
    const state = isArray ? workstation[1] : workstation.state;
    const cpu = isArray ? workstation[2] : workstation.cpu;
    const ram = isArray ? workstation[3] : workstation.ram;
    const idle = isArray ? workstation[4] : workstation.idle;
    const presence = isArray ? workstation[5] : workstation.presence;

    return (
        <div className={`workstation-card ${stateClassMap[state]}`}>
            <div className="card-topline">
                <div className="card-identity">
                    <span className="card-monitor"><Monitor size={12} /></span>
                    <span className="card-id">{id}</span>
                </div>
                <button className="card-menu" aria-label={`More options for ${id}`}>
                    ⋮
                </button>
            </div>
            <div className="card-state-dot-row">
                <span className="state-dot" />
                <span className="state-label">{state}</span>
            </div>
            <div className="metric-stack">
                <div className="metric-row">
                    <span>CPU</span>
                    <span>{cpu}%</span>
                </div>
                <div className="bar-track"><span style={{ width: `${Math.max(cpu, 8)}%` }} /></div>
                <div className="metric-row">
                    <span>RAM</span>
                    <span>{ram}%</span>
                </div>
                <div className="bar-track"><span style={{ width: `${Math.max(ram, 8)}%` }} /></div>
            </div>
            <div className="card-footer">
                <span>Idle {idle}</span>
                <span>{presence}</span>
            </div>
        </div>
    );
}

export default function LabViewPage() {
    return (
        <div className="labview-page">
            <div className="labview-heading-row">
                <div>
                    <h1 className="labview-title">Lab View</h1>
                    <div className="labview-subtitle">Monitor all laboratories and workstations in real-time</div>
                </div>
            </div>

            <div className="kpi-row">
                {kpis.map((kpi) => (
                    <KpiCard key={kpi.label} {...kpi} />
                ))}
            </div>

            <div className="labview-main-grid">
                <section className="lab-panel panel-surface">
                    <div className="lab-panel-header">
                        <div className="lab-heading-group">
                            <div className="lab-heading-label">Computer Laboratory 1</div>
                            <span className="lab-badge">AI &amp; ML Department</span>
                        </div>
                        <div className="lab-controls">
                            <div className="select-pill">
                                <span>Computer Laboratory 1</span>
                                <ChevronDown size={14} />
                            </div>
                            <button className="icon-action">
                                <Filter size={14} />
                                <span>Filter</span>
                            </button>
                            <div className="search-box">
                                <Search size={14} />
                                <span>Search workstation...</span>
                            </div>
                        </div>
                    </div>

                    <div className="workstation-grid">
                        {workstations.map((workstation, index) => (
                            <WorkstationCard key={`${(Array.isArray(workstation) ? workstation[0] : workstation.id)}-${index}`} workstation={workstation} />
                        ))}
                    </div>
                </section>

                <aside className="lab-sidebar">
                    <div className="panel-surface sidebar-panel labs-panel">
                        <div className="panel-head">
                            <span className="panel-title">Laboratories</span>
                            <button className="mini-action">+ Add Lab</button>
                        </div>
                        <div className="lab-list">
                            {labList.map((lab) => (
                                <div key={lab.name} className={`lab-item ${lab.active ? 'selected' : ''}`}>
                                    <div className="lab-name-block">
                                        <div className="lab-name">{lab.name}</div>
                                        <div className="lab-dept">{lab.department}</div>
                                    </div>
                                    <div className="lab-count-badge">● {lab.count}</div>
                                </div>
                            ))}
                        </div>
                    </div>

                    <div className="panel-surface sidebar-panel summary-panel">
                        <div className="panel-head compact-head">
                            <span className="panel-title">Lab Summary</span>
                        </div>
                        <div className="summary-layout">
                            <div className="donut-wrap">
                                <div className="donut-chart" aria-label="Lab summary donut chart">
                                    <div className="donut-center">
                                        <strong>72</strong>
                                        <span>Total PCs</span>
                                    </div>
                                </div>
                            </div>

                            <div className="summary-legend">
                                <div className="legend-row"><span className="legend-swatch green" /> <span>Active</span> <strong>28</strong> <small>(38.9%)</small></div>
                                <div className="legend-row"><span className="legend-swatch amber" /> <span>Idle</span> <strong>24</strong> <small>(33.3%)</small></div>
                                <div className="legend-row"><span className="legend-swatch red" /> <span>Absent/Off</span> <strong>16</strong> <small>(22.2%)</small></div>
                                <div className="legend-row"><span className="legend-swatch blue" /> <span>Protected</span> <strong>4</strong> <small>(5.6%)</small></div>
                            </div>
                        </div>
                    </div>

                    <div className="panel-surface sidebar-panel actions-panel">
                        <div className="panel-head compact-head">
                            <span className="panel-title">Quick Actions</span>
                        </div>
                        <div className="action-list">
                            <button>Send Message to Lab</button>
                            <button>Lock Workstations</button>
                            <button>Apply Shutdown Policy</button>
                            <button>Generate Report</button>
                        </div>
                    </div>
                </aside>
            </div>

            <div className="labview-footer">
                <div className="footer-text">Showing 1 to 18 of 72 workstations</div>
                <div className="pagination">
                    <button className="page-arrow disabled">&lt;</button>
                    <button className="page-num active">1</button>
                    <button className="page-num">2</button>
                    <button className="page-num">3</button>
                    <button className="page-num">4</button>
                    <button className="page-arrow">&gt;</button>
                </div>
            </div>
        </div>
    );
}

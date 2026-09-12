import { useState } from 'react';
import {
    CheckCircle2,
    Database,
    Gauge,
    RefreshCw,
    Cpu,
    HardDrive,
} from 'lucide-react';

interface ComponentStatus {
    name: string;
    status: 'OPERATIONAL' | 'DEGRADED' | 'OFFLINE';
    details?: string;
    lastUpdate?: string;
}

interface WorkstationAgent {
    id: string;
    status: 'ONLINE' | 'DEGRADED' | 'OFFLINE';
    heartbeat: string;
    cpu: number;
    memory: number;
}

interface SystemHealthData {
    globalHealthScore: number;
    lastHeartbeat: string;
    uptime: string;
    environment: 'DEMO' | 'DEVELOPMENT' | 'PRODUCTION';
    systemStatus: 'OPERATIONAL' | 'DEGRADED' | 'OFFLINE';
    coreServices: ComponentStatus[];
    workstations: WorkstationAgent[];
    database: {
        status: 'OPERATIONAL' | 'DEGRADED' | 'OFFLINE';
        type: string;
        connections: { active: number; total: number };
        latency: number;
        size: string;
        lastBackup: string;
        backupStatus: 'SUCCESS' | 'FAILED';
    };
    apiHealth: {
        avgLatency: number;
        requestsPerMin: number;
        errorRate: number;
        endpoints: Array<{ path: string; status: 'HEALTHY' | 'DEGRADED' | 'OFFLINE' }>;
    };
    iotNetwork: {
        gateways: { online: number; total: number };
        sensors: { online: number; total: number };
        network: 'HEALTHY' | 'DEGRADED' | 'OFFLINE';
        lastTelemetry: string;
    };
    resourceUtilization: {
        cpu: number;
        memory: number;
        dbConnections: number;
        networkThroughput: number;
    };
    activeIncidents: Array<{
        id: string;
        severity: 'LOW' | 'MEDIUM' | 'HIGH';
        title: string;
        component: string;
        detected: string;
        status: 'INVESTIGATING' | 'RESOLVED';
    }>;
    systemEvents: Array<{
        time: string;
        message: string;
    }>;
}

// Demo data for development/testing
const DEMO_DATA: SystemHealthData = {
    globalHealthScore: 98.7,
    lastHeartbeat: '10:42:18 PM',
    uptime: '14d 08h 32m',
    environment: 'DEMO',
    systemStatus: 'OPERATIONAL',
    coreServices: [
        {
            name: 'Backend API',
            status: 'OPERATIONAL',
            details: 'All endpoints responding',
            lastUpdate: '10:42:18 PM',
        },
        {
            name: 'Database',
            status: 'OPERATIONAL',
            details: 'PostgreSQL · 8/50 connections',
            lastUpdate: '10:42:15 PM',
        },
        {
            name: 'Decision Engine',
            status: 'OPERATIONAL',
            details: 'Deterministic safety authority',
            lastUpdate: '10:42:10 PM',
        },
        {
            name: 'ML Advisory Engine',
            status: 'OPERATIONAL',
            details: 'Advisory only · Model: prototype-v1',
            lastUpdate: '10:41:58 PM',
        },
        {
            name: 'Authentication',
            status: 'OPERATIONAL',
            details: 'JWT authentication',
            lastUpdate: '10:42:18 PM',
        },
        {
            name: 'Notification Service',
            status: 'OPERATIONAL',
            details: 'No active delivery failures',
            lastUpdate: '10:42:12 PM',
        },
    ],
    workstations: [
        {
            id: 'LAB-A-01',
            status: 'ONLINE',
            heartbeat: '12 sec ago',
            cpu: 31,
            memory: 54,
        },
        {
            id: 'LAB-A-02',
            status: 'ONLINE',
            heartbeat: '8 sec ago',
            cpu: 24,
            memory: 48,
        },
        {
            id: 'LAB-A-03',
            status: 'DEGRADED',
            heartbeat: '2 min ago',
            cpu: 72,
            memory: 81,
        },
        {
            id: 'LAB-B-01',
            status: 'OFFLINE',
            heartbeat: '14 min ago',
            cpu: 0,
            memory: 0,
        },
        { id: 'LAB-B-02', status: 'ONLINE', heartbeat: '5 sec ago', cpu: 18, memory: 42 },
        { id: 'LAB-B-03', status: 'ONLINE', heartbeat: '11 sec ago', cpu: 44, memory: 56 },
        { id: 'LAB-C-01', status: 'ONLINE', heartbeat: '3 sec ago', cpu: 28, memory: 51 },
        { id: 'LAB-C-02', status: 'ONLINE', heartbeat: '9 sec ago', cpu: 61, memory: 67 },
    ],
    database: {
        status: 'OPERATIONAL',
        type: 'PostgreSQL',
        connections: { active: 8, total: 50 },
        latency: 6,
        size: '184 MB',
        lastBackup: 'Today, 02:00 AM',
        backupStatus: 'SUCCESS',
    },
    apiHealth: {
        avgLatency: 24,
        requestsPerMin: 184,
        errorRate: 0.12,
        endpoints: [
            { path: '/api/v1/auth', status: 'HEALTHY' },
            { path: '/api/v1/devices', status: 'HEALTHY' },
            { path: '/api/v1/laboratories', status: 'HEALTHY' },
            { path: '/api/v1/telemetry', status: 'HEALTHY' },
            { path: '/api/v1/alerts', status: 'HEALTHY' },
            { path: '/api/v1/analytics', status: 'HEALTHY' },
        ],
    },
    iotNetwork: {
        gateways: { online: 8, total: 8 },
        sensors: { online: 23, total: 24 },
        network: 'HEALTHY',
        lastTelemetry: '10:42:15 PM',
    },
    resourceUtilization: {
        cpu: 62,
        memory: 54,
        dbConnections: 16,
        networkThroughput: 184,
    },
    activeIncidents: [
        {
            id: 'INC-001',
            severity: 'LOW',
            title: 'Agent heartbeat delayed',
            component: 'LAB-A-03',
            detected: '10:39:12 PM',
            status: 'INVESTIGATING',
        },
    ],
    systemEvents: [
        { time: '10:42:18', message: 'Global heartbeat received' },
        { time: '10:42:15', message: 'IoT telemetry synchronized' },
        { time: '10:41:52', message: 'LAB-A-02 agent heartbeat received' },
        { time: '10:41:31', message: 'Database health check passed' },
        { time: '10:40:58', message: 'ML advisory inference completed' },
    ],
};

const StatusIndicator: React.FC<{
    status: 'OPERATIONAL' | 'DEGRADED' | 'OFFLINE';
}> = ({ status }) => {
    const statusStyles = {
        OPERATIONAL: 'bg-emerald-500 shadow-lg shadow-emerald-500/50',
        DEGRADED: 'bg-amber-500 shadow-lg shadow-amber-500/50',
        OFFLINE: 'bg-red-500 shadow-lg shadow-red-500/50',
    };

    return (
        <div className="flex items-center gap-2">
            <div className={`w-2.5 h-2.5 rounded-full ${statusStyles[status]} animate-pulse`} />
            <span className="text-xs font-mono text-slate-300">{status}</span>
        </div>
    );
};

function SystemHealthPage() {
    const data = DEMO_DATA;
    const [lastUpdated, setLastUpdated] = useState(new Date());
    const [isRefreshing, setIsRefreshing] = useState(false);

    const handleRefresh = () => {
        setIsRefreshing(true);
        setTimeout(() => {
            setLastUpdated(new Date());
            setIsRefreshing(false);
        }, 800);
    };

    const healthyCount = data.coreServices.filter((s) => s.status === 'OPERATIONAL').length;
    const degradedCount = data.coreServices.filter((s) => s.status === 'DEGRADED').length;
    const offlineCount = data.coreServices.filter((s) => s.status === 'OFFLINE').length;

    const workstationOnline = data.workstations.filter((w) => w.status === 'ONLINE').length;
    const workstationDegraded = data.workstations.filter((w) => w.status === 'DEGRADED').length;
    const workstationOffline = data.workstations.filter((w) => w.status === 'OFFLINE').length;

    return (
        <div className="system-health-page">
            {/* Page Header */}
            <div className="system-health-header">
                <div>
                    <div className="policy-eyebrow">
                        <span /> Infrastructure & Service Monitoring
                    </div>
                    <h1>SYSTEM HEALTH</h1>
                    <p>Real-time monitoring of SmartLab Guardian infrastructure and core services.</p>
                </div>

                <div className="system-health-status-block">
                    <div className="status-display">
                        <div className="status-label">SYSTEM STATUS</div>
                        <div className="flex items-center gap-2">
                            <div className="w-3 h-3 rounded-full bg-emerald-500 animate-pulse shadow-lg shadow-emerald-500/50" />
                            <span className="text-sm font-mono">{data.systemStatus}</span>
                        </div>
                    </div>

                    <div className="status-display">
                        <div className="status-label">Last Global Heartbeat</div>
                        <span className="text-sm font-mono text-slate-200">{data.lastHeartbeat}</span>
                    </div>

                    <div className="status-display">
                        <div className="status-label">Uptime</div>
                        <span className="text-sm font-mono text-slate-200">{data.uptime}</span>
                    </div>

                    <div className="status-display environment-badge">
                        <div className="status-label">Environment</div>
                        <span className="text-sm font-mono font-bold">{data.environment}</span>
                    </div>
                </div>
            </div>

            {/* Global Health Score */}
            <div className="system-health-score">
                <h2 className="section-title">SYSTEM HEALTH</h2>

                <div className="health-score-content">
                    <div className="health-score-display">
                        <div className="health-score-value">{data.globalHealthScore}%</div>
                        <div className="health-score-label">HEALTH SCORE</div>
                    </div>

                    <div className="health-score-bar-container">
                        <div
                            className="health-score-bar"
                            style={{ width: `${data.globalHealthScore}%` }}
                        />
                    </div>

                    <div className="health-score-stats">
                        <div className="health-stat">
                            <span className="health-stat-value" style={{ color: '#34d399' }}>
                                {healthyCount}
                            </span>
                            <span className="health-stat-label">HEALTHY</span>
                        </div>
                        <div className="health-stat">
                            <span className="health-stat-value" style={{ color: '#fbbf24' }}>
                                {degradedCount}
                            </span>
                            <span className="health-stat-label">DEGRADED</span>
                        </div>
                        <div className="health-stat">
                            <span className="health-stat-value" style={{ color: '#fb7185' }}>
                                {offlineCount}
                            </span>
                            <span className="health-stat-label">OFFLINE</span>
                        </div>
                    </div>
                </div>
            </div>

            {/* Refresh and update time */}
            <div className="system-health-controls">
                <button
                    onClick={handleRefresh}
                    className={`refresh-button ${isRefreshing ? 'refreshing' : ''}`}
                    disabled={isRefreshing}
                >
                    <RefreshCw size={14} />
                    Refresh
                </button>
                <span className="text-xs text-slate-400">
                    Last updated: {lastUpdated.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}
                </span>
            </div>

            {/* Core Services */}
            <section className="system-health-section">
                <h2 className="section-title">CORE SERVICES</h2>
                <div className="services-grid">
                    {data.coreServices.map((service) => (
                        <div key={service.name} className="service-card">
                            <div className="service-header">
                                <div className="service-name">{service.name}</div>
                                <StatusIndicator status={service.status} />
                            </div>
                            {service.details && <div className="service-details">{service.details}</div>}
                            {service.lastUpdate && <div className="service-timestamp">Last update: {service.lastUpdate}</div>}
                        </div>
                    ))}
                </div>
            </section>

            {/* Workstation Agents */}
            <section className="system-health-section">
                <h2 className="section-title">WORKSTATION AGENTS</h2>

                <div className="workstations-summary">
                    <div className="summary-item">
                        <div className="summary-value">{data.workstations.length}</div>
                        <div className="summary-label">TOTAL</div>
                    </div>
                    <div className="summary-item">
                        <div className="summary-value" style={{ color: '#34d399' }}>
                            {workstationOnline}
                        </div>
                        <div className="summary-label">ONLINE</div>
                    </div>
                    <div className="summary-item">
                        <div className="summary-value" style={{ color: '#fbbf24' }}>
                            {workstationDegraded}
                        </div>
                        <div className="summary-label">DEGRADED</div>
                    </div>
                    <div className="summary-item">
                        <div className="summary-value" style={{ color: '#fb7185' }}>
                            {workstationOffline}
                        </div>
                        <div className="summary-label">OFFLINE</div>
                    </div>
                </div>

                <div className="workstations-table">
                    <div className="table-header">
                        <div className="col-device">DEVICE</div>
                        <div className="col-status">STATUS</div>
                        <div className="col-heartbeat">HEARTBEAT</div>
                        <div className="col-resource">CPU</div>
                        <div className="col-resource">MEMORY</div>
                    </div>
                    {data.workstations.map((ws) => (
                        <div key={ws.id} className="table-row">
                            <div className="col-device">
                                <span className="font-mono font-medium text-slate-200">{ws.id}</span>
                            </div>
                            <div className="col-status">
                                <StatusIndicator status={ws.status === 'ONLINE' ? 'OPERATIONAL' : ws.status} />
                            </div>
                            <div className="col-heartbeat">
                                <span className="text-xs font-mono text-slate-400">{ws.heartbeat}</span>
                            </div>
                            <div className="col-resource">
                                <span className="text-xs font-mono text-slate-300">{ws.cpu}%</span>
                            </div>
                            <div className="col-resource">
                                <span className="text-xs font-mono text-slate-300">{ws.memory}%</span>
                            </div>
                        </div>
                    ))}
                </div>
            </section>

            {/* IoT Health */}
            <section className="system-health-section">
                <h2 className="section-title">IOT SENSOR NETWORK</h2>

                <div className="iot-grid">
                    <div className="iot-card">
                        <div className="iot-label">ESP32 GATEWAYS</div>
                        <div className="iot-value">
                            {data.iotNetwork.gateways.online} / {data.iotNetwork.gateways.total}
                        </div>
                        <div className="iot-status">
                            {data.iotNetwork.gateways.online === data.iotNetwork.gateways.total ? (
                                <span style={{ color: '#34d399' }}>● ONLINE</span>
                            ) : (
                                <span style={{ color: '#fbbf24' }}>● PARTIAL</span>
                            )}
                        </div>
                    </div>

                    <div className="iot-card">
                        <div className="iot-label">MMWAVE PRESENCE SENSORS</div>
                        <div className="iot-value">
                            {data.iotNetwork.sensors.online} / {data.iotNetwork.sensors.total}
                        </div>
                        <div className="iot-status">
                            {data.iotNetwork.sensors.online === data.iotNetwork.sensors.total ? (
                                <span style={{ color: '#34d399' }}>● ONLINE</span>
                            ) : (
                                <span style={{ color: '#fbbf24' }}>● PARTIAL</span>
                            )}
                        </div>
                    </div>

                    <div className="iot-card">
                        <div className="iot-label">NETWORK</div>
                        <div className="iot-value" style={{ fontSize: '1rem' }}>
                            {data.iotNetwork.network === 'HEALTHY' ? (
                                <span style={{ color: '#34d399' }}>● HEALTHY</span>
                            ) : (
                                <span style={{ color: '#fbbf24' }}>● DEGRADED</span>
                            )}
                        </div>
                        <div className="iot-status">All connections stable</div>
                    </div>

                    <div className="iot-card">
                        <div className="iot-label">LAST TELEMETRY</div>
                        <div className="iot-value" style={{ fontSize: '0.9rem' }}>
                            {data.iotNetwork.lastTelemetry}
                        </div>
                        <div className="iot-status">Synchronized</div>
                    </div>
                </div>
            </section>

            {/* Database Health */}
            <section className="system-health-section">
                <h2 className="section-title">DATABASE HEALTH</h2>

                <div className="database-grid">
                    <div className="db-info-block">
                        <div className="db-label">{data.database.type}</div>
                        <StatusIndicator status={data.database.status} />
                    </div>

                    <div className="db-stat">
                        <div className="db-stat-label">Connection Pool</div>
                        <div className="db-stat-value">
                            {data.database.connections.active} / {data.database.connections.total}
                        </div>
                    </div>

                    <div className="db-stat">
                        <div className="db-stat-label">Average Query Latency</div>
                        <div className="db-stat-value">{data.database.latency} ms</div>
                    </div>

                    <div className="db-stat">
                        <div className="db-stat-label">Database Size</div>
                        <div className="db-stat-value">{data.database.size}</div>
                    </div>

                    <div className="db-stat">
                        <div className="db-stat-label">Last Backup</div>
                        <div className="db-stat-value">{data.database.lastBackup}</div>
                    </div>

                    <div className="db-stat">
                        <div className="db-stat-label">Backup Status</div>
                        <div className="db-stat-value">
                            {data.database.backupStatus === 'SUCCESS' ? (
                                <span style={{ color: '#34d399' }}>● SUCCESS</span>
                            ) : (
                                <span style={{ color: '#fb7185' }}>● FAILED</span>
                            )}
                        </div>
                    </div>
                </div>
            </section>

            {/* API & Network Health */}
            <section className="system-health-section">
                <h2 className="section-title">API & NETWORK HEALTH</h2>

                <div className="api-overview">
                    <div className="api-stat">
                        <div className="api-stat-label">Average API Latency</div>
                        <div className="api-stat-value">{data.apiHealth.avgLatency} ms</div>
                    </div>
                    <div className="api-stat">
                        <div className="api-stat-label">Requests / Min</div>
                        <div className="api-stat-value">{data.apiHealth.requestsPerMin}</div>
                    </div>
                    <div className="api-stat">
                        <div className="api-stat-label">Error Rate</div>
                        <div className="api-stat-value">{data.apiHealth.errorRate}%</div>
                    </div>
                </div>

                <div className="endpoints-grid">
                    {data.apiHealth.endpoints.map((endpoint) => (
                        <div key={endpoint.path} className="endpoint-item">
                            <span className="endpoint-path font-mono text-xs">{endpoint.path}</span>
                            <StatusIndicator status={endpoint.status === 'HEALTHY' ? 'OPERATIONAL' : endpoint.status} />
                        </div>
                    ))}
                </div>
            </section>

            {/* Resource Utilization */}
            <section className="system-health-section">
                <h2 className="section-title">RESOURCE UTILIZATION</h2>

                <div className="resource-grid">
                    <div className="resource-item">
                        <div className="resource-label">
                            <Cpu size={14} /> CPU
                        </div>
                        <div className="resource-bar-container">
                            <div
                                className="resource-bar"
                                style={{
                                    width: `${data.resourceUtilization.cpu}%`,
                                    backgroundColor: data.resourceUtilization.cpu > 80 ? '#fbbf24' : '#60a5fa',
                                }}
                            />
                        </div>
                        <div className="resource-value">{data.resourceUtilization.cpu}%</div>
                    </div>

                    <div className="resource-item">
                        <div className="resource-label">
                            <HardDrive size={14} /> MEMORY
                        </div>
                        <div className="resource-bar-container">
                            <div
                                className="resource-bar"
                                style={{
                                    width: `${data.resourceUtilization.memory}%`,
                                    backgroundColor: data.resourceUtilization.memory > 80 ? '#fbbf24' : '#60a5fa',
                                }}
                            />
                        </div>
                        <div className="resource-value">{data.resourceUtilization.memory}%</div>
                    </div>

                    <div className="resource-item">
                        <div className="resource-label">
                            <Database size={14} /> DB CONNECTIONS
                        </div>
                        <div className="resource-bar-container">
                            <div
                                className="resource-bar"
                                style={{
                                    width: `${data.resourceUtilization.dbConnections}%`,
                                    backgroundColor:
                                        data.resourceUtilization.dbConnections > 80 ? '#fbbf24' : '#60a5fa',
                                }}
                            />
                        </div>
                        <div className="resource-value">{data.resourceUtilization.dbConnections}%</div>
                    </div>

                    <div className="resource-item">
                        <div className="resource-label">
                            <Gauge size={14} /> NETWORK
                        </div>
                        <div className="resource-value-large">{data.resourceUtilization.networkThroughput} req/min</div>
                    </div>
                </div>
            </section>

            {/* Active Incidents */}
            <section className="system-health-section">
                <h2 className="section-title">ACTIVE INCIDENTS</h2>

                {data.activeIncidents.length === 0 ? (
                    <div className="no-incidents">
                        <CheckCircle2 size={32} style={{ color: '#34d399' }} />
                        <div className="no-incidents-title">NO ACTIVE INCIDENTS</div>
                        <div className="no-incidents-subtitle">
                            All monitored services are operating normally.
                        </div>
                    </div>
                ) : (
                    <div className="incidents-list">
                        {data.activeIncidents.map((incident) => (
                            <div key={incident.id} className={`incident-item severity-${incident.severity.toLowerCase()}`}>
                                <div className="incident-badge">[{incident.severity}]</div>
                                <div className="incident-content">
                                    <div className="incident-title">{incident.component}</div>
                                    <div className="incident-message">{incident.title}</div>
                                    <div className="incident-meta">
                                        <span>Detected: {incident.detected}</span>
                                        <span>Status: {incident.status}</span>
                                    </div>
                                </div>
                            </div>
                        ))}
                    </div>
                )}
            </section>

            {/* System Events Timeline */}
            <section className="system-health-section">
                <h2 className="section-title">SYSTEM EVENTS</h2>

                <div className="timeline">
                    {data.systemEvents.map((event, index) => (
                        <div key={index} className="timeline-entry">
                            <div className="timeline-time">{event.time}</div>
                            <div className="timeline-marker" />
                            <div className="timeline-message">{event.message}</div>
                        </div>
                    ))}
                </div>
            </section>

            {/* System Component Map */}
            <section className="system-health-section">
                <h2 className="section-title">SYSTEM COMPONENT MAP</h2>

                <div className="component-map">
                    <div className="component-box main-component">
                        <div className="component-label">SMARTLAB GUARDIAN</div>
                        <div className="component-status">● OPERATIONAL</div>
                    </div>

                    <div className="component-connections">
                        <div className="vertical-line" />

                        <div className="horizontal-line">
                            <div className="h-line" />
                            <div className="h-line" />
                            <div className="h-line" />
                        </div>

                        <div className="component-row">
                            <div className="component-box">
                                <div className="component-label">BACKEND</div>
                                <StatusIndicator status={data.coreServices[0].status} />
                            </div>

                            <div className="component-box">
                                <div className="component-label">DATABASE</div>
                                <StatusIndicator status={data.coreServices[1].status} />
                            </div>

                            <div className="component-box">
                                <div className="component-label">ML ADVISORY</div>
                                <StatusIndicator status={data.coreServices[3].status} />
                            </div>
                        </div>

                        <div className="horizontal-line">
                            <div className="h-line" />
                            <div className="h-line" />
                        </div>

                        <div className="component-row">
                            <div className="component-box">
                                <div className="component-label">WORKSTATION AGENTS</div>
                                <StatusIndicator status={workstationOffline > 0 ? 'DEGRADED' : 'OPERATIONAL'} />
                            </div>

                            <div className="component-box">
                                <div className="component-label">IOT NETWORK</div>
                                <StatusIndicator status={data.iotNetwork.network === 'HEALTHY' ? 'OPERATIONAL' : 'DEGRADED'} />
                            </div>
                        </div>

                        <div className="horizontal-line">
                            <div className="h-line" />
                        </div>

                        <div className="component-box telemetry-box">
                            <div className="component-label">TELEMETRY & MONITORING</div>
                            <div className="component-status">● OPERATIONAL</div>
                        </div>
                    </div>
                </div>
            </section>

            {/* Footer indicator */}
            <div className="system-health-footer">
                <span className="demo-badge">DEMO DATA</span>
            </div>
        </div>
    );
}

export default SystemHealthPage;

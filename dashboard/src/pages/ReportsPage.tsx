import { useState, useMemo } from 'react';
import {
  Activity, AlertTriangle, Calendar, Check, ChevronDown, Download, FileText,
  MoreHorizontal, Pause, Play, Plus, RefreshCw, Search, Settings,
  Trash2, X, Zap, Monitor, Clock, User, FileCheck, KeyRound, Eye, Copy, CalendarClock,
  PlayCircle
} from 'lucide-react';
import { CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis, LineChart, Line, PieChart, Pie, Cell } from 'recharts';

type ReportType = 'WORKSTATION' | 'ENERGY' | 'ALERTS' | 'LAB_ACTIVITY' | 'SCHEDULES' | 'POLICIES' | 'OVERRIDES' | 'USER_ACTIVITY';
type ReportStatus = 'GENERATING' | 'READY' | 'FAILED' | 'EXPIRED';
type ReportFormat = 'PDF' | 'CSV' | 'EXCEL';
type Frequency = 'DAILY' | 'WEEKLY' | 'MONTHLY';

interface Report {
  id: string;
  name: string;
  type: ReportType;
  lab: string;
  dateRange: string;
  generatedBy: string;
  generatedOn: string;
  format: ReportFormat;
  status: ReportStatus;
}

interface ScheduledReport {
  id: string;
  name: string;
  type: ReportType;
  lab: string;
  frequency: Frequency;
  day?: string;
  time: string;
  format: ReportFormat;
  status: 'ACTIVE' | 'PAUSED';
  lastRun?: string;
  nextRun?: string;
}

const LABS = ['All Laboratories', 'AI/ML Laboratory', 'Data Science Lab', 'Computer Lab 1', 'Computer Lab 2', 'Networking Lab'];
const REPORT_TYPES: { type: ReportType; label: string; icon: any; description: string; color: string }[] = [
  { type: 'WORKSTATION', label: 'Workstation Report', icon: <Monitor size={20} />, description: 'Monitor workstation status, uptime, inactivity, and shutdown activity.', color: '#60a5fa' },
  { type: 'ENERGY', label: 'Energy Report', icon: <Zap size={20} />, description: 'Analyze energy consumption, estimated savings, and workstation usage.', color: '#4ade80' },
  { type: 'ALERTS', label: 'Alert Report', icon: <AlertTriangle size={20} />, description: 'Analyze alerts, severity, response time, and resolution status.', color: '#f87171' },
  { type: 'LAB_ACTIVITY', label: 'Lab Activity Report', icon: <Activity size={20} />, description: 'View lab utilization, active sessions, and workstation activity.', color: '#a78bfa' },
  { type: 'SCHEDULES', label: 'Schedule Report', icon: <Calendar size={20} />, description: 'Review scheduled monitoring and automated actions.', color: '#fbbf24' },
  { type: 'POLICIES', label: 'Policy Compliance Report', icon: <FileCheck size={20} />, description: 'Analyze workstation compliance with configured policies.', color: '#22d3ee' },
  { type: 'OVERRIDES', label: 'Override Report', icon: <KeyRound size={20} />, description: 'Review manual overrides and administrator interventions.', color: '#fb923c' },
  { type: 'USER_ACTIVITY', label: 'User Activity Report', icon: <User size={20} />, description: 'Review authorized user activity and administrative actions.', color: '#94a3b8' },
];

const RECENT_REPORTS: Report[] = [
  {
    id: 'RPT-001',
    name: 'Monthly Energy Report',
    type: 'ENERGY',
    lab: 'All Laboratories',
    dateRange: 'Aug 1 – Aug 30',
    generatedBy: 'Administrator',
    generatedOn: 'Aug 30, 2026',
    format: 'PDF',
    status: 'READY'
  },
  {
    id: 'RPT-002',
    name: 'Workstation Utilization',
    type: 'WORKSTATION',
    lab: 'Computer Lab 1',
    dateRange: 'Last 7 Days',
    generatedBy: 'Lab Manager',
    generatedOn: 'Aug 29, 2026',
    format: 'CSV',
    status: 'READY'
  },
  {
    id: 'RPT-003',
    name: 'Alert Analysis',
    type: 'ALERTS',
    lab: 'All Laboratories',
    dateRange: 'Last 30 Days',
    generatedBy: 'Administrator',
    generatedOn: 'Aug 28, 2026',
    format: 'PDF',
    status: 'READY'
  },
  {
    id: 'RPT-004',
    name: 'Policy Compliance',
    type: 'POLICIES',
    lab: 'AI/ML Laboratory',
    dateRange: 'This Month',
    generatedBy: 'Lab Manager',
    generatedOn: 'Aug 27, 2026',
    format: 'EXCEL',
    status: 'READY'
  },
];

const SCHEDULED_REPORTS: ScheduledReport[] = [
  {
    id: 'SCH-001',
    name: 'Weekly Energy Summary',
    type: 'ENERGY',
    lab: 'All Laboratories',
    frequency: 'WEEKLY',
    day: 'Monday',
    time: '09:00 AM',
    format: 'PDF',
    status: 'ACTIVE',
    lastRun: 'Aug 26, 2026',
    nextRun: 'Sep 2, 2026'
  },
  {
    id: 'SCH-002',
    name: 'Monthly Policy Audit',
    type: 'POLICIES',
    lab: 'All Laboratories',
    frequency: 'MONTHLY',
    day: '1st',
    time: '08:00 AM',
    format: 'PDF',
    status: 'ACTIVE',
    lastRun: 'Aug 1, 2026',
    nextRun: 'Sep 1, 2026'
  },
];


function SelectControl({ value, options, onChange }: { value: string; options: string[]; onChange: (value: string) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="reports-select">
      <button type="button" className="reports-select__button" onClick={() => setOpen((current) => !current)}>
        <span>{value}</span>
        <ChevronDown size={14} />
      </button>
      {open && (
        <div className="reports-select__menu">
          {options.map((option) => (
            <button
              type="button"
              key={option}
              onClick={() => {
                onChange(option);
                setOpen(false);
              }}
            >
              {option}
              {option === value && <Check size={14} />}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function StatCard({ label, value, icon, tone }: { label: string; value: string; icon: any; tone: string }) {
  const toneColors: Record<string, string> = {
    blue: '#60a5fa',
    green: '#4ade80',
    amber: '#fbbf24',
    red: '#f87171',
    cyan: '#22d3ee',
    purple: '#a78bfa',
  };
  return (
    <div className="reports-stat-card">
      <div className="reports-stat-top">
        <span>{label}</span>
        <span className="reports-stat-icon" style={{ color: toneColors[tone], borderColor: toneColors[tone] }}>
          {icon}
        </span>
      </div>
      <div className="reports-stat-value">{value}</div>
    </div>
  );
}

function ReportTypeCard({ report, onGenerate }: { report: typeof REPORT_TYPES[0]; onGenerate: (type: ReportType) => void }) {
  return (
    <div className="report-type-card">
      <div className="report-type-header">
        <div className="report-type-icon" style={{ color: report.color, borderColor: report.color }}>
          {report.icon}
        </div>
        <h3>{report.label}</h3>
      </div>
      <p className="report-type-description">{report.description}</p>
      <button
        type="button"
        className="report-type-generate"
        onClick={() => onGenerate(report.type)}
      >
        <FileText size={14} />
        Generate Report
      </button>
    </div>
  );
}

function ReportGenerationModal({
  isOpen,
  onClose,
  onGenerate
}: {
  isOpen: boolean;
  onClose: () => void;
  onGenerate: (config: any) => void;
}) {
  const [reportType, setReportType] = useState<ReportType>('WORKSTATION');
  const [lab, setLab] = useState('All Laboratories');
  const [dateRange, setDateRange] = useState('Last 7 Days');
  const [format, setFormat] = useState<ReportFormat>('PDF');
  const [includeSummary, setIncludeSummary] = useState(true);
  const [includeCharts, setIncludeCharts] = useState(true);
  const [includeDetailedData, setIncludeDetailedData] = useState(true);
  const [generating, setGenerating] = useState(false);

  if (!isOpen) return null;

  const handleGenerate = () => {
    setGenerating(true);
    setTimeout(() => {
      setGenerating(false);
      onGenerate({ reportType, lab, dateRange, format, includeSummary, includeCharts, includeDetailedData });
      onClose();
    }, 2000);
  };

  return (
    <div className="reports-modal-backdrop" onClick={onClose}>
      <div className="reports-modal" onClick={(e) => e.stopPropagation()}>
        <button type="button" className="reports-modal-close" onClick={onClose}>
          <X size={18} />
        </button>

        <div className="modal-icon">
          <FileText size={32} />
        </div>

        <h2>Generate Report</h2>
        <p className="modal-subtitle">Configure your report parameters</p>

        <div className="modal-fields">
          <div className="modal-field">
            <label>Report Type</label>
            <SelectControl
              value={REPORT_TYPES.find(r => r.type === reportType)?.label || 'Workstation Report'}
              options={REPORT_TYPES.map(r => r.label)}
              onChange={(val) => setReportType(REPORT_TYPES.find(r => r.label === val)?.type || 'WORKSTATION')}
            />
          </div>

          <div className="modal-field">
            <label>Lab</label>
            <SelectControl value={lab} options={LABS} onChange={setLab} />
          </div>

          <div className="modal-field">
            <label>Date Range</label>
            <SelectControl
              value={dateRange}
              options={['Today', 'Yesterday', 'Last 7 Days', 'Last 30 Days', 'This Month', 'Previous Month', 'Custom Range']}
              onChange={setDateRange}
            />
          </div>

          <div className="modal-field">
            <label>Format</label>
            <SelectControl value={format} options={['PDF', 'CSV', 'EXCEL']} onChange={(val) => setFormat(val as ReportFormat)} />
          </div>

          <div className="modal-field">
            <label>Include</label>
            <div className="checkbox-group">
              <label className="checkbox-item">
                <input type="checkbox" checked={includeSummary} onChange={(e) => setIncludeSummary(e.target.checked)} />
                <span>Summary</span>
              </label>
              <label className="checkbox-item">
                <input type="checkbox" checked={includeCharts} onChange={(e) => setIncludeCharts(e.target.checked)} />
                <span>Charts</span>
              </label>
              <label className="checkbox-item">
                <input type="checkbox" checked={includeDetailedData} onChange={(e) => setIncludeDetailedData(e.target.checked)} />
                <span>Detailed Data</span>
              </label>
            </div>
          </div>
        </div>

        <div className="modal-actions">
          <button type="button" onClick={onClose}>Cancel</button>
          <button
            type="button"
            className="generate-button"
            onClick={handleGenerate}
            disabled={generating}
          >
            {generating ? (
              <>
                <RefreshCw size={14} className="spinner" />
                Generating...
              </>
            ) : (
              <>
                <FileText size={14} />
                Generate Report
              </>
            )}
          </button>
        </div>
      </div>
    </div>
  );
}

function ReportPreviewModal({
  isOpen,
  onClose,
  report
}: {
  isOpen: boolean;
  onClose: () => void;
  report: any;
}) {
  if (!isOpen || !report) return null;

  const mockChartData = [
    { name: 'Mon', value: 65 },
    { name: 'Tue', value: 72 },
    { name: 'Wed', value: 58 },
    { name: 'Thu', value: 81 },
    { name: 'Fri', value: 76 },
    { name: 'Sat', value: 42 },
    { name: 'Sun', value: 28 },
  ];

  const mockPieData = [
    { name: 'Active', value: 35, color: '#4ade80' },
    { name: 'Idle', value: 28, color: '#fbbf24' },
    { name: 'Offline', value: 22, color: '#94a3b8' },
    { name: 'Maintenance', value: 15, color: '#60a5fa' },
  ];

  return (
    <div className="reports-modal-backdrop" onClick={onClose}>
      <div className="reports-modal reports-modal-large" onClick={(e) => e.stopPropagation()}>
        <button type="button" className="reports-modal-close" onClick={onClose}>
          <X size={18} />
        </button>

        <div className="report-preview-header">
          <div>
            <h2>{report.name}</h2>
            <p className="report-preview-meta">
              {REPORT_TYPES.find(r => r.type === report.type)?.label} • {report.lab} • {report.dateRange}
            </p>
          </div>
          <div className="report-preview-actions">
            <button type="button" className="download-button">
              <Download size={14} />
              Download
            </button>
          </div>
        </div>

        <div className="report-preview-info">
          <div className="report-info-item">
            <span>Generated By:</span>
            <strong>{report.generatedBy}</strong>
          </div>
          <div className="report-info-item">
            <span>Generated On:</span>
            <strong>{report.generatedOn}</strong>
          </div>
          <div className="report-info-item">
            <span>Format:</span>
            <strong>{report.format}</strong>
          </div>
        </div>

        <div className="report-executive-summary">
          <h3>Executive Summary</h3>
          <div className="summary-metrics">
            <div className="summary-metric">
              <span>Total Workstations</span>
              <strong>48</strong>
            </div>
            <div className="summary-metric">
              <span>Average Utilization</span>
              <strong>72%</strong>
            </div>
            <div className="summary-metric">
              <span>Energy Consumption</span>
              <strong>184 kWh</strong>
            </div>
            <div className="summary-metric">
              <span>Alerts</span>
              <strong>17</strong>
            </div>
            <div className="summary-metric">
              <span>Policy Compliance</span>
              <strong>94%</strong>
            </div>
          </div>
        </div>

        <div className="report-charts-section">
          <h3>Utilization Trend</h3>
          <div className="report-chart">
            <ResponsiveContainer width="100%" height={200}>
              <LineChart data={mockChartData} margin={{ top: 10, right: 30, left: 0, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1b3347" vertical={false} />
                <XAxis dataKey="name" tick={{ fill: '#8195a8', fontSize: 10 }} axisLine={false} tickLine={false} />
                <YAxis tick={{ fill: '#8195a8', fontSize: 10 }} axisLine={false} tickLine={false} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#091b2b',
                    border: '1px solid rgba(148,163,184,0.25)',
                    borderRadius: '10px',
                    color: '#e5edf8',
                  }}
                />
                <Line type="monotone" dataKey="value" stroke="#60a5fa" strokeWidth={2} dot={{ fill: '#60a5fa', r: 4 }} />
              </LineChart>
            </ResponsiveContainer>
          </div>

          <h3>Status Distribution</h3>
          <div className="report-chart">
            <ResponsiveContainer width="100%" height={200}>
              <PieChart>
                <Pie data={mockPieData} cx="50%" cy="50%" innerRadius={40} outerRadius={70} paddingAngle={3} dataKey="value" stroke="none">
                  {mockPieData.map((entry) => (
                    <Cell key={entry.name} fill={entry.color} />
                  ))}
                </Pie>
              </PieChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="modal-actions">
          <button type="button" onClick={onClose}>Close</button>
          <button type="button" className="download-button">
            <Download size={14} />
            Download Report
          </button>
        </div>
      </div>
    </div>
  );
}

function RecentReportsTable({
  reports,
  onView,
  onDownload,
  onDelete
}: {
  reports: Report[];
  onView: (report: Report) => void;
  onDownload: (report: Report) => void;
  onDelete: (id: string) => void;
}) {
  const [menuOpen, setMenuOpen] = useState<string | null>(null);

  const getStatusConfig = (status: ReportStatus) => {
    const configs: Record<ReportStatus, { color: string; label: string }> = {
      GENERATING: { color: '#fbbf24', label: 'Generating' },
      READY: { color: '#4ade80', label: 'Ready' },
      FAILED: { color: '#f87171', label: 'Failed' },
      EXPIRED: { color: '#94a3b8', label: 'Expired' },
    };
    return configs[status];
  };

  if (reports.length === 0) {
    return (
      <div className="reports-table-section">
        <div className="reports-table-header">
          <h2>Recent Reports</h2>
          <span className="reports-count">0 reports</span>
        </div>

        <div className="reports-empty-state">
          <FileText size={48} />
          <strong>No reports yet</strong>
          <p>Generate your first report to view lab performance and operational insights.</p>
          <button type="button" className="generate-button">
            <Plus size={15} />
            Generate Report
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="reports-table-section">
      <div className="reports-table-header">
        <h2>Recent Reports</h2>
        <span className="reports-count">{reports.length} reports</span>
      </div>

      <div className="reports-table-wrap">
        <table className="reports-table">
          <thead>
            <tr>
              <th>Report Name</th>
              <th>Type</th>
              <th>Lab</th>
              <th>Date Range</th>
              <th>Generated By</th>
              <th>Generated On</th>
              <th>Format</th>
              <th>Status</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {reports.map((report) => {
              const statusConfig = getStatusConfig(report.status);
              return (
                <tr key={report.id}>
                  <td>
                    <strong>{report.name}</strong>
                    <small>{report.id}</small>
                  </td>
                  <td>
                    <span className="report-type-cell">
                      {REPORT_TYPES.find((r) => r.type === report.type)?.icon}
                      {REPORT_TYPES.find((r) => r.type === report.type)?.label}
                    </span>
                  </td>
                  <td>{report.lab}</td>
                  <td>{report.dateRange}</td>
                  <td>{report.generatedBy}</td>
                  <td>{report.generatedOn}</td>
                  <td>{report.format}</td>
                  <td>
                    <span className="report-status-badge" style={{ color: statusConfig.color, borderColor: statusConfig.color }}>
                      <span className="status-dot" style={{ background: statusConfig.color }} />
                      {statusConfig.label}
                    </span>
                  </td>
                  <td className="actions-cell">
                    <button
                      type="button"
                      className="table-more-button"
                      onClick={() => setMenuOpen(menuOpen === report.id ? null : report.id)}
                    >
                      <MoreHorizontal size={16} />
                    </button>
                    {menuOpen === report.id && (
                      <div className="action-menu">
                        <button type="button" onClick={() => { onView(report); setMenuOpen(null); }}>
                          <Eye size={14} /> View
                        </button>
                        <button type="button" onClick={() => { onDownload(report); setMenuOpen(null); }}>
                          <Download size={14} /> Download
                        </button>
                        <button type="button" onClick={() => { setMenuOpen(null); }}>
                          <Copy size={14} /> Duplicate
                        </button>
                        <button type="button" onClick={() => { onDelete(report.id); setMenuOpen(null); }} className="danger">
                          <Trash2 size={14} /> Delete
                        </button>
                      </div>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function ScheduledReportsTable({
  reports,
  onPause,
  onResume,
  onRunNow,
  onDelete
}: {
  reports: ScheduledReport[];
  onPause: (id: string) => void;
  onResume: (id: string) => void;
  onRunNow: (id: string) => void;
  onDelete: (id: string) => void;
}) {
  const [menuOpen, setMenuOpen] = useState<string | null>(null);

  return (
    <div className="reports-table-section">
      <div className="reports-table-header">
        <h2>Scheduled Reports</h2>
        <span className="reports-count">{reports.length} scheduled</span>
      </div>

      <div className="reports-table-wrap">
        <table className="reports-table">
          <thead>
            <tr>
              <th>Report Name</th>
              <th>Type</th>
              <th>Lab</th>
              <th>Frequency</th>
              <th>Schedule</th>
              <th>Format</th>
              <th>Status</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {reports.map((report) => (
              <tr key={report.id}>
                <td>
                  <strong>{report.name}</strong>
                  <small>{report.id}</small>
                </td>
                <td>
                  <span className="report-type-cell">
                    {REPORT_TYPES.find((r) => r.type === report.type)?.icon}
                    {REPORT_TYPES.find((r) => r.type === report.type)?.label}
                  </span>
                </td>
                <td>{report.lab}</td>
                <td>
                  <strong>{report.frequency}</strong>
                  {report.day && <small>{report.day}</small>}
                </td>
                <td>
                  <strong>{report.time}</strong>
                  {report.nextRun && <small>Next: {report.nextRun}</small>}
                </td>
                <td>{report.format}</td>
                <td>
                  <span className={`report-status-badge ${report.status === 'ACTIVE' ? 'status-active' : 'status-paused'}`}>
                    <span className="status-dot" />
                    {report.status}
                  </span>
                </td>
                <td className="actions-cell">
                  <button
                    type="button"
                    className="table-more-button"
                    onClick={() => setMenuOpen(menuOpen === report.id ? null : report.id)}
                  >
                    <MoreHorizontal size={16} />
                  </button>
                  {menuOpen === report.id && (
                    <div className="action-menu">
                      <button type="button" onClick={() => { setMenuOpen(null); }}>
                        <Settings size={14} /> Edit
                      </button>
                      {report.status === 'ACTIVE' ? (
                        <button type="button" onClick={() => { onPause(report.id); setMenuOpen(null); }}>
                          <Pause size={14} /> Pause
                        </button>
                      ) : (
                        <button type="button" onClick={() => { onResume(report.id); setMenuOpen(null); }}>
                          <Play size={14} /> Resume
                        </button>
                      )}
                      <button type="button" onClick={() => { onRunNow(report.id); setMenuOpen(null); }}>
                        <PlayCircle size={14} /> Run Now
                      </button>
                      <button type="button" onClick={() => { onDelete(report.id); setMenuOpen(null); }} className="danger">
                        <Trash2 size={14} /> Delete
                      </button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default function ReportsPage() {
  const [showGenerateModal, setShowGenerateModal] = useState(false);
  const [showPreviewModal, setShowPreviewModal] = useState(false);
  const [selectedReport, setSelectedReport] = useState<Report | null>(null);
  const [activeTab, setActiveTab] = useState<'recent' | 'scheduled'>('recent');
  const [search, setSearch] = useState('');
  const [typeFilter, setTypeFilter] = useState('All Types');
  const [labFilter, setLabFilter] = useState('All Labs');
  const [statusFilter, setStatusFilter] = useState('All Status');
  const [sortBy, setSortBy] = useState('Newest');

  const stats = useMemo(() => ({
    total: 142,
    thisMonth: 28,
    scheduled: SCHEDULED_REPORTS.length,
    lastReport: 'Aug 30, 2026',
  }), []);

  const filteredReports = useMemo(() => {
    return RECENT_REPORTS.filter((report) => {
      const matchesSearch = `${report.name} ${report.type} ${report.lab} ${report.generatedBy}`.toLowerCase().includes(search.toLowerCase());
      const matchesType = typeFilter === 'All Types' || report.type === typeFilter;
      const matchesLab = labFilter === 'All Labs' || report.lab === labFilter;
      const matchesStatus = statusFilter === 'All Status' || report.status === statusFilter;
      return matchesSearch && matchesType && matchesLab && matchesStatus;
    });
  }, [search, typeFilter, labFilter, statusFilter]);

  const handleGenerateReport = (config: any) => {
    console.log('Generating report with config:', config);
    // In real implementation, this would call the backend API
  };

  const handleViewReport = (report: Report) => {
    setSelectedReport(report);
    setShowPreviewModal(true);
  };

  const handleDownloadReport = (report: Report) => {
    console.log('Downloading report:', report.id);
    // In real implementation, this would trigger download
  };

  const handleDeleteReport = (id: string) => {
    console.log('Deleting report:', id);
    // In real implementation, this would call the backend API
  };

  return (
    <div className="reports-page">
      <div className="reports-header">
        <div>
          <div className="reports-eyebrow">
            <span className="live-dot" />
            Lab Operations & Analytics
          </div>
          <h1>Reports</h1>
          <p>Generate insights and operational reports for your computer labs.</p>
        </div>
        <div className="reports-header-actions">
          <button type="button" className="generate-button" onClick={() => setShowGenerateModal(true)}>
            <Plus size={15} />
            Generate Report
          </button>
        </div>
      </div>

      {/* Summary Cards */}
      <div className="reports-stats-grid">
        <StatCard label="Reports Generated" value={stats.total.toString()} icon={<FileText size={18} />} tone="blue" />
        <StatCard label="This Month" value={stats.thisMonth.toString()} icon={<Calendar size={18} />} tone="green" />
        <StatCard label="Scheduled Reports" value={stats.scheduled.toString()} icon={<CalendarClock size={18} />} tone="amber" />
        <StatCard label="Last Report" value={stats.lastReport} icon={<Clock size={18} />} tone="cyan" />
      </div>

      {/* Report Type Section */}
      <div className="report-types-section">
        <div className="section-header">
          <h2>Report Center</h2>
          <p>Select a report type to generate detailed insights</p>
        </div>

        <div className="report-types-grid">
          {REPORT_TYPES.map((report) => (
            <ReportTypeCard
              key={report.type}
              report={report}
              onGenerate={() => {
                // Open generate modal with pre-selected type
                setShowGenerateModal(true);
              }}
            />
          ))}
        </div>
      </div>

      {/* Tabs */}
      <div className="reports-tabs">
        <button
          type="button"
          className={`reports-tab ${activeTab === 'recent' ? 'active' : ''}`}
          onClick={() => setActiveTab('recent')}
        >
          <FileText size={14} />
          Recent Reports
        </button>
        <button
          type="button"
          className={`reports-tab ${activeTab === 'scheduled' ? 'active' : ''}`}
          onClick={() => setActiveTab('scheduled')}
        >
          <CalendarClock size={14} />
          Scheduled Reports
        </button>
      </div>

      {/* Search and Filters */}
      <div className="reports-filters">
        <div className="reports-search">
          <Search size={14} />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search reports..."
          />
        </div>
        <SelectControl value={typeFilter} options={['All Types', ...REPORT_TYPES.map(r => r.label)]} onChange={setTypeFilter} />
        <SelectControl value={labFilter} options={LABS} onChange={setLabFilter} />
        <SelectControl value={statusFilter} options={['All Status', 'Ready', 'Generating', 'Failed', 'Expired']} onChange={setStatusFilter} />
        <SelectControl value={sortBy} options={['Newest', 'Oldest', 'Name', 'Type']} onChange={setSortBy} />
      </div>

      {/* Tab Content */}
      {activeTab === 'recent' && (
        <RecentReportsTable
          reports={filteredReports}
          onView={handleViewReport}
          onDownload={handleDownloadReport}
          onDelete={handleDeleteReport}
        />
      )}

      {activeTab === 'scheduled' && (
        <ScheduledReportsTable
          reports={SCHEDULED_REPORTS}
          onPause={(id) => console.log('Pause:', id)}
          onResume={(id) => console.log('Resume:', id)}
          onRunNow={(id) => console.log('Run now:', id)}
          onDelete={(id) => console.log('Delete:', id)}
        />
      )}

      {/* Modals */}
      <ReportGenerationModal
        isOpen={showGenerateModal}
        onClose={() => setShowGenerateModal(false)}
        onGenerate={handleGenerateReport}
      />

      <ReportPreviewModal
        isOpen={showPreviewModal}
        onClose={() => setShowPreviewModal(false)}
        report={selectedReport}
      />
    </div>
  );
}
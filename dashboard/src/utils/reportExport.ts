import type { ReportResponse } from '../types/models';

export interface ExportReportMetadata {
  generatedReportsCount: number;
  clientTimezone: string;
  exportedAtIso: string;
}

function escapeCsvCell(value: unknown): string {
  const raw = value == null ? '' : String(value);
  const safe = typeof value === 'string' && /^[\t\r ]*[=+\-@]/.test(raw) ? `'${raw}` : raw;
  return `"${safe.replaceAll('"', '""')}"`;
}

function normalizePdfAscii(value: unknown): string {
  const raw = value == null ? '' : String(value);
  return raw
    .replaceAll('\u20B9', 'INR ')
    .replaceAll('\u2082', '2')
    .replaceAll('\u2013', '-')
    .replaceAll('\u2014', '-')
    .replaceAll('\u2022', '*')
    .replaceAll('\u00B7', '|')
    .replace(/[^\x20-\x7E]/g, ' ');
}

function escapePdfLiteral(value: string): string {
  return value.replaceAll('\\', '\\\\').replaceAll('(', '\\(').replaceAll(')', '\\)');
}

function formatNumberOrUnavailable(value: number | null | undefined, suffix = ''): string {
  if (value == null || !Number.isFinite(value)) return 'Unavailable';
  return `${value}${suffix}`;
}

export function extractTabularDataForCategory(
  report: ReportResponse,
): { headers: string[]; rows: Array<Array<string | number>> } {
  switch (report.category) {
    case 'ENERGY_USAGE':
      return {
        headers: [
          'device_id',
          'pc_number',
          'device_name',
          'lab_name',
          'energy_consumed_kwh',
          'estimated_cost',
          'saved_hours',
          'potential_energy_avoided_kwh',
          'co2_avoided_kg',
          'shutdown_commands_dispatched',
          'simulated_excluded',
          'measurement_type',
        ],
        rows: report.energy_rows.map((row) => [
          row.device_id,
          row.pc_number,
          row.device_name,
          row.lab_name,
          row.energy_consumed_kwh,
          row.estimated_cost != null ? row.estimated_cost : 'Unavailable',
          row.saved_hours,
          row.potential_energy_avoided_kwh,
          row.co2_avoided_kg != null ? row.co2_avoided_kg : 'Unavailable',
          row.shutdown_commands_dispatched_count,
          row.simulated_events_count,
          row.measurement_type,
        ]),
      };
    case 'ALERTS_INCIDENTS':
      return {
        headers: [
          'alert_id',
          'created_at',
          'severity',
          'status',
          'category',
          'title',
          'lab_name',
          'pc_number',
          'source',
          'resolved_at',
        ],
        rows: report.alert_rows.map((row) => [
          row.alert_id,
          row.created_at,
          row.severity,
          row.status,
          row.category,
          row.title,
          row.lab_name ?? 'Unscoped',
          row.pc_number ?? row.device_id ?? 'N/A',
          row.source,
          row.resolved_at ?? 'Unresolved',
        ]),
      };
    case 'ADMINISTRATIVE_AUDIT':
      return {
        headers: [
          'event_id',
          'recorded_at',
          'admin_username',
          'admin_role',
          'resource_type',
          'resource_id',
          'lab_name',
          'result',
        ],
        rows: report.audit_rows.map((row) => [
          row.event_id,
          row.recorded_at,
          row.admin_username ?? row.admin_id,
          row.admin_role ?? 'Unknown',
          row.resource_type,
          row.resource_id,
          row.lab_name ?? row.resource_lab_id,
          row.result,
        ]),
      };
    default:
      return {
        headers: [
          'device_id',
          'pc_number',
          'device_name',
          'lab_name',
          'current_state',
          'decision',
          'reason',
          'cpu_percent',
          'memory_percent',
          'disk_percent',
          'utilization_percent',
          'active_duration_seconds',
          'idle_duration_seconds',
          'data_status',
        ],
        rows: report.workstation_rows.map((row) => [
          row.device_id,
          row.pc_number,
          row.device_name,
          row.lab_name,
          row.current_state,
          row.decision,
          row.reason,
          row.cpu_percent != null ? row.cpu_percent : 'Unavailable',
          row.memory_percent != null ? row.memory_percent : 'Unavailable',
          row.disk_percent != null ? row.disk_percent : 'Unavailable',
          row.utilization_percent != null ? row.utilization_percent : 'Unavailable',
          row.active_duration_seconds,
          row.idle_duration_seconds,
          row.data_status,
        ]),
      };
  }
}

export function buildReportCsv(
  report: ReportResponse,
  metadata: ExportReportMetadata,
): string {
  const { summary, applied_filters: filters, coverage } = report;
  const { headers, rows: detailRows } = extractTabularDataForCategory(report);

  const outputRows: Array<Array<string | number | boolean>> = [
    ['report_category', report.category],
    ['report_generated_at_utc', report.generated_at],
    ['exported_at', metadata.exportedAtIso],
    ['client_timezone', metadata.clientTimezone],
    ['server_timezone', report.timezone],
    ['reporting_period', report.reporting_period],
    ['start_time', report.start_time ?? 'All Available History'],
    ['end_time', report.end_time],
    ['selected_lab_id', filters.lab_id ?? 'ALL'],
    ['selected_lab_name', filters.lab_name ?? 'All Laboratories'],
    ['selected_device_id', filters.device_id ?? 'ALL'],
    ['status_filter', filters.status_filter ?? 'ALL'],
    ['severity_filter', filters.severity_filter ?? 'ALL'],
    ['search_filter', filters.search ?? ''],
    ['granularity', filters.granularity],
    ['coverage_status', coverage.coverage_status],
    ['data_coverage_percent', coverage.data_coverage_percent ?? 'Unavailable'],
    ['fresh_telemetry_devices', `${coverage.fresh_telemetry_devices}/${coverage.total_devices_in_scope}`],
    ['is_energy_estimated', summary.is_energy_estimated],
    ['is_energy_measured', summary.is_energy_measured],
    ['physically_verified_power_off', summary.physically_verified_power_off],
    ['workspace_generated_reports_total', metadata.generatedReportsCount],
    [],
    ['summary_metric', 'value', 'unit'],
    ['total_workstations', summary.total_workstations, 'count'],
    ['online_workstations', summary.online_workstations, 'count'],
    ['idle_workstations', summary.idle_workstations, 'count'],
    ['likely_unused_workstations', summary.likely_unused_workstations, 'count'],
    ['average_utilization_percent', summary.average_utilization_percent ?? 'Unavailable', '%'],
    ['modeled_energy_consumed_kwh', summary.total_energy_consumed_kwh ?? 'Unavailable', 'kWh (Estimated)'],
    ['potential_energy_avoided_kwh', summary.total_potential_energy_avoided_kwh ?? 'Unavailable', 'kWh (Estimated)'],
    ['estimated_consumption_cost', summary.estimated_consumption_cost ?? 'Unavailable', summary.currency],
    ['total_alerts', summary.total_alerts, 'count'],
    ['open_alerts', summary.open_alerts, 'count'],
    ['critical_alerts', summary.critical_alerts, 'count'],
    ['total_shutdown_events', summary.total_shutdown_events, 'count'],
    ['audit_events_total', summary.audit_events_total ?? 'Restricted/Unavailable', 'count'],
    [],
    headers,
    ...detailRows,
  ];

  return outputRows
    .map((row) => row.map((cell) => escapeCsvCell(cell)).join(','))
    .join('\n');
}

export function buildReportPdfBytes(
  report: ReportResponse,
  metadata: ExportReportMetadata,
): Uint8Array {
  const { summary, applied_filters: filters, coverage } = report;
  const { headers, rows: detailRows } = extractTabularDataForCategory(report);

  const rawLines: Array<{ text: string; bold: boolean }> = [
    { text: `SmartLab Guardian - ${report.category.replaceAll('_', ' ')} Report`, bold: true },
    {
      text: `Report Generated (UTC): ${report.generated_at} | Exported: ${metadata.exportedAtIso}`,
      bold: false,
    },
    {
      text: `Timezones: Client=${metadata.clientTimezone} | Server=${report.timezone} | Period=${report.reporting_period}`,
      bold: false,
    },
    {
      text: `Window: ${report.start_time ?? 'All History'} to ${report.end_time}`,
      bold: false,
    },
    {
      text: `Filters: Lab=${filters.lab_name ?? 'All Laboratories'} (${filters.lab_id ?? 'ALL'}) | Device=${filters.device_id ?? 'ALL'} | Status=${filters.status_filter ?? 'ALL'}`,
      bold: false,
    },
    {
      text: `Coverage: ${coverage.coverage_status} (${formatNumberOrUnavailable(coverage.data_coverage_percent, '%')}) | Fresh Telemetry: ${coverage.fresh_telemetry_devices}/${coverage.total_devices_in_scope}`,
      bold: false,
    },
    {
      text: `Energy Integrity: ${summary.measurement_type} | Measured Hardware Meter: ${summary.is_energy_measured ? 'Yes' : 'No (Model Estimate)'}`,
      bold: false,
    },
    { text: '', bold: false },
    { text: 'Executive Summary', bold: true },
    {
      text: `Workstations: ${summary.total_workstations} total | ${summary.online_workstations} online | ${summary.idle_workstations} idle | ${summary.likely_unused_workstations} likely unused`,
      bold: false,
    },
    {
      text: `Utilization: ${formatNumberOrUnavailable(summary.average_utilization_percent, '%')} | Workspace Reports Generated: ${metadata.generatedReportsCount}`,
      bold: false,
    },
    {
      text: `Energy (Estimated): ${formatNumberOrUnavailable(summary.total_energy_consumed_kwh, ' kWh')} consumed | ${formatNumberOrUnavailable(summary.total_potential_energy_avoided_kwh, ' kWh')} avoided`,
      bold: false,
    },
    {
      text: `Alerts: ${summary.total_alerts} total (${summary.critical_alerts} critical, ${summary.open_alerts} open, ${summary.resolved_alerts} resolved)`,
      bold: false,
    },
    {
      text: `Shutdowns: ${summary.total_shutdown_events} total (${summary.completed_shutdown_events} completed, ${summary.simulated_shutdown_events} simulated excluded)`,
      bold: false,
    },
    { text: '', bold: false },
    { text: 'Detailed Records', bold: true },
    { text: headers.join(' | '), bold: true },
  ];

  if (detailRows.length === 0) {
    rawLines.push({
      text: 'No matching records available for the selected filters and reporting period.',
      bold: false,
    });
  } else {
    for (const row of detailRows) {
      const pairs = headers.map((header, idx) => `${header}=${String(row[idx] ?? '')}`);
      for (let i = 0; i < pairs.length; i += 3) {
        const prefix = i === 0 ? '- ' : '  ';
        rawLines.push({
          text: `${prefix}${pairs.slice(i, i + 3).join(' | ')}`,
          bold: i === 0,
        });
      }
    }
  }

  const wrapped: Array<{ text: string; bold: boolean }> = [];
  const wrapLineWords = (line: string, width: number): string[] => {
    if (!line) return [''];
    if (line.length <= width) return [line];
    const parts: string[] = [];
    let current = '';
    for (const word of line.split(' ')) {
      if (!current) {
        if (word.length <= width) {
          current = word;
        } else {
          for (let j = 0; j < word.length; j += width) {
            parts.push(word.slice(j, j + width));
          }
        }
      } else if (current.length + 1 + word.length <= width) {
        current = `${current} ${word}`;
      } else {
        parts.push(current);
        if (word.length <= width) {
          current = word;
        } else {
          current = '';
          for (let j = 0; j < word.length; j += width) {
            parts.push(word.slice(j, j + width));
          }
        }
      }
    }
    if (current) parts.push(current);
    return parts;
  };

  for (const item of rawLines) {
    const clean = normalizePdfAscii(item.text);
    const maxLen = item.bold ? 90 : 102;
    for (const chunk of wrapLineWords(clean, maxLen)) {
      wrapped.push({ text: chunk, bold: item.bold });
    }
  }

  const maxLinesPerPage = 56;
  const pages: Array<Array<{ text: string; bold: boolean }>> = [];
  for (let i = 0; i < wrapped.length; i += maxLinesPerPage) {
    pages.push(wrapped.slice(i, i + maxLinesPerPage));
  }
  if (pages.length === 0) {
    pages.push([{ text: 'Empty Report', bold: true }]);
  }

  const pageObjIds = pages.map((_, idx) => 5 + idx * 2);
  const objects: string[] = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    `<< /Type /Pages /Kids [${pageObjIds.map((id) => `${id} 0 R`).join(' ')}] /Count ${pages.length} >>`,
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>',
  ];

  pages.forEach((pageRows, idx) => {
    const pageId = 5 + idx * 2;
    const contentId = pageId + 1;
    const cmds: string[] = ['BT'];
    let y = 800;
    for (const row of pageRows) {
      const font = row.bold ? '/F2' : '/F1';
      const size = row.bold ? 11 : 9;
      cmds.push(`${font} ${size} Tf`);
      cmds.push(`1 0 0 1 40 ${y} Tm`);
      cmds.push(`(${escapePdfLiteral(row.text)}) Tj`);
      y -= 13;
    }
    const footer = `Page ${idx + 1} of ${pages.length} | SmartLab Guardian Export`;
    cmds.push('/F1 8 Tf');
    cmds.push('1 0 0 1 40 24 Tm');
    cmds.push(`(${escapePdfLiteral(footer)}) Tj`);
    cmds.push('ET');
    const stream = cmds.join('\n');

    objects.push(
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents ${contentId} 0 R >>`,
    );
    objects.push(`<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`);
  });

  let pdf = '%PDF-1.4\n';
  const offsets: number[] = [0];
  objects.forEach((body, idx) => {
    offsets.push(pdf.length);
    pdf += `${idx + 1} 0 obj\n${body}\nendobj\n`;
  });
  const xrefOffset = pdf.length;
  pdf += `xref\n0 ${objects.length + 1}\n`;
  pdf += '0000000000 65535 f \n';
  for (let i = 1; i < offsets.length; i += 1) {
    pdf += `${String(offsets[i]).padStart(10, '0')} 00000 n \n`;
  }
  pdf += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xrefOffset}\n%%EOF\n`;

  const bytes = new Uint8Array(pdf.length);
  for (let i = 0; i < pdf.length; i += 1) {
    bytes[i] = pdf.charCodeAt(i) & 0xff;
  }
  return bytes;
}

export function triggerReportDownload(
  report: ReportResponse,
  format: 'CSV' | 'PDF',
  metadata: ExportReportMetadata,
): void {
  const slug = `smartlab-report-${report.category.toLowerCase()}-${report.reporting_period}`;
  const blob =
    format === 'CSV'
      ? new Blob([buildReportCsv(report, metadata)], { type: 'text/csv;charset=utf-8' })
      : new Blob([buildReportPdfBytes(report, metadata).buffer as ArrayBuffer], {
          type: 'application/pdf',
        });

  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = `${slug}.${format.toLowerCase()}`;
  anchor.click();
  URL.revokeObjectURL(url);
}

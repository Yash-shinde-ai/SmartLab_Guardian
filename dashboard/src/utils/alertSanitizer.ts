import type { Alert } from '../types/models';

/**
 * Redacts attempted login identifiers / usernames from failed-login Security alert descriptions
 * so unprivileged monitoring roles (e.g. FACULTY) cannot inspect sensitive account probes.
 */
export function sanitizeAlertDescription(
  alert: Pick<Alert, 'category' | 'title' | 'description'>,
): string {
  const raw = alert.description ?? '';
  const isLoginRelated =
    alert.category === 'Security' ||
    /unauthorized access|login attempt|failed login/i.test(`${alert.title} ${raw}`);
  if (!isLoginRelated) return raw;

  return raw
    .replace(
      /\bwith username\s+(['"]).*\1(?=\s+on\s+workstation\b|\s*[.,;!?]|\s*$)/gi,
      '',
    )
    .replace(
      /\bwith username\s+(['"])(?:\\.|[^\\])*?\1\s*/gi,
      '',
    )
    .replace(
      /\b(username|login(?:_id)?|user(?:name)?)\s*[:=]\s*(['"]?)[^\s,'"]+\2/gi,
      '$1 [redacted]',
    )
    .replace(/\s+([.,;])/g, '$1')
    .replace(/\s{2,}/g, ' ')
    .trim();
}

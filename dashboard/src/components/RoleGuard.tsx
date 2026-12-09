import type { ReactNode } from 'react';
import { ShieldAlert } from 'lucide-react';
import { ApiClient } from '../services/api';
import { useVerifiedSession } from '../services/session';

export function RoleGuard({
  allowed,
  title = 'Access Restricted',
  detail,
  children,
}: {
  allowed: readonly string[];
  title?: string;
  detail?: string;
  children: ReactNode;
}) {
  const verified = useVerifiedSession();
  const role =
    verified?.role ?? (typeof ApiClient.getCurrentRole === 'function' ? ApiClient.getCurrentRole() : null);

  if (role === null && !allowed.includes('FACULTY')) {
    return (
      <div className="schedule-error-banner schedule-error-page" role="status">
        <ShieldAlert size={22} />
        <strong>Verifying Permissions</strong>
        <p>Checking session authorization before loading this page.</p>
      </div>
    );
  }

  if (role !== null && !allowed.includes(role)) {
    return (
      <div className="schedule-error-banner schedule-error-page" role="alert">
        <ShieldAlert size={22} />
        <strong>{title}</strong>
        <p>
          {detail ??
            `Signed-in role ${role} is not permitted to open this page.`}
        </p>
      </div>
    );
  }

  return <>{children}</>;
}

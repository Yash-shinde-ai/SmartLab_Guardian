# Policies and Overrides

Monitoring policies are administrator-managed, effective-dated, and versioned. A decision records the policy ID and version used for evaluation. Policies can define idle thresholds, protected workloads, presence requirements, shutdown windows, minimum confidence metadata, and a stored warning duration. Warning execution is deferred.

Policies belong to a normalized laboratory. `SUPER_ADMIN` can manage every lab; `LAB_ADMIN` can manage only assigned active labs; `FACULTY` can use permitted assigned-lab overrides; and `STUDENT` has no administrative policy or override access. The backend resolves policy and device ownership and never trusts a frontend lab identifier.

Temporary workstation overrides are tied to an authenticated administrator session, device, reason, start time, expiry, and status. Supported statuses are `ACTIVE`, `EXPIRED`, and `CANCELLED`. `SUPER_ADMIN`, `LAB_ADMIN`, and `FACULTY` may create overrides; `STUDENT` cannot. Overrides take precedence and `KEEP_ON` is always honored.

The backend stores decision events idempotently and exposes current state separately from historical decisions. Passwords, tokens, typed content, file contents, and other sensitive data are not recorded by this feature.

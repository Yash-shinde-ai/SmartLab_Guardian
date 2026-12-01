export function formatIdleSeconds(value: number | null | undefined): string {
    if (value == null || !Number.isFinite(value)) return 'Not reported';
    if (value === 0) return '0.0 seconds';
    const formatted = value.toFixed(3).replace(/0+$/, '').replace(/\.$/, '');
    return `${formatted} seconds`;
}

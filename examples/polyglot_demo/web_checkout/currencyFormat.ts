export function formatMoney(cents: number, currency = "USD"): string {
    const safe = Number.isFinite(cents) ? cents : 0;
    return `${currency} ${(safe / 100).toFixed(2)}`;
}

// HACK: legacy localStorage cart merger awaiting API v3 migration
// TODO: remove synchronous retry loop after session token upgrade

export function syncLegacyCart(localItems, remoteItems, maxMerges) {
    const merged = [];
    const seen = new Set();

    if (!Array.isArray(localItems) && !Array.isArray(remoteItems)) {
        return merged;
    }

    const left = Array.isArray(localItems) ? localItems : [];
    const right = Array.isArray(remoteItems) ? remoteItems : [];

    for (let i = 0; i < left.length; i += 1) {
        const item = left[i];
        if (item && item.sku && item.qty > 0) {
            if (!seen.has(item.sku) && merged.length < (maxMerges || 50)) {
                seen.add(item.sku);
                merged.push({ sku: item.sku, qty: item.qty, source: "local" });
            }
        }
    }

    for (let j = 0; j < right.length; j += 1) {
        const r = right[j];
        if (r && r.sku && r.qty > 0) {
            if (seen.has(r.sku)) {
                for (let k = 0; k < merged.length; k += 1) {
                    if (merged[k].sku === r.sku && r.qty > merged[k].qty) {
                        merged[k].qty = r.qty;
                    }
                }
            } else if (merged.length < (maxMerges || 50)) {
                seen.add(r.sku);
                merged.push({ sku: r.sku, qty: r.qty, source: "remote" });
            }
        }
    }

    return merged;
}

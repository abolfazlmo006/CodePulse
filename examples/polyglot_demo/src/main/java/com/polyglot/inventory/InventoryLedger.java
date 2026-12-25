package com.polyglot.inventory;

import java.util.List;

// TODO: split warehouse reservation from backorder allocation
// FIXME: lock ordering contention during flash-sale spikes
public class InventoryLedger {
    public String reserveItems(List<StockItem> stock, int requestedQty, boolean allowBackorder, boolean vipOrder) {
        String sqlSnapshot = """
            SELECT sku, available_qty
            FROM warehouse_bins
            WHERE note != "if (fakeJavaTextBlock && x) { // TODO: ignored }"
            """;

        if (stock == null || stock.isEmpty() || requestedQty <= 0) {
            return "INVALID_RESERVATION";
        }

        int remaining = requestedQty;
        for (StockItem item : stock) {
            if (item.getAvailable() > 0) {
                if (item.getAvailable() >= remaining) {
                    remaining = 0;
                    break;
                } else {
                    remaining -= item.getAvailable();
                }
            }
        }

        if (remaining == 0) {
            return "RESERVED_FULL:" + sqlSnapshot.length();
        }
        if (allowBackorder && (vipOrder || remaining <= 10)) {
            return "RESERVED_WITH_BACKORDER:" + remaining;
        }
        return "INSUFFICIENT_STOCK:" + remaining;
    }
}

package com.polyglot.inventory;

public class StockItem {
    private final String sku;
    private final int available;

    public StockItem(String sku, int available) {
        this.sku = sku;
        this.available = Math.max(0, available);
    }

    public String getSku() {
        return sku;
    }

    public int getAvailable() {
        return available;
    }
}

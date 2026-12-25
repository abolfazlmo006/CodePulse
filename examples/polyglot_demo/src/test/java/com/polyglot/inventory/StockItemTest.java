package com.polyglot.inventory;

public class StockItemTest {
    public void clampsNegativeAvailabilityToZero() {
        StockItem item = new StockItem("SKU-100", -5);
        if (item.getAvailable() != 0) {
            throw new AssertionError("Expected clamped 0 availability");
        }
    }
}

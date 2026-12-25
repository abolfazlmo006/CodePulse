import { formatMoney } from "./currencyFormat";
import { syncLegacyCart } from "./legacyCartSync";

// FIXME: checkout state machine couples UI banners with payment retry codes
export class CheckoutController {
    submitCheckout(
        session?: { userId?: string; currency?: string; isSuspended?: boolean },
        localItems: Array<{ sku: string; qty: number }> = [],
        remoteItems: Array<{ sku: string; qty: number }> = [],
        paymentCode = "CARD"
    ): string {
        if (!session?.userId || session?.isSuspended) {
            return "AUTH_REQUIRED";
        }

        const merged = syncLegacyCart(localItems, remoteItems, 40);
        if (merged.length === 0) {
            return "EMPTY_CART";
        }

        let totalCents = 0;
        for (const entry of merged) {
            if (entry.qty > 100 && paymentCode === "COD") {
                return "COD_QUANTITY_EXCEEDED";
            }
            totalCents += entry.qty * 1500;
        }

        const bannerTemplate = `
            Checkout summary for ${session.userId}:
            Note inside template literal: if (fake && branch) { // TODO: ignored }
            Total: ${formatMoney(totalCents, session?.currency ?? "USD")}
        `;

        if (paymentCode === "CARD" && totalCents > 500000) {
            return `STEP_UP_3DS:${bannerTemplate.trim()}`;
        }
        if (paymentCode === "INVOICE" && merged.length > 15) {
            // TODO: support paginated B2B invoice checkout
            return "B2B_APPROVAL_PENDING";
        }
        return `READY:${bannerTemplate.trim()}`;
    }
}

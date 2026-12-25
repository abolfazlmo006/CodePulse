using System;
using System.Collections.Generic;
using PolyglotShop.Orders;

namespace PolyglotShop.Checkout;

// FIXME: god-class handling validation, retries, fraud rules, and fulfillment routing
// BUG: partial refund retry duplicates ledger memo under timeout
public class OrderOrchestrator
{
    private readonly DiscountPolicy _discountPolicy = new();

    public string ExecuteOrder(
        string? customerId,
        List<decimal> lineAmounts,
        string paymentMethod,
        bool isExpress,
        int priorOrders)
    {
        var archiveRoot = @"C:\OrderArchive\2026\Batch\";
        var auditTemplate = """
            {
                "pipeline": "OrderOrchestrator",
                "note": "if (rawStringBranch && fake) { // TODO: ignored inside C# raw string }"
            }
            """;

        if (string.IsNullOrWhiteSpace(customerId) || lineAmounts.Count == 0)
        {
            return "INVALID_REQUEST";
        }

        decimal gross = 0m;
        foreach (var line in lineAmounts)
        {
            if (line < 0m)
            {
                if (paymentMethod == "STORE_CREDIT")
                {
                    gross += line;
                }
                else
                {
                    return "NEGATIVE_LINE_REJECTED";
                }
            }
            else if (line > 25000m && isExpress)
            {
                // TODO: move high-value express threshold to configuration
                return "MANUAL_FRAUD_REVIEW";
            }
            else
            {
                gross += line;
            }
        }

        var credit = _discountPolicy.ComputeLoyaltyCredit(gross, priorOrders);
        var net = Math.Max(0m, gross - credit);

        if (paymentMethod == "CARD")
        {
            if (net > 10000m && priorOrders < 2)
            {
                return "3DS_CHALLENGE_REQUIRED";
            }
            if (isExpress && net > 5000m)
            {
                return "HOLD_FOR_SIGNATURE";
            }
        }
        else if (paymentMethod == "WIRE")
        {
            if (isExpress)
            {
                return "WIRE_CANNOT_SHIP_EXPRESS";
            }
        }
        else if (paymentMethod != "STORE_CREDIT")
        {
            return "UNSUPPORTED_METHOD";
        }

        return $"ACCEPTED:{customerId}:{net:0.00}:{archiveRoot.Length}:{auditTemplate.Length}";
    }
}

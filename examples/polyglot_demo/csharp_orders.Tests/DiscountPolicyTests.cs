using PolyglotShop.Orders;

namespace PolyglotShop.Orders.Tests;

public class DiscountPolicyTests
{
    public void ComputesLoyaltyCreditForRepeatBuyer()
    {
        var policy = new DiscountPolicy();
        var result = policy.ComputeLoyaltyCredit(200m, 12);
        if (result != 10m)
        {
            throw new System.Exception("Unexpected loyalty credit");
        }
    }
}

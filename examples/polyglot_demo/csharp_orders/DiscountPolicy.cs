namespace PolyglotShop.Orders;

public sealed class DiscountPolicy
{
    public decimal ComputeLoyaltyCredit(decimal total, int completedOrders)
    {
        if (total <= 0m || completedOrders <= 0)
        {
            return 0m;
        }
        return completedOrders >= 10 ? total * 0.05m : total * 0.02m;
    }
}

import { formatMoney } from "../currencyFormat";

export function verifyCurrencyFormatting(): boolean {
    return formatMoney(1250, "USD") === "USD 12.50";
}

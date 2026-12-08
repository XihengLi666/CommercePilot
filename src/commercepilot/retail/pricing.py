def round_half_up(numerator: int, denominator: int) -> int:
    sign = -1 if numerator < 0 else 1
    return sign * ((2 * abs(numerator) + denominator) // (2 * denominator))


def calculate_price(list_price_cents: int, discount_bps: int) -> tuple[int, int]:
    subsidy = round_half_up(list_price_cents * discount_bps, 10_000)
    return list_price_cents - subsidy, subsidy

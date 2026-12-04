from dataclasses import dataclass


@dataclass(frozen=True)
class TrayEvidence:
    orders: tuple[tuple[int, ...], ...]

    def contains(self, front_id):
        return any(front_id in order for order in self.orders)


def filter_orders(evidence, position, matches):
    return TrayEvidence(tuple(
        order for order in evidence.orders
        if position < len(order) and matches(order[position])
    ))


def compatible_top_impressions(evidence):
    return tuple(sorted({order[0] for order in evidence.orders if order}))

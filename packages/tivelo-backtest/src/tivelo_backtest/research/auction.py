"""Conservative open-auction guard. All prices are unadjusted, same-day yuan."""
import numpy as np

OPEN_LIMIT_FIELDS = frozenset({"limit_up_price", "limit_down_price"})
OPEN_QUOTE_FIELDS = OPEN_LIMIT_FIELDS | {"raw_open"}


def auction_states(fields, shape):
    """None means legacy input. -1 = declared quote unavailable, 0 = clear, 1 = touching."""
    if not OPEN_LIMIT_FIELDS.intersection(fields):
        return None, None
    price = np.asarray(fields.get("raw_open", np.nan))
    out = []
    for name in ("limit_up_price", "limit_down_price"):
        level = np.asarray(fields.get(name, np.nan))
        known = np.isfinite(price) & (price > 0) & np.isfinite(level) & (level > 0)
        touch = price >= level - .004 if name == "limit_up_price" else price <= level + .004
        state = np.empty(shape, dtype=np.int8)
        state[:] = np.where(known, touch, -1)
        state.flags.writeable = False
        out.append(state)
    return tuple(out)


def auction_decision(state, index, direction):
    val = int(state[index])
    if val < 0:
        return False, f"{direction}_open_quote_unknown"
    if val:
        return False, "buy_limit_up" if direction == "buy" else "sell_limit_down"
    return True, ""

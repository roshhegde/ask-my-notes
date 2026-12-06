"""Rupee cost of each (action, outcome) pair. Every number is an assumption, kept here
in one place so you can change it and re-run the eval. All values are in INR.

outcome: rto=True means the buyer would have refused / not been found if we shipped COD.
"""

RTO_LOSS = 250            # forward + return shipping + handling for one failed COD delivery
MARGIN = 0.30             # merchant's margin on a good order (lost if a good buyer abandons)
CONFIRM_MSG_COST = 1      # one WhatsApp/SMS confirmation
CONFIRM_ABANDON = 0.05    # good buyers who drop off when asked to confirm their address
CONFIRM_SAVES = 0.50      # share of would-be RTOs a confirmation step prevents
PREPAID_ABANDON = 0.30    # good buyers who drop off when COD is removed


def cost(action, rto, order_value):
    """Expected loss in INR for one COD order."""
    lost_sale = MARGIN * order_value
    if action == "ALLOW_COD":
        return RTO_LOSS if rto else 0.0
    if action == "CONFIRM_ADDRESS":
        if rto:
            return CONFIRM_MSG_COST + (1 - CONFIRM_SAVES) * RTO_LOSS
        return CONFIRM_MSG_COST + CONFIRM_ABANDON * lost_sale
    if action == "PREPAID_ONLY":
        # A would-be RTO either pays upfront (delivered) or leaves (nothing shipped).
        return 0.0 if rto else PREPAID_ABANDON * lost_sale
    raise ValueError(f"unknown action {action}")

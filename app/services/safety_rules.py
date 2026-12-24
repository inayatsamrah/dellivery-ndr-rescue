from datetime import datetime, date, timedelta, timezone
from zoneinfo import ZoneInfo


IST = timezone(timedelta(hours=5, minutes=30))


class SafetyRuleError(Exception):
    """Raised when a business safety rule is violated."""


def ist_today():
    """Return today's date in Indian Standard Time."""
    return datetime.now(IST).date()


def validate_reattempt(date_value, slot, confirmed):
    """
    Validate a proposed reattempt.

    Allowed:
    - Today through the next 3 days.
    - Monday through Saturday.
    - Non-empty delivery slot.
    - Explicit customer confirmation.
    """

    if not confirmed:
        raise SafetyRuleError(
            "Customer confirmation is required before reattempt."
        )

    if not isinstance(slot, str) or not slot.strip():
        raise SafetyRuleError("A valid reattempt slot is required.")

    try:
        reattempt_date = date.fromisoformat(str(date_value))
    except (TypeError, ValueError):
        raise SafetyRuleError("Invalid reattempt date. Use YYYY-MM-DD.")

    today = ist_today()
    latest_allowed = today + timedelta(days=3)

    if reattempt_date < today:
        raise SafetyRuleError("Reattempt date cannot be in the past.")

    if reattempt_date > latest_allowed:
        raise SafetyRuleError(
            "Reattempt date cannot be more than 3 days ahead."
        )

    if reattempt_date.weekday() == 6:
        raise SafetyRuleError("Sunday reattempts are not allowed.")

    return {
        "valid": True,
        "date": reattempt_date.isoformat(),
        "slot": slot.strip(),
        "confirmed": True,
    }


def validate_address_update(tms_client, pincode):
    """
    Validate a pincode against the TMS serviceability API.
    Both valid and serviceable must be true.
    """

    if not pincode:
        raise SafetyRuleError("Pincode is required.")

    pincode = str(pincode).strip()

    if not pincode.isdigit() or len(pincode) != 6:
        raise SafetyRuleError("Pincode must contain exactly 6 digits.")

    try:
        result = tms_client.validate_pincode(pincode)
    except Exception as exc:
        raise SafetyRuleError(
            "Unable to verify pincode serviceability with TMS."
        ) from exc

    if not isinstance(result, dict):
        raise SafetyRuleError("Invalid pincode validation response.")

    if result.get("valid") is not True:
        raise SafetyRuleError("Pincode is not valid.")

    if result.get("serviceable") is not True:
        raise SafetyRuleError("Delivery is not serviceable at this pincode.")

    return {
        "valid": True,
        "serviceable": True,
        "pincode": pincode,
    }


def validate_action(action, payload, confirmed=False, tms_client=None):
    """
    Apply business safety rules before any TMS write.

    STOP/opt-out always takes priority.
    """

    if not isinstance(payload, dict):
        raise SafetyRuleError("Action payload must be a dictionary.")

    action = str(action).strip().lower()

    # Opt-out must never be blocked by ordinary confirmation rules.
    if action == "opt_out":
        return {
            "valid": True,
            "action": "opt_out",
            "priority": "highest",
        }

    # Do not allow other actions after an opt-out request.
    if payload.get("opt_out_requested") is True:
        raise SafetyRuleError(
            "Customer has requested opt-out. No other action is allowed."
        )

    if action == "reattempt":
        result = validate_reattempt(
            date_value=payload.get("date"),
            slot=payload.get("slot"),
            confirmed=confirmed,
        )
        return {"action": action, **result}

    if action == "address":
        if not confirmed:
            raise SafetyRuleError(
                "Customer confirmation is required before changing address."
            )

        if tms_client is None:
            raise SafetyRuleError(
                "TMS client is required to validate pincode serviceability."
            )

        result = validate_address_update(
            tms_client,
            payload.get("pincode"),
        )
        return {"action": action, **result}

    if action in {"prepaid", "rto"}:
        if not confirmed:
            raise SafetyRuleError(
                f"Customer confirmation is required before {action}."
            )

        return {
            "valid": True,
            "action": action,
        }

    raise SafetyRuleError(f"Unsupported action: {action}")


def prepaid_status():
    """Return the correct status after a prepaid conversion request."""
    return "PREPAID_PENDING"
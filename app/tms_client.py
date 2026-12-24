
import os
import time
import logging
import random
import threading
from collections import deque
from pathlib import Path
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx
from dotenv import load_dotenv


# Project configuration
ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

BASE_URL = os.getenv("TMS_BASE_URL", "").rstrip("/")
API_KEY = os.getenv("TMS_API_KEY", "")

logger = logging.getLogger(__name__)


class TMSError(Exception):
    """Raised when the TMS API returns an error."""

    def __init__(self, status_code, message):
        self.status_code = status_code
        self.message = message
        super().__init__(f"TMS HTTP {status_code}: {message}")


class TMSClient:
    """Safe HTTP client for TMS sandbox communication."""

    def __init__(self, timeout=20, max_retries=3):
        if not BASE_URL:
            raise ValueError("TMS_BASE_URL is missing in .env")

        if not API_KEY:
            raise ValueError("TMS_API_KEY is missing in .env")

        self.max_retries = max_retries

        # Local rate limiter: maximum 30 requests per 60 seconds
        self._request_times = deque()
        self._rate_limit_lock = threading.Lock()

        self.client = httpx.Client(
            base_url=BASE_URL,
            timeout=timeout,
            headers={
                "Authorization": f"Bearer {API_KEY}",
                "Accept": "application/json",
            },
        )

    def close(self):
        self.client.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()

    def _wait_for_rate_limit(self):
        """Limit this client instance to 30 requests per minute."""

        with self._rate_limit_lock:
            now = time.monotonic()

            while (
                self._request_times
                and now - self._request_times[0] >= 60
            ):
                self._request_times.popleft()

            if len(self._request_times) >= 30:
                wait_time = 60 - (now - self._request_times[0])

                if wait_time > 0:
                    time.sleep(wait_time)

                now = time.monotonic()

                while (
                    self._request_times
                    and now - self._request_times[0] >= 60
                ):
                    self._request_times.popleft()

            self._request_times.append(time.monotonic())

    @staticmethod
    def _retry_delay(response, attempt):
        """Calculate retry delay, respecting Retry-After when possible."""

        retry_after = response.headers.get("Retry-After")

        if retry_after:
            try:
                return min(float(retry_after), 30)

            except ValueError:
                try:
                    retry_date = parsedate_to_datetime(retry_after)

                    if retry_date.tzinfo is None:
                        retry_date = retry_date.replace(
                            tzinfo=timezone.utc
                        )

                    seconds = (
                        retry_date - datetime.now(timezone.utc)
                    ).total_seconds()

                    return min(max(seconds, 0), 30)

                except (TypeError, ValueError, OverflowError):
                    pass

        return min(2 ** attempt, 30)

    @staticmethod
    def _add_jitter(delay):
        """Add random jitter to prevent synchronized retries."""

        return delay + random.uniform(0, min(delay * 0.25, 1))

    def _request(
        self,
        method,
        path,
        params=None,
        json=None,
        idempotency_key=None,
    ):

        method = method.upper()

        headers = {}

        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key

        # Only GET requests are automatically retried.
        # POST requests are deliberately not retried until
        # database-backed idempotency protection is implemented.

        attempts = self.max_retries + 1 if method == "GET" else 1

        for attempt in range(attempts):

            try:
                self._wait_for_rate_limit()

                response = self.client.request(
                    method,
                    path,
                    params=params,
                    json=json,
                    headers=headers,
                )

            except httpx.TransportError as error:

                if method == "GET" and attempt < attempts - 1:
                    delay = self._add_jitter(
                        min(2 ** (attempt + 1), 30)
                    )

                    logger.warning(
                        "TMS GET network failure; retrying in %.2f seconds",
                        delay,
                    )

                    time.sleep(delay)
                    continue

                raise TMSError(
                    0,
                    f"Network failure: {type(error).__name__}",
                ) from error

            if (
                method == "GET"
                and response.status_code in (429, 500, 502, 503, 504)
                and attempt < attempts - 1
            ):
                delay = self._add_jitter(
                    self._retry_delay(response, attempt + 1)
                )

                logger.warning(
                    "TMS GET HTTP %s; retrying in %.2f seconds",
                    response.status_code,
                    delay,
                )

                time.sleep(delay)
                continue

            try:
                data = response.json()

            except ValueError:
                data = {
                    "message": "TMS returned a non-JSON response"
                }

            if not response.is_success:

                error = (
                    data.get("error", {})
                    if isinstance(data, dict)
                    else {}
                )

                message = (
                    error.get("message")
                    or data.get("message")
                    or "TMS request failed"
                )

                raise TMSError(response.status_code, message)

            return data

        raise TMSError(0, "TMS request failed after retries")

    # -------------------------
    # READ OPERATIONS
    # -------------------------

    def get_ndr_page(self, page=1, per_page=50, status="open"):

        return self._request(
            "GET",
            "/v1/ndr",
            params={
                "status": status,
                "page": page,
                "per_page": per_page,
            },
        )

    def iter_ndrs(self, status="open", per_page=50):

        page = 1

        while True:

            result = self.get_ndr_page(
                page=page,
                per_page=per_page,
                status=status,
            )

            records = result.get("data", [])

            for record in records:
                yield record

            next_page = result.get("next_page")

            if next_page is None or next_page is False:
                break

            if isinstance(next_page, int) and not isinstance(next_page, bool):
                page = next_page
            else:
                page += 1

    def get_ndr(self, awb):

        return self._request(
            "GET",
            "/v1/ndr",
            params={"awb": awb},
        )

    def get_shipment(self, awb):

        return self._request(
            "GET",
            f"/v1/shipments/{awb}",
        )

    def validate_pincode(self, pincode):

        return self._request(
            "GET",
            f"/v1/pincodes/{pincode}",
        )


    # -------------------------
    # WRITE OPERATIONS
    # -------------------------

    def _write(self, path, payload, idempotency_key):
        """Execute a TMS write with a mandatory idempotency key."""

        if not idempotency_key or not idempotency_key.strip():
            raise ValueError("An idempotency key is required for TMS writes")

        return self._request(
            "POST",
            path,
            json=payload,
            idempotency_key=idempotency_key,
        )

    def create_reattempt(self, awb, date, slot, note, idempotency_key):
        """Request a delivery reattempt."""

        return self._write(
            f"/v1/shipments/{awb}/reattempt",
            {
                "date": date,
                "slot": slot,
                "note": note,
            },
            idempotency_key,
        )

    def update_address(
        self,
        awb,
        line1,
        landmark,
        city,
        pincode,
        idempotency_key,
    ):
        """Update the shipment delivery address."""

        return self._write(
            f"/v1/shipments/{awb}/address",
            {
                "line1": line1,
                "landmark": landmark,
                "city": city,
                "pincode": pincode,
            },
            idempotency_key,
        )

    def convert_to_prepaid(self, awb, idempotency_key):
        """Request COD to prepaid conversion."""

        return self._write(
            f"/v1/shipments/{awb}/payment-mode",
            {
                "mode": "prepaid",
            },
            idempotency_key,
        )

    def mark_rto(self, awb, reason, idempotency_key):
        """Request return to origin."""

        return self._write(
            f"/v1/shipments/{awb}/rto",
            {
                "reason": reason,
            },
            idempotency_key,
        )

    def opt_out(self, awb, idempotency_key):
        """Register customer opt-out with TMS."""

        return self._write(
            f"/v1/shipments/{awb}/opt-out",
            {},
            idempotency_key,
        )

"""Component 0: see what the TMS sandbox really returns. Read-only after creating a key."""
import json
import os
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv, set_key

ROOT = Path(__file__).resolve().parent.parent   # the project folder
ENV_FILE = ROOT / ".env"
OUT_FILE = ROOT / "probe_output" / "read_check.txt"

load_dotenv(ENV_FILE)
BASE_URL = os.getenv("TMS_BASE_URL", "").rstrip("/")

PERSONAL = {"name", "phone", "line1", "landmark", "email"}
SECRET_WORDS = ("key", "token", "secret", "authorization")


def mask(data):
    """Return a copy that is safe to paste: hides secrets and personal details."""
    if isinstance(data, dict):
        safe = {}
        for field, value in data.items():
            if field.lower() in PERSONAL or any(w in field.lower() for w in SECRET_WORDS):
                safe[field] = "***"
            else:
                safe[field] = mask(value)
        return safe
    if isinstance(data, list):
        return [mask(item) for item in data[:2]]   # two examples are enough
    return data


def log(text):
    print(text)
    with OUT_FILE.open("a", encoding="utf-8") as f:
        f.write(text + "\n")


def call(client, method, path, **kwargs):
    """Send one request. Retry up to 4 times if the server is busy or failing."""
    for attempt in range(1, 5):
        try:
            response = client.request(method, path, **kwargs)
        except httpx.TransportError as error:
            log(f"  attempt {attempt}: network problem ({type(error).__name__})")
            time.sleep(2 ** attempt)
            continue
        if response.status_code == 429 or response.status_code >= 500:
            wait = response.headers.get("Retry-After", "")
            wait = int(wait) if wait.isdigit() else 2 ** attempt
            log(f"  attempt {attempt}: HTTP {response.status_code}, waiting {wait}s")
            time.sleep(wait)
            continue
        return response
    raise SystemExit(f"Gave up on {method} {path}. Try again in a minute.")


def show(title, response):
    try:
        body = response.json()
    except ValueError:
        body = {"not_json": response.text[:300]}
    log(f"\n=== {title} -> HTTP {response.status_code}")
    log(json.dumps(mask(body), indent=2)[:2500])
    return body


def find_key(data):
    """We don't know the field name, so look for one containing 'key' or 'token'."""
    if isinstance(data, dict):
        for field, value in data.items():
            if isinstance(value, str) and ("key" in field.lower() or "token" in field.lower()):
                return value
            found = find_key(value)
            if found:
                return found
    return None


def find_records(data):
    """Find the list of NDR records inside the response."""
    if isinstance(data, list):
        return data
    for value in data.values():
        if isinstance(value, list) and value and isinstance(value[0], dict):
            return value
    return []


def main():
    if not BASE_URL:
        raise SystemExit("TMS_BASE_URL is empty. Check your .env file.")
    OUT_FILE.parent.mkdir(exist_ok=True)
    OUT_FILE.write_text("", encoding="utf-8")

    with httpx.Client(base_url=BASE_URL, timeout=20) as client:
        api_key = os.getenv("TMS_API_KEY", "")
        if not api_key:
            response = call(client, "POST", "/v1/sandbox/tenants", json={"name": "ndr-rescue-dev"})
            body = show("Create tenant", response)
            api_key = find_key(body)
            if not api_key:
                raise SystemExit("No key found in the response. Paste the output above.")
            set_key(str(ENV_FILE), "TMS_API_KEY", api_key)
            log("Key saved to .env (not shown).")

        client.headers["Authorization"] = f"Bearer {api_key}"

        params = {"status": "open", "page": 1, "per_page": 50}
        page1 = show("NDR list, page 1", call(client, "GET", "/v1/ndr", params=params))
        records = find_records(page1)
        if not records:
            raise SystemExit("No NDR records found. Paste the output above.")
        log(f"Records on page 1: {len(records)}")
        log(f"attempted_at on page 1: {[r.get('attempted_at') for r in records[:3]]}")

        params["page"] = 40
        last = call(client, "GET", "/v1/ndr", params=params).json()
        log(f"attempted_at on page 40: {[r.get('attempted_at') for r in find_records(last)[:3]]}")

        awb = records[0]["awb"]
        pincode = records[0]["address"]["pincode"]
        show("One NDR by AWB", call(client, "GET", "/v1/ndr", params={"awb": awb}))
        show("Shipment", call(client, "GET", f"/v1/shipments/{awb}"))
        show("Pincode from an event", call(client, "GET", f"/v1/pincodes/{pincode}"))
        show("Pincode 999999", call(client, "GET", "/v1/pincodes/999999"))
        show("Pincode with 5 digits", call(client, "GET", "/v1/pincodes/12345"))
        show("Unknown shipment", call(client, "GET", "/v1/shipments/NOSUCHAWB"))
        show("Wrong key", call(client, "GET", "/v1/ndr",
                               headers={"Authorization": "Bearer wrong"}))

    log(f"\nDone. Results saved in {OUT_FILE}")


if __name__ == "__main__":
    main()
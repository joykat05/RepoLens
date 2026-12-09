"""Payment provider integration with retries."""
import time

import requests

PROVIDER_URL = "https://payments.example.com/v1/charge"
RETRY_ATTEMPTS = 3


class PaymentFailed(Exception):
    """The payment provider declined or could not process the charge."""


def charge_card(token: str, amount_cents: int, currency: str = "INR") -> str:
    """Charge a card through the external payment provider and return the transaction id.

    Retries up to RETRY_ATTEMPTS times with exponential backoff on network errors.
    """
    last_error = None
    for attempt in range(RETRY_ATTEMPTS):
        try:
            resp = requests.post(
                PROVIDER_URL, json={"token": token, "amount": amount_cents, "currency": currency}, timeout=10
            )
            if resp.status_code == 402:
                raise PaymentFailed("card declined")
            resp.raise_for_status()
            return resp.json()["transaction_id"]
        except requests.RequestException as exc:
            last_error = exc
            time.sleep(2 ** attempt)
    raise PaymentFailed(f"payment provider unreachable: {last_error}")


def refund(transaction_id: str) -> bool:
    """Refund a previous transaction. Returns True on success."""
    resp = requests.post(PROVIDER_URL + "/refund", json={"transaction_id": transaction_id}, timeout=10)
    return resp.ok

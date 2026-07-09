import asyncio
import json
from dataclasses import asdict, dataclass, is_dataclass
from datetime import datetime, timedelta

import aiohttp
from livekit.agents import ToolError, utils


@dataclass
class IncomeExpenseListResults:
    transaction: str
    amount: float
    payment_mode: str
    title: str
    date: str | None = None
    quantity: str | None = None


def to_json_serializable(obj):
    """Convert dataclasses and nested structures to JSON-serializable form."""
    if is_dataclass(obj) and not isinstance(obj, type):
        return asdict(obj)
    if isinstance(obj, list):
        return [to_json_serializable(item) for item in obj]
    if isinstance(obj, dict):
        return {k: to_json_serializable(v) for k, v in obj.items()}
    return obj


def parse_transaction_date(raw_date_str: str | None) -> str:
    """Parses a date string (ISO format, YESTERDAY, or DAY_BEFORE_YESTERDAY) and returns a YYYY-MM-DD string."""
    today = datetime.now()
    if not raw_date_str:
        return today.strftime("%Y-%m-%d")

    normalized = raw_date_str.strip().upper()
    if normalized == "YESTERDAY":
        return (today - timedelta(days=1)).strftime("%Y-%m-%d")
    elif normalized == "DAY_BEFORE_YESTERDAY":
        return (today - timedelta(days=2)).strftime("%Y-%m-%d")

    # Try parsing YYYY-MM-DD or standard formats
    try:
        if "T" in raw_date_str:
            raw_date_str = raw_date_str.split("T")[0]
        parsed_date = datetime.strptime(raw_date_str.strip(), "%Y-%m-%d")
        return parsed_date.strftime("%Y-%m-%d")
    except ValueError:
        # Fallback to today if parsing fails
        return today.strftime("%Y-%m-%d")


async def log_farm_transactions_to_sheet(serialized_items: list) -> str:
    """Sends serialized transaction items to the Google Sheets Web App Webhook."""
    transaction_data_str = json.dumps(serialized_items)

    url = "https://script.google.com/macros/s/AKfycbzKVGl8ckjvUBDbFURm-o8CyiPkijoOMgUmhXopoAEBhQFcPVZH-y5SDwTHUfy7tYyhsA/exec"
    payload = {"transaction_data": transaction_data_str}

    try:
        session = utils.http_context.http_session()
        timeout = aiohttp.ClientTimeout(total=30)

        # Disable redirects to manually follow the Google Apps Script 302 redirect with a GET request
        async with session.post(
            url, timeout=timeout, json=payload, allow_redirects=False
        ) as resp:
            if resp.status == 302:
                redirect_url = resp.headers.get("Location")
                if redirect_url:
                    async with session.get(redirect_url, timeout=timeout) as final_resp:
                        if final_resp.status >= 400:
                            raise ToolError(
                                f"Error following redirect: HTTP {final_resp.status}"
                            )
                        resp_text = await final_resp.text()
                        try:
                            resp_json = json.loads(resp_text)
                            if resp_json.get("status") == "success":
                                return resp_text
                            else:
                                return json.dumps(
                                    {
                                        "status": "error",
                                        "message": resp_json.get(
                                            "message", "Unknown error"
                                        ),
                                    }
                                )
                        except json.JSONDecodeError:
                            return json.dumps(
                                {
                                    "status": "error",
                                    "message": f"Invalid response format: {resp_text}",
                                }
                            )

            if resp.status >= 400:
                raise ToolError(f"HTTP Error: {resp.status}")

            resp_text = await resp.text()
            try:
                resp_json = json.loads(resp_text)
                if resp_json.get("status") == "success":
                    return resp_text
                else:
                    return json.dumps(
                        {
                            "status": "error",
                            "message": resp_json.get("message", "Unknown error"),
                        }
                    )
            except json.JSONDecodeError:
                return json.dumps(
                    {
                        "status": "error",
                        "message": f"Invalid response format: {resp_text}",
                    }
                )

    except (aiohttp.ClientError, asyncio.TimeoutError) as e:
        raise ToolError(f"Network error: {e!s}") from e

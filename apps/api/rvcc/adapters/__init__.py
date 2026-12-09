"""Read-only clients for real equipment. They never change device settings.

Each client returns plain dicts and raises AdapterError with a human-readable message.
Modules turn the results into readings in the telemetry contract.
"""


class AdapterError(Exception):
    """A device could not be read. The message is shown to admins as module health."""


def normalize_url(address: str, default_scheme: str = "http") -> str:
    """Accept "10.100.0.254", "10.100.0.254/", "http://10.100.0.254/rpc"... -> "http://10.100.0.254"."""
    a = (address or "").strip().rstrip("/")
    if a and "://" not in a:
        a = f"{default_scheme}://{a}"
    if a.endswith("/rpc"):
        a = a[: -len("/rpc")]
    return a

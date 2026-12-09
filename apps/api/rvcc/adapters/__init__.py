"""Read-only clients for real equipment. They never change device settings.

Each client returns plain dicts and raises AdapterError with a human-readable message.
Modules turn the results into readings in the telemetry contract.
"""


class AdapterError(Exception):
    """A device could not be read. The message is shown to admins as module health."""

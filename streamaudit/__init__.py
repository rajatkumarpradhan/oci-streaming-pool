"""streamaudit - audit an OCI Streaming pool and its streams.

The audit reads a pool inventory as JSON: the pool endpoint type and each
stream's partitions, retention, recorded throughput and consumer lag. It
reports the settings that the service would reject, the ones that quietly lose
data, and the ones that only cost money. Nothing here calls the OCI API.
"""

__version__ = "1.0.0"

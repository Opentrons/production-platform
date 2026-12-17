"""Shared timing for aging device log collection (not browser cache polling)."""

LOG_SAMPLE_INTERVAL = 3 * 60
# Allow three missed collection windows before expiring a snapshot or identity.
SAMPLE_TTL = 3 * LOG_SAMPLE_INTERVAL
IDENTITY_INTERVAL = LOG_SAMPLE_INTERVAL
IDENTITY_TTL = SAMPLE_TTL
PROGRESS_TTL = SAMPLE_TTL
# Keep ownership across the entire wait so another API worker cannot resample.
LEASE_SECONDS = SAMPLE_TTL

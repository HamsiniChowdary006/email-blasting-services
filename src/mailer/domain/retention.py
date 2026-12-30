from datetime import datetime

AUDIT_LOG_RETENTION_MONTHS = 24


def audit_log_cutoff(now: datetime) -> datetime:
    try:
        return now.replace(year=now.year - AUDIT_LOG_RETENTION_MONTHS // 12)
    except ValueError:
        return now.replace(year=now.year - AUDIT_LOG_RETENTION_MONTHS // 12, day=28)

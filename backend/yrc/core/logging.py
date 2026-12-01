"""Keep request-query filenames/contact searches out of Uvicorn access logs."""

import logging


class AccessQueryFilter(logging.Filter):
    def filter(self, record):
        if isinstance(record.args, tuple) and len(record.args) == 5:
            client, method, target, version, status = record.args
            if isinstance(target, str):
                record.args = (client, method, target.partition("?")[0], version, status)
        return True


def protect_access_logs():
    logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(item, AccessQueryFilter) for item in logger.filters):
        logger.addFilter(AccessQueryFilter())

import logging
import time

from sqlalchemy.exc import SQLAlchemyError

from backend.job_worker import heartbeat, process_one

logger = logging.getLogger(__name__)


def main():
    while True:
        try:
            heartbeat()
            if not process_one():
                time.sleep(1)
        except SQLAlchemyError:
            logger.warning("Database unavailable. Retrying in five seconds.")
            time.sleep(5)


if __name__ == "__main__":
    main()

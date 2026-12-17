import logging

import uvicorn

from service.bootstrap import build_from_settings
from service.config import load_settings


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = load_settings()
    built = build_from_settings(settings)
    uvicorn.run(built.app, host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()

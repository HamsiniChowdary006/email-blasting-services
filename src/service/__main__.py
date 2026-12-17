import uvicorn

from service.bootstrap import build_from_settings
from service.config import load_settings


def main() -> None:
    settings = load_settings()
    built = build_from_settings(settings)
    uvicorn.run(built.app, host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()

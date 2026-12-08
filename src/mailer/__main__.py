from mailer.bootstrap import serve
from mailer.config import load_settings


def main() -> None:
    serve(load_settings())


if __name__ == "__main__":
    main()

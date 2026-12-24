"""Start the prototype: python -m app"""
import os

import uvicorn

from app.main import create_app

HOST = "127.0.0.1"  # this computer only (architecture D-11)


def main() -> None:
    uvicorn.run(create_app(), host=HOST, port=int(os.environ.get("PORT", "8000")))


if __name__ == "__main__":
    main()

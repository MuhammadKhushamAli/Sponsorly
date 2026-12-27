from dotenv import load_dotenv
from pathlib import Path
import os
from .server import app
import uvicorn

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

PORT: int = int(os.getenv("PORT", "10000"))


def main():
    try:
        uvicorn.run(app, port=PORT, host="0.0.0.0")
    except Exception as e:
        print(f"Exception occured: {e}")


if __name__ == "__main__":
    main()

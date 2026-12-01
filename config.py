import os
from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))


def _get_int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


DB_HOST = os.getenv("DB_HOST", "localhost").strip() or "localhost"
DB_PORT = _get_int_env("DB_PORT", 3306)
DB_USER = os.getenv("DB_USER", "root").strip() or "root"
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_NAME = os.getenv("DB_NAME", "viviendas_proyecto").strip() or "viviendas_proyecto"

SECRET_KEY = os.getenv("SECRET_KEY", "").strip() or "dev-local-rentify-cambia-en-env"
GEOAPIFY_PUBLIC_API_KEY = os.getenv("GEOAPIFY_PUBLIC_API_KEY", "").strip()
GEOAPIFY_SERVER_API_KEY = os.getenv("GEOAPIFY_SERVER_API_KEY", "").strip()

UPLOAD_SUBDIR = "uploads/inmuebles"
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads", "inmuebles")
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB

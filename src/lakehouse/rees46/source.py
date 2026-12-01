from src.lakehouse import REPO_ROOT

DEFAULT_SOURCE = REPO_ROOT / "data/REES46/2019-Oct.csv"
CSV_COLUMNS = [
    "event_time", "event_type", "product_id", "category_id", "category_code",
    "brand", "price", "user_id", "user_session",
]

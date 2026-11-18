
import csv
import time
from pathlib import Path
from pymongo import MongoClient

# Cau hinh
NUM_DRIVERS = 100000
BATCH_SIZE = 1000

PROJECT_DIR = Path(__file__).resolve().parent.parent
CSV_FILE = PROJECT_DIR / "datasets" / f"drivers_{NUM_DRIVERS}.csv"

client = MongoClient(
    "mongodb://localhost:27017/",
    serverSelectionTimeoutMS=5000
)

# Kiem tra ket noi
client.admin.command("ping")

db = client["delivery_benchmark"]
collection = db["drivers_100k"]

# Tranh ghi de du lieu cu
if collection.estimated_document_count() > 0:
    raise RuntimeError(
        "Collection drivers_100k da co du lieu. Dung lai de kiem tra."
    )

batch = []
total = 0

start_time = time.perf_counter()

with open(CSV_FILE, "r", encoding="utf-8", newline="") as file:
    reader = csv.DictReader(file)

    for row in reader:
        driver = {
            "_id": int(row["id"]),
            "status": row["status"],
            "location": {
                "type": "Point",
                "coordinates": [
                    float(row["longitude"]),
                    float(row["latitude"])
                ]
            }
        }

        batch.append(driver)

        if len(batch) == BATCH_SIZE:
            collection.insert_many(batch)
            total += len(batch)
            batch = []

            if total % 10000 == 0:
                print(f"Da nhap {total} tai xe...")

    # Nhap lo cuoi neu chua du 1000
    if batch:
        collection.insert_many(batch)
        total += len(batch)

elapsed = time.perf_counter() - start_time

print(f"\nTong so tai xe da nhap: {total}")
print(f"So document trong MongoDB: {collection.count_documents({})}")
print(f"Thoi gian nhap: {elapsed:.3f} giay")

client.close()

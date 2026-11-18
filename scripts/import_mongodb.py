
import csv
from pathlib import Path
from pymongo import MongoClient

# Ket noi MongoDB trong Docker
client = MongoClient("mongodb://localhost:27017/")

# Chon database va collection thu nghiem
db = client["delivery_benchmark"]
collection = db["drivers_test"]

# Duong dan file CSV
PROJECT_DIR = Path(__file__).resolve().parent.parent
CSV_FILE = PROJECT_DIR / "datasets" / "drivers_10.csv"

# Doc CSV va chuyen thanh document GeoJSON
drivers = []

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

        drivers.append(driver)

# Chi dung collection rieng cho thu nghiem
# Xoa du lieu cu trong collection test de tranh trung ID
collection.delete_many({})

# Them 10 tai xe
result = collection.insert_many(drivers)

print(f"Da nhap {len(result.inserted_ids)} tai xe.")
print(f"So document: {collection.count_documents({})}")

client.close()

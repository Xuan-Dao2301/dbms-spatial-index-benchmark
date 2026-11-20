
import time
from statistics import median
from pymongo import MongoClient

client = MongoClient("mongodb://localhost:27017/")
client.admin.command("ping")

collection = client["delivery_benchmark"]["drivers_100k"]

CUSTOMER_LOCATION = {
    "type": "Point",
    "coordinates": [105.84, 21.03]
}

pipeline = [
    {
        "$geoNear": {
            "near": CUSTOMER_LOCATION,
            "key": "location",
            "distanceField": "distance_m",
            "spherical": True
        }
    },
    {"$limit": 10}
]

# Chay thu 5 lan de lam nong
for _ in range(5):
    list(collection.aggregate(pipeline))

# Do 20 lan
times_ms = []

for i in range(20):
    start = time.perf_counter()

    results = list(collection.aggregate(pipeline))

    elapsed_ms = (time.perf_counter() - start) * 1000
    times_ms.append(elapsed_ms)

    print(
        f"Lan {i + 1:02d}: "
        f"{elapsed_ms:.3f} ms - "
        f"{len(results)} tai xe"
    )

print("\nKET QUA BENCHMARK KNN - 100K")
print(f"So lan do: {len(times_ms)}")
print(f"Trung vi: {median(times_ms):.3f} ms")
print(f"Nho nhat: {min(times_ms):.3f} ms")
print(f"Lon nhat: {max(times_ms):.3f} ms")

client.close()

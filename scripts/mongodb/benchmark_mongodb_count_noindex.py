
import time
import math
from statistics import median
from pymongo import MongoClient

client = MongoClient("mongodb://localhost:27017/")
client.admin.command("ping")

collection = client["delivery_benchmark"]["drivers_100k_noindex"]

LON0 = math.radians(105.84)
LAT0 = math.radians(21.03)
EARTH_RADIUS = 6378100

# Tinh khoang cach hinh cau cho tung tai xe
distance_expr = {
    "$let": {
        "vars": {
            "lon": {
                "$degreesToRadians": {
                    "$arrayElemAt": ["$location.coordinates", 0]
                }
            },
            "lat": {
                "$degreesToRadians": {
                    "$arrayElemAt": ["$location.coordinates", 1]
                }
            }
        },
        "in": {
            "$multiply": [
                EARTH_RADIUS,
                {
                    "$acos": {
                        "$max": [
                            -1,
                            {
                                "$min": [
                                    1,
                                    {
                                        "$add": [
                                            {
                                                "$multiply": [
                                                    {"$sin": "$$lat"},
                                                    math.sin(LAT0)
                                                ]
                                            },
                                            {
                                                "$multiply": [
                                                    {"$cos": "$$lat"},
                                                    math.cos(LAT0),
                                                    {
                                                        "$cos": {
                                                            "$subtract": [
                                                                "$$lon", LON0
                                                            ]
                                                        }
                                                    }
                                                ]
                                            }
                                        ]
                                    }
                                ]
                            }
                        ]
                    }
                }
            ]
        }
    }
}

pipeline = [
    {"$addFields": {"distance_m": distance_expr}},
    {"$match": {"distance_m": {"$lte": 2000}}},
    {"$count": "total_drivers"}
]

# Chay thu 5 lan
for _ in range(5):
    list(collection.aggregate(pipeline))

# Do 20 lan
times_ms = []

for i in range(20):
    start = time.perf_counter()

    results = list(collection.aggregate(pipeline))

    elapsed_ms = (time.perf_counter() - start) * 1000
    times_ms.append(elapsed_ms)

    total = results[0]["total_drivers"] if results else 0

    print(
        f"Lan {i + 1:02d}: "
        f"{elapsed_ms:.3f} ms - "
        f"{total} tai xe"
    )

    if total != 2687:
        raise ValueError(f"So tai xe khong khop: {total}")

print("\nKET QUA BENCHMARK COUNT 2KM WITHOUT INDEX - 100K")
print(f"So lan do: {len(times_ms)}")
print(f"Trung vi: {median(times_ms):.3f} ms")
print(f"Nho nhat: {min(times_ms):.3f} ms")
print(f"Lon nhat: {max(times_ms):.3f} ms")

client.close()

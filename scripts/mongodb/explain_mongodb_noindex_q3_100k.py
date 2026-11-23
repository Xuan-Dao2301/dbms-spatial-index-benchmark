
import time
import math
from statistics import median
from pymongo import MongoClient

client = MongoClient("mongodb://localhost:27017/")
client.admin.command("ping")

collection = client["delivery_benchmark"]["drivers_100k_noindex"]

LON0 = math.radians(105.84)
LAT0 = math.radians(21.03)

pipeline = [
    {"$match": {"status": "available"}},
    {
        "$addFields": {
            "distance_m": {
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
                            6378100,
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
        }
    },
    {"$match": {"distance_m": {"$lte": 2000}}},
    {"$sort": {"distance_m": 1}},
    {"$limit": 10}
]

# EXPLAIN Q3 WITHOUT INDEX - 100K
explain = collection.database.command({
    "explain": {
        "aggregate": collection.name,
        "pipeline": pipeline,
        "cursor": {}
    },
    "verbosity": "executionStats"
})

cursor_stage = next(
    (stage["$cursor"] for stage in explain.get("stages", [])
     if "$cursor" in stage),
    None
)

if cursor_stage:
    stats = cursor_stage["executionStats"]
    planner = cursor_stage["queryPlanner"]
else:
    stats = explain.get("executionStats", {})
    planner = explain.get("queryPlanner", {})

print("\nEXPLAIN Q3 WITHOUT INDEX - 100K")
print("Total Keys Examined:", stats.get("totalKeysExamined"))
print("Total Docs Examined:", stats.get("totalDocsExamined"))
print("Cursor Execution Time:", stats.get("executionTimeMillis"))
print("Winning Plan:", planner.get("winningPlan"))

for stage in explain.get("stages", []):
    print(
        "Pipeline Stage:",
        list(stage.keys())[0],
        "Time Estimate:",
        stage.get("executionTimeMillisEstimate")
    )

client.close()
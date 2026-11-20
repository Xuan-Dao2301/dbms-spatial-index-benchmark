
import csv
import random
import sys
from pathlib import Path

# So tai xe lay tu tham so dong lenh
NUM_DRIVERS = int(sys.argv[1])

# Moi lan chay deu bat dau tu cung seed
random.seed(2026)

CENTER_LON = 105.84
CENTER_LAT = 21.03

PROJECT_DIR = Path(__file__).resolve().parent.parent[2]
OUTPUT_FILE = (
    PROJECT_DIR / "datasets" /
    f"drivers_{NUM_DRIVERS}.csv"
)

with open(OUTPUT_FILE, "w", newline="", encoding="utf-8") as file:
    writer = csv.writer(file)
    writer.writerow(["id", "status", "longitude", "latitude"])

    for driver_id in range(1, NUM_DRIVERS + 1):
        longitude = CENTER_LON + random.uniform(-0.1, 0.1)
        latitude = CENTER_LAT + random.uniform(-0.1, 0.1)

        status = (
            "available"
            if random.random() < 0.7
            else "busy"
        )

        writer.writerow([
            driver_id,
            status,
            round(longitude, 6),
            round(latitude, 6)
        ])

print(f"Da tao {NUM_DRIVERS} tai xe.")
print(f"File: {OUTPUT_FILE}")

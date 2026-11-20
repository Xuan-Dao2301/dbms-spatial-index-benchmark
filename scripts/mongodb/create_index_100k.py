
import time
from pymongo import MongoClient

client = MongoClient("mongodb://localhost:27017/")
client.admin.command("ping")

collection = client["delivery_benchmark"]["drivers_100k"]

# Kiem tra de khong do lai mot index da ton tai
index_names = [idx["name"] for idx in collection.list_indexes()]

if "location_2dsphere" in index_names:
    raise RuntimeError("Index da ton tai. Khong tao lai.")

print("Bat dau tao chi muc 2dsphere...")

start = time.perf_counter()

index_name = collection.create_index(
    [("location", "2dsphere")]
)

elapsed = time.perf_counter() - start

print(f"Ten chi muc: {index_name}")
print(f"Thoi gian tao chi muc: {elapsed:.3f} giay")

print("Danh sach chi muc:")
for index in collection.list_indexes():
    print(index["name"], index["key"])

client.close()

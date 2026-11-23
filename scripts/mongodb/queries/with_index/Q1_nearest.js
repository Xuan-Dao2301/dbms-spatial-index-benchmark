// Q1: Tim 10 tai xe gan khach hang nhat
// Dataset: 100,000 tai xe

const database = db.getSiblingDB("delivery_benchmark");

// Chon bo du lieu: "drivers_100k" hoac "drivers_1m"
const collectionName = "drivers_1m";

const result = database.getCollection(collectionName).aggregate([
  {
    $geoNear: {
      near: {
        type: "Point",
        coordinates: [105.84, 21.03]
      },
      distanceField: "distance",
      spherical: true
    }
  },
  {
    $limit: 10
  }
]).toArray();

printjson(result);
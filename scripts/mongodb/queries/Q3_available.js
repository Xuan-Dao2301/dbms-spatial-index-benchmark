// Q3: Tim 10 tai xe available gan nhat trong ban kinh 2 km
// Dataset: 100,000 tai xe

const database = db.getSiblingDB("delivery_benchmark");

const result = database.drivers_100k.aggregate([
  {
    $geoNear: {
      near: {
        type: "Point",
        coordinates: [105.84, 21.03]
      },
      distanceField: "distance",
      maxDistance: 2000,
      spherical: true
    }
  },
  {
    $match: {
      status: "available"
    }
  },
  {
    $limit: 10
  }
]).toArray();

printjson(result);
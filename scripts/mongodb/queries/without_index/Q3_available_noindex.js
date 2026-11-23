
const database = db.getSiblingDB("delivery_benchmark");

// Doi thanh "drivers_1m_noindex" neu muon thu tren 1M
const collectionName = "drivers_100k_noindex";

const lon0 = 105.84 * Math.PI / 180;
const lat0 = 21.03 * Math.PI / 180;

const pipeline = [
  { $match: { status: "available" } },
  {
    $addFields: {
      distance_m: {
        $let: {
          vars: {
            lon: {
              $degreesToRadians: {
                $arrayElemAt: ["$location.coordinates", 0]
              }
            },
            lat: {
              $degreesToRadians: {
                $arrayElemAt: ["$location.coordinates", 1]
              }
            }
          },
          in: {
            $multiply: [
              6378100,
              {
                $acos: {
                  $max: [
                    -1,
                    {
                      $min: [
                        1,
                        {
                          $add: [
                            {
                              $multiply: [
                                { $sin: "$$lat" },
                                Math.sin(lat0)
                              ]
                            },
                            {
                              $multiply: [
                                { $cos: "$$lat" },
                                Math.cos(lat0),
                                {
                                  $cos: {
                                    $subtract: ["$$lon", lon0]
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
  { $match: { distance_m: { $lte: 2000 } } },
  { $sort: { distance_m: 1, _id: 1 } },
  { $limit: 10 },
  { $project: { _id: 1, status: 1, distance_m: 1 } }
];

printjson(
  database.getCollection(collectionName)
    .aggregate(pipeline)
    .toArray()
);

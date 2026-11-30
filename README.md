# Spatial Index Benchmark: PostgreSQL/PostGIS vs MongoDB

## 1. Giới thiệu đề tài

**Nghiên cứu chỉ mục không gian GiST trong PostgreSQL/PostGIS cho bài toán tìm tài xế gần nhất và so sánh với chỉ mục 2dsphere của MongoDB.**

Đề tài nghiên cứu khả năng tối ưu truy vấn không gian thông qua chỉ mục GiST trong PostgreSQL/PostGIS, đồng thời thực hiện so sánh với chỉ mục 2dsphere trong MongoDB trên cùng bộ dữ liệu tài xế giả lập.

### Thông tin nhóm

- Học phần: Hệ quản trị cơ sở dữ liệu – INT3201 1
- Nhóm: 20
- Giảng viên: Nguyễn Thị Cẩm Vân

| Thành viên | Mã sinh viên | Phân công |
|---|---|---|
| Đặng Xuân Đào | 24020059 | MongoDB |
| Phạm Chí Dũng | 24020093 | PostgreSQL/PostGIS |

## 2. Mục tiêu nghiên cứu

- Tìm hiểu cơ chế hoạt động của chỉ mục không gian GiST và 2dsphere.
- Đánh giá hiệu năng truy vấn khi có và không có chỉ mục không gian.
- Phân tích kế hoạch thực thi thông qua cơ chế Explain.
- Đánh giá khả năng mở rộng khi kích thước dữ liệu tăng.
- Kiểm chứng tính nhất quán của kết quả truy vấn giữa hai hệ quản trị cơ sở dữ liệu.

## 3. Công nghệ sử dụng

| Công nghệ | Phiên bản thực nghiệm |
|---|---|
| PostgreSQL | 18.7 |
| PostGIS | 3.7.0 |
| MongoDB | 8.0.38 |
| Python | 3.14.0 |
| psycopg2-binary | 2.9.13 |
| PyMongo | 4.20.0 |
| Docker | Môi trường triển khai DBMS |

## 4. Cấu trúc repository

- `datasets/`
  - `drivers_100000.csv`
  - `drivers_1000000.csv`
- `scripts/`
  - `common/`
    - `generate_drivers.py`
  - `postgresql/`
    - `benchmark.py`
  - `mongodb/`
    - `benchmark.py`
- `results/`
  - `postgresql_final/`
    - `with_index/`
    - `without_index/`
    - Các file metadata, verification và indexes.
  - `mongodb_final/`
    - `with_index/`
    - `without_index/`
    - Các file metadata và verification.
- `.gitignore`
- `README.md`

### Mã nguồn

| File | Chức năng |
|---|---|
| `scripts/common/generate_drivers.py` | Sinh dữ liệu tài xế giả lập |
| `scripts/postgresql/benchmark.py` | Chuẩn bị dữ liệu, quản lý GiST, đo hiệu năng và kiểm chứng PostgreSQL |
| `scripts/mongodb/benchmark.py` | Chuẩn bị dữ liệu, kiểm tra 2dsphere, đo hiệu năng và đối chiếu với PostgreSQL |

## 5. Bộ dữ liệu thực nghiệm

Hai hệ quản trị sử dụng chung hai tập dữ liệu:

- 100.000 tài xế.
- 1.000.000 tài xế.

Mỗi bản ghi gồm:

| Thuộc tính | Ý nghĩa |
|---|---|
| `id` | Mã định danh tài xế |
| `status` | Trạng thái available hoặc busy |
| `longitude` | Kinh độ |
| `latitude` | Vĩ độ |

### Tham số sinh dữ liệu

| Tham số | Giá trị |
|---|---|
| Random seed | 2026 |
| Kinh độ trung tâm | 105.84 |
| Vĩ độ trung tâm | 21.03 |
| Phạm vi sinh tọa độ | ±0.1 độ |
| Xác suất available | 70% |
| Xác suất busy | 30% |
| Độ chính xác tọa độ | 6 chữ số thập phân |

PostgreSQL lưu vị trí bằng kiểu `GEOGRAPHY(Point, 4326)`, trong khi MongoDB sử dụng GeoJSON Point.

## 6. Các truy vấn thực nghiệm

| Truy vấn | Mô tả |
|---|---|
| Q1 | Tìm 10 tài xế gần nhất với điểm tham chiếu |
| Q2 | Đếm số tài xế trong bán kính tìm kiếm |
| Q3 | Tìm tối đa 10 tài xế khả dụng gần nhất trong bán kính tìm kiếm |

### Phương pháp thực hiện

| Truy vấn | PostgreSQL/PostGIS | MongoDB không index | MongoDB có index |
|---|---|---|---|
| Q1 | Toán tử khoảng cách `<->` | Tính khoảng cách và sắp xếp | `$geoNear` |
| Q2 | `ST_DWithin` và `COUNT(*)` | `$geoWithin` và `$count` | `$geoWithin` và `$count` |
| Q3 | `ST_DWithin`, lọc trạng thái và KNN | Lọc trạng thái, tính khoảng cách, lọc bán kính và sắp xếp | `$geoNear` kết hợp điều kiện lọc |

Bán kính tìm kiếm mục tiêu là 2.000 m trong MongoDB. PostgreSQL tự động hiệu chỉnh bán kính để đảm bảo phạm vi góc tương đương do hai hệ quản trị sử dụng bán kính Trái Đất khác nhau khi tính khoảng cách trên mặt cầu.

## 7. Phương pháp thực nghiệm

### Cấu hình benchmark

| Tham số | Giá trị |
|---|---|
| Kích thước dữ liệu | 100K và 1M |
| Số truy vấn | 3 |
| Trạng thái chỉ mục | Có và không có chỉ mục không gian |
| Số lần warm-up | 5 |
| Số lần đo chính thức | 20 |
| Đơn vị thời gian | Millisecond (ms) |
| Chỉ số so sánh chính | Median |

Mỗi hệ quản trị có 12 cấu hình thực nghiệm, tương ứng với 240 mẫu đo thời gian chính thức.

### Quy trình thực nghiệm

1. Chuẩn bị dữ liệu và chỉ mục.
2. Kiểm tra tính toàn vẹn của dữ liệu.
3. Kiểm chứng kết quả truy vấn.
4. Thực hiện 5 lần warm-up.
5. Thực hiện 20 lần đo thời gian.
6. Tính toán các chỉ số thống kê.
7. Thu thập kế hoạch thực thi bằng Explain.
8. Kiểm chứng lại kết quả.
9. Xuất kết quả dưới dạng CSV và JSON.

Thời gian thực thi được đo bằng `time.perf_counter()` từ phía Python, bao gồm quá trình gửi truy vấn và nhận toàn bộ kết quả.

Các thao tác chuẩn bị dữ liệu, tạo chỉ mục, Explain và kiểm chứng không được tính vào thời gian đo chính thức.

## 8. Hướng dẫn cài đặt và chạy

### 8.1. Clone repository

    git clone https://github.com/Xuan-Dao2301/dbms-spatial-index-benchmark.git
    cd dbms-spatial-index-benchmark

### 8.2. Cài đặt thư viện Python

    python -m pip install psycopg2-binary pymongo

### 8.3. Chuẩn bị dữ liệu

Hai file CSV đã được cung cấp trong thư mục `datasets/`, vì vậy không cần sinh lại dữ liệu khi thực hiện benchmark.

Nếu muốn tạo lại dữ liệu:

    python scripts/common/generate_drivers.py 100000
    python scripts/common/generate_drivers.py 1000000

Lưu ý: Các lệnh trên sẽ ghi đè file CSV tương ứng nếu đã tồn tại.

### 8.4. Khởi tạo PostgreSQL/PostGIS

Nếu chưa có container PostgreSQL:

    docker run -d --name postgis-driver -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=driver_db -p 127.0.0.1:5432:5432 -v postgis-data:/var/lib/postgresql postgis/postgis:18-3.7

Nếu container đã tồn tại:

    docker start postgis-driver

Kiểm tra kết nối:

    docker exec postgis-driver pg_isready -U postgres -d driver_db

### 8.5. Chạy benchmark PostgreSQL

    python scripts/postgresql/benchmark.py

Chương trình tự động:

- Kích hoạt PostGIS.
- Tạo bảng và import CSV nếu bảng chưa tồn tại.
- Kiểm tra dữ liệu.
- Tạo và xóa chỉ mục GiST theo từng chế độ.
- Thực hiện benchmark Q1, Q2, Q3.
- Thu thập Explain.
- Kiểm chứng và lưu kết quả.

Kết quả mới được lưu tại:

`results/postgresql_final/<timestamp>/`

### 8.6. Khởi tạo MongoDB

Dừng PostgreSQL trước khi thực nghiệm MongoDB để hạn chế cạnh tranh tài nguyên:

    docker stop postgis-driver

Nếu chưa có container MongoDB:

    docker volume create mongodb-benchmark-data
    docker run -d --name dbms-mongo -p 127.0.0.1:27017:27017 -v mongodb-benchmark-data:/data/db mongodb/mongodb-community-server:8.0-ubi8

Nếu container đã tồn tại và đường dẫn lưu trữ dữ liệu vẫn hợp lệ:

    docker start dbms-mongo

### 8.7. Chạy benchmark MongoDB

    python scripts/mongodb/benchmark.py --prepare --postgres-results "results/postgresql_final/<timestamp>"

Thay `<timestamp>` bằng tên thư mục kết quả được tạo khi chạy PostgreSQL.

Tham số `--prepare` cho phép chương trình tự động import dữ liệu và tạo những collection còn thiếu. Các collection đã tồn tại không bị xóa hoặc ghi đè.

MongoDB sử dụng bốn collection:

| Collection | Chỉ mục không gian |
|---|---|
| `drivers_100k_noindex` | Không |
| `drivers_1m_noindex` | Không |
| `drivers_100k` | 2dsphere |
| `drivers_1m` | 2dsphere |

Kết quả mới được lưu tại:

`results/mongodb_final/<timestamp>/`

## 9. Ý nghĩa các file kết quả

Repository lưu 51 file kết quả thực nghiệm chính thức, gồm 27 file PostgreSQL và 24 file MongoDB.

| File | Nội dung |
|---|---|
| `timings.csv` | Thời gian thực thi của từng lần đo |
| `summary.csv` | Median, Mean, Min, Max, IQR và P95 |
| `explain_*.json` | Output chi tiết của cơ chế Explain |
| `explain_100k.csv` | Tổng hợp thông số Explain trên tập 100K |
| `explain_1m.csv` | Tổng hợp thông số Explain trên tập 1M |
| `verification_without_index.json` | Kết quả truy vấn khi không có chỉ mục |
| `verification_with_index.json` | Kết quả truy vấn khi có chỉ mục |
| `verification_summary.json` | Kết quả đối chiếu tính nhất quán |
| `metadata.json` | Thông tin môi trường, cấu hình và nguồn gốc thực nghiệm |

Riêng PostgreSQL có thêm:

| File | Nội dung |
|---|---|
| `indexes_without_index.json` | Trạng thái chỉ mục khi không có GiST |
| `indexes_with_index.json` | Trạng thái chỉ mục khi có GiST |
| `indexes_final.json` | Trạng thái chỉ mục sau thực nghiệm |

## 10. Kết quả thực nghiệm

### PostgreSQL/PostGIS

Thời gian trung vị, đơn vị ms:

| Dữ liệu | Truy vấn | Không GiST | Có GiST | Tăng tốc |
|---|---|---:|---:|---:|
| 100K | Q1 | 52.329 | 1.082 | 48.35x |
| 100K | Q2 | 124.516 | 31.878 | 3.91x |
| 100K | Q3 | 94.093 | 31.866 | 2.95x |
| 1M | Q1 | 300.723 | 0.957 | 314.20x |
| 1M | Q2 | 293.521 | 60.777 | 4.83x |
| 1M | Q3 | 306.838 | 1.633 | 187.87x |

### MongoDB

Thời gian trung vị, đơn vị ms:

| Dữ liệu | Truy vấn | Không 2dsphere | Có 2dsphere | Tăng tốc |
|---|---|---:|---:|---:|
| 100K | Q1 | 253.381 | 2.148 | 117.97x |
| 100K | Q2 | 102.272 | 12.237 | 8.36x |
| 100K | Q3 | 214.934 | 2.292 | 93.78x |
| 1M | Q1 | 2629.125 | 3.041 | 864.70x |
| 1M | Q2 | 1072.280 | 126.566 | 8.47x |
| 1M | Q3 | 1984.234 | 3.219 | 616.48x |

## 11. Kiểm chứng kết quả

Thực nghiệm kiểm chứng:

- Tính nhất quán giữa chế độ có và không có chỉ mục trong PostgreSQL.
- Tính nhất quán giữa chế độ có và không có chỉ mục trong MongoDB.
- Tính nhất quán giữa PostgreSQL và MongoDB.

Q1 và Q3 được kiểm chứng bằng danh sách ID tài xế theo thứ tự trả về. Q2 được kiểm chứng bằng số lượng và toàn bộ danh sách ID tài xế thỏa mãn điều kiện.

Tất cả phép đối chiếu trong bộ kết quả thực nghiệm chính thức đều đạt.

## 12. Kết luận

Kết quả thực nghiệm cho thấy cả GiST và 2dsphere đều giúp cải thiện đáng kể hiệu năng truy vấn không gian.

PostgreSQL/PostGIS có thời gian thực thi thấp hơn MongoDB trong 4/6 cấu hình có chỉ mục, trong khi MongoDB đạt hệ số tăng tốc cao hơn so với chế độ không có chỉ mục trong cả 6 cấu hình.

Hiệu quả của chỉ mục phụ thuộc vào loại truy vấn, kích thước dữ liệu, phương pháp thực thi và môi trường thực nghiệm. Các kết quả không nhằm khẳng định một hệ quản trị luôn vượt trội hơn hệ quản trị còn lại.

# Kế hoạch: cobol-bank-modernization

Hiện đại hóa hệ thống batch COBOL của dự án 1 (`cobol-bank-batch`) **mà không làm sai một con số**.
Đây là **dự án 2/2** trong bộ portfolio.

## 1. Mục tiêu

- Đọc được dữ liệu legacy: phân tích copybook, giải mã fixed-width, COMP-3, EBCDIC.
- Mở hệ thống cũ ra bên ngoài qua REST API, trong khi COBOL vẫn là hệ thống gốc (system of record).
- Viết lại một module (INTCALC) bằng Java và **chứng minh** cho ra kết quả giống hệt bằng chạy song song (parallel run).
- Đóng gói và chạy toàn bộ trên Kubernetes: chạy trên máy bằng k3d, sau đó thử trên OpenShift.
- Thời gian dự kiến: **6–7 tuần**. Bắt đầu M1 ngay (copybook đã cố định); M4 trở đi cần dự án 1 xong M4 (INTCALC).

**Câu chuyện cho CV:** "Hiện đại hóa hệ thống batch COBOL: công cụ đọc copybook, REST API bọc logic COBOL, viết lại module tính lãi bằng Java và chứng minh tương đương từng byte trên hàng chục nghìn bản ghi, triển khai batch dạng Kubernetes Job bằng Helm."

## 2. Kiến trúc mục tiêu

```
                 ┌──────────────── Kubernetes (k3d / OpenShift) ─────────────────┐
                 │                                                               │
 client ──HTTP──►│ API (FastAPI) ──ctypes──► COBOL module VALIDTXN (libcob)      │
                 │     │   ▲                                                     │
                 │     │   └── đọc ── Postgres (read model, nạp lại mỗi đêm)     │
                 │     └── ghi giao dịch mới ──► pending_txn ──export──► TXNIN    │
                 │                                                               │
                 │ CronJob EODBATCH: COBOL batch (dự án 1) ── PVC: data/, work/   │
                 │     └── sau batch: unload master ─► nạp Postgres              │
                 │                                                               │
                 │ parallel-run Job: INTCALC (COBOL) ⇄ InterestCalculator (Java)  │
                 └───────────────────────────────────────────────────────────────┘
```

Nguyên tắc: **COBOL vẫn là nguồn dữ liệu gốc.** Postgres chỉ là bản đọc (read model). Giao dịch mới từ API được xếp hàng và đưa vào batch đêm, giống cách ngân hàng thật làm theo mô hình strangler (thay dần từng phần).

## 3. Công nghệ

| Phần | Lựa chọn |
|------|----------|
| Copybook parser, API, parallel-run | Python 3.12+, FastAPI, pytest, Hypothesis |
| Cơ sở dữ liệu | PostgreSQL 17 |
| Viết lại module | Java 21, Maven, JUnit 5, `BigDecimal` với `RoundingMode.HALF_EVEN` |
| Container | Docker, Docker Compose (chạy trên máy) |
| Triển khai | Kubernetes: k3d trên máy, Helm chart, thử trên OpenShift Developer Sandbox |
| Giám sát | Prometheus, Grafana |
| CI | GitHub Actions |

## 4. Các mốc (milestones)

### M0. Khung dự án (đã xong)
Cấu trúc thư mục, Python package, Helm chart rỗng, CI.

### M1. Copybook parser (tuần 1–2)
- Phân tích copybook của dự án 1 thành danh sách field: tên, level, offset, độ dài, kiểu.
- Hỗ trợ: `PIC X`, `PIC 9`, `S`, `V`, `COMP-3`, `SIGN LEADING SEPARATE`, `REDEFINES`, `OCCURS`, `FILLER`, level 88.
- Giải mã bản ghi thành `dict` với `Decimal`. Hỗ trợ cả ASCII và EBCDIC (code page 037).
- CLI: `bankmod copybook show ACCTREC.cpy`, `bankmod convert --copybook ... --in ... --out x.jsonl`.
- **Xong khi:** độ dài tính ra khớp với chú thích trong copybook (ACCTIN 77, ACCTREC 75, TXNREC 53, REJREC 97); test giải mã COMP-3 cho số âm, số 0, số lớn nhất.

### M2. Di chuyển dữ liệu sang Postgres (tuần 2)
- Thêm chương trình COBOL `ACCTUNLD` (trong `cobol/`): đọc master indexed, ghi ra file tuần tự độ dài cố định. Đây là cách làm thật trên mainframe: unload VSAM trước khi chuyển dữ liệu.
- Sinh schema SQL từ copybook, nạp dữ liệu, rồi **đối soát**: số bản ghi và tổng số dư phải khớp.
- **Xong khi:** `bankmod migrate` chạy lại nhiều lần vẫn cho cùng kết quả, và lệnh đối soát báo khớp.

### M3. REST API (tuần 3)
- `GET /accounts/{id}`, `GET /branches/{code}/accounts`: đọc từ Postgres.
- `POST /transactions`: kiểm tra bằng **chính logic COBOL**. Dùng chương trình con `VALIDTXN` của dự án 1 (chứa quy tắc R001–R005, TXNVALID cũng gọi nó), build thành shared library (`cobc -m`), gọi từ Python qua `ctypes`. Giao dịch hợp lệ vào bảng `pending_txn`, mỗi đêm export ra file TXNIN.
- OpenAPI docs, test API bằng pytest.
- **Xong khi:** cùng một giao dịch lỗi bị từ chối với cùng mã lý do ở API và ở batch.

### M4. Viết lại INTCALC bằng Java (tuần 4)
- Maven project trong `rewrite-java/`: đọc file unload (tự giải mã COMP-3), tính lãi theo mục 3.3 trong PLAN của dự án 1, ghi kết quả cùng định dạng.
- Dùng `BigDecimal`, không bao giờ dùng `double`.
- **Xong khi:** JUnit test cho các trường hợp làm tròn đúng .5, số dư âm, số 0, tài khoản không phải tiết kiệm.

### M5. Parallel run: chứng minh tương đương (tuần 4–5)
- Bộ chạy (`src/bankmod/parallel_run/`) sinh dữ liệu, chạy INTCALC COBOL và bản Java trên cùng đầu vào, so sánh từng byte, báo cáo chỗ khác nhau theo từng field (dùng copybook parser).
- Dùng Hypothesis để sinh trường hợp biên. Chạy ít nhất 50.000 tài khoản.
- Cố tình gây lỗi một lần (ví dụ đổi sang `HALF_UP`) và ghi lại việc bộ so sánh bắt được lỗi.
- **Xong khi:** CI chạy parallel run trên mỗi commit, kết quả 0 khác biệt.

### M6. Container (tuần 5)
- Image cho: COBOL batch (chỉ cần runtime libcob), API, Java. Multi-stage build, chạy bằng user không phải root.
- `docker compose up` dựng toàn bộ trên máy.

### M7. Kubernetes với Helm (tuần 5–6)
- Cụm k3d trên máy.
- Helm chart `deploy/helm/cobol-bank/`:
  - CronJob EODBATCH, chạy `run-eod.sh` của dự án 1.
  - PersistentVolumeClaim cho `data/` và `work/`.
  - API: Deployment, Service, Ingress.
  - Postgres: StatefulSet.
  - Cấu hình qua ConfigMap, mật khẩu qua Secret.
  - Job parallel-run.
- Tài liệu so sánh JCL với Kubernetes: JOB ↔ Job, DD ↔ volume và env, COND ↔ cách xử lý exit code, scheduler ↔ CronJob.
- Nâng cao (nếu còn thời gian): mỗi step một pod bằng Argo Workflows, điều kiện chạy giống `COND`.
- **Xong khi:** `helm install` trên cụm k3d mới chạy được job và gọi được API.

### M8. OpenShift (tuần 6)
- Triển khai chart lên OpenShift Developer Sandbox. Kiểm tra lại điều kiện sử dụng trước khi bắt đầu.
- Xử lý khác biệt: container chạy với UID ngẫu nhiên (SCC), dùng Route thay cho Ingress.
- Ghi lại trong `docs/openshift-notes.md`.

### M9. Giám sát (tuần 6–7)
- API xuất metrics Prometheus. Batch đẩy thời gian chạy, số reject và RC của từng step.
- Một dashboard Grafana, kèm ảnh chụp trong README.

### M10. Hoàn thiện để đưa vào CV (tuần 7)
- Ghi các quyết định quan trọng thành ADR trong `docs/adr/`, ví dụ: vì sao COBOL vẫn là hệ thống gốc, vì sao chọn Kubernetes Job thay vì serverless cho batch.
- README có sơ đồ, demo trong 3 lệnh, kết quả parallel run.
- Viết một bài blog: "Viết lại COBOL mà không sai một xu".
- Gắn tag `v1.0`, chuyển repo sang public.

## 5. Ngoài phạm vi

- Tự động dịch toàn bộ COBOL sang Java bằng công cụ: dự án này chứng minh *cách kiểm chứng*, không phải dịch hàng loạt.
- Cloud có tính phí (AWS, Azure, GCP).

## 6. Liên kết với dự án 1

- Dự án 1 được gắn vào thư mục `legacy/` dưới dạng git submodule. Cập nhật bằng `git submodule update --remote legacy`.
- Copybook và quy tắc nghiệp vụ trong `legacy/docs/PLAN.md` là hợp đồng giữa hai dự án. Không sửa chúng ở đây; sửa ở dự án 1 rồi cập nhật submodule.
- `VALIDTXN` nằm ở dự án 1 vì batch và API phải dùng chung một bộ quy tắc. Chương trình COBOL chỉ phục vụ hiện đại hóa (như `ACCTUNLD`) nằm trong `cobol/` của dự án này.

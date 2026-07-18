# Smart Hospital MVP

Monorepo demo cho hackathon, gồm `frontend/` (React + Vite + TypeScript + shadcn/ui) và `backend/` (FastAPI + SQLite chuẩn). Toàn bộ dữ liệu là giả lập cho một cơ sở khám ngoại trú; không phải hệ thống y tế triển khai thực tế.

## Chạy local

Mở hai terminal từ thư mục gốc.

```powershell
cd backend
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Nếu chưa có virtual environment, tạo trước bằng `python -m venv .venv` trong `backend/`.

```powershell
cd frontend
npm install
npm run dev
```

Mở `http://127.0.0.1:5173`.

## Tài khoản demo

| Vai trò | Email | Mật khẩu |
| --- | --- | --- |
| Bệnh nhân | `patient@demo.local` | `demo123` |
| Bác sĩ | `doctor@demo.local` | `demo123` |
| Nhân viên y tế | `ops@demo.local` | `demo123` |

## Kiểm tra

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend\tests -q
```

```powershell
cd frontend
npm run lint
npm run build
```

Backend ghi event bất biến cho các mốc nghiệp vụ và tài khoản nhân viên y tế có thể xuất CSV từ màn hình **Dữ liệu**. Phạm vi AI ưu tiên tối ưu lộ trình khám (US2), sau đó gợi ý lịch hẹn (US1), và cuối cùng mới dự báo nhu cầu bệnh nhân/vật tư/thiết bị (US3).

## Train model US2 local

US2 v3 dự báo p50/p90 cho thời gian chờ, thời gian thực hiện và thời gian trả kết quả, sau đó tối ưu thứ tự các phòng cận lâm sàng. Nếu artifact thiếu hoặc không đạt gate, backend tự quay về heuristic hiện có.

```bash
backend/.venv/bin/pip install -r backend/requirements-ml.txt
PYTHONPATH=backend backend/.venv/bin/python -m ai.us2.simulator --output backend/ai_data/us2_candidates.csv
PYTHONPATH=backend backend/.venv/bin/python -m ai.us2.train --dataset backend/ai_data/us2_candidates.csv --output backend/ai/us2/artifacts/current
```

Chi tiết contract, model card và fallback nằm tại [`backend/ai/us2/README.md`](backend/ai/us2/README.md). Mô tả đầy đủ nghiệp vụ, kiến trúc, kiểm thử và giới hạn production nằm tại [`docs/US2_ROUTE_RECOMMENDER.md`](docs/US2_ROUTE_RECOMMENDER.md). Artifact synthetic chỉ phục vụ hackathon/offline research.

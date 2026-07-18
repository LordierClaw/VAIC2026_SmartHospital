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

## US2 AI runtime demo

Route recommendation cho các phòng cận lâm sàng có thể dùng artifact US2 đã được `ACCEPTED/PASSED`:

```powershell
python -m backend.ai_us2.cli run-all --config backend/ai_us2/configs/demo_4h.yaml --artifact-root artifacts/us2_research --reduced
$env:US2_AI_RUN_DIR = "artifacts/us2_research/<RUN_ID>"
```

Nếu `US2_AI_RUN_DIR` thiếu, manifest không accepted, hoặc `US2_AI_ENABLED=0`, backend tự quay về heuristic `queue_wait_min + travel_min` và trả `recommendation_source=heuristic_fallback`.

Release gate subgroup của US2 so sánh p90 completion proxy của policy model với current heuristic theo scenario, mobility và appointment source; không dùng raw label dispersion để tự reject một artifact tốt hơn baseline.

Backend ghi event bất biến cho các mốc nghiệp vụ và tài khoản nhân viên y tế có thể xuất CSV từ màn hình **Dữ liệu**. Phạm vi AI ưu tiên tối ưu lộ trình khám (US2), sau đó gợi ý lịch hẹn (US1), và cuối cùng mới dự báo nhu cầu bệnh nhân/vật tư/thiết bị (US3).

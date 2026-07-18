# Queue Attendance Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tự vào hàng chờ khi chọn phòng và bắt buộc xác nhận có mặt sau khi gọi, với tối đa hai lần gọi vắng.

**Architecture:** Tái sử dụng `care_tasks` và event log. Route selection gọi chung logic cấp số trong cùng transaction; `/start` xác nhận có mặt; endpoint `/miss` dùng event để đếm số lần vắng và đưa lại cuối hàng hoặc gỡ khỏi hàng.

**Tech Stack:** FastAPI, sqlite3, React, TypeScript, pytest.

## Global Constraints

- Không thêm bảng, cột hoặc dependency.
- Dịch vụ cùng phòng tiếp tục cập nhật theo nhóm.
- Sai vai trò hoặc trạng thái trả `403/409`.

---

### Task 1: Backend queue attendance

**Files:**
- Modify: `backend/tests/test_service_groups.py`
- Modify: `backend/app.py`

**Interfaces:**
- Consumes: `task_group`, `transition`, `destination_groups`.
- Produces: route-selection trả `queue_number`; `POST /api/care-tasks/{id}/start`; `POST /api/care-tasks/{id}/miss`.

- [ ] Thêm test tạo ca, chọn phòng và xác nhận các task cùng phòng nhận chung số ngay.
- [ ] Thêm test gọi số, `/start` chuyển cả nhóm sang `in_progress`.
- [ ] Thêm test `/miss`: lần một nhận số mới cuối hàng; lần hai trở về `queued` và xóa dữ liệu hàng chờ.
- [ ] Chạy `.\.venv\Scripts\python.exe -m pytest tests/test_service_groups.py -q` và xác nhận test mới fail vì route chưa tự xếp hàng và `/miss` chưa tồn tại.
- [ ] Viết một helper cấp số dùng chung cho route selection và arrive; mở rộng `/start`; thêm `/miss` với event `patient_missed_call`.
- [ ] Chạy lại test file và toàn bộ pytest, kỳ vọng tất cả pass.

### Task 2: Frontend attendance actions

**Files:**
- Modify: `frontend/src/App.tsx`

**Interfaces:**
- Consumes: route-selection response, `/start`, `/miss`.
- Produces: UI gọi số rồi hiển thị hai nút xác nhận có mặt/vắng; chỉ mở hồ sơ hoặc hoàn tất sau `/start`.

- [ ] Đổi hành động chọn phòng để refresh dashboard và hiển thị số chờ ngay.
- [ ] Doctor UI: sau gọi hiển thị `Bệnh nhân vào phòng` và `Vắng mặt`; chỉ mở hồ sơ khi `in_progress`.
- [ ] Ops UI: sau gọi hiển thị hai xác nhận; sau có mặt mới cho hoàn tất lượt.
- [ ] Chạy `npm run lint` và `npm run build`, kỳ vọng exit code 0.
- [ ] Test browser xuyên patient/doctor/ops, desktop/mobile và kiểm tra console không có error.


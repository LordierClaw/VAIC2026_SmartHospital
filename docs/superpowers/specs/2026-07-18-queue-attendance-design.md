# Queue attendance design

## Hành vi

- `POST /api/encounters/{id}/route-selection` vừa lưu phòng được chọn vừa đưa toàn bộ dịch vụ cùng phòng vào hàng chờ trong một transaction và trả số chờ chung.
- Sau khi gọi số, UI không cho thực hiện hoặc mở hồ sơ ngay. Bác sĩ/nhân viên phải chọn **Bệnh nhân vào phòng** hoặc **Vắng mặt**.
- **Bệnh nhân vào phòng** chuyển cả nhóm sang `in_progress`; sau đó bác sĩ mở hồ sơ hoặc nhân viên hoàn tất lượt.
- Lần vắng thứ nhất: giữ trạng thái `arrived`, xóa thời điểm gọi và cấp số mới ở cuối hàng.
- Lần vắng thứ hai: chuyển task về `queued`, xóa thông tin hàng chờ và gỡ khỏi hàng. Chỉ định không bị xóa nên bệnh nhân có thể chọn lại phòng để vào hàng sau.

## Dữ liệu và event

- Không thêm bảng/cột. Số lần vắng được đếm từ event bất biến `patient_missed_call` của task trong ca khám.
- Event vắng lưu số cũ, số mới nếu có, lần vắng và danh sách task cùng nhóm.
- Event `service_started` là xác nhận bệnh nhân đã vào phòng.

## Phân quyền và lỗi

- Bác sĩ phụ trách xác nhận có mặt/vắng mặt cho lượt khám; ops làm tương tự cho cận lâm sàng và nhà thuốc.
- Chỉ thao tác sau khi task đã được gọi; thao tác sai vai trò hoặc sai trạng thái trả `403/409`.
- Route selection chỉ nhận phòng còn dịch vụ `queued` của đúng bệnh nhân.

## Kiểm thử

- Chọn phòng tạo số chờ ngay cho mọi dịch vụ cùng phòng.
- Xác nhận có mặt chuyển cả nhóm sang `in_progress`.
- Vắng lần một cấp số cuối hàng; vắng lần hai gỡ khỏi hàng nhưng không xóa task.
- UI ba vai trò hiển thị đúng hai lựa chọn sau gọi số.


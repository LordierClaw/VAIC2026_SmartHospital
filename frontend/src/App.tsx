import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { Activity, Check, ClipboardList, Download, FlaskConical, HeartPulse, LogOut, MapPin, Pill, ReceiptText, Route, Stethoscope, UserRound, UsersRound } from 'lucide-react'
import { Toaster, toast } from 'sonner'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import './App.css'

const API = import.meta.env.VITE_API_URL ?? 'http://127.0.0.1:8000/api'
type Role = 'patient' | 'doctor' | 'ops'
type User = { id: number; email: string; role: Role; display_name: string; patient_id: number | null }
type Room = { id: number; code: string; name: string; department: string; building: string; floor: string; zone: string; instructions: string }
type Task = { id: number; encounter_id: number; kind: 'consultation' | 'followup' | 'lab' | 'pharmacy'; label: string; department: string; room_id: number; status: string; estimated_wait_min: number; instructions: string; room: Room; result_text?: string | null; dependencies: number[]; patient_name?: string; queue_number?: number | null; queue_ahead?: number; called_at?: string | null }
type DestinationGroup = { room_id: number; room: Room; tasks: Task[]; status: string; eligible?: boolean; eligibility_reason?: string | null; queue_number?: number | null; queue_ahead?: number; queue_wait_min: number; travel_min: number; score: number; predicted_wait_p50_min?: number; predicted_wait_p90_min?: number; predicted_service_p50_min?: number; predicted_service_p90_min?: number; predicted_result_tat_p50_min?: number; predicted_result_tat_p90_min?: number }
type Service = { code: string; name: string; department_code: string; avg_service_min: number; result_turnaround_min: number; preparation: string; room_id: number; room_name: string; floor: string; zone: string }
type EventLog = { id: number; timestamp: string; type: string; department?: string | null }
type RecordItem = { phase: string; symptoms: string; notes: string; diagnosis: string; doctor_name?: string }
type Prescription = { medication: string; instructions: string; revisit_date?: string | null }
type Encounter = { id: number; status: string; patient_name: string; checkin_at?: string | null; paid_at?: string | null; doctor_name?: string | null; tasks: Task[]; next_task?: Task | null; events?: EventLog[]; records?: RecordItem[]; prescriptions?: Prescription[]; destination_groups?: DestinationGroup[]; recommended_room_id?: number | null; recommended_route_room_ids?: number[]; selected_room_id?: number | null; predicted_completion_p50_min?: number; predicted_completion_p90_min?: number; recommendation_source?: 'model' | 'heuristic'; recommendation_reason_codes?: string[]; recommendation_fallback_reason?: string | null; recommendation_updated_at?: string; recommendation_reason?: string; model_version?: string }
type Suggestion = { scheduled_for: string; bookings: number; rank: number; label: string }
type OpsData = { encounters: Encounter[]; labs: Task[]; pharmacy: Task[]; doctors: Pick<User, 'id' | 'display_name'>[]; rooms: Room[] }

async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.body) headers.set('Content-Type', 'application/json')
  const response = await fetch(`${API}${path}`, { ...init, headers, credentials: 'include' })
  const payload = response.headers.get('content-type')?.includes('application/json') ? await response.json() : null
  if (!response.ok) throw new Error(payload?.detail ?? 'Không thể hoàn tất thao tác.')
  return payload as T
}

const eventLabel: Record<string, string> = { appointment_created: 'Đã đặt lịch khám', checked_in: 'Đã check-in tại viện', outpatient_fee_paid: 'Đã thanh toán phí khám', doctor_room_assigned: 'Đã được chỉ định phòng khám', patient_arrived_at_room: 'Đã đến phòng', queue_joined: 'Đã vào hàng chờ', patient_called: 'Đã được gọi vào phòng', patient_missed_call: 'Vắng khi được gọi', clinical_consultation_completed: 'Bác sĩ đã cập nhật bệnh án', lab_ordered: 'Đã có chỉ định cận lâm sàng', lab_result_ready: 'Kết quả đã sẵn sàng', care_task_ready: 'Bước tiếp theo đã sẵn sàng', prescription_issued: 'Đã kê đơn thuốc', medicine_dispensed: 'Đã nhận thuốc', checked_out: 'Đã rời viện', walk_in_registered: 'Đã đăng ký khám trực tiếp', service_started: 'Đã xác nhận vào phòng', service_performed: 'Đã thực hiện dịch vụ', service_completed: 'Dịch vụ đã hoàn tất', followup_created: 'Đã tạo lượt tái khám', route_selected: 'Đã chọn điểm đến' }
const statusLabel: Record<string, string> = { booked: 'Đã đặt', registered: 'Đã đăng ký', checked_in: 'Đã đến viện', assigned: 'Đã phân phòng', in_care: 'Đang khám', awaiting_pharmacy: 'Chờ lấy thuốc', completed: 'Hoàn tất', blocked: 'Chờ kết quả', queued: 'Chưa đến', arrived: 'Đang chờ', in_progress: 'Đang thực hiện', waiting_result: 'Chờ kết quả' }

function displayDate(value?: string | null) { return value ? new Intl.DateTimeFormat('vi-VN', { dateStyle: 'short', timeStyle: 'short' }).format(new Date(value)) : '—' }
function floorLabel(value: string) { return /^tầng\s/i.test(value) ? value : `tầng ${value}` }
function zoneLabel(value: string) { return /^khu\s/i.test(value) ? value : `khu ${value}` }
function locationLabel(room: Pick<Room, 'building' | 'floor' | 'zone'>) { return `${room.building} · ${floorLabel(room.floor)} · ${zoneLabel(room.zone)}` }
function Status({ value }: { value: string }) { return <Badge className={value === 'completed' ? 'bg-emerald-100 text-emerald-800' : value === 'blocked' || value === 'waiting_result' ? 'bg-amber-100 text-amber-800' : 'bg-cyan-100 text-cyan-800'}>{statusLabel[value] ?? value}</Badge> }
function serviceGroupName(code: string) { return code === 'IMAGING' ? 'Chẩn đoán hình ảnh' : code === 'LAB' ? 'Xét nghiệm' : 'Thăm dò & chuyên khoa' }
function taskIcon(task: Task) { return task.kind === 'lab' ? <FlaskConical size={15} /> : task.kind === 'pharmacy' ? <Pill size={15} /> : <Stethoscope size={15} /> }

function LocationCard({ room }: { room: Room }) {
  return <div className="location-card">
<MapPin size={19} />
<div>
<strong>{room.name}</strong>
<p>{locationLabel(room)}</p>
<p>{room.instructions}</p>
</div>
</div>
}

function Login({ onLogin }: { onLogin: (user: User) => void }) {
  const [email, setEmail] = useState('patient@demo.local'); const [password, setPassword] = useState('demo123'); const [busy, setBusy] = useState(false)
  const submit = async (event: FormEvent) => { event.preventDefault(); setBusy(true); try { onLogin((await api<{ user: User }>('/auth/login', { method: 'POST', body: JSON.stringify({ email, password }) })).user) } catch (error) { toast.error(error instanceof Error ? error.message : 'Không thể đăng nhập.') } finally { setBusy(false) } }
  return <main className="login-page">
<Card className="login-card shadow-xl shadow-cyan-950/8">
<CardHeader>
<div className="brand">
<span className="brand-mark">
<HeartPulse size={20} />
</span>CareFlow</div>
<CardTitle className="mt-5 text-2xl">Bệnh viện thông minh</CardTitle>
<CardDescription>Demo luồng khám ngoại trú. Dữ liệu hoàn toàn giả lập.</CardDescription>
</CardHeader>
<CardContent>
<div className="credentials mb-5">
<Button type="button" data-testid="login-patient" variant="outline" onClick={() => setEmail('patient@demo.local')}>Bệnh nhân</Button>
<Button type="button" data-testid="login-doctor" variant="outline" onClick={() => setEmail('doctor@demo.local')}>Bác sĩ</Button>
<Button type="button" data-testid="login-ops" variant="outline" onClick={() => setEmail('ops@demo.local')}>Nhân viên y tế</Button>
</div>
<form className="form-grid" onSubmit={submit}>
<div>
<Label htmlFor="email">Email demo</Label>
<Input id="email" value={email} onChange={(event) => setEmail(event.target.value)} />
</div>
<div>
<Label htmlFor="password">Mật khẩu</Label>
<Input id="password" type="password" value={password} onChange={(event) => setPassword(event.target.value)} />
</div>
<Button data-testid="login-submit" disabled={busy} className="w-full">{busy ? 'Đang vào hệ thống…' : 'Đăng nhập'}</Button>
<p className="text-center text-xs text-muted-foreground">Mật khẩu mọi tài khoản: <strong>demo123</strong>
</p>
</form>
</CardContent>
</Card>
</main>
}

function PatientView() {
  const [dashboard, setDashboard] = useState<Encounter | null | undefined>(undefined); const [suggestions, setSuggestions] = useState<Suggestion[]>([]); const latestEventId = useRef<number | null>(null)
  const refresh = async (notify = false) => { try { const encounter = (await api<{ encounter: Encounter | null }>('/patient/dashboard')).encounter; const latest = encounter?.events?.[0]?.id ?? null; if (notify && latest && latestEventId.current && latest !== latestEventId.current) toast.info('Hành trình vừa có cập nhật mới.'); latestEventId.current = latest; setDashboard(encounter) } catch (error) { toast.error(error instanceof Error ? error.message : 'Không tải được hành trình.') } }
  useEffect(() => { void refresh(); void api<Suggestion[]>('/appointments/suggestions').then(setSuggestions); const stream = new EventSource(`${API}/events/stream`, { withCredentials: true }); stream.onmessage = () => void refresh(true); const timer = window.setInterval(() => void refresh(true), 5000); return () => { stream.close(); window.clearInterval(timer) } }, [])
  const action = async (path: string, body?: unknown) => { try { await api(path, { method: 'POST', body: body ? JSON.stringify(body) : undefined }); toast.success('Đã cập nhật hành trình.'); await refresh() } catch (error) { toast.error(error instanceof Error ? error.message : 'Không thể cập nhật.') } }
  const book = async (slot: Suggestion) => { try { await api('/appointments', { method: 'POST', body: JSON.stringify({ scheduled_for: slot.scheduled_for, suggestion_rank: slot.rank }) }); toast.success('Đã đặt lịch thành công.'); await refresh() } catch (error) { toast.error(error instanceof Error ? error.message : 'Không thể đặt lịch.') } }
  if (dashboard === undefined) return <div className="empty">Đang tải hành trình…</div>
  if (!dashboard) return <section>
<div className="page-heading">
<div>
<h1>Đặt lịch khám</h1>
<p>Chọn khung giờ ít đông để tiết kiệm thời gian chờ.</p>
</div>
</div>
<Card className="hero-card">
<CardHeader>
<Badge className="w-fit bg-white/15 text-white">Gợi ý lịch hẹn</Badge>
<CardTitle>Chọn giờ khám phù hợp</CardTitle>
<CardDescription>Gợi ý dựa trên số lượt đặt hiện tại — AI mock.</CardDescription>
</CardHeader>
<CardContent className="grid grid-3">{suggestions.map((slot) => <Card key={slot.scheduled_for} className="border-white/20 bg-white/10 text-white">
<CardContent className="p-4">
<p className="text-sm opacity-80">{slot.label}</p>
<strong className="mt-2 block text-lg">{displayDate(slot.scheduled_for)}</strong>
<p className="mt-1 text-sm opacity-80">{slot.bookings} lượt đã đặt</p>
<Button className="mt-4 w-full bg-white text-cyan-800 hover:bg-white/90" onClick={() => void book(slot)}>Chọn giờ này</Button>
</CardContent>
</Card>)}</CardContent>
</Card>
</section>
  const groups = dashboard.destination_groups ?? []; const selectedGroup = groups.find((group) => group.room_id === dashboard.selected_room_id && group.status === 'queued'); const recommended = groups.find((group) => group.room_id === dashboard.recommended_room_id && group.status === 'queued'); const activeGroup = groups.find((group) => group.status === 'arrived' || group.status === 'in_progress') ?? selectedGroup ?? recommended; const next = dashboard.next_task; const recommendedRoute = (dashboard.recommended_route_room_ids ?? []).map((roomId) => groups.find((group) => group.room_id === roomId)?.room.name).filter(Boolean)
  return <section id="journey">
<div className="page-heading">
<div>
<h1>Chào {dashboard.patient_name}</h1>
<p>Theo dõi từng điểm đến trong hành trình khám.</p>
</div>
<Status value={dashboard.status} />
</div>
<div className="grid grid-3 mb-4">
<div className="metric">
<span>Check-in</span>
<strong>{dashboard.checkin_at ? 'Đã đến' : 'Chưa đến'}</strong>
</div>
<div className="metric">
<span>Phí khám</span>
<strong>{dashboard.paid_at ? 'Đã thanh toán' : '150.000đ'}</strong>
</div>
<div className="metric">
<span>Bác sĩ phụ trách</span>
<strong className="text-base">{dashboard.doctor_name ?? 'Đang điều phối'}</strong>
</div>
</div>
    {!dashboard.checkin_at && <Card className="mb-4">
<CardHeader>
<CardTitle>Xác nhận đã tới viện</CardTitle>
<CardDescription>Check-in trực tuyến để lễ tân chuẩn bị hồ sơ.</CardDescription>
</CardHeader>
<CardContent>
<Button data-testid="patient-checkin" onClick={() => void action(`/encounters/${dashboard.id}/check-in`)}>
<MapPin /> Tôi đã tới bệnh viện</Button>
</CardContent>
</Card>}
    {dashboard.checkin_at && !dashboard.paid_at && <Card className="mb-4">
<CardHeader>
<CardTitle>Thanh toán phí khám ngoại trú</CardTitle>
<CardDescription>Thanh toán giả lập cho buổi demo.</CardDescription>
</CardHeader>
<CardContent>
<Button data-testid="patient-pay" onClick={() => void action(`/encounters/${dashboard.id}/pay`)}>
<ReceiptText /> Xác nhận thanh toán 150.000đ</Button>
</CardContent>
</Card>}
    {activeGroup ? <>
<div className="grid grid-2">
<Card className="hero-card">
<CardHeader>
<Badge className="w-fit bg-white/15 text-white">{activeGroup.status === 'arrived' || activeGroup.status === 'in_progress' ? 'Đang chờ thực hiện' : selectedGroup ? 'Điểm đến bạn đã chọn' : 'Gợi ý đi ngay'}</Badge>
<CardTitle>{activeGroup.room.name}</CardTitle>
<CardDescription>{activeGroup.tasks.map((task) => task.label).join(' · ')}</CardDescription>
</CardHeader>
<CardContent>
<p className="text-sm opacity-90">{locationLabel(activeGroup.room)}</p>
<p className="mt-3 text-sm opacity-80">Chờ p50/p90: {activeGroup.predicted_wait_p50_min ?? activeGroup.queue_wait_min}/{activeGroup.predicted_wait_p90_min ?? activeGroup.queue_wait_min} phút · di chuyển {activeGroup.travel_min} phút.</p>
    {recommendedRoute.length > 0 && <div className="route-summary"><strong>Lộ trình: {recommendedRoute.join(' → ')}</strong><span>Hoàn tất dự kiến p50/p90: {dashboard.predicted_completion_p50_min ?? '—'}/{dashboard.predicted_completion_p90_min ?? '—'} phút</span><small>{dashboard.recommendation_source === 'model' ? `Model ${dashboard.model_version}` : 'Fallback heuristic'} · cập nhật {displayDate(dashboard.recommendation_updated_at)}</small></div>}{activeGroup.status === 'queued' && <Button data-testid="patient-arrive" className="mt-5 bg-white text-cyan-800 hover:bg-white/90" onClick={() => void action(`/encounters/${dashboard.id}/route-selection`, { room_id: activeGroup.room_id })}>
<Check /> Chọn phòng & vào hàng chờ</Button>}{activeGroup.status === 'arrived' && !activeGroup.tasks.some((task) => task.called_at) && <div className="queue-ticket">
<span>Số thứ tự chung</span>
<strong>{activeGroup.queue_number}</strong>
<small>Còn {activeGroup.queue_ahead ?? 0} lượt phía trước</small>
</div>}{activeGroup.status === 'arrived' && activeGroup.tasks.some((task) => task.called_at) && <div className="call-banner">Đã đến lượt bạn — vui lòng vào {activeGroup.room.name}</div>}{activeGroup.status === 'in_progress' && <p className="mt-5 rounded-md bg-white/15 p-3 text-sm">Phòng đang thực hiện các dịch vụ trong lượt này.</p>}</CardContent>
</Card>
<Card>
<CardHeader>
<CardTitle className="flex items-center gap-2">
<Route size={19} />Vị trí cần đến</CardTitle>
<CardDescription>Thông tin vị trí lấy trực tiếp từ danh mục phòng.</CardDescription>
</CardHeader>
<CardContent>
<LocationCard room={activeGroup.room} />
</CardContent>
</Card>
</div>
<Card className="mt-4">
<CardHeader>
<CardTitle>Các điểm cận lâm sàng còn lại</CardTitle>
<CardDescription>Hệ thống xếp hạng lại mỗi 5 giây. Bạn có thể chọn thứ tự phù hợp, nhưng chỉ trong các phòng đã được chỉ định.</CardDescription>
</CardHeader>
<CardContent>{groups.some((group) => group.status === 'queued') ? groups.filter((group) => group.status === 'queued').map((group) => <div className="destination-row" key={group.room_id}>
<div>
<strong>{group.room.name}</strong>
<p>{group.tasks.map((task) => task.label).join(' · ')} · chờ p50/p90 {group.predicted_wait_p50_min ?? group.queue_wait_min}/{group.predicted_wait_p90_min ?? group.queue_wait_min} phút · làm {group.predicted_service_p50_min ?? '—'} phút · trả kết quả {group.predicted_result_tat_p50_min ?? '—'} phút · đi {group.travel_min} phút</p>
</div>
<Button size="sm" variant={group.room_id === activeGroup.room_id ? 'secondary' : 'outline'} disabled={group.room_id === activeGroup.room_id || group.eligible === false} onClick={() => void action(`/encounters/${dashboard.id}/route-selection`, { room_id: group.room_id })}>{group.eligible === false ? 'Tạm không khả dụng' : group.room_id === dashboard.recommended_room_id ? 'Chọn gợi ý & vào hàng' : 'Chọn & vào hàng chờ'}</Button>
</div>) : <p className="empty">Không còn điểm cận lâm sàng chưa thực hiện.</p>}</CardContent>
</Card>
</> : next ? <div className="grid grid-2">
<Card className="hero-card">
<CardHeader>
<Badge className="w-fit bg-white/15 text-white">Điểm đến tiếp theo</Badge>
<CardTitle>{next.label}</CardTitle>
<CardDescription>{next.room.name}</CardDescription>
</CardHeader>
<CardContent>{next.status === 'queued' && <Button data-testid="patient-arrive" className="bg-white text-cyan-800 hover:bg-white/90" onClick={() => void action(`/care-tasks/${next.id}/arrive`)}>
<Check /> Vào hàng chờ</Button>}{next.status === 'arrived' && !next.called_at && <div className="queue-ticket">
<span>Số thứ tự</span>
<strong>{next.queue_number}</strong>
<small>Còn {next.queue_ahead ?? 0} lượt phía trước</small>
</div>}{next.status === 'arrived' && next.called_at && <div className="call-banner">Đã đến lượt bạn — vui lòng vào {next.room.name}</div>}{next.status === 'in_progress' && <p className="mt-5 rounded-md bg-white/15 p-3 text-sm">Dịch vụ đang được thực hiện.</p>}{next.status === 'waiting_result' && <p className="mt-5 rounded-md bg-white/15 p-3 text-sm">Đã thực hiện xong, đang chờ kết quả.</p>}</CardContent>
</Card>
<Card>
<CardHeader>
<CardTitle className="flex items-center gap-2">
<Route size={19} />Vị trí cần đến</CardTitle>
</CardHeader>
<CardContent>
<LocationCard room={next.room} />
</CardContent>
</Card>
</div> : dashboard.paid_at && <Card>
<CardContent className="p-5">
<Activity className="mb-2 text-primary" />
<strong>Lễ tân đang điều phối bác sĩ và phòng khám.</strong>
</CardContent>
</Card>}
    <div className="grid grid-2 mt-4">
<Card>
<CardHeader>
<CardTitle>Tiến độ dịch vụ</CardTitle>
</CardHeader>
<CardContent>{dashboard.tasks.map((task) => <div className="task-row" key={task.id}>
<div className="task-dot">{taskIcon(task)}</div>
<div className="min-w-0 flex-1">
<div className="flex flex-wrap items-center gap-2">
<h3>{task.label}</h3>
<Status value={task.status} />
</div>
<p>{task.room.name} · {task.result_text ? `Kết quả: ${task.result_text}` : task.instructions}</p>
</div>
</div>)}</CardContent>
</Card>
<Card id="records">
<CardHeader>
<CardTitle>Sổ bệnh án điện tử</CardTitle>
</CardHeader>
<CardContent>{dashboard.records?.length ? <div className="grid gap-4">{dashboard.records.map((item, index) => <div key={`${item.phase}-${index}`}>
<strong>{item.phase === 'initial' ? 'Khám ban đầu' : 'Kết luận'}</strong>
<p className="mt-1 text-sm text-muted-foreground">{item.diagnosis || item.notes}</p>
</div>)}{dashboard.prescriptions?.map((item, index) => <div className="rounded-lg bg-emerald-50 p-3 text-sm" key={`${item.medication}-${index}`}>
<strong>Đơn thuốc: {item.medication}</strong>
<p>{item.instructions}</p>
</div>)}</div> : <p className="empty">Bệnh án sẽ xuất hiện sau khi bác sĩ khám.</p>}</CardContent>
</Card>
</div>
<Card id="timeline" className="mt-4">
<CardHeader>
<CardTitle>Nhật ký ca khám</CardTitle>
</CardHeader>
<CardContent className="timeline">{dashboard.events?.map((item) => <div className="timeline-item" key={item.id}>
<strong>{eventLabel[item.type] ?? item.type}</strong>
<time>{displayDate(item.timestamp)}{item.department ? ` · ${item.department}` : ''}</time>
</div>)}</CardContent>
</Card>
  </section>
}

function DoctorView() {
  const [tasks, setTasks] = useState<Task[]>([]); const [catalog, setCatalog] = useState<Service[]>([]); const [selected, setSelected] = useState<Task | null>(null); const [detail, setDetail] = useState<Encounter | null>(null); const [symptoms, setSymptoms] = useState(''); const [notes, setNotes] = useState(''); const [diagnosis, setDiagnosis] = useState(''); const [orders, setOrders] = useState<string[]>([]); const [medication, setMedication] = useState('Paracetamol 500mg'); const [instructions, setInstructions] = useState('Uống sau ăn khi cần'); const [saved, setSaved] = useState(false); const [saving, setSaving] = useState(false); const detailRequest = useRef(0)
  const refresh = async () => { try { setTasks(await api<Task[]>('/doctor/dashboard')) } catch (error) { toast.error(error instanceof Error ? error.message : 'Không tải được danh sách khám.') } }
  useEffect(() => { void refresh(); void api<Service[]>('/service-catalog').then(setCatalog).catch((error: Error) => toast.error(error.message)); const stream = new EventSource(`${API}/events/stream`, { withCredentials: true }); stream.onmessage = () => void refresh(); const timer = window.setInterval(() => void refresh(), 15000); return () => { stream.close(); window.clearInterval(timer) } }, [])
  const catalogGroups = useMemo(() => Object.entries(catalog.reduce<Record<string, Service[]>>((groups, service) => { const key = serviceGroupName(service.department_code); (groups[key] ??= []).push(service); return groups }, {})), [catalog])
  const call = async (task: Task) => { try { await api(`/care-tasks/${task.id}/call`, { method: 'POST' }); toast.success(`Đã gọi số ${task.queue_number}.`); await refresh() } catch (error) { toast.error(error instanceof Error ? error.message : 'Không thể gọi bệnh nhân.') } }
  const attendance = async (task: Task, present: boolean) => { try { await api(`/care-tasks/${task.id}/${present ? 'start' : 'miss'}`, { method: 'POST' }); toast.success(present ? 'Đã xác nhận bệnh nhân vào phòng.' : 'Đã cập nhật bệnh nhân vắng mặt.'); await refresh() } catch (error) { toast.error(error instanceof Error ? error.message : 'Không thể xác nhận bệnh nhân.') } }
  const loadDetail = async (encounterId: number) => { const request = ++detailRequest.current; try { const encounter = await api<Encounter>(`/encounters/${encounterId}`); if (request === detailRequest.current) setDetail(encounter); return encounter } catch (error) { if (request === detailRequest.current) toast.error(error instanceof Error ? error.message : 'Không tải được hồ sơ.'); return null } }
  const choose = async (task: Task) => { if (saving) return; if (task.status !== 'in_progress') { toast.info('Hãy xác nhận bệnh nhân đã vào phòng trước khi mở hồ sơ.'); return } setSelected(task); setDetail(null); setSaved(false); setOrders([]); setMedication('Paracetamol 500mg'); setInstructions('Uống sau ăn khi cần'); setSymptoms('Đau đầu, mệt'); setNotes('Khám lâm sàng và tư vấn cho người bệnh.'); setDiagnosis(task.kind === 'followup' ? 'Theo dõi tại nhà' : 'Cần xét nghiệm xác nhận'); await loadDetail(task.encounter_id) }
  const submit = async (event: FormEvent) => { event.preventDefault(); if (!selected || saving) return; const final = selected.kind === 'followup'; if (!final && orders.length === 0) { toast.error('Chọn ít nhất một dịch vụ.'); return } setSaving(true); try { await api(`/encounters/${selected.encounter_id}/clinical`, { method: 'POST', body: JSON.stringify({ phase: final ? 'final' : 'initial', symptoms, notes, diagnosis, test_orders: final ? [] : orders, medication: final ? medication : '', medication_instructions: final ? instructions : '', revisit_date: final ? '2026-08-01' : null }) }); toast.success(final ? 'Đã kết luận và kê đơn.' : 'Đã lưu chỉ định.'); await loadDetail(selected.encounter_id); setSaved(true); await refresh() } catch (error) { toast.error(error instanceof Error ? error.message : 'Không thể lưu bệnh án.') } finally { setSaving(false) } }
  const confirmArrival = async (group: DestinationGroup) => { try { await api(`/care-tasks/${group.tasks[0].id}/arrive`, { method: 'POST' }); toast.success('Đã xác nhận bệnh nhân đến phòng.'); if (selected) await loadDetail(selected.encounter_id) } catch (error) { toast.error(error instanceof Error ? error.message : 'Không thể xác nhận.') } }
  return <section id="doctor-queue">
<div className="page-heading">
<div>
<h1>Phòng khám bác sĩ</h1>
<p>Cập nhật bệnh án và chỉ định đúng điểm phục vụ.</p>
</div>
<Badge>{tasks.length} lượt đang chờ</Badge>
</div>
<div className="grid grid-2">
<Card>
<CardHeader>
<CardTitle>Danh sách cần khám</CardTitle>
<CardDescription>Chỉ hiển thị các ca được phân cho bạn.</CardDescription>
</CardHeader>
<CardContent>{tasks.length ? tasks.map((task) => <div className="task-row w-full text-left" key={task.id}>
<div className="task-dot">
<Stethoscope size={15} />
</div>
<div className="min-w-0 flex-1">
<div className="flex items-center gap-2">
<h3>{task.patient_name}</h3>
<Status value={task.status} />
</div>
<p>{task.kind === 'followup' ? 'Tái khám nhận kết quả' : 'Khám ban đầu'} · {task.room.name}{task.queue_number ? ` · Số ${task.queue_number}` : ''}</p>
</div>
<div className="flex flex-wrap gap-2">{task.status === 'arrived' && !task.called_at && <Button size="sm" onClick={() => void call(task)}>Gọi số {task.queue_number}</Button>}{task.status === 'arrived' && task.called_at && <><Button size="sm" onClick={() => void attendance(task, true)}>Bệnh nhân vào phòng</Button><Button size="sm" variant="destructive" onClick={() => void attendance(task, false)}>Vắng mặt</Button></>}{task.status === 'in_progress' && <Button size="sm" variant="outline" onClick={() => void choose(task)}>Mở hồ sơ</Button>}</div>
</div>) : <p className="empty">Chưa có bệnh nhân đang chờ.</p>}</CardContent>
</Card>
<Card id="doctor-record">
<CardHeader>
<CardTitle>{selected ? (saved ? 'Các điểm cận lâm sàng đã chỉ định' : selected.kind === 'followup' ? 'Kết luận sau xét nghiệm' : 'Khám ban đầu & chỉ định') : 'Chọn một bệnh nhân'}</CardTitle>
<CardDescription>{selected ? `Ca #${selected.encounter_id} · ${selected.room.name}` : 'Thông tin bệnh án sẽ hiện tại đây.'}</CardDescription>
</CardHeader>
<CardContent>{selected && !saved && <form className="form-grid" onSubmit={submit}>
<div>
<Label htmlFor="clinical-symptoms">Triệu chứng</Label>
<Textarea id="clinical-symptoms" value={symptoms} onChange={(event) => setSymptoms(event.target.value)} />
</div>
<div>
<Label htmlFor="clinical-notes">Ghi chú lâm sàng</Label>
<Textarea id="clinical-notes" value={notes} onChange={(event) => setNotes(event.target.value)} />
</div>
<div>
<Label htmlFor="clinical-diagnosis">Chẩn đoán</Label>
<Input id="clinical-diagnosis" value={diagnosis} onChange={(event) => setDiagnosis(event.target.value)} />
</div>{selected.kind === 'consultation' ? <div>
<Label>Chỉ định dịch vụ</Label>{catalogGroups.map(([name, services]) => <div className="catalog-group" key={name}>
<strong>{name}</strong>
<div className="test-order mt-2">{services.map((service) => <Button type="button" key={service.code} variant="outline" aria-pressed={orders.includes(service.code)} onClick={() => setOrders((current) => current.includes(service.code) ? current.filter((value) => value !== service.code) : [...current, service.code])}>{service.name}<small>{service.room_name} · {floorLabel(service.floor)} · {service.avg_service_min}p</small>
</Button>)}</div>
<p className="catalog-note">{services.map((service) => service.preparation).filter(Boolean).join(' · ')}</p>
</div>)}</div> : <>
<div className="rounded-lg bg-amber-50 p-3 text-sm">
<strong>Kết quả cận lâm sàng</strong>{detail?.tasks.filter((task) => task.kind === 'lab').map((task) => <p key={task.id}>{task.label}: {task.result_text ?? 'Chưa có kết quả'}</p>)}</div>
<div>
<Label htmlFor="clinical-medication">Đơn thuốc</Label>
<Input id="clinical-medication" value={medication} onChange={(event) => setMedication(event.target.value)} />
</div>
<div>
<Label htmlFor="clinical-instructions">Hướng dẫn dùng thuốc</Label>
<Input id="clinical-instructions" value={instructions} onChange={(event) => setInstructions(event.target.value)} />
</div>
</>}<Button data-testid="doctor-save-clinical" type="submit">
<ClipboardList /> {selected.kind === 'followup' ? 'Kết luận & kê đơn' : 'Lưu chỉ định'}</Button>
</form>}{selected && saved && <div>{detail?.destination_groups?.map((group) => <div className="destination-row" key={group.room_id}>
<div>
<strong>{group.room.name}</strong>
<p>{group.tasks.map((task) => task.label).join(' · ')} · {statusLabel[group.status] ?? group.status}</p>
</div>{group.status === 'queued' && <Button size="sm" onClick={() => void confirmArrival(group)}>Xác nhận đã đến</Button>}</div>)}{selected.kind === 'followup' && <p className="empty">Đã tạo đơn thuốc; người bệnh sẽ được hướng dẫn tới nhà thuốc.</p>}</div>}</CardContent>
</Card>
</div>
</section>
}

function groupLabTasks(tasks: Task[]) { return Object.values(tasks.reduce<Record<string, Task[]>>((groups, task) => { const key = `${task.encounter_id}-${task.room_id}-${task.queue_number ?? 'pending'}`; (groups[key] ??= []).push(task); return groups }, {})) }
function OpsView() {
  const [data, setData] = useState<OpsData | null>(null); const [activeTab, setActiveTab] = useState('reception'); const [name, setName] = useState('Trần Gia Hân'); const [phone, setPhone] = useState('0900000000'); const [doctorChoice, setDoctorChoice] = useState<Record<number, string>>({}); const [timeline, setTimeline] = useState<EventLog[]>([])
  const refresh = async () => { try { setData(await api<OpsData>('/ops/dashboard')) } catch (error) { toast.error(error instanceof Error ? error.message : 'Không tải được dữ liệu nhân viên y tế.') } }
  useEffect(() => { void refresh(); const stream = new EventSource(`${API}/events/stream`, { withCredentials: true }); stream.onmessage = () => void refresh(); const timer = window.setInterval(() => void refresh(), 15000); return () => { stream.close(); window.clearInterval(timer) } }, [])
  const action = async (path: string, body?: unknown) => { try { await api(path, { method: 'POST', body: body ? JSON.stringify(body) : undefined }); toast.success('Đã cập nhật dữ liệu vận hành.'); await refresh() } catch (error) { toast.error(error instanceof Error ? error.message : 'Không thể cập nhật.') } }
  const walkIn = async (event: FormEvent) => { event.preventDefault(); await action('/encounters/walk-in', { patient_name: name, phone }); setName(''); setPhone('') }; const openTimeline = async (encounterId: number) => { try { setTimeline(await api<EventLog[]>(`/encounters/${encounterId}/events`)) } catch (error) { toast.error(error instanceof Error ? error.message : 'Không tải được timeline.') } }
  const labGroups = useMemo(() => groupLabTasks(data?.labs ?? []), [data]); const patientName = (id: number) => data?.encounters.find((encounter) => encounter.id === id)?.patient_name ?? `Ca #${id}`
  if (!data) return <div className="empty">Đang tải khu vực nhân viên y tế…</div>
  return <section id="ops-dashboard">
<div className="page-heading">
<div>
<h1>Nhân viên y tế</h1>
<p>Tiếp đón, cận lâm sàng, nhà thuốc và dữ liệu trong một view.</p>
</div>
<Badge>{data.encounters.length} ca hoạt động</Badge>
</div>
<Tabs value={activeTab} onValueChange={setActiveTab}>
<TabsList className="mb-4 flex h-auto flex-wrap">
<TabsTrigger value="reception">Tiếp đón</TabsTrigger>
<TabsTrigger value="lab">Cận lâm sàng</TabsTrigger>
<TabsTrigger value="pharmacy">Nhà thuốc</TabsTrigger>
<TabsTrigger value="data">Dữ liệu</TabsTrigger>
</TabsList>
<TabsContent value="reception">
<div className="grid grid-2">
<Card>
<CardHeader>
<CardTitle>Đăng ký trực tiếp</CardTitle>
<CardDescription>Tạo ca walk-in khi người bệnh chưa đặt lịch.</CardDescription>
</CardHeader>
<CardContent>
<form className="form-grid" onSubmit={walkIn}>
<Input placeholder="Họ tên bệnh nhân" value={name} onChange={(event) => setName(event.target.value)} />
<Input placeholder="Số điện thoại" value={phone} onChange={(event) => setPhone(event.target.value)} />
<Button data-testid="ops-walkin" type="submit">
<UsersRound /> Tạo ca walk-in</Button>
</form>
</CardContent>
</Card>
<Card>
<CardHeader>
<CardTitle>Nguyên tắc điều phối</CardTitle>
</CardHeader>
<CardContent>
<p className="text-sm text-muted-foreground">Hệ thống chọn bác sĩ cùng chuyên khoa có ít ca hoạt động nhất. Nhân viên có thể đổi bác sĩ trước khi xác nhận.</p>
</CardContent>
</Card>
</div>
<Card className="mt-4">
<CardHeader>
<CardTitle>Ca khám đang hoạt động</CardTitle>
</CardHeader>
<CardContent className="table-scroll">
<Table>
<TableHeader>
<TableRow>
<TableHead>Bệnh nhân</TableHead>
<TableHead>Trạng thái</TableHead>
<TableHead>Bác sĩ</TableHead>
<TableHead>Thao tác</TableHead>
</TableRow>
</TableHeader>
<TableBody>{data.encounters.map((encounter) => <TableRow key={encounter.id}>
<TableCell>
<strong>{encounter.patient_name}</strong>
<div className="text-xs text-muted-foreground">Ca #{encounter.id}</div>
</TableCell>
<TableCell>
<Status value={encounter.status} />
</TableCell>
<TableCell>{encounter.doctor_name ?? <Select value={doctorChoice[encounter.id] ?? ''} onValueChange={(value) => setDoctorChoice((current) => ({ ...current, [encounter.id]: value }))}>
<SelectTrigger className="w-42">
<SelectValue placeholder="Tự động" />
</SelectTrigger>
<SelectContent>{data.doctors.map((doctor) => <SelectItem value={String(doctor.id)} key={doctor.id}>{doctor.display_name}</SelectItem>)}</SelectContent>
</Select>}</TableCell>
<TableCell>
<div className="flex flex-wrap gap-2">{!encounter.checkin_at && <Button size="sm" variant="outline" onClick={() => void action(`/encounters/${encounter.id}/check-in`)}>Check-in</Button>}{encounter.checkin_at && !encounter.paid_at && <Button size="sm" variant="outline" onClick={() => void action(`/encounters/${encounter.id}/pay`)}>Thanh toán</Button>}{encounter.checkin_at && encounter.paid_at && !encounter.doctor_name && <Button size="sm" data-testid={`ops-assign-${encounter.id}`} onClick={() => void action(`/encounters/${encounter.id}/assign`, { doctor_id: doctorChoice[encounter.id] ? Number(doctorChoice[encounter.id]) : null })}>Điều phối</Button>}<Button size="sm" variant="ghost" onClick={() => void openTimeline(encounter.id)}>Timeline</Button>
</div>
</TableCell>
</TableRow>)}</TableBody>
</Table>
</CardContent>
</Card>
</TabsContent>
<TabsContent value="lab">
<Card>
<CardHeader>
<CardTitle>Hàng chờ theo điểm phục vụ</CardTitle>
<CardDescription>Một dòng là một người bệnh tại một phòng; các dịch vụ cùng phòng được thực hiện cùng lượt.</CardDescription>
</CardHeader>
<CardContent>{labGroups.length ? labGroups.map((group) => { const representative = group[0]; const called = group.some((task) => task.called_at); const status = group.some((task) => task.status === 'arrived') ? 'arrived' : group.some((task) => task.status === 'in_progress') ? 'in_progress' : group.some((task) => task.status === 'waiting_result') ? 'waiting_result' : group[0].status; return <div className="task-row" key={`${representative.encounter_id}-${representative.room_id}-${representative.queue_number}`}>
<div className="task-dot">
<FlaskConical size={15} />
</div>
<div className="flex-1">
<h3>{patientName(representative.encounter_id)} · {representative.room.name}</h3>
<p>{group.map((task) => task.label).join(' · ')}{representative.queue_number ? ` · Số ${representative.queue_number}` : ''}</p>
<Status value={status} />
</div>
<div className="flex flex-wrap gap-2">{status === 'arrived' && !called && <Button size="sm" variant="outline" onClick={() => void action(`/care-tasks/${representative.id}/call`)}>Gọi số</Button>}{status === 'arrived' && called && <><Button size="sm" onClick={() => void action(`/care-tasks/${representative.id}/start`)}>Bệnh nhân vào phòng</Button><Button size="sm" variant="destructive" onClick={() => void action(`/care-tasks/${representative.id}/miss`)}>Vắng mặt</Button></>}{status === 'in_progress' && <Button size="sm" onClick={() => void action(`/care-tasks/${representative.id}/perform`)}>Hoàn tất lượt</Button>}{group.filter((task) => task.status === 'waiting_result').map((task) => <Button key={task.id} size="sm" variant="secondary" onClick={() => void action(`/care-tasks/${task.id}/result`, { result_text: 'Kết quả demo: trong giới hạn bình thường.' })}>Trả {task.label}</Button>)}</div>
</div> }) : <p className="empty">Không có dịch vụ đang chờ.</p>}</CardContent>
</Card>
</TabsContent>
<TabsContent value="pharmacy">
<Card>
<CardHeader>
<CardTitle>Phát thuốc</CardTitle>
</CardHeader>
<CardContent>{data.pharmacy.length ? data.pharmacy.map((task) => <div className="task-row" key={task.id}>
<div className="task-dot">
<Pill size={15} />
</div>
<div className="flex-1">
<h3>{task.label}</h3>
<p>Ca #{task.encounter_id}{task.queue_number ? ` · Số ${task.queue_number}` : ''} · {task.room.name}</p>
</div><div className="flex flex-wrap gap-2">{task.status === 'arrived' && !task.called_at && <Button size="sm" variant="outline" onClick={() => void action(`/care-tasks/${task.id}/call`)}>Gọi số</Button>}{task.status === 'arrived' && task.called_at && <><Button size="sm" onClick={() => void action(`/care-tasks/${task.id}/start`)}>Bệnh nhân nhận thuốc</Button><Button size="sm" variant="destructive" onClick={() => void action(`/care-tasks/${task.id}/miss`)}>Vắng mặt</Button></>}{task.status === 'in_progress' && <Button data-testid="ops-dispense" size="sm" onClick={() => void action(`/care-tasks/${task.id}/complete`)}>Đã phát thuốc</Button>}</div></div>) : <p className="empty">Chưa có đơn thuốc chờ phát.</p>}</CardContent>
</Card>
</TabsContent>
<TabsContent value="data">
<div className="grid grid-2">
<Card>
<CardHeader>
<CardTitle>Dữ liệu huấn luyện AI</CardTitle>
<CardDescription>16 bộ dữ liệu liên kết cho vận hành, lâm sàng, hàng đợi và dự đoán.</CardDescription>
</CardHeader>
<CardContent>
<Button asChild>
<a href={`${API}/data/export.zip`}>
<Download /> Tải bộ dữ liệu AI (.zip)</a>
</Button>
</CardContent>
</Card>
<Card>
<CardHeader>
<CardTitle>Timeline ca khám</CardTitle>
</CardHeader>
<CardContent className="timeline">{timeline.length ? timeline.map((item) => <div className="timeline-item" key={item.id}>
<strong>{eventLabel[item.type] ?? item.type}</strong>
<time>{displayDate(item.timestamp)}</time>
</div>) : <p className="empty">Chọn Timeline ở tab Tiếp đón để xem các mốc.</p>}</CardContent>
</Card>
</div>
</TabsContent>
</Tabs>
<nav className="mobile-ops-nav" aria-label="Điều hướng nhân viên y tế">
<Button variant="ghost" onClick={() => setActiveTab('reception')}>
<UsersRound size={17} />Tiếp đón</Button>
<Button variant="ghost" onClick={() => setActiveTab('lab')}>
<FlaskConical size={17} />Dịch vụ</Button>
<Button variant="ghost" onClick={() => setActiveTab('pharmacy')}>
<Pill size={17} />Thuốc</Button>
<Button variant="ghost" onClick={() => setActiveTab('data')}>
<Download size={17} />Dữ liệu</Button>
</nav>
</section>
}

function MobileNav({ role, onLogout }: { role: Exclude<Role, 'ops'>; onLogout: () => void }) { return role === 'patient' ? <nav className="mobile-nav" aria-label="Điều hướng bệnh nhân">
<a href="#journey">
<Route size={17} />Hành trình</a>
<a href="#records">
<ClipboardList size={17} />Bệnh án</a>
<a href="#timeline">
<Activity size={17} />Nhật ký</a>
<button type="button" onClick={onLogout}>
<LogOut size={17} />Thoát</button>
</nav> : <nav className="mobile-nav" aria-label="Điều hướng bác sĩ">
<a href="#doctor-queue">
<Stethoscope size={17} />Lượt khám</a>
<a href="#doctor-record">
<ClipboardList size={17} />Bệnh án</a>
<button type="button" onClick={onLogout}>
<LogOut size={17} />Thoát</button>
</nav> }
function App() { const [user, setUser] = useState<User | null | undefined>(undefined); useEffect(() => { void api<{ user: User }>('/auth/me').then((result) => setUser(result.user)).catch(() => setUser(null)) }, []); const logout = async () => { setUser(null); try { await api('/auth/logout', { method: 'POST' }); toast.success('Đã đăng xuất.') } catch (error) { toast.error(error instanceof Error ? error.message : 'Phiên server chưa đóng.') } }; if (user === undefined) return <div className="login-page">Đang khởi động CareFlow…</div>; if (!user) return <>
<Login onLogin={setUser} />
<Toaster position="top-center" richColors />
</>; const icon = user.role === 'patient' ? <UserRound size={17} /> : user.role === 'doctor' ? <Stethoscope size={17} /> : <UsersRound size={17} />; const roleLabel = user.role === 'patient' ? 'Bệnh nhân' : user.role === 'doctor' ? 'Bác sĩ' : 'Nhân viên y tế'; return <div className="app-shell">
<header className="app-header">
<div className="brand">
<span className="brand-mark">
<HeartPulse size={20} />
</span>CareFlow</div>
<div className="flex items-center gap-3">
<Badge className="mobile-role">{roleLabel}</Badge>
<span className="account-name text-sm text-muted-foreground">{user.display_name}</span>
<Button variant="ghost" size="icon" aria-label="Đăng xuất" onClick={() => void logout()}>
<LogOut size={18} />
</Button>
</div>
</header>
<div className="shell-grid">
<aside className="sidebar">
<div className="role-card">{icon}<strong className="mt-2">{roleLabel}</strong>{user.display_name}</div>
<p className="px-3 text-xs leading-5 text-muted-foreground">MVP hackathon · dữ liệu giả lập · luồng ngoại trú</p>
</aside>
<main className="main">{user.role === 'patient' ? <PatientView /> : user.role === 'doctor' ? <DoctorView /> : <OpsView />}</main>
</div>{user.role !== 'ops' && <MobileNav role={user.role} onLogout={() => void logout()} />}<Toaster position="top-center" richColors />
</div> }
export default App

import { useRef, useState } from 'react'
import type { ComponentProps, FormEvent } from 'react'
import { Button } from '@astryxdesign/core/Button'
import { DateInput } from '@astryxdesign/core/DateInput'
import { Divider } from '@astryxdesign/core/Divider'
import { EmptyState } from '@astryxdesign/core/EmptyState'
import { FormLayout } from '@astryxdesign/core/FormLayout'
import { Grid } from '@astryxdesign/core/Grid'
import { Heading } from '@astryxdesign/core/Heading'
import { useMediaQuery } from '@astryxdesign/core/hooks'
import { Selector } from '@astryxdesign/core/Selector'
import { HStack, VStack } from '@astryxdesign/core/Stack'
import { Table } from '@astryxdesign/core/Table'
import type { TableColumn } from '@astryxdesign/core/Table'
import { Text } from '@astryxdesign/core/Text'
import { TextInput } from '@astryxdesign/core/TextInput'
import { TimeInput } from '@astryxdesign/core/TimeInput'
import { listPath, useQuery } from './api'
import PrivateCaseChannel from './PrivateCaseChannel'
import type { Api, CoverageAlert, Delivery, Page, ShiftInvitation, WorkShift } from './api'
import { BusinessBadge, ErrorNotice, Facts, fieldStatus, formatTime, ListPages, LoadingRows, ResultNotice, useFormErrors } from './ui'

const base = '/api/staffing'

export default function ShiftManagement({ api, onHistory, guildUrl }: { api: Api; onHistory: (id: string) => void; guildUrl?: string }) {
  const [revision, setRevision] = useState(0)
  const [page, setPage] = useState(1)
  const [showCreate, setShowCreate] = useState(false)
  const [selectedId, setSelectedId] = useState('')
  const [delivery, setDelivery] = useState<Delivery>()
  const compact = useMediaQuery('(max-width: 45rem)')
  const reload = () => setRevision((value) => value + 1)
  const shifts = useQuery<Page<WorkShift>>(api, listPath(`${base}/shifts`, { page }), revision)
  const alerts = useQuery<Page<CoverageAlert>>(api, `${base}/alerts?status=open&pageSize=100`, revision)
  const selected = shifts.data?.data.find((row) => row.id === selectedId)
  const shiftColumns: TableColumn<WorkShift>[] = [
    { key: 'name', header: 'Ca trực', renderCell: (row) => <VStack gap={1}><Text weight="medium">{row.name}</Text><Text type="supporting" color="secondary">{formatTime(row.startsAt)} – {formatTime(row.endsAt)}</Text></VStack> },
    ...(compact ? [{ key: 'staffing', header: 'Định biên', align: 'center' as const, renderCell: (row: WorkShift) => <VStack gap={1}><Text type="supporting">{row.availableStaff} / {row.minimumStaff}</Text><Text type="supporting">Thiếu {row.shortage}</Text></VStack> }]
      : [{ key: 'availableStaff', header: 'Có thể trực', align: 'center' as const }, { key: 'minimumStaff', header: 'Tối thiểu', align: 'center' as const }, { key: 'shortage', header: 'Cần bổ sung', align: 'center' as const }]),
    { key: 'action', header: 'Phân công', align: 'center', renderCell: (row) => <Button label={row.shortage > 0 ? 'Mời người thay' : 'Xem phân công'} size="sm" variant="ghost" onClick={() => setSelectedId(row.id)}><Text as="span" type="label" style={{ whiteSpace: 'normal' }}>{row.shortage > 0 ? 'Mời người thay' : 'Xem phân công'}</Text></Button> },
  ]
  const alertColumns: TableColumn<CoverageAlert>[] = [
    { key: 'shiftName', header: 'Ca trực' },
    ...(compact ? [{ key: 'staffing', header: 'Có / tối thiểu', align: 'center' as const, renderCell: (row: CoverageAlert) => `${row.availableStaff} / ${row.minimumStaff}` }]
      : [{ key: 'availableStaff', header: 'Có thể trực', align: 'center' as const }, { key: 'minimumStaff', header: 'Tối thiểu', align: 'center' as const }]),
    { key: 'shortage', header: 'Cần bổ sung', align: 'center' },
    ...(!compact ? [{ key: 'status', header: 'Trạng thái', align: 'center' as const, renderCell: (row: CoverageAlert) => <BusinessBadge status={row.status} /> }] : []),
  ]
  return <VStack gap={6} padding={6}>
    <HStack hAlign="between" vAlign="center" gap={3} wrap="wrap">
      <VStack gap={1} maxWidth="65ch"><Heading level={2}>Ca trực và định biên</Heading>
        <Text color="secondary">Khi nghỉ phép được duyệt, hệ thống tính lại số người có thể trực và báo ca thiếu người. Nghỉ phép không bị tự động thu hồi.</Text>
      </VStack>
      <HStack gap={2} wrap="wrap">
        <Button label={showCreate ? 'Đóng biểu mẫu ca' : 'Tạo ca trực'} variant="secondary" onClick={() => setShowCreate((value) => !value)} />
        <Button label="Tải lại ca trực" variant="ghost" isDisabled={shifts.isLoading || alerts.isLoading} onClick={reload} />
      </HStack>
    </HStack>
    {delivery && <ResultNotice delivery={delivery} business onHistory={onHistory} />}
    {showCreate && <><ShiftForm api={api} onCreated={(result) => { setDelivery(result); setShowCreate(false); setPage(1); reload() }} /><Divider /></>}
    <VStack gap={3}>
      <Heading level={3}>Cảnh báo cần bổ sung người</Heading>
      {alerts.error && <ErrorNotice error={alerts.error} onRetry={reload} />}
      {alerts.isLoading && <LoadingRows />}
      {alerts.data && <VStack isScrollable style={{ maxWidth: '100%' }}><Table idKey="id" data={alerts.data.data} density="compact"
        emptyState={<EmptyState title="Không có cảnh báo thiếu người" description="Số người có thể trực được đối chiếu từ phân công và nghỉ phép đã duyệt." isCompact />}
        columns={alertColumns} /></VStack>}
    </VStack>
    <VStack gap={3}>
      <Heading level={3}>Danh sách ca trực</Heading>
      {shifts.error && <ErrorNotice error={shifts.error} onRetry={reload} />}
      {shifts.isLoading && <LoadingRows />}
      {shifts.data && <>
        <VStack isScrollable style={{ maxWidth: '100%' }}><Table idKey="id" data={shifts.data.data} density="compact" hasHover
          emptyState={<EmptyState title="Chưa có ca trực" description="Tạo ca, nhập định biên tối thiểu và phân công ban đầu để bắt đầu theo dõi." isCompact />}
          columns={shiftColumns} /></VStack>
        <ListPages data={shifts.data} onChange={(value) => { setPage(value); setSelectedId('') }} />
      </>}
    </VStack>
    {selected && <><Divider /><Grid columns={{ minWidth: 320, max: 2 }} gap={8} align="start">
      <VStack gap={4} style={{ minWidth: 0 }}>
        <Heading level={3}>{selected.name}</Heading>
        <Facts items={[
          ['Bắt đầu', formatTime(selected.startsAt)], ['Kết thúc', formatTime(selected.endsAt)],
          ['Có thể trực / tối thiểu', `${selected.availableStaff} / ${selected.minimumStaff}`],
          ['Cần bổ sung', selected.shortage],
        ]} />
        <VStack isScrollable style={{ maxWidth: '100%' }}><Table idKey="id" data={selected.assignments} density="compact"
          emptyState={<EmptyState title="Chưa có phân công" description="Người chấp nhận lời mời sẽ được bổ sung vào ca." isCompact />}
          columns={[
            { key: 'displayName', header: 'Nhân viên' },
            { key: 'available', header: 'Khả năng trực', align: 'center', renderCell: (row) => row.available ? 'Có thể trực' : 'Nghỉ đã duyệt' },
          ]} /></VStack>
      </VStack>
      <ShiftInvitations key={selected.id} api={api} shift={selected} revision={revision} guildUrl={guildUrl} onCreated={(result) => { setDelivery(result); reload() }} />
    </Grid></>}
  </VStack>
}

type DateValue = ComponentProps<typeof DateInput>['value']
type TimeValue = ComponentProps<typeof TimeInput>['value']
type Employee = { employeeId: string; discordUserId: string; fullName: string }
type RosterEntry = { key: string; discordUserId: string }

function ShiftForm({ api, onCreated }: { api: Api; onCreated: (delivery: Delivery) => void }) {
  const [values, setValues] = useState<Record<string, string>>({ minimumStaff: '3', startTime: '08:00', endTime: '12:00' })
  const [roster, setRoster] = useState<RosterEntry[]>([])
  const [saving, setSaving] = useState(false)
  const [entryErrors, setEntryErrors] = useState<Record<string, string>>({})
  const inFlight = useRef(false)
  const form = useFormErrors()
  const [directoryRevision, setDirectoryRevision] = useState(0)
  const directory = useQuery<{ data: Employee[] }>(api, `${base}/employees`, directoryRevision)
  const employees = directory.data?.data ?? []
  const change = (name: string, value: string) => { setValues((current) => ({ ...current, [name]: value })); form.clear(name) }
  const status = (name: string) => fieldStatus(form.fields, name)
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (inFlight.current) return
    const errors = Object.fromEntries(Object.entries(entryErrors).filter(([, value]) => value))
    for (const name of ['name', 'startDate', 'endDate', 'startTime', 'endTime']) if (!values[name]?.trim()) errors[name] = 'Vui lòng nhập giá trị.'
    if (!/^[1-9][0-9]?$/.test(values.minimumStaff ?? '') || Number(values.minimumStaff) > 50) errors.minimumStaff = 'Nhập số nguyên từ 1 đến 50.'
    const startsAt = `${values.startDate}T${values.startTime}:00+07:00`
    const endsAt = `${values.endDate}T${values.endTime}:00+07:00`
    if (!errors.startDate && !errors.endDate && !errors.startTime && !errors.endTime && new Date(endsAt) <= new Date(startsAt)) errors.endTime = 'Kết thúc phải sau thời điểm bắt đầu.'
    if (!errors.startDate && !errors.endDate && !errors.startTime && !errors.endTime && new Date(endsAt).getTime() - new Date(startsAt).getTime() > 24 * 60 * 60 * 1000) errors.endTime = 'Một ca trực không được dài quá 24 giờ.'
    if (roster.some((row) => !employees.some((employee) => employee.discordUserId === row.discordUserId))) errors.assignments = 'Chọn nhân viên từ danh sách đã hoàn tất hồ sơ.'
    if (new Set(roster.map((row) => row.discordUserId.trim())).size !== roster.length) errors.assignments = 'Một nhân viên chỉ được phân công một lần trong ca.'
    if (Object.keys(errors).length) { form.invalid(errors); return }
    inFlight.current = true; setSaving(true); form.reset()
    try {
      const response = await api.post<WorkShift>(`${base}/shifts`, { name: values.name.trim(), startsAt, endsAt,
        minimumStaff: Number(values.minimumStaff), assignments: roster.map(({ discordUserId }) => ({ discordUserId, displayName: employees.find((employee) => employee.discordUserId === discordUserId)!.fullName })) })
      onCreated(response.notification)
    } catch (error) { form.fail(error) }
    finally { inFlight.current = false; setSaving(false) }
  }
  const date = (name: string, label: string) => <DateInput label={label} value={values[name] as DateValue} format="system_date" placeholder="YYYY-MM-DD" isRequired isDisabled={saving}
    onChange={(value) => { change(name, value ?? ''); if (name === 'startDate' && !values.endDate) change('endDate', value ?? '') }} status={status(name)} statusVariant="detached"
    onEntryErrorChange={(error) => setEntryErrors((current) => ({ ...current, [name]: error ? 'Ngày không hợp lệ.' : '' }))} />
  const time = (name: string, label: string) => <TimeInput label={label} value={values[name] as TimeValue} hourFormat="24h" presentation="text-input" isRequired isDisabled={saving}
    onChange={(value) => change(name, value ?? '')} status={status(name)} statusVariant="detached"
    onEntryErrorChange={(error) => setEntryErrors((current) => ({ ...current, [name]: error ? 'Giờ không hợp lệ.' : '' }))} />
  return <VStack gap={4} maxWidth="54rem"><Heading level={3}>Thiết lập ca trực</Heading>
    <Text color="secondary">Thời gian theo Việt Nam. Chọn nhân viên đã hoàn tất hồ sơ; hệ thống kiểm tra tài khoản thuộc server và lịch bị trùng.</Text>
    <form onSubmit={submit} noValidate><FormLayout defaultOptionality="required">
      {form.error && <ErrorNotice error={form.error} />}
      <Grid columns={{ minWidth: 220, max: 2 }} gap={3}>
        <TextInput label="Tên ca trực" value={values.name ?? ''} onChange={(value) => change('name', value)} isRequired isDisabled={saving} status={status('name')} statusVariant="detached" />
        <TextInput label="Số người tối thiểu" value={values.minimumStaff} onChange={(value) => change('minimumStaff', value)} inputMode="numeric" isRequired isDisabled={saving} status={status('minimumStaff')} statusVariant="detached" />
        {date('startDate', 'Ngày bắt đầu ca')}{time('startTime', 'Giờ bắt đầu ca')}
        {date('endDate', 'Ngày kết thúc ca')}{time('endTime', 'Giờ kết thúc ca')}
      </Grid>
      <VStack gap={3}>
        <Heading level={3}>Phân công ban đầu</Heading>
        <EmployeeDirectoryState query={directory} onRetry={() => setDirectoryRevision((value) => value + 1)} />
        {roster.map((row, index) => <Grid key={row.key} columns={{ minWidth: 180, max: 3 }} gap={3} align="end">
          <Selector label={`Nhân viên ${index + 1}`} value={row.discordUserId || undefined} placeholder="Chọn nhân viên" hasSearch searchPlaceholder="Tìm mã hoặc họ tên"
            options={employees.map((employee) => ({ value: employee.discordUserId, label: `${employee.employeeId} — ${employee.fullName}`, disabled: roster.some((item) => item.key !== row.key && item.discordUserId === employee.discordUserId) }))}
            isDisabled={saving || directory.isLoading || !!directory.error || employees.length === 0} onChange={(value) => { setRoster((current) => current.map((item) => item.key === row.key ? { ...item, discordUserId: value ?? '' } : item)); form.clear('assignments') }} />
          <Button label={`Bỏ nhân viên ${index + 1}`} size="sm" variant="ghost" isDisabled={saving} onClick={() => setRoster((current) => current.filter((item) => item.key !== row.key))} />
        </Grid>)}
        {form.fields.assignments && <Text>{form.fields.assignments}</Text>}
        <HStack><Button label="Thêm nhân viên vào ca" variant="secondary" size="sm" isDisabled={saving || roster.length >= 50 || directory.isLoading || !!directory.error || employees.length === 0} onClick={() => setRoster((current) => [...current, { key: crypto.randomUUID(), discordUserId: '' }])} /></HStack>
      </VStack>
      <HStack><Button label="Lưu ca trực" type="submit" variant="primary" isLoading={saving} /></HStack>
    </FormLayout></form>
  </VStack>
}

function ShiftInvitations({ api, shift, revision, onCreated, guildUrl }: { api: Api; shift: WorkShift; revision: number; onCreated: (delivery: Delivery) => void; guildUrl?: string }) {
  const [userId, setUserId] = useState('')
  const [saving, setSaving] = useState(false)
  const [page, setPage] = useState(1)
  const inFlight = useRef(false)
  const form = useFormErrors()
  const [directoryRevision, setDirectoryRevision] = useState(0)
  const directory = useQuery<{ data: Employee[] }>(api, `${base}/employees`, directoryRevision)
  const employees = directory.data?.data ?? []
  const path = `${base}/shifts/${shift.id}/invitations`
  const query = useQuery<Page<ShiftInvitation>>(api, listPath(path, { page }), revision)
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (inFlight.current) return
    const errors: Record<string, string> = {}
    const employee = employees.find((item) => item.discordUserId === userId)
    if (!employee) errors.inviteeDiscordUserId = 'Chọn nhân viên từ danh sách đã hoàn tất hồ sơ.'
    if (Object.keys(errors).length) { form.invalid(errors); return }
    inFlight.current = true; setSaving(true); form.reset()
    try {
      const result = await api.post<ShiftInvitation>(path, { inviteeDiscordUserId: employee!.discordUserId, inviteeName: employee!.fullName })
      setUserId(''); onCreated(result.notification)
    } catch (error) { form.fail(error) }
    finally { inFlight.current = false; setSaving(false) }
  }
  return <VStack gap={4} style={{ minWidth: 0 }}>
    <Heading level={3}>Mời nhận ca thay</Heading>
    <Text color="secondary">Chọn nhân viên thuộc server. Lời mời chưa làm tăng số người trực; chỉ khi đúng người đồng ý và còn hợp lệ mới được phân công.</Text>
    <form onSubmit={submit} noValidate><FormLayout>
      {form.error && <ErrorNotice error={form.error} />}
      <EmployeeDirectoryState query={directory} onRetry={() => setDirectoryRevision((value) => value + 1)} />
      <Selector label="Nhân viên nhận lời mời" value={userId || undefined} placeholder="Chọn nhân viên" hasSearch searchPlaceholder="Tìm mã hoặc họ tên"
        options={employees.map((employee) => ({ value: employee.discordUserId, label: `${employee.employeeId} — ${employee.fullName}` }))}
        onChange={(value) => { setUserId(value ?? ''); form.clear('inviteeDiscordUserId') }} isRequired
        isDisabled={saving || directory.isLoading || !!directory.error || employees.length === 0} status={fieldStatus(form.fields, 'inviteeDiscordUserId')} statusVariant="detached" />
      <HStack><Button label="Gửi lời mời ca thay" type="submit" variant="primary" isLoading={saving} isDisabled={shift.shortage <= 0 || directory.isLoading || !!directory.error || employees.length === 0} /></HStack>
      {shift.shortage <= 0 && <Text type="supporting" color="secondary">Ca hiện đủ người; chưa cần mời bổ sung.</Text>}
    </FormLayout></form>
    <Heading level={3}>Lời mời của ca</Heading>
    {query.error && <ErrorNotice error={query.error} />}
    {query.isLoading && <LoadingRows />}
    {query.data && <>
      <VStack isScrollable style={{ maxWidth: '100%' }}><Table idKey="id" data={query.data.data} density="compact"
        emptyState={<EmptyState title="Chưa gửi lời mời" description="Lời mời của ca sẽ được theo dõi tại đây." isCompact />}
        columns={[
          { key: 'inviteeName', header: 'Nhân viên', align: 'center' },
          { key: 'status', header: 'Phản hồi', align: 'center', renderCell: (row) => <BusinessBadge status={row.status} /> },
          { key: 'discordChannelId', header: 'Kênh riêng', align: 'center', renderCell: (row) => <PrivateCaseChannel record={row} guildUrl={guildUrl} /> },
        ]} /></VStack>
      <ListPages data={query.data} onChange={setPage} />
    </>}
  </VStack>
}

function EmployeeDirectoryState({ query, onRetry }: { query: ReturnType<typeof useQuery<{ data: Employee[] }>>; onRetry: () => void }) {
  return <>
    {query.isLoading && <Text role="status">Đang tải danh sách nhân viên…</Text>}
    {query.error && <ErrorNotice error={query.error} onRetry={onRetry} />}
    {query.data?.data.length === 0 && <Text color="secondary">Chưa có nhân viên hoàn tất hồ sơ. Nhân viên cần đăng nhập Discord và lưu họ tên trước khi được phân công hoặc nhận lời mời.</Text>}
  </>
}

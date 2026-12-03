import { useRef, useState } from 'react'
import type { ComponentProps, FormEvent, ReactNode } from 'react'
import { Button } from '@astryxdesign/core/Button'
import { DateInput } from '@astryxdesign/core/DateInput'
import { Divider } from '@astryxdesign/core/Divider'
import { EmptyState } from '@astryxdesign/core/EmptyState'
import { FormLayout } from '@astryxdesign/core/FormLayout'
import { Grid } from '@astryxdesign/core/Grid'
import { Heading } from '@astryxdesign/core/Heading'
import { Section } from '@astryxdesign/core/Section'
import { HStack, VStack } from '@astryxdesign/core/Stack'
import { Tab, TabList } from '@astryxdesign/core/TabList'
import { Table } from '@astryxdesign/core/Table'
import { Text } from '@astryxdesign/core/Text'
import { TextArea } from '@astryxdesign/core/TextArea'
import { ApiError, listPath, useQuery } from './api'
import type { Api, BusinessView, Delivery, Leave, Page, ShiftInvitation } from './api'
import LeaveDetail from './LeaveDetail'
import PrivateCaseChannel from './PrivateCaseChannel'
import ShiftManagement from './ShiftManagement'
import type { EmployeeSession } from './api'
import { BusinessBadge, DetailDrawer, ErrorNotice, Facts, fieldStatus, formatDate, formatTime, ListPages, LoadingRows, ResultNotice, useFormErrors } from './ui'

const views = [
  { id: 'leave', label: 'Nghỉ phép' },
  { id: 'staffing', label: 'Ca trực & cảnh báo' },
  { id: 'invitation', label: 'Lời mời ca thay' },
] as const
type Props = { view: BusinessView; onViewChange: (view: BusinessView) => void; session: EmployeeSession;
  api?: Api; staffApi?: Api; accessNotice: ReactNode; onHistory: (id: string) => void }

export default function Staffing({ view, onViewChange, session, api, staffApi, accessNotice, onHistory }: Props) {
  return <VStack gap={0}>
    <Section paddingInline={6} paddingBlock={0} dividers={['bottom']}>
      <TabList value={view} onChange={(value) => onViewChange(value as BusinessView)} role="tablist">
        {views.map(({ id, label }) => <Tab key={id} value={id} label={label} panelId={`staffing-${id}`} />)}
      </TabList>
    </Section>
    {views.map(({ id, label }) => <section key={id} id={`staffing-${id}`} role="tabpanel" aria-label={label} hidden={id !== view}>
      {id === view && (!staffApi || !session.user ? <StaffAccess session={session} />
        : id === 'leave' ? <LeaveWorkspace staffApi={staffApi} api={api} session={session} onHistory={onHistory} />
          : id === 'staffing' ? api ? <ShiftManagement api={api} onHistory={onHistory} guildUrl={session.guildUrl} /> : accessNotice
            : <Invitations api={staffApi} guildUrl={session.guildUrl} />)}
    </section>)}
  </VStack>
}

function StaffAccess({ session }: { session: EmployeeSession }) {
  return <Section padding={6}><VStack gap={3} maxWidth="38rem">
    <Heading level={2}>Đăng nhập để gửi đơn nghỉ</Heading>
    <Text color="secondary">Dùng tài khoản Discord của bạn để nộp đơn, theo dõi kết quả và phản hồi lời mời nhận ca thay.</Text>
    {session.loginEnabled === false ? <Text>Đăng nhập Discord chưa được cấu hình. Liên hệ người vận hành để thiết lập.</Text>
      : <Button label="Đăng nhập Discord" variant="primary" href="/auth/discord/login" />}
  </VStack></Section>
}

function LeaveWorkspace({ staffApi, api, session, onHistory }: { staffApi: Api; api?: Api; session: EmployeeSession; onHistory: (id: string) => void }) {
  const [page, setPage] = useState(1)
  const [revision, setRevision] = useState(0)
  const [selected, setSelected] = useState<Leave>()
  const [delivery, setDelivery] = useState<Delivery>()
  const reload = () => setRevision((value) => value + 1)
  const query = useQuery<Page<Leave>>(api ?? staffApi, listPath(api ? '/api/employee/leave-requests' : '/staff-api/leave-requests', { page }), revision)
  return <VStack gap={6} padding={6}>
    <Text color="secondary">Nộp đơn → quản lý duyệt → kiểm tra ca thiếu người → mời người nhận ca thay.</Text>
    {delivery && <ResultNotice delivery={delivery} business onHistory={api ? onHistory : undefined} />}
    <Grid columns={{ minWidth: 320, max: 2 }} gap={8} align="start">
      <VStack gap={4} style={{ minWidth: 0 }}>
        <VStack gap={1}>
          <Heading level={2}>Gửi đơn xin nghỉ</Heading>
          <Text color="secondary">Quản lý nhận thông báo trên Discord ngay khi đơn được ghi nhận.</Text>
        </VStack>
        <Facts items={[
          ['Người nộp', session.user!.fullName!], ['Mã nhân viên', session.user!.employeeId!],
        ]} />
        <SelfLeaveForm api={staffApi} onCreated={(result) => { setDelivery(result); setPage(1); reload() }} />
      </VStack>
      <VStack gap={4} style={{ minWidth: 0 }}>
        <HStack gap={2} hAlign="between" vAlign="center" wrap="wrap">
          <Heading level={2}>{api ? 'Đơn nghỉ cần quản lý' : 'Đơn nghỉ của tôi'}</Heading>
          <Button label="Tải lại đơn nghỉ" variant="ghost" size="sm" onClick={reload} isDisabled={query.isLoading} />
        </HStack>
        {query.error && <ErrorNotice error={query.error} onRetry={reload} />}
        {query.isLoading && <LoadingRows />}
        {query.data && <>
          <VStack isScrollable style={{ maxWidth: '100%' }}>
            <Table idKey="id" data={query.data.data} density="compact" hasHover
              emptyState={<EmptyState title="Chưa có đơn nghỉ" description={api ? 'Đơn do nhân viên gửi sẽ xuất hiện tại đây và trên Discord.' : 'Gửi đơn đầu tiên bằng biểu mẫu bên cạnh.'} isCompact />}
              columns={[
                { key: 'employeeName', header: api ? 'Nhân viên' : 'Đơn nghỉ', align: 'center', renderCell: (row) => <Button label={api ? row.employeeName : `Đơn #${row.id.slice(0, 8)}`} variant="ghost" size="sm" onClick={() => setSelected(row)} /> },
                { key: 'dates', header: 'Ngày nghỉ', align: 'center', renderCell: (row) => <Text type="supporting">{formatDate(row.fromDate)} – {formatDate(row.toDate)}</Text> },
                { key: 'status', header: 'Trạng thái', align: 'center', renderCell: (row) => <BusinessBadge status={row.status} /> },
              ]} />
          </VStack>
          <ListPages data={query.data} onChange={setPage} />
        </>}
      </VStack>
    </Grid>
    {selected && (api ? <LeaveDetail api={api} recordId={selected.id} initialRecord={selected}
      guildUrl={session.guildUrl}
      onClose={() => setSelected(undefined)} onHistory={onHistory} onChanged={(result) => { setDelivery(result); reload() }} onConflict={reload} />
      : <DetailDrawer title="Đơn nghỉ của tôi" onClose={() => setSelected(undefined)}>
        <PrivateCaseChannel record={selected} guildUrl={session.guildUrl} />
        <Facts items={[
          ['Từ ngày', formatDate(selected.fromDate)], ['Đến ngày', formatDate(selected.toDate)],
          ['Lý do', selected.reason], ['Trạng thái', <BusinessBadge status={selected.status} />],
          ...(selected.reviewedBy ? [['Người duyệt', selected.reviewedBy] as [string, ReactNode]] : []),
          ...(selected.rejectionReason ? [['Lý do từ chối', selected.rejectionReason] as [string, ReactNode]] : []),
        ]} />
      </DetailDrawer>)}
  </VStack>
}

type DateValue = ComponentProps<typeof DateInput>['value']

function SelfLeaveForm({ api, onCreated }: { api: Api; onCreated: (delivery: Delivery) => void }) {
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [reason, setReason] = useState('')
  const [entryErrors, setEntryErrors] = useState<Record<string, string>>({})
  const [saving, setSaving] = useState(false)
  const inFlight = useRef(false)
  const form = useFormErrors()
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (inFlight.current) return
    const errors = { ...entryErrors }
    if (!from) errors.fromDate = 'Chọn ngày bắt đầu.'
    if (!to) errors.toDate = 'Chọn ngày kết thúc.'
    if (from && to && from > to) errors.toDate = 'Ngày kết thúc phải từ ngày bắt đầu trở đi.'
    if (!reason.trim()) errors.reason = 'Nhập lý do xin nghỉ.'
    const problems = Object.fromEntries(Object.entries(errors).filter(([, value]) => value))
    if (Object.keys(problems).length) { form.invalid(problems); return }
    form.reset()
    inFlight.current = true
    setSaving(true)
    try {
      const result = await api.post<Leave>('/staff-api/leave-requests', { reason: reason.trim(), fromDate: from, toDate: to })
      setFrom(''); setTo(''); setReason(''); setEntryErrors({})
      onCreated(result.notification)
    } catch (failure) { form.fail(failure) }
    finally { inFlight.current = false; setSaving(false) }
  }
  return <form onSubmit={submit} noValidate><FormLayout defaultOptionality="required">
    {form.error && <ErrorNotice error={form.error} />}
    <Grid columns={{ minWidth: 160, max: 2 }} gap={3}>
      <DateInput label="Từ ngày" value={from as DateValue} format="system_date" placeholder="YYYY-MM-DD" isRequired isDisabled={saving}
        onChange={(value) => { setFrom(value ?? ''); form.clear('fromDate') }} status={fieldStatus(form.fields, 'fromDate')} statusVariant="detached"
        onEntryErrorChange={(error) => setEntryErrors((current) => ({ ...current, fromDate: error ? 'Ngày không hợp lệ.' : '' }))} />
      <DateInput label="Đến ngày" value={to as DateValue} format="system_date" placeholder="YYYY-MM-DD" isRequired isDisabled={saving}
        onChange={(value) => { setTo(value ?? ''); form.clear('toDate') }} status={fieldStatus(form.fields, 'toDate')} statusVariant="detached"
        onEntryErrorChange={(error) => setEntryErrors((current) => ({ ...current, toDate: error ? 'Ngày không hợp lệ.' : '' }))} />
    </Grid>
    <TextArea label="Lý do xin nghỉ" value={reason} onChange={(value) => { setReason(value); form.clear('reason') }} htmlMaxLength={1024}
      rows={3} isRequired isDisabled={saving} status={fieldStatus(form.fields, 'reason')} statusVariant="detached" />
    <HStack><Button label="Gửi đơn xin nghỉ" type="submit" variant="primary" isLoading={saving} /></HStack>
  </FormLayout></form>
}

function Invitations({ api, guildUrl }: { api: Api; guildUrl?: string }) {
  const [revision, setRevision] = useState(0)
  const [page, setPage] = useState(1)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState<Error>()
  const [delivery, setDelivery] = useState<Delivery>()
  const inFlight = useRef(false)
  const reload = () => setRevision((value) => value + 1)
  const query = useQuery<Page<ShiftInvitation>>(api, listPath('/staff-api/invitations', { page }), revision)
  async function respond(id: string, action: 'accept' | 'decline') {
    if (inFlight.current) return
    inFlight.current = true; setBusy(id); setError(undefined)
    try {
      const result = await api.post<ShiftInvitation>(`/staff-api/invitations/${id}/${action}`, {})
      setDelivery(result.notification); reload()
    } catch (failure) { setError(failure as Error); if (failure instanceof ApiError && failure.status === 409) reload() }
    finally { inFlight.current = false; setBusy('') }
  }
  return <VStack gap={5} padding={6}>
    <HStack gap={2} hAlign="between" vAlign="center" wrap="wrap">
      <VStack gap={1}><Heading level={2}>Lời mời dành cho tôi</Heading><Text color="secondary">Chỉ bạn được xác nhận nhận ca. Hệ thống kiểm tra lịch nghỉ và ca bị trùng khi bạn đồng ý.</Text></VStack>
      <Button label="Tải lại lời mời" size="sm" variant="ghost" onClick={reload} isDisabled={query.isLoading || !!busy} />
    </HStack>
    {delivery && <ResultNotice delivery={delivery} business />}
    {error && <ErrorNotice error={error} />}
    {query.error && <ErrorNotice error={query.error} onRetry={reload} />}
    {query.isLoading && <LoadingRows />}
    {query.data && <>
      {query.data.data.length === 0 && <EmptyState title="Bạn chưa có lời mời ca thay" description="Khi quản lý mời bạn hỗ trợ một ca, lời mời sẽ xuất hiện ở đây và trên Discord." isCompact />}
      {query.data.data.map((invitation) => <VStack key={invitation.id} gap={3}>
        <HStack gap={2} hAlign="between" vAlign="center" wrap="wrap"><Heading level={3}>{invitation.shiftName}</Heading><BusinessBadge status={invitation.status} /></HStack>
        <Facts items={[
          ['Bắt đầu', formatTime(invitation.startsAt)], ['Kết thúc', formatTime(invitation.endsAt)],
          ['Người mời', invitation.createdBy], ['Người nhận', invitation.inviteeName],
        ]} />
        <PrivateCaseChannel record={invitation} guildUrl={guildUrl} />
        {invitation.status === 'pending' && <HStack gap={2} wrap="wrap">
          <Button label="Nhận ca" variant="primary" isLoading={busy === invitation.id} isDisabled={!!busy || query.isLoading} onClick={() => void respond(invitation.id, 'accept')} />
          <Button label="Từ chối ca" variant="secondary" isDisabled={!!busy || query.isLoading} onClick={() => void respond(invitation.id, 'decline')} />
        </HStack>}
        <Divider />
      </VStack>)}
      <ListPages data={query.data} onChange={setPage} />
    </>}
  </VStack>
}

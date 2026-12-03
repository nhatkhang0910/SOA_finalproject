import { useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { Button } from '@astryxdesign/core/Button'
import { Divider } from '@astryxdesign/core/Divider'
import { FormLayout } from '@astryxdesign/core/FormLayout'
import { Heading } from '@astryxdesign/core/Heading'
import { Link } from '@astryxdesign/core/Link'
import { HStack, VStack } from '@astryxdesign/core/Stack'
import { Text } from '@astryxdesign/core/Text'
import { TextArea } from '@astryxdesign/core/TextArea'
import { ApiError, listPath, useQuery } from './api'
import type { Api, Leave, Delivery, Detail, NotificationEvent, Page } from './api'
import { BusinessBadge, DeliveryBadge, DetailDrawer, ErrorNotice, Facts, fieldStatus, formatDate, formatTime, LoadingRows, ResultNotice, useFormErrors } from './ui'
import PrivateCaseChannel from './PrivateCaseChannel'

export default function LeaveDetail({ api, recordId, initialRecord, delivery, onClose, onHistory, onChanged, onConflict, guildUrl }: {
  api: Api; recordId: string; initialRecord?: Leave; delivery?: Delivery
  guildUrl?: string
  onClose: () => void; onHistory: (id: string) => void; onChanged: (delivery: Delivery) => void; onConflict: () => void
}) {
  const [current, setCurrent] = useState(initialRecord)
  const [revision, setRevision] = useState(0)
  const [reason, setReason] = useState('')
  const [rejecting, setRejecting] = useState(false)
  const [saving, setSaving] = useState(false)
  const inFlight = useRef(false)
  const form = useFormErrors()
  const path = `/api/employee/leave-requests/${recordId}`
  const query = useQuery<Detail<Leave>>(api, path, revision)
  const lastEvent = useQuery<Page<NotificationEvent>>(api,
    listPath('/api/notification-events', { leaveRequestId: recordId, pageSize: 1 }), revision)
  const record = query.data?.data ?? current
  const relevantDelivery = lastEvent.data?.data[0]
  const reload = () => setRevision((value) => value + 1)

  async function run(action: 'approve' | 'reject') {
    if (inFlight.current || query.isLoading || query.error) return
    if (action === 'reject' && !reason.trim()) { form.invalid({ reasonForRejection: 'Vui lòng nhập lý do từ chối.' }); return }
    const payload = action === 'reject'
      ? { reviewerName: 'Operator', reasonForRejection: reason.trim() }
      : { reviewerName: 'Operator' }
    const actionPath = `/api/boss/leave-requests/${recordId}/${action}`
    form.reset()
    inFlight.current = true
    setSaving(true)
    try {
      const result = await api.post<Leave>(actionPath, payload)
      setCurrent(result.data)
      onChanged(result.notification)
      reload()
    } catch (failure) {
      form.fail(failure)
      if (failure instanceof ApiError && failure.status === 409) { reload(); onConflict() }
    } finally {
      inFlight.current = false
      setSaving(false)
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void run(rejecting ? 'reject' : 'approve')
  }

  const status = (key: string) => fieldStatus(form.fields, key)
  return <DetailDrawer title="Chi tiết đơn xin nghỉ" onClose={onClose}>
    <VStack gap={5}>
      {query.error && <ErrorNotice error={query.error} onRetry={reload} />}
      {query.isLoading && !record && <LoadingRows />}
      {record && <>
        <Facts items={[
          ...describe(record),
          ['Trạng thái nghiệp vụ', <BusinessBadge status={record.status} />],
          ['Tạo lúc', formatTime(record.createdAt)],
          ['Cập nhật lúc', formatTime(record.updatedAt)],
        ]} />
        <VStack gap={3}>
          <Heading level={3}>Ảnh hưởng đến ca trực</Heading>
          <Text color="secondary">Sau khi duyệt, hệ thống đối chiếu các phân công để cảnh báo ca thiếu người. Cảnh báo không tự thu hồi quyết định nghỉ.</Text>
          {record.staffingContext?.status === 'UNKNOWN' && <Text color="secondary">Đơn cũ chưa liên kết tài khoản Discord nên chưa đối chiếu được ca trực.</Text>}
          {record.staffingContext?.status === 'CHECKED' && <Text color="secondary">{record.staffingContext.shifts.length} ca được đối chiếu · tổng số người cần bổ sung: {record.staffingContext.shortage}.</Text>}
          {record.staffingContext?.shifts.map((shift) => <VStack key={shift.id} gap={1}>
            <Link href="#business/staffing">{shift.name}</Link>
            <Text type="supporting" color="secondary">Có thể trực {shift.availableStaff} / {shift.minimumStaff} · cần bổ sung {shift.shortage}</Text>
          </VStack>)}
          <Link href="#business/staffing">Xem ca trực và cảnh báo mới nhất</Link>
        </VStack>
        <Divider />
        <VStack gap={3}>
          <Heading level={3}>Giao thông báo Discord</Heading>
          <PrivateCaseChannel record={record} guildUrl={guildUrl} />
          {delivery ? <ResultNotice delivery={delivery} business onHistory={onHistory} />
            : relevantDelivery ? <HStack vAlign="center" gap={2} wrap="wrap">
                <DeliveryBadge status={relevantDelivery.status} />
                <Button size="sm" label="Xem lịch sử" variant="ghost" onClick={() => onHistory(relevantDelivery.id)} />
              </HStack>
              : lastEvent.isLoading ? <LoadingRows /> : lastEvent.error ? <ErrorNotice error={lastEvent.error} onRetry={reload} />
                : <Text type="supporting" color="secondary">Chưa có sự kiện gửi cho bản ghi này.</Text>}
        </VStack>
        {form.error && <ErrorNotice error={form.error} />}
        {record.status === 'pending' && !query.error && <>
          <Divider />
          <Heading level={3}>Xử lý đơn</Heading>
          <form onSubmit={submit} noValidate>
            <FormLayout defaultOptionality="required">
              <Text color="secondary">Người duyệt được xác định từ tài khoản đang đăng nhập.</Text>
              {rejecting && <TextArea label="Lý do từ chối" value={reason} htmlMaxLength={1000}
                onChange={(value) => { setReason(value); form.clear('reasonForRejection') }} isRequired isDisabled={saving}
                status={status('reasonForRejection')} statusVariant="detached" />}
              <HStack gap={2} wrap="wrap">
                <Button label={rejecting ? 'Xác nhận từ chối' : 'Duyệt đơn'} type="submit"
                  variant={rejecting ? 'destructive' : 'primary'} isLoading={saving} isDisabled={query.isLoading} />
                <Button label={rejecting ? 'Quay lại' : 'Từ chối đơn'} variant="secondary" isDisabled={saving || query.isLoading}
                  onClick={() => { form.reset(); setRejecting((value) => !value) }} />
              </HStack>
            </FormLayout>
          </form>
        </>}

      </>}
    </VStack>
  </DetailDrawer>
}

function describe(record: Leave): [string, ReactNode][] {
  return [
    ['Nhân viên', record.employeeName], ['Mã nhân viên', record.employeeID],
    ['Tài khoản Discord', record.employeeDiscordUserId ?? 'Chưa liên kết (dữ liệu cũ)'],
    ['Từ ngày', formatDate(record.fromDate)], ['Đến ngày', formatDate(record.toDate)], ['Lý do xin nghỉ', record.reason],
    ...(record.reviewedBy ? [['Người duyệt', record.reviewedBy] as [string, string]] : []),
    ...(record.rejectionReason ? [['Lý do từ chối', record.rejectionReason] as [string, string]] : []),
  ]
}

import type { ReactNode } from 'react'
import { useState } from 'react'
import { Badge } from '@astryxdesign/core/Badge'
import { Banner } from '@astryxdesign/core/Banner'
import { Button } from '@astryxdesign/core/Button'
import { Drawer, DrawerHeader } from '@astryxdesign/core/Drawer'
import { Layout, LayoutContent } from '@astryxdesign/core/Layout'
import { Pagination } from '@astryxdesign/core/Pagination'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { HStack, VStack } from '@astryxdesign/core/Stack'
import { Text } from '@astryxdesign/core/Text'
import type { ApiError, BusinessStatus, Delivery, DeliveryStatus, EventType, Page } from './api'

const dateTime = new Intl.DateTimeFormat('vi-VN', { dateStyle: 'short', timeStyle: 'short', timeZone: 'Asia/Ho_Chi_Minh' })
export const formatTime = (value?: string | null) => value ? dateTime.format(new Date(value)) : '—'
export const formatDate = (value: string) => value.split('-').reverse().join('/')

const businessNames: Record<BusinessStatus, string> = {
  pending: 'Chờ xử lý',
  approved: 'Đã duyệt',
  rejected: 'Từ chối',
  accepted: 'Đã nhận ca', declined: 'Đã từ chối', open: 'Đang thiếu người', resolved: 'Đã đủ người',
}
export const deliveryNames: Record<DeliveryStatus, string> = {
  PENDING: 'Chờ gửi', SENDING: 'Đang gửi', SENT: 'Đã gửi',
  FAILED: 'Gửi thất bại', UNKNOWN: 'Chưa rõ kết quả', SUPERSEDED: 'Đã có bản mới',
}
export const eventNames: Record<EventType, string> = {
  leave: 'Xin nghỉ',
  deployment: 'Deployment', alert: 'System Alert', activity: 'Activity',
  coverage: 'Thiếu người trực', invitation: 'Lời mời ca thay',
}

export function BusinessBadge({ status }: { status: BusinessStatus }) {
  const variant = status === 'pending' || status === 'open' ? 'warning' : status === 'rejected' ? 'error' : status === 'declined' ? 'neutral' : 'success'
  return <Badge variant={variant} label={businessNames[status]} />
}

export function DeliveryBadge({ status }: { status: DeliveryStatus }) {
  const variant = status === 'FAILED' ? 'error' : status === 'UNKNOWN' ? 'warning'
    : status === 'SENT' ? 'success' : status === 'SENDING' ? 'info' : 'neutral'
  return <Badge variant={variant} label={deliveryNames[status]} />
}

export function ResultNotice({ delivery, business = false, onHistory }: {
  delivery: Delivery; business?: boolean; onHistory?: (id: string) => void
}) {
  const prefix = business ? 'Đã ghi nhận nghiệp vụ. ' : ''
  const notices = {
    SENT: ['success', 'Đã gửi Discord.', 'Thông báo đã được Discord xác nhận.'],
    FAILED: ['error', 'Gửi Discord thất bại.', 'Thông báo đã được lưu. Xem lịch sử để kiểm tra và thử gửi lại.'],
    UNKNOWN: ['warning', 'Chưa rõ kết quả gửi Discord.', 'Discord có thể đã nhận thông báo. Gửi lại có thể tạo tin nhắn trùng.'],
    PENDING: ['info', 'Thông báo đang chờ gửi.', 'Xem trạng thái mới nhất và tùy chọn gửi lại trong lịch sử.'],
    SENDING: ['info', 'Thông báo đang được gửi.', 'Tải lại lịch sử để kiểm tra kết quả.'],
    SUPERSEDED: ['info', 'Đã có phiên bản nghiệp vụ mới hơn.', 'Mở lịch sử để tìm sự kiện mới nhất.'],
  } as const
  const [status, title, copy] = notices[delivery.status]
  const retry = delivery.retryAfterAt ? ` Có thể thử lại từ ${formatTime(delivery.retryAfterAt)}.` : ''
  return <output aria-live="polite">
    <Banner
      status={status}
      title={prefix + title}
      description={copy + retry}
      endContent={onHistory && <Button size="sm" variant="ghost" label="Xem lịch sử" onClick={() => onHistory(delivery.eventId)} />}
    />
  </output>
}

export function ErrorNotice({ error, onRetry }: { error: ApiError | Error; onRetry?: () => void }) {
  return <output aria-live="polite">
    <Banner status="error" title={error.message} endContent={onRetry && <Button size="sm" variant="ghost" label="Tải lại" onClick={onRetry} />} />
  </output>
}

export const fieldStatus = (fields: Record<string, string>, name: string) =>
  fields[name] ? { type: 'error' as const, message: fields[name] } : undefined

export function useFormErrors() {
  const [error, setError] = useState<ApiError | Error>()
  const [fields, setFields] = useState<Record<string, string>>({})
  return {
    error,
    fields,
    clear: (name: string) => {
      setFields((current) => ({ ...current, [name]: '' }))
      setError(undefined)
    },
    reset: () => { setFields({}); setError(undefined) },
    invalid: (problems: Record<string, string>) => {
      setFields(problems)
      setError(new Error('Kiểm tra các trường được đánh dấu.'))
    },
    fail: (failure: unknown) => {
      const error = failure as ApiError
      setError(error)
      setFields(error.fields ?? {})
    },
  }
}

export function LoadingRows() {
  return <VStack gap={2} aria-busy="true" aria-label="Đang tải dữ liệu" role="status">
    {[0, 1, 2].map((index) => <Skeleton key={index} index={index} height="2.25rem" />)}
  </VStack>
}

export function ListPages<T>({ data, onChange }: { data?: Page<T>; onChange: (page: number) => void }) {
  return data && data.total > data.pageSize
    ? <Pagination label="Phân trang" page={data.page} totalItems={data.total} pageSize={data.pageSize}
        onChange={onChange} variant="compact" />
    : null
}

export function DetailDrawer({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const onOpenChange = (open: boolean) => { if (!open) onClose() }
  return <Drawer isOpen onOpenChange={onOpenChange} label={title} padding={0} width="31rem">
    <Layout
      header={<DrawerHeader title={title} endContent={<Button label="Đóng" variant="ghost" size="sm" onClick={onClose} />} />}
      content={<LayoutContent padding={5} label="Nội dung chi tiết">{children}</LayoutContent>}
    />
  </Drawer>
}

export function Facts({ items }: { items: [string, ReactNode][] }) {
  return <VStack as="dl" gap={3} style={{ margin: 0 }}>
    {items.map(([label, content]) => <HStack key={label} gap={1} wrap="wrap" hAlign="between" vAlign="start">
      <dt><Text as="span" type="supporting" color="secondary">{label}</Text></dt>
      <dd style={{ margin: 0, overflowWrap: 'anywhere' }}><Text as="span" type="supporting" weight="medium">{content ?? '—'}</Text></dd>
    </HStack>)}
  </VStack>
}

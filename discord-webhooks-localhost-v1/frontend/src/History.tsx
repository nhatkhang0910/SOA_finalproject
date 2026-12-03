import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { AlertDialog } from '@astryxdesign/core/AlertDialog'
import { Button } from '@astryxdesign/core/Button'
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
import { ApiError, listPath, useQuery } from './api'
import type { Api, Delivery, Detail, NotificationEvent, Page } from './api'
import { DeliveryBadge, deliveryNames, DetailDrawer, ErrorNotice, eventNames, Facts, formatTime, ListPages, LoadingRows, ResultNotice } from './ui'

const route = '/api/notification-events'
const typeOptions = [{ value: '', label: 'Tất cả loại sự kiện' }, ...Object.entries(eventNames).map(([value, label]) => ({ value, label }))]
const statusOptions = [{ value: '', label: 'Tất cả trạng thái' }, ...Object.entries(deliveryNames).map(([value, label]) => ({ value, label }))]

export default function History({ api, activeEventId }: { api: Api; activeEventId?: string }) {
  const [type, setType] = useState('')
  const [status, setStatus] = useState('')
  const [search, setSearch] = useState('')
  const [q, setQ] = useState('')
  const [page, setPage] = useState(1)
  const [revision, setRevision] = useState(0)
  const [selected, setSelected] = useState<NotificationEvent>()
  const compact = useMediaQuery('(max-width: 53rem)')
  const eventId = activeEventId ?? selected?.id
  const query = useQuery<Page<NotificationEvent>>(api, listPath(route, { type, status, q, page }), revision)
  const reload = () => setRevision((value) => value + 1)
  const columns: TableColumn<NotificationEvent>[] = [
    { key: 'title', header: 'Sự kiện', renderCell: (item) => <Button label={item.title} size="sm" variant="ghost" onClick={() => setSelected(item)}>
        <Text as="span" type="label" style={{ whiteSpace: 'normal', overflowWrap: 'anywhere', textAlign: 'start' }}>{item.title}</Text>
      </Button> },
    { key: 'type', header: 'Loại', renderCell: (item) => eventNames[item.type] ?? item.type },
    { key: 'status', header: 'Giao Discord', renderCell: (item) => <DeliveryBadge status={item.status} /> },
    { key: 'occurredAt', header: 'Thời điểm', renderCell: (item) => formatTime(item.occurredAt) },
  ]

  function applySearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setQ(search.trim())
    setPage(1)
  }

  function close() {
    setSelected(undefined)
    if (activeEventId) window.location.hash = 'history'
  }

  return <VStack gap={5} padding={6}>
      <form onSubmit={applySearch}>
        <FormLayout>
          <Grid columns={{ minWidth: 200, max: 3 }} gap={3}>
            <TextInput type="search" label="Tìm sự kiện" placeholder="Tiêu đề, nguồn hoặc nội dung" value={search}
              onChange={setSearch} />
            <Selector label="Loại sự kiện" value={type} options={typeOptions}
              onChange={(value) => { setType(value ?? ''); setPage(1) }} />
            <Selector label="Trạng thái gửi" value={status} options={statusOptions}
              onChange={(value) => { setStatus(value ?? ''); setPage(1) }} />
          </Grid>
          <HStack gap={2} wrap="wrap">
            <Button type="submit" label="Tìm kiếm" variant="secondary" size="sm" />
            <Button label="Tải lại" variant="ghost" size="sm" isDisabled={query.isLoading} onClick={reload} />
          </HStack>
        </FormLayout>
      </form>
      {query.error && <ErrorNotice error={query.error} onRetry={reload} />}
      {query.isLoading && <LoadingRows />}
      {query.data && <>
        <Text color="secondary" type="supporting">{query.data.total} sự kiện · Giờ Việt Nam</Text>
        <VStack isScrollable style={{ maxWidth: '100%' }}>
          <Table idKey="id" data={query.data.data} density="compact" hasHover
            emptyState={<EmptyState title={type || status || q ? 'Không có sự kiện phù hợp' : 'Chưa có sự kiện'}
              description={type || status || q ? 'Hãy thay đổi bộ lọc hoặc từ khóa tìm kiếm.' : 'Thao tác nghiệp vụ hoặc gửi thông báo mẫu để tạo sự kiện.'} isCompact />}
            columns={compact ? columns.filter(({ key }) => key === 'title' || key === 'status') : columns} />
        </VStack>
        <ListPages data={query.data} onChange={setPage} />
      </>}
      {eventId && <HistoryDetail key={eventId} api={api} eventId={eventId}
        initial={selected?.id === eventId ? selected : undefined} onClose={close} onRetried={reload} />}
  </VStack>
}

function HistoryDetail({ api, eventId, initial, onClose, onRetried }: {
  api: Api; eventId: string; initial?: NotificationEvent; onClose: () => void; onRetried: () => void
}) {
  const [current, setCurrent] = useState(initial)
  const [revision, setRevision] = useState(0)
  const [confirm, setConfirm] = useState(false)
  const [saving, setSaving] = useState(false)
  const [result, setResult] = useState<Delivery>()
  const [error, setError] = useState<Error>()
  const inFlight = useRef(false)
  const query = useQuery<Detail<NotificationEvent>>(api, `${route}/${eventId}`, revision)
  const item = query.data?.data ?? current
  const reload = () => setRevision((value) => value + 1)
  const canRetry = item && ['FAILED', 'UNKNOWN', 'PENDING'].includes(item.status)
  const retryNotReady = !!item?.retryAfterAt && new Date(item.retryAfterAt).getTime() > Date.now()

  async function retry(confirmUnknown: boolean) {
    if (inFlight.current || !canRetry || query.isLoading || query.error || retryNotReady) return
    inFlight.current = true
    setConfirm(false)
    setSaving(true)
    setError(undefined)
    try {
      const response = await api.post<NotificationEvent>(`${route}/${eventId}/retry`, confirmUnknown ? { confirmUnknown } : {})
      setCurrent(response.data)
      setResult(response.notification)
      onRetried()
      reload()
    } catch (failure) {
      setError(failure as Error)
      if (failure instanceof ApiError && failure.status === 409) { reload(); onRetried() }
    } finally {
      inFlight.current = false
      setSaving(false)
    }
  }

  return <>
    <DetailDrawer title="Chi tiết thông báo" onClose={onClose}>
      <VStack gap={5}>
        {query.error && <ErrorNotice error={query.error} onRetry={reload} />}
        {query.isLoading && !item && <LoadingRows />}
        {item && <>
          <VStack gap={2} style={{ overflowWrap: 'anywhere' }}>
            <Heading level={3}>{item.title}</Heading>
            <Text style={{ whiteSpace: 'pre-wrap' }}>{item.description}</Text>
          </VStack>
          <Facts items={[
            ['Loại sự kiện', eventNames[item.type] ?? item.type],
            ['Nguồn', item.source === 'demo-lab' ? 'demo-lab · Dữ liệu mô phỏng' : item.source],
            ['Tạo lúc', formatTime(item.occurredAt)],
            ...(item.actor ? [['Người thực hiện', item.actor] as [string, string]] : []),
          ]} />
          <Divider />
          <Heading level={3}>Giao thông báo Discord</Heading>
          {result && <ResultNotice delivery={result} />}
          <Facts items={[
            ['Trạng thái gửi', <DeliveryBadge status={item.status} />],
            ['Số lần thử', item.attemptCount],
            ['Lần thử gần nhất', formatTime(item.lastAttemptAt)],
            ['Mã tin nhắn Discord', item.discordMessageId],
            ...(item.lastErrorCode ? [['Mã lỗi', item.lastErrorCode] as [string, string]] : []),
            ...(item.retryAfterAt ? [['Có thể thử lại từ', formatTime(item.retryAfterAt)] as [string, string]] : []),
          ]} />
          {error && <ErrorNotice error={error} />}
          {canRetry && !query.error && <HStack gap={2} wrap="wrap">
            <Button label="Thử gửi lại" variant="primary" isLoading={saving} isDisabled={query.isLoading || retryNotReady}
              onClick={() => item.status === 'UNKNOWN' ? setConfirm(true) : void retry(false)} />
            <Button label="Tải lại trạng thái" variant="ghost" isDisabled={query.isLoading || saving} onClick={reload} />
          </HStack>}
          <Divider />
          <details>
            <summary><Text as="span" type="label">Dữ liệu sự kiện</Text></summary>
            <Text type="code" style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{JSON.stringify(item.payload, null, 2)}</Text>
          </details>
        </>}
      </VStack>
    </DetailDrawer>
    <AlertDialog isOpen={confirm} onOpenChange={setConfirm} title="Gửi lại thông báo?"
      description="Discord có thể đã nhận thông báo trước đó. Xác nhận nếu bạn chấp nhận khả năng tạo thêm một tin nhắn."
      cancelLabel="Quay lại" actionLabel="Xác nhận gửi lại" onAction={() => void retry(true)} />
  </>
}

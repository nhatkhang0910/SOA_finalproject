import { useEffect, useState } from 'react'

export type Page<T> = { data: T[]; page: number; pageSize: number; total: number }
export type Detail<T> = { data: T }
export type DeliveryStatus = 'PENDING' | 'SENDING' | 'SENT' | 'FAILED' | 'UNKNOWN' | 'SUPERSEDED'
export type BusinessStatus = 'pending' | 'approved' | 'rejected' | 'accepted' | 'declined' | 'open' | 'resolved'
export type BusinessKind = 'leave'
export type BusinessView = BusinessKind | 'staffing' | 'invitation'
export type LabType = 'deployment' | 'alert' | 'activity'
export type EventType = BusinessKind | LabType | 'coverage' | 'invitation'
export type EmbedField = { name: string; value: string; inline?: boolean }
export type Delivery = {
  eventId: string
  status: DeliveryStatus
  discordMessageId: string | null
  attemptCount: number
  lastErrorCode: string | null
  retryAfterAt: string | null
}
export type NotificationEvent = Omit<Delivery, 'eventId'> & {
  id: string
  type: EventType
  source: string
  title: string
  description: string
  payload: { fields?: EmbedField[] } & Record<string, unknown>
  occurredAt: string
  actor: string | null
  leaveRequestId: string | null
  coverageAlertId?: string | null
  shiftInvitationId?: string | null
  businessVersion: number | null
  lastAttemptAt: string | null
}
export type WriteResult<T> = { data: T; message: string; notification: Delivery }

type BaseRecord = {
  id: string
  status: BusinessStatus
  createdAt: string
  updatedAt: string
  discordMessageId: string | null
  version: number
  discordChannelId?: string | null
  channelProvisioning?: ChannelProvisioning
}
export type Leave = BaseRecord & {
  employeeID: string
  employeeName: string
  reason: string
  fromDate: string
  toDate: string
  reviewedBy: string | null
  rejectionReason: string | null
  employeeDiscordUserId?: string | null
  staffingContext?: { status: 'CHECKED' | 'UNKNOWN'; shortage: number; shifts: WorkShift[] }
}
export type ShiftAssignment = { id: string; discordUserId: string; displayName: string; available: boolean }
export type WorkShift = {
  id: string; name: string; startsAt: string; endsAt: string; minimumStaff: number
  availableStaff: number; shortage: number; assignments: ShiftAssignment[]
}
export type CoverageAlert = BaseRecord & {
  shiftId: string; shiftName: string; startsAt: string; endsAt: string
  minimumStaff: number; availableStaff: number; shortage: number
}
export type ShiftInvitation = BaseRecord & {
  shiftId: string; shiftName: string; startsAt: string; endsAt: string
  inviteeDiscordUserId: string; inviteeName: string; createdBy: string; respondedAt: string | null
}
export type ChannelProvisioning = 'NONE' | 'PENDING' | 'CREATING' | 'READY' | 'FAILED' | 'UNKNOWN'
export type EmployeeIdentity = { id: string; displayName: string; employeeId?: string | null; fullName?: string | null }
export type EmployeeSession = { authenticated: boolean; onboardingRequired?: boolean; guildUrl?: string; user?: EmployeeIdentity; csrfToken?: string; isOperator?: boolean; loginEnabled?: boolean }

type ValidationItem = { loc?: (string | number)[]; msg?: string; type?: string }

export class ApiError extends Error {
  constructor(public status: number, detail: string | ValidationItem[] | undefined) {
    const fallback = 'Máy chủ chưa thể xử lý yêu cầu. Vui lòng thử lại.'
    const message = status === 0 ? 'Không kết nối được với máy chủ. Vui lòng thử lại.'
      : status === 401 ? 'Đăng nhập Discord để tiếp tục.'
      : typeof detail === 'string' && detail ? detail
      : status === 404 ? 'Không tìm thấy bản ghi.'
      : status === 409 ? 'Thao tác xung đột với trạng thái hiện tại. Hãy tải lại dữ liệu.'
      : status === 422 ? 'Kiểm tra các trường được đánh dấu.'
      : fallback
    super(message)
    if (Array.isArray(detail)) {
      for (const item of detail) {
        const field = typeof item.loc?.[1] === 'string' ? item.loc[1] : ''
        if (!field) continue
        this.fields[field] = item.type === 'missing' || item.type === 'string_too_short'
          ? 'Vui lòng nhập giá trị.'
          : item.type === 'string_too_long'
            ? 'Nội dung vượt quá độ dài cho phép.'
            : item.type?.includes('date')
              ? 'Ngày không hợp lệ.'
              : item.type?.includes('int')
                ? 'Vui lòng nhập số nguyên hợp lệ.'
                : item.msg || 'Giá trị không hợp lệ.'
      }
    }
  }

  fields: Record<string, string> = {}
}

function createClient(csrfToken?: string) {
  const writes = new Map<string, { key: string; promise?: Promise<unknown> }>()

  async function request<T>(path: string, init?: RequestInit): Promise<T> {
    const headers = new Headers(init?.headers)
    if (csrfToken !== undefined && init?.method === 'POST') headers.set('X-CSRF-Token', csrfToken)
    let response: Response
    try {
      response = await fetch(path, { ...init, headers, credentials: 'same-origin', cache: 'no-store' })
    } catch (error) {
      if (init?.signal?.aborted) throw error
      throw new ApiError(0, undefined)
    }
    const body = await response.json().catch(() => undefined)
    if (!response.ok || !body) throw new ApiError(response.ok ? 502 : response.status, body?.detail)
    return body as T
  }

  async function post<T>(path: string, payload: object): Promise<WriteResult<T>> {
    const body = JSON.stringify(payload)
    const operation = JSON.stringify([path, body])
    const write = writes.get(operation) ?? { key: crypto.randomUUID() }
    if (write.promise) return write.promise as Promise<WriteResult<T>>
    writes.set(operation, write)
    const promise = request<WriteResult<T>>(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Idempotency-Key': write.key },
      body,
    })
    write.promise = promise
    try {
      const result = await promise
      writes.delete(operation)
      return result
    } catch (error) {
      if (error instanceof ApiError && error.status >= 400 && error.status < 500 && error.status !== 408) {
        writes.delete(operation)
      }
      throw error
    } finally {
      delete write.promise
    }
  }

  return { get: <T,>(path: string, signal?: AbortSignal) => request<T>(path, { signal }), post }
}

export const createApi = (csrfToken: string) => createClient(csrfToken)
export const createStaffApi = (csrfToken: string) => createClient(csrfToken)

export type Api = ReturnType<typeof createApi>

export function useQuery<T>(api: Api, path: string | null, revision = 0) {
  const [state, setState] = useState<{ path: string | null; revision: number; data?: T; error?: ApiError }>({ path: null, revision })
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    void api.get<T>(path, controller.signal).then(
      (data) => { if (!controller.signal.aborted) setState({ path, revision, data }) },
      (error: ApiError) => { if (!controller.signal.aborted) setState({ path, revision, error }) },
    )
    return () => controller.abort()
  }, [api, path, revision])
  const isCurrent = state.path === path && state.revision === revision
  return { data: isCurrent ? state.data : undefined, error: isCurrent ? state.error : undefined, isLoading: !!path && !isCurrent }
}

export function listPath(path: string, options: Record<string, string | number | undefined>) {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(options)) {
    if (value !== undefined && value !== '') query.set(key, String(value))
  }
  return query.size ? `${path}?${query}` : path
}

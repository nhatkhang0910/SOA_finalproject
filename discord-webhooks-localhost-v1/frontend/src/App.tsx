import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AppShell } from '@astryxdesign/core/AppShell'
import { Button } from '@astryxdesign/core/Button'
import { Heading } from '@astryxdesign/core/Heading'
import { Icon } from '@astryxdesign/core/Icon'
import { Layout, LayoutContent } from '@astryxdesign/core/Layout'
import { NavIcon } from '@astryxdesign/core/NavIcon'
import { Section } from '@astryxdesign/core/Section'
import { SideNav, SideNavHeading, SideNavItem, SideNavSection } from '@astryxdesign/core/SideNav'
import { HStack, VStack } from '@astryxdesign/core/Stack'
import { Text } from '@astryxdesign/core/Text'
import { TopNav } from '@astryxdesign/core/TopNav'
import { ApiError, createApi, createStaffApi, type BusinessView } from './api'
import Guide from './Guide'
import History from './History'
import NotificationLab from './NotificationLab'
import Staffing from './Staffing'
import EmployeeOnboarding from './EmployeeOnboarding'
import { ErrorNotice } from './ui'
import type { EmployeeSession } from './api'

const sections = [
  { id: 'business', label: 'Nghiệp vụ', icon: 'viewColumns' },
  { id: 'notifications', label: 'Thông báo', icon: 'warning' },
  { id: 'history', label: 'Lịch sử', icon: 'clock' },
  { id: 'guide', label: 'Hướng dẫn', icon: 'info' },
] as const
type Route = { section: typeof sections[number]['id']; eventId?: string; businessKind?: BusinessView }

function getRoute(): Route {
  const [hash, detail] = window.location.hash.slice(1).split('/')
  const section = sections.find(({ id }) => id === hash)?.id ?? 'business'
  return { section, eventId: section === 'history' && /^[\da-f-]{36}$/i.test(detail ?? '') ? detail : undefined,
    businessKind: section === 'business' && ['leave', 'staffing', 'invitation'].includes(detail) ? detail as BusinessView : 'leave' }
}

export default function App() {
  const [route, setRoute] = useState(getRoute)
  const [employeeSession, setEmployeeSession] = useState<EmployeeSession>({ authenticated: false })
  const [authLoading, setAuthLoading] = useState(true)
  const [authError, setAuthError] = useState<Error>()
  const [logoutPending, setLogoutPending] = useState(false)
  const [logoutError, setLogoutError] = useState<Error>()
  const authGeneration = useRef(0)
  const api = useMemo(() => employeeSession.authenticated && employeeSession.isOperator && employeeSession.csrfToken
    ? createApi(employeeSession.csrfToken) : undefined, [employeeSession.authenticated, employeeSession.user?.id, employeeSession.isOperator, employeeSession.csrfToken])
  const staffApi = useMemo(() => employeeSession.authenticated && employeeSession.user && employeeSession.csrfToken
    ? createStaffApi(employeeSession.csrfToken) : undefined, [employeeSession.authenticated, employeeSession.user?.id, employeeSession.csrfToken])
  const refreshSession = useCallback(async () => {
    const generation = ++authGeneration.current
    try {
      const response = await fetch('/auth/me', { credentials: 'same-origin', cache: 'no-store' })
      if (!response.ok) throw new ApiError(response.status, 'Không tải được phiên Discord. Vui lòng thử lại.')
      const session = await response.json() as EmployeeSession
      if (generation !== authGeneration.current) return
      setEmployeeSession(session)
      setAuthError(undefined)
    } catch (error) {
      if (generation !== authGeneration.current) return
      if (error instanceof ApiError && error.status === 401) {
        setEmployeeSession((current) => ({ ...current, authenticated: false, isOperator: false, user: undefined, csrfToken: undefined }))
      }
      setAuthError(error instanceof Error ? error : new Error('Không tải được phiên Discord.'))
    } finally { if (generation === authGeneration.current) setAuthLoading(false) }
  }, [])
  useEffect(() => {
    const update = () => setRoute(getRoute())
    window.addEventListener('hashchange', update)
    return () => window.removeEventListener('hashchange', update)
  }, [])
  useEffect(() => {
    void refreshSession()
    const refresh = () => { void refreshSession() }
    window.addEventListener('focus', refresh)
    return () => { window.removeEventListener('focus', refresh); authGeneration.current++ }
  }, [refreshSession])

  async function logout() {
    if (logoutPending || !employeeSession.csrfToken) return
    authGeneration.current++
    setLogoutPending(true)
    setLogoutError(undefined)
    try {
      const response = await fetch('/auth/logout', { method: 'POST', credentials: 'same-origin',
        headers: { 'X-CSRF-Token': employeeSession.csrfToken }, cache: 'no-store' })
      if (!response.ok) {
        const body = await response.json().catch(() => undefined)
        throw new ApiError(response.status, body?.detail ?? 'Đăng xuất chưa thành công. Vui lòng thử lại.')
      }
      setEmployeeSession((current) => ({ ...current, authenticated: false, isOperator: false, user: undefined, csrfToken: undefined }))
      await refreshSession()
    } catch (error) { setLogoutError(error instanceof Error ? error : new Error('Đăng xuất chưa thành công.')) }
    finally { setLogoutPending(false) }
  }

  const needsProfile = employeeSession.authenticated && (employeeSession.onboardingRequired || !employeeSession.user?.fullName || !employeeSession.user?.employeeId)
  const onHistory = (id: string) => { window.location.hash = `history/${id}` }
  const workspaceKey = `${employeeSession.user?.id ?? ''}:${employeeSession.csrfToken ?? ''}`
  const heading = sections.find(({ id }) => id === route.section)!.label
  const accessNotice = <OperatorAccess session={employeeSession} />
  return <AppShell
    variant="section"
    contentPadding={0}
    topNav={
      <TopNav label="Phiên demo"
        heading={<Text type="label" weight="semibold">Discord Webhooks</Text>}
        endContent={employeeSession.authenticated && <HStack gap={2} vAlign="center"><Button label="Đăng xuất Discord" size="sm" variant="ghost" onClick={() => void logout()} isLoading={logoutPending} /></HStack>}
      />
    }
    sideNav={
      <SideNav
        header={<SideNavHeading heading="Seminar SOA" headingHref="#business"
          icon={<NavIcon icon={<Icon icon="viewColumns" size="sm" />} />} />}
      >
        <SideNavSection title="Điều hướng" isHeaderHidden>
          {sections.map(({ id, label, icon }) => <SideNavItem key={id} href={`#${id}`} label={label} icon={icon} isSelected={route.section === id} />)}
        </SideNavSection>
      </SideNav>
    }
  >
    <Layout height="auto" contentWidth="77rem" content={
      <LayoutContent padding={0} isScrollable={false}>
        <VStack gap={0}>
          <Section padding={6} paddingBlock={5} dividers={['bottom']}>
            <VStack gap={1}>
              <Heading level={1}>{heading}</Heading>
              <Text color="secondary">{
                route.section === 'business' ? 'Nghỉ phép, giám sát định biên và phối hợp nhận ca thay qua Discord.'
                    : route.section === 'notifications' ? 'Soạn nội dung, thêm các trường và xem trước thông báo gửi đến Discord.'
                    : route.section === 'history' ? 'Tra cứu sự kiện đã lưu và kết quả gửi gần nhất của từng thông báo.'
                      : 'Theo dõi một quy trình từ đơn nghỉ đến ca trực được bổ sung đủ người.'
              }</Text>
              {employeeSession.authenticated && employeeSession.user?.fullName && <Text type="supporting" style={{ overflowWrap: 'anywhere' }}>{employeeSession.user.employeeId} — {employeeSession.user.fullName}</Text>}
            </VStack>
          </Section>
          {authError && <Section padding={6}><ErrorNotice error={authError} onRetry={() => void refreshSession()} /></Section>}
          {logoutError && <Section padding={6}><ErrorNotice error={logoutError} /></Section>}
          {route.section === 'guide' ? <Guide /> : authLoading ? <Section padding={6}><Text>Đang tải phiên đăng nhập…</Text></Section> : authError ? null
            : needsProfile ? <EmployeeOnboarding key={workspaceKey} session={employeeSession} onComplete={refreshSession} />
            : route.section === 'business' ? <Staffing key={workspaceKey} view={route.businessKind ?? 'leave'} session={employeeSession} api={api} staffApi={staffApi}
                  accessNotice={accessNotice} onHistory={onHistory} onViewChange={(view) => { window.location.hash = `business/${view}` }} />
            : !api ? accessNotice : route.section === 'notifications' ? <NotificationLab key={workspaceKey} api={api} onHistory={onHistory} />
            : <History key={workspaceKey} api={api} activeEventId={route.eventId} />}

        </VStack>
      </LayoutContent>
    } />
  </AppShell>
}

function OperatorAccess({ session }: { session: EmployeeSession }) {
  return <Section padding={6}><VStack gap={3} maxWidth="38rem">
    <Heading level={2}>{session.authenticated ? 'Quyền quản trị' : 'Đăng nhập để quản trị'}</Heading>
    <Text color="secondary">{session.authenticated ? 'Bạn cần role Operator trong server Discord để duyệt đơn nghỉ, quản lý ca trực và gửi thông báo.'
      : 'Đăng nhập Discord bằng tài khoản có role Operator để quản lý ca trực, thông báo và lịch sử.'}</Text>
    {!session.authenticated && (session.loginEnabled === false ? <Text>Đăng nhập Discord chưa được cấu hình. Xem hướng dẫn thiết lập của nhóm.</Text>
      : <Button label="Đăng nhập Discord" variant="primary" href="/auth/discord/login" />)}
    <Button label="Đến đơn nghỉ của tôi" variant="secondary" href="#business/leave" />
  </VStack></Section>
}

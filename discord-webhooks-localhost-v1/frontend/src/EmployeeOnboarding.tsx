import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Button } from '@astryxdesign/core/Button'
import { FormLayout } from '@astryxdesign/core/FormLayout'
import { Heading } from '@astryxdesign/core/Heading'
import { Section } from '@astryxdesign/core/Section'
import { HStack, VStack } from '@astryxdesign/core/Stack'
import { Text } from '@astryxdesign/core/Text'
import { TextInput } from '@astryxdesign/core/TextInput'
import { ApiError } from './api'
import type { EmployeeSession } from './api'
import { ErrorNotice, Facts, fieldStatus, useFormErrors } from './ui'

export default function EmployeeOnboarding({ session, onComplete }: { session: EmployeeSession; onComplete: () => Promise<void> }) {
  const [fullName, setFullName] = useState('')
  const [saving, setSaving] = useState(false)
  const inFlight = useRef(false)
  const form = useFormErrors()
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (inFlight.current) return
    const normalized = fullName.trim().replace(/\s+/g, ' ')
    if (normalized.length < 2 || normalized.length > 128) { form.invalid({ fullName: 'Nhập họ tên từ 2 đến 128 ký tự.' }); return }
    inFlight.current = true; setSaving(true); form.reset()
    try {
      const response = await fetch('/auth/profile', { method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': session.csrfToken ?? '' }, body: JSON.stringify({ fullName: normalized }) })
      if (!response.ok) {
        const body = await response.json().catch(() => undefined)
        throw new ApiError(response.status, body?.detail ?? 'Chưa lưu được hồ sơ. Vui lòng thử lại.')
      }
      await onComplete()
    } catch (error) { form.fail(error instanceof ApiError ? error : new ApiError(0, undefined)) }
    finally { inFlight.current = false; setSaving(false) }
  }
  return <Section padding={6}><VStack gap={5} maxWidth="38rem">
    <VStack gap={2}>
      <Heading level={2}>Hoàn tất hồ sơ nhân viên</Heading>
      <Text color="secondary">Nhập họ tên thật một lần để đơn nghỉ, phân công và thông báo luôn dùng đúng danh tính của bạn.</Text>
    </VStack>
    <Facts items={[
      ['Mã nhân viên', session.user?.employeeId ?? 'Được cấp khi lưu hồ sơ'],
      ['Tài khoản Discord', session.user?.displayName ?? ''],
    ]} />
    <form onSubmit={submit} noValidate><FormLayout defaultOptionality="required">
      {form.error && <ErrorNotice error={form.error} />}
      <TextInput label="Họ và tên" value={fullName} onChange={(value) => { setFullName(value); form.clear('fullName') }} autoComplete="name"
        description="Dùng tên đầy đủ để quản lý và đồng nghiệp nhận ra bạn. Họ tên được lưu cho các lần đăng nhập sau."
        isRequired isDisabled={saving} status={fieldStatus(form.fields, 'fullName')} statusVariant="detached" />
      <HStack><Button label="Lưu hồ sơ và tiếp tục" type="submit" variant="primary" isLoading={saving} /></HStack>
    </FormLayout></form>
    {session.guildUrl && <HStack><Button label="Mở server Discord" href={session.guildUrl} variant="secondary" /></HStack>}
    <Text type="supporting" color="secondary">Bạn có thể đăng xuất ở thanh trên để dùng tài khoản Discord khác.</Text>
  </VStack></Section>
}

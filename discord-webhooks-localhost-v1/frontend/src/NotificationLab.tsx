import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Button } from '@astryxdesign/core/Button'
import { Card } from '@astryxdesign/core/Card'
import { CheckboxInput } from '@astryxdesign/core/CheckboxInput'
import { Divider } from '@astryxdesign/core/Divider'
import { FormLayout } from '@astryxdesign/core/FormLayout'
import { Grid, GridSpan } from '@astryxdesign/core/Grid'
import { Heading } from '@astryxdesign/core/Heading'
import { Selector } from '@astryxdesign/core/Selector'
import { HStack, VStack } from '@astryxdesign/core/Stack'
import { Text } from '@astryxdesign/core/Text'
import { TextArea } from '@astryxdesign/core/TextArea'
import { TextInput } from '@astryxdesign/core/TextInput'
import type { Api, Delivery, EmbedField, LabType, NotificationEvent } from './api'
import { ErrorNotice, fieldStatus, ResultNotice, useFormErrors } from './ui'

const categories = [
  { value: 'activity', label: 'Hoạt động' },
  { value: 'deployment', label: 'Triển khai' },
  { value: 'alert', label: 'Cảnh báo' },
]
type Props = { api: Api; onHistory: (id: string) => void }
type ExtraField = EmbedField & { id: string }

export default function NotificationLab({ api, onHistory }: Props) {
  const [type, setType] = useState<LabType>('activity')
  const [values, setValues] = useState({ source: 'demo-lab', title: '', description: '', externalId: '' })
  const [fields, setFields] = useState<ExtraField[]>([])
  const [result, setResult] = useState<Delivery>()
  const [saving, setSaving] = useState(false)
  const inFlight = useRef(false)
  const form = useFormErrors()
  const change = (name: keyof typeof values, value: string) => {
    setValues((current) => ({ ...current, [name]: value }))
    form.clear(name)
    setResult(undefined)
  }
  const changeField = (id: string, change: Partial<EmbedField>) => {
    setFields((current) => current.map((field) => field.id === id ? { ...field, ...change } : field))
    form.clear('fields')
    form.clear('description')
    for (const key of Object.keys(change)) form.clear(`${id}.${key}`)
    setResult(undefined)
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (inFlight.current) return
    const source = values.source.trim()
    const title = values.title.trim()
    const description = values.description.trim()
    const externalId = values.externalId.trim()
    const extra = fields.map(({ name, value, inline }) => ({ name: name.trim(), value: value.trim(), inline: !!inline }))
    const problems: Record<string, string> = {}
    if (!source) problems.source = 'Vui lòng nhập nguồn gửi.'
    else if ([...source].length > 128) problems.source = 'Nguồn gửi tối đa 128 ký tự.'
    if (!title) problems.title = 'Vui lòng nhập tiêu đề.'
    else if ([...title].length > 256) problems.title = 'Tiêu đề tối đa 256 ký tự.'
    if (!description) problems.description = 'Vui lòng nhập nội dung.'
    else if ([...description].length > 4096) problems.description = 'Nội dung tối đa 4096 ký tự.'
    if ([...externalId].length > 128) problems.externalId = 'Mã tham chiếu tối đa 128 ký tự.'
    extra.forEach((field, index) => {
      if (!field.name) problems[`${fields[index].id}.name`] = 'Vui lòng nhập tên trường bổ sung.'
      else if ([...field.name].length > 256) problems[`${fields[index].id}.name`] = 'Tên trường tối đa 256 ký tự.'
      if (!field.value) problems[`${fields[index].id}.value`] = 'Vui lòng nhập giá trị trường bổ sung.'
      else if ([...field.value].length > 1024) problems[`${fields[index].id}.value`] = 'Giá trị trường tối đa 1024 ký tự.'
    })
    const length = [...source + title + description].length + extra.reduce((total, field) => total + [...field.name + field.value].length, 0)
    if (length > 6000) problems.description = 'Tổng nội dung embed không được vượt quá 6000 ký tự.'
    if (Object.keys(problems).length) { form.invalid(problems); return }

    inFlight.current = true
    setSaving(true)
    form.reset()
    try {
      const response = await api.post<NotificationEvent>('/api/notification-events', {
        type, source, title, description, fields: extra, ...(externalId ? { externalId } : {}),
      })
      setResult(response.notification)
    } catch (failure) {
      form.fail(failure)
    } finally {
      inFlight.current = false
      setSaving(false)
    }
  }

  return <VStack gap={5} padding={6}>
    {result && <ResultNotice delivery={result} onHistory={onHistory} />}
    <Grid columns={{ minWidth: 315, max: 2 }} gap={8} align="start">
      <VStack gap={4} style={{ minWidth: 0 }}>
        <VStack gap={1}>
          <Heading level={2}>Soạn thông báo</Heading>
          <Text color="secondary">Một biểu mẫu dùng chung để gửi thông báo đến Discord. Phân loại giúp lọc lịch sử; cách gửi và xử lý lỗi giống nhau.</Text>
        </VStack>
        <form onSubmit={submit} noValidate>
          <FormLayout defaultOptionality="required">
            {form.error && <ErrorNotice error={form.error} />}
            <Selector label="Phân loại" value={type} options={categories} isRequired isDisabled={saving}
              onChange={(value) => { if (value) { setType(value as LabType); setResult(undefined) } }} />
            <TextInput label="Nguồn gửi" description="Tên hệ thống hoặc dịch vụ phát thông báo. Dùng demo-lab khi gửi dữ liệu mô phỏng."
              value={values.source} onChange={(value) => change('source', value)} status={fieldStatus(form.fields, 'source')} statusVariant="detached" isRequired isDisabled={saving} />
            <TextInput label="Tiêu đề" value={values.title} onChange={(value) => change('title', value)}
              status={fieldStatus(form.fields, 'title')} statusVariant="detached" isRequired isDisabled={saving} />
            <TextArea label="Nội dung" value={values.description} onChange={(value) => change('description', value)}
              rows={4} status={fieldStatus(form.fields, 'description')} statusVariant="detached" isRequired isDisabled={saving} />
            <TextInput label="Mã tham chiếu" description="Mã deployment, sự cố hoặc hoạt động để tìm trong lịch sử; không hiển thị trong embed."
              value={values.externalId} onChange={(value) => change('externalId', value)} status={fieldStatus(form.fields, 'externalId')} statusVariant="detached" isOptional isDisabled={saving} />
            <VStack gap={4}>
              <VStack gap={1}>
                <Heading level={3}>Trường bổ sung</Heading>
                <Text color="secondary">Thêm tối đa 25 cặp tên và giá trị. Tổng nội dung embed tối đa 6000 ký tự.</Text>
              </VStack>
              {fields.map((field, index) => <VStack key={field.id} gap={3}>
                <Grid columns={{ minWidth: 155, max: 2 }} gap={3}>
                  <TextInput label={`Tên trường ${index + 1}`} value={field.name} onChange={(name) => changeField(field.id, { name })}
                    status={fieldStatus(form.fields, `${field.id}.name`) ?? fieldStatus(form.fields, 'fields')} statusVariant="detached" isRequired isDisabled={saving} />
                  <TextArea label={`Giá trị trường ${index + 1}`} rows={2} value={field.value} onChange={(value) => changeField(field.id, { value })}
                    status={fieldStatus(form.fields, `${field.id}.value`)} statusVariant="detached" isRequired isDisabled={saving} />
                </Grid>
                <HStack gap={3} hAlign="between" vAlign="center" wrap="wrap">
                  <CheckboxInput label={`Xếp cùng hàng ${index + 1}`} value={!!field.inline} onChange={(inline) => changeField(field.id, { inline })} isDisabled={saving} />
                  <Button label={`Xóa trường ${index + 1}`} variant="ghost" size="sm" isDisabled={saving}
                    onClick={() => { setFields((current) => current.filter((item) => item.id !== field.id)); form.reset(); setResult(undefined) }} />
                </HStack>
                <Divider />
              </VStack>)}
              <Button label="Thêm trường" variant="secondary" isDisabled={saving || fields.length >= 25}
                onClick={() => { setFields((current) => [...current, { id: crypto.randomUUID(), name: '', value: '', inline: false }]); setResult(undefined) }} />
            </VStack>
            <Button label="Gửi thông báo" type="submit" variant="primary" isLoading={saving} />
          </FormLayout>
        </form>
      </VStack>
      <VStack as="section" role="region" aria-label="Xem trước thông báo" gap={3} style={{ minWidth: 0 }}>
        <Heading level={2}>Xem trước embed</Heading>
        <Card variant="muted" padding={5}>
          <VStack gap={3} style={{ overflowWrap: 'anywhere' }}>
            <Text type="supporting" color="secondary">{values.source.trim() || 'Nguồn gửi'} · {categories.find((category) => category.value === type)?.label}</Text>
            <Divider />
            <Heading level={3}>{values.title.trim() || 'Tiêu đề thông báo'}</Heading>
            <Text style={{ whiteSpace: 'pre-wrap' }}>{values.description.trim() || 'Nội dung thông báo'}</Text>
            <Grid columns={{ minWidth: 140, max: 3 }} gap={3}>
              {fields.map((field) => <GridSpan key={field.id} columns={field.inline ? 1 : 'full'}>
                <VStack gap={1}><Text weight="semibold">{field.name.trim() || 'Tên trường'}</Text><Text style={{ whiteSpace: 'pre-wrap' }}>{field.value.trim() || 'Giá trị'}</Text></VStack>
              </GridSpan>)}
            </Grid>
          </VStack>
        </Card>
        <Text type="supporting" color="secondary">Bản xem trước mô phỏng nội dung. Discord có thể xuống dòng khác theo kích thước cửa sổ.</Text>
      </VStack>
    </Grid>
  </VStack>
}

import { Button } from '@astryxdesign/core/Button'
import { HStack } from '@astryxdesign/core/Stack'
import { Text } from '@astryxdesign/core/Text'
import type { ChannelProvisioning } from './api'

export default function PrivateCaseChannel({ record, guildUrl }: {
  record: { channelProvisioning?: ChannelProvisioning; discordChannelId?: string | null }; guildUrl?: string
}) {
  const state = record.channelProvisioning
  if (!state || state === 'NONE') return null
  const ready = state === 'READY' && /^https:\/\/discord\.com\/channels\/[0-9]{1,24}$/.test(guildUrl ?? '') && /^[0-9]{1,24}$/.test(record.discordChannelId ?? '')
  if (ready) return <HStack><Button label="Mở kênh riêng Discord" href={`${guildUrl}/${record.discordChannelId}`} target="_blank" rel="noopener noreferrer" variant="secondary" size="sm" /></HStack>
  const message = state === 'UNKNOWN'
    ? 'Chưa xác định được kết quả tạo kênh riêng. Quản lý cần đối chiếu trong Lịch sử trước khi thử lại.'
    : state === 'FAILED' ? 'Chưa tạo được kênh riêng. Nghiệp vụ đã lưu; quản lý kiểm tra quyền bot và thử lại từ Lịch sử.'
      : state === 'READY' ? 'Kênh riêng đã được tạo. Mở server Discord để xem kênh của bạn.'
        : 'Đang tạo kênh riêng Discord. Tải lại để xem kết quả.'
  return <Text type="supporting" color="secondary">{message}</Text>
}

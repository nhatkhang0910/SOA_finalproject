import { Divider } from '@astryxdesign/core/Divider'
import { Heading } from '@astryxdesign/core/Heading'
import { Link } from '@astryxdesign/core/Link'
import { VStack } from '@astryxdesign/core/Stack'
import { Text } from '@astryxdesign/core/Text'

const workflows = [
  ['Nhân viên nộp đơn nghỉ', 'Đăng nhập Discord, nhập ngày và lý do trong Nghỉ phép. Danh tính người nộp lấy từ phiên đăng nhập. Quản lý được báo trên Discord và duyệt hoặc từ chối bằng nút trên thẻ hay trên web.'],
  ['Hệ thống phát hiện ca thiếu người', 'Operator tạo ca trực, định biên tối thiểu và phân công ban đầu. Khi một đơn nghỉ được duyệt, hệ thống đối chiếu ca trong khoảng ngày Việt Nam và gửi cảnh báo khi số người có thể trực thấp hơn định biên.'],
  ['Mời và xác nhận ca thay', 'Operator chọn ca thiếu người, nhập tài khoản Discord của người được mời. Người đó phản hồi trong Lời mời ca thay hoặc trên thẻ Discord. Khi nhận ca hợp lệ, hệ thống bổ sung phân công và cập nhật cảnh báo.'],
] as const

export default function Guide() {
  return <VStack as="article" gap={5} padding={6} maxWidth="68ch">
    <VStack gap={2}>
      <Heading level={2}>Một quy trình nghỉ phép và ca trực</Heading>
      <Text>Nhân viên gửi đơn → quản lý duyệt → phát hiện thiếu người → mời người thay → nhân viên nhận ca → cập nhật đủ người.</Text>
      <Text>Thành viên server dùng <Link href="#business/leave">Nghỉ phép</Link> và <Link href="#business/invitation">Lời mời ca thay</Link> cho chính tài khoản của mình. Role Operator quản lý đơn nghỉ, lịch ca, thông báo và lịch sử.</Text>
    </VStack>
    <Divider />
    <VStack gap={4}>
      <Heading level={2}>Ba use case liên thông</Heading>
      {workflows.map(([title, copy]) => <VStack key={title} gap={1}><Heading level={3}>{title}</Heading><Text color="secondary">{copy}</Text></VStack>)}
    </VStack>
    <Divider />
    <VStack gap={2}>
      <Heading level={2}>Diễn tập thống nhất</Heading>
      <Text>Ca sáng cần 3 người A, B, C. A gửi đơn nghỉ và được duyệt, ca còn 2/3 người. Operator nhận cảnh báo thiếu một người và mời D. D nhận ca, hệ thống trở lại 3/3 người và cập nhật cảnh báo đã giải quyết.</Text>
      <Text>Chỉ nghỉ đã duyệt làm giảm số người có thể trực. Lời mời chưa xác nhận chưa được tính vào định biên. Người nhận ca phải không trùng phân công và không có nghỉ đã duyệt trong thời gian đó.</Text>
    </VStack>
    <Divider />
    <VStack gap={2}>
      <Heading level={2}>Webhook và tương tác bot</Heading>
      <Text>Webhook đẩy thông báo chủ động tới Discord. Bot/application interactions xử lý nút duyệt, từ chối và phản hồi lời mời. Trạng thái chuẩn được lưu ở backend; thông báo gửi lỗi không làm mất đơn hoặc quyết định đã lưu.</Text>
      <Text>Cảnh báo thiếu người là cảnh báo nghiệp vụ. Deployment, System Alert và Activity vẫn có trong <Link href="#notifications">biểu mẫu thông báo</Link> để minh họa tích hợp kỹ thuật, dùng chung nội dung và cơ chế giao nhận.</Text>
    </VStack>
    <Divider />
    <VStack gap={2}>
      <Heading level={2}>Kiểm tra kết quả gửi</Heading>
      <Text>Operator mở <Link href="#history">Lịch sử</Link> để lọc loại sự kiện, xem mã lỗi và kết quả gửi gần nhất. Khi kết quả chưa rõ, kiểm tra tin trên Discord trước khi xác nhận gửi lại vì có thể tạo tin trùng.</Text>
      <Text>Thẻ nghỉ chỉ dành cho quản lý. Lời mời và cảnh báo ca không công khai lý do nghỉ của nhân viên.</Text>
    </VStack>
  </VStack>
}

# anniversary_remind — yêu cầu trong chat, 2026-12-18

## Yêu cầu gốc của người dùng

> Tự tạo custom module nhỏ để nghiệm thu:
> Tạo 1 module depend: crm,base 
> Yêu cầu: Nhắc lịch ngày kỷ niệm và sinh nhật cho sale phụ trách res.partner.
> UI: Kanban/List + Form view ticket reminder; Config 2 loại là birthday; anniversary_date config trên res.partner; Ngày nhắc config trong crm > configuration > settings default là 14 ngày. UI chia thành trạng thái todo, sent, done, cancelled, có mail.activity trong form view để ghi lại trạng thái.
> Feat: Chạy cron theo config day tạo ticket nhắc sale phụ trách nếu res.partner không có sale_person thì nhắc cho người thay thế trong crm > configuration > settings default.
> Có menu reminder > my reminders (chỉ hiện thị ticket reminder của bản thân - crm_users); all reminders (tất cả ticker cho crm_manager)
> Chống tạo trùng ticket reminders nếu đã có; (Trừ archived)
> Tự bổ sung AC; edge-case.
> modul name: `anniversary_remind` trong "02_modules/custom"

## Trả lời của người dùng về `sent`

Câu hỏi: Trong ticket, trạng thái `sent` có nghĩa sale đã liên hệ khách và tự đánh dấu, hay hệ thống phải gửi email tự động? Tôi đề xuất sale tự đánh dấu; cron chỉ tạo ticket và mail.activity.

> Sale tự đánh dấu sau khi liên hệ

## Trả lời của người dùng về công ty trên ticket

Câu hỏi: Với partner dùng chung nhiều công ty, ticket nhắc nên thuộc công ty nào? Quy tắc này cần chốt trước khi QA ký AC.

> Công ty chính của sale phụ trách; nếu không có sale thì công ty của sale thay thế

## Trả lời của người dùng về activity đang mở

Câu hỏi: Khi ticket chuyển sang `sent`, `done`, `cancelled` hoặc bị lưu trữ, xử lý mail.activity đang mở thế nào?

> Giữ activity cho sale tự đóng

## Trả lời của người dùng về phạm vi chống trùng

Câu hỏi: Nếu sale đổi sang công ty khác trong cùng kỳ nhắc, hệ thống có được tạo ticket thứ hai cho cùng khách, cùng dịp và cùng năm không? Phương án B: Có. Mỗi công ty được một ticket riêng.

> B.

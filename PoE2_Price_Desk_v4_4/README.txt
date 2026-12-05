PoE2 Price Desk v4.3 — Dark Mode

Cập nhật: tắt ứng dụng, sao lưu main.py cũ, giải nén và thay main.py trong thư mục cũ.
Giữ START.bat và runtime hiện có. Không cần thêm thư viện.

Ctrl+T: rê chuột lên item trong GFN, chụp và kéo chọn tooltip. Cửa sổ chính không tự ẩn/thu nhỏ; lớp chọn vùng tạm thời phủ lên màn hình.
Check giá: giữ nguyên kích thước cửa sổ (kể cả khi maximize), chỉ hiện giá thấp nhất theo currency và bảng listing. Tối đa 10 listing.
Ctrl+H (Windows): khi cửa sổ PoE2 hoặc GeForce NOW đang được chọn và chat đang đóng, nhấn rồi thả phím để gửi Enter → /hideout → Enter. Không dùng khi đang gõ chat. Cửa sổ được nhận diện qua tiêu đề, nên một số cửa sổ trình duyệt/stream có tiêu đề khác có thể không nhận. Ctrl+H bị chặn ở các ứng dụng khác trong lúc Price Desk chạy; thoát Price Desk để trả lại phím tắt. Macro chỉ gửi một lệnh mỗi lần kích hoạt, không tự lặp.

Giữ các chức năng OCR, lọc modifier, Trade API, cache 6 giờ và Luôn nổi của v4.
Nếu dùng Python riêng: python -m pip install -r requirements.txt rồi python main.py.
Chưa kiểm thử thực tế trên Windows/GFN và Trade API. ZIP không chứa runtime hoặc START.bat.

V4.3: Unique chỉ hiện tên và không bao giờ gửi base type trong truy vấn. Xóa tên Unique để hiện lại ô base. Có thể tích modifier/chỉ số tổng khi cần. Rare và các item khác tìm theo base. Nút Bỏ lọc giữ nhận diện item. Nếu 0 kết quả, kiểm tra League và thử Trade Mode Any.

V4.4.0 — ONLINE UPDATE
Chép main.py vào thư mục cũ; giữ runtime và START.bat. Không thêm thư viện.
Chủ chương trình: tạo repository GitHub công khai, nhánh main. Chạy python publish_update.py (hoặc dùng Python của runtime cũ) trong thư mục bản phát hành. Upload nguyên thư mục updates lên repo (giữ đúng đường dẫn, gồm latest.json và x.y.z/main.py), cùng một commit. Các file mẫu 4.4.0 đã tạo sẵn. Không upload runtime, cache, cấu hình, log hoặc thông tin riêng tư.
Người dùng: nhấn Cập nhật ở góc dưới bên phải, nhập owner/repo (không nhập URL). Chỉ chọn repo do bạn quản lý hoặc thực sự tin tưởng. Từ lần mở sau, tự kiểm tra online. Nếu có bản cao hơn, hỏi xác nhận tải/cài; sau đó mở lại START.bat. Muốn đổi hoặc tắt nguồn cập nhật, thoát ứng dụng rồi xóa update_config.json, hoặc chỉnh repo trong file đó.
Mỗi lần phát hành: tăng APP_VERSION trong main.py (vd 4.4.1), chạy publish_update.py và upload hai file mới theo đúng cấu trúc. Không sửa nội dung của phiên bản đã phát hành. Chỉ hỗ trợ cập nhật main.py tương thích thư viện hiện có; nếu có thư viện mới, phải cập nhật runtime riêng.
An toàn: HTTPS, không chuyển hướng, giới hạn kích thước, SHA-256 và cú pháp Python, sao lưu main.py.bak, thay file nguyên tử. SHA-256 không phải chữ ký độc lập; người quản lý repo có thể thay mã và manifest, nên chỉ tin nguồn chính chủ. Nếu lỗi sau khi cài: thoát app, sao chép main.py.bak đè main.py, có thể xóa update_config.json để tắt auto-check. Nếu offline thì vẫn check giá như trước (Trade API vẫn cần mạng); lỗi auto-check ghi vào error.log.
Không có kho GitHub online được tạo sẵn. Chưa kiểm thử trực tiếp trên Windows/GFN hoặc server thật.

# Technical Specification v1.0 — triển khai và nghiệm thu

## 1. Thông số và topology

Một nguồn cấu hình `controller/config.py`: lấy mẫu 5 s; LOW < 20% trong 3 mẫu;
HIGH > 70% trong mẫu mới nhất; tối ưu chỉ chọn phương án tải dự kiến <= 80%;
cooldown link 30 s tính từ thời điểm xác nhận chuyển trạng thái thành công.
Bốn link 100 Mbps: s1:2–s2:2, s1:3–s3:2, s2:3–s4:2, s3:3–s4:3.
Host dùng cổng 1; controller kết nối ngoài băng qua TCP 6653. Cổng host không
bị sleep. Link host không giới hạn 100 Mbps để thử nhiều luồng tổng tải cao.
Đồ thị vật lý cố định được lưu cả khi LLDP không còn thấy link đang ngủ.
Không hỗ trợ thay dây hoặc đổi topology mà không cập nhật config.

## 2. Monitoring và nhu cầu lưu lượng

Port Statistics đo RX/TX bằng byte delta và thời gian monotonic. Mẫu đầu,
counter reset, thời gian không tăng hoặc khoảng lấy mẫu >15 s đều không có
giá trị tải hợp lệ. Bỏ mẫu không tương đương tải bằng 0. Không làm mượt để
tránh biến 3 mẫu LOW thành thêm một cửa sổ trì hoãn không có trong đặc tả.

Mỗi hướng link lấy max(TX đầu nguồn, RX đầu đích); tải link là max hai hướng,
không cộng RX và TX. FlowStats tại switch ingress đo nhu cầu mỗi cặp MAC
có hướng; các TCP/UDP flow cùng cặp MAC được coi là một aggregate.
Khi dự báo, trừ nhu cầu aggregate khỏi tuyến cũ rồi cộng vào tuyến mới,
giữ lại lưu lượng dư chưa gán được. Thiếu nhu cầu của một tuyến hoặc thiếu
mẫu của link active thì không tối ưu/sleep trong vòng đó.

Nhu cầu của một flow mới chưa biết từ gói đầu tiên. Controller cho phép phục
vụ trên tuyến active, đo ở vòng tiếp theo rồi xét lại; đây không phải cơ chế
đặt trước băng thông hoặc bảo đảm không mất gói cho một burst chưa quan sát.

## 3. Định tuyến, Barrier và lỗi

MVP duyệt đường đơn giản trên Diamond; lựa chọn theo công suất dự kiến,
tải đỉnh, rồi số tuyến phải thay đổi. Gom tải chỉ khi toàn mạng vẫn liên thông,
không link nào vượt 80% và công suất giảm. Các đường thay thế trong Diamond
có nội bộ tách rời; mở rộng topology cần xem lại an toàn cập nhật flow.

Cài từng switch từ đích về nguồn, chờ Barrier từng bước; cập nhật ingress sau
khi downstream xác nhận; chỉ sau đó xóa flow trên switch không còn thuộc
đường cũ, rồi chờ Barrier. Theo dõi ErrorMsg theo xid; Barrier không che lỗi
FlowMod. Timeout/lỗi: không sleep, thử phục hồi tuyến cũ và đánh dấu degraded.
Barrier chỉ xác nhận switch xử lý thông điệp, không chứng minh kết nối đầu cuối.
Ping liên tục/iperf và pingall trong demo/benchmark cung cấp kiểm chứng dữ liệu.
Cần khởi động lại controller sau lỗi migration để hết degraded, sau khi đã xử lý nguyên nhân.

Quá tải: thử phân bố trên các link active trước. Chỉ wake một link nếu nó
thực sự giảm tải đỉnh. Nếu mức hiện tại >80% và không có phương án <=80%,
cho phép phương án cứu dịch vụ có tải thấp hơn dù vẫn vượt 80%.
Một aggregate 75 Mbps chuyển sang link 100 Mbps khác vẫn là 75%; không tự
wake tất cả link chỉ vì vượt ngưỡng 70%.

## 4. Sleep/wake và recovery

LOW 3 mẫu toàn mạng -> xét từng link -> kiểm tra liên thông -> lập phương án
gom tải -> migration có Barrier -> kiểm tra không còn tuyến dùng link ->
PortMod PORT_DOWN cả hai đầu -> Barrier và đọc PortDesc xác nhận cả hai đầu.
Chỉ sau xác nhận mới ghi SLEEP và cập nhật cooldown.

Sleep lỗi một phần: cố bật lại cả hai đầu, không báo thành công. State UNKNOWN,
DOWN, WAKING, SLEEPING không được dùng để suy đoán công suất tiết kiệm.
Emergency Wake bỏ qua cooldown; lần Sleep tiếp theo vẫn chờ đủ 30 s.
Wake bật cả hai đầu, xác nhận config/carry state rồi mới cài tuyến dùng link.
Topology Diamond giữ toàn bộ host kết nối nên chỉ ngủ tối đa một link, nhưng
code kiểm tra liên thông thực sự thay vì chỉ kiểm tra số lượng link.

Khi một link active bị lỗi, phục hồi kết nối được ưu tiên hơn công suất và
ngưỡng 80%. Link SLEEP cần thiết sẽ được wake; link lỗi vật lý vẫn DOWN.
Khi controller khởi động/kết nối lại, xóa flow thuộc cookie của ứng dụng,
khôi phục toàn bộ cổng inter-switch đã biết, xác nhận, rồi mới cho tối ưu.
Khi controller chết, nó không thể thực hiện thêm sleep; khôi phục diễn ra
sau khi controller hoạt động lại. Không có watchdog độc lập ngoài controller.

## 5. Dashboard và mô hình năng lượng

ACTIVE: P=2+u W (u giới hạn 0..1 cho mô hình); SLEEP: P=0.2 W.
Chỉ tính bốn link logic, không tính chassis hoặc cổng host. Đây là công suất
giả định, không phải điện thật của Mininet hoặc switch vật lý.

Controller ghi snapshot nguyên tử state.json và power.csv mỗi vòng.
Dashboard chỉ đọc snapshot đã xác nhận; mất file hoặc quá 15 s thì báo stale,
không tiếp tục hiển thị công suất/link giả định. Biểu đồ không cần CDN.

E = tổng P(t_k) * delta_t_k theo phép giữ giá trị mẫu bên trái. Độ phân giải
là chu kỳ polling, không phải đo điện liên tục tại từng thời điểm PortMod.
Khoảng thiếu dữ liệu không được xem là công suất 0. Benchmark cắt đúng cửa
sổ đo, xuất energy_coverage và để trống energy_j nếu không đủ độ phủ;
energy_observed_j chỉ là tổng phần quan sát được, không thay cho tổng năng lượng.

## 6. Demo và 24 lượt benchmark

`sudo bash demo.sh`: chờ link ngủ; chọn host nguồn tại đầu link ngủ (bậc 1
trong cây active), gửi hai aggregate tới hai switch láng giềng vật lý của nó.
Mỗi aggregate lần lượt 5 -> 75 -> 5 Mbps, mỗi pha 40 s. Khi wake, hai nhánh
có thể mang 75 Mbps mỗi nhánh thay vì dồn vào cùng một cổng 100 Mbps.
Chỉ coi demo đạt khi có WAKE, SLEEP trong giai đoạn workload và pingall cuối
không mất gói. Kết quả lưu demo-result.json, kèm loss và khoảng mất trả lời ping liên tục dài nhất
trong workload (demo-ping.txt). Cần xem chỉ số này khi nghiệm thu chất lượng;
trạng thái passed chỉ xác nhận sleep/wake, có log ping hợp lệ và pingall cuối,
không tự chứng nhận mọi mức QoS. Demo chưa thay thế kiểm thử lỗi link.

`sudo bash demo.sh --interactive`: thử `pingall`, tạo tải bằng iperf3, dùng
`link sX sY down/up` để kiểm tra failure recovery. Chỉ làm lỗi link đang ACTIVE
trong dashboard; sau wake dự phòng, chạy lại pingall và kiểm tra events.jsonl.

`sudo bash benchmark.sh`: 10%, 40%, 75%, step 10->75->10% trên h1->h4;
2 chế độ x3 lần =24. Mỗi lần dựng lại mạng/controller, warmup 45 s giống nhau,
đo 180 s. Step có ba pha 60 s. Lưu JSON receiver iperf3 để tính throughput,
UDP packet loss; ping 0.2 s để tính RTT/loss; power.csv để tính J và link active.
Bộ step một aggregate không bắt buộc wake, do chuyển một aggregate không giảm
được tải đỉnh; demo hai aggregate bên trên kiểm tra wake vì năng lực.
Không dùng thông số khác nhau giữa baseline và energy trong benchmark.

Mỗi kịch bản có trung bình/độ lệch chuẩn; chỉ tính Saving=(Ebase-Eenergy)/Ebase
khi đủ 3 lượt hợp lệ ở cả hai chế độ. Không đặt trước mức tiết kiệm bắt buộc.
Các lượt failed/incomplete phải được điều tra, không loại bỏ im lặng.

## Nghiệm thu trên Linux còn phải chạy

- Demo tự động và 24 lượt benchmark bằng dependency/OVS thực tế.
- Ping liên tục trong migration; kiểm tra không mất kết nối kéo dài.
- Failure khi đang có một link sleep; kiểm tra emergency wake và tuyến thay thế.
- Restart controller khi link đang sleep; kiểm tra các cổng được khôi phục.
- Burst/multi-flow, tải dao động gần ngưỡng, không sleep lại trước cooldown.
- Đối chiếu state.json với `ovs-ofctl -O OpenFlow13 dump-ports-desc s1` và flow table.

Unit tests dùng transport OpenFlow giả lập để kiểm tra thứ tự/lỗi, không thay
thế việc chạy Ryu/OVS. Các kết quả đo chưa chạy không được tạo giả.

## Nguồn API

[Ryu OpenFlow 1.3 reference](https://ryu.readthedocs.io/en/latest/ofproto_v1_3_ref.html)
cho OFPPortMod, OFPBarrierRequest/Reply, PortDesc, PortStats và FlowStats.

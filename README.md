# SDN Energy-Aware Routing & Link Sleeping

Triển khai Technical Specification v1.0 cho Mininet + Open vSwitch + Ryu + OpenFlow 1.3.
Phạm vi MVP: Diamond 4 switch, 4 host, 4 link inter-switch 100 Mbps.

## Trạng thái

Đã triển khai mã nguồn cho cả 6 bước: cấu hình, topology, monitoring, routing,
sleep/wake, dashboard và bộ chạy demo/benchmark. Unit test chạy độc lập với
Mininet. **Chưa nghiệm thu chạy thật trên Mininet/OVS trong môi trường Windows
của phiên chỉnh sửa này; chưa có 24 lượt đo thực tế.**

Các CSV cũ nằm trực tiếp trong `results/` thuộc thử nghiệm trước đây (10 Mbps).
Không dùng các file đó làm kết quả của bản v1.0.

## Chạy trên máy Linux có sẵn môi trường lab

Cần quyền root cho Mininet; Python chạy script phải import được `mininet`,
`ryu`, `networkx`, `flask`; cần các lệnh `ovs-vsctl`, `ovs-ofctl`, `iperf3`,
`arping`, `ping` và dịch vụ Open vSwitch đang chạy. Môi trường cũ của nhóm dùng
Python 3.8; cần kiểm tra tương thích Ryu/eventlet trong VM trước khi chạy.
Script kiểm tra dependency và từ chối chiếm cổng/bridge đang thuộc phiên khác.

```bash
# Demo tự động: ngủ khi nhàn rỗi, 2 luồng thấp -> cao -> thấp, kiểm tra cuối.
sudo bash demo.sh

# CLI Mininet để kiểm thử lỗi link hoặc tự tạo tải.
sudo bash demo.sh --interactive

# Chỉ xem ma trận 24 lượt, không khởi tạo mạng.
python3 -m scripts.benchmark --plan

# 4 kịch bản x 2 chế độ x 3 lần; mặc định 180 giây đo/lượt + 45 giây ổn định.
sudo bash benchmark.sh

# Kiểm thử logic/adapter giả lập, không cần Ryu hoặc Mininet.
python3 -m unittest discover -s tests -v
```

Nếu dùng Python riêng, truyền `sudo env PYTHON=/duong/dan/python bash demo.sh`.
Dashboard ở `http://127.0.0.1:5000` trên máy chạy demo, được khởi động và dừng
cùng phiên. Demo tự động kết thúc sau khi kiểm tra; dùng `--interactive` để giữ CLI.
Benchmark mặc định mất khoảng 90 phút cộng thời gian khởi động/dọn từng lượt.

## Cấu trúc chính

| File | Vai trò |
|---|---|
| `controller/config.py` | Thông số v1.0, topology vật lý và cổng |
| `topology/topology.py` | Dựng 100 Mbps, kết nối controller và kiểm tra pingall |
| `controller/metrics.py` | Byte delta hai chiều, mô hình W/link, tích phân J |
| `controller/traffic_monitor.py` | Monitor độc lập; dùng chung cấu hình và bộ tính delta |
| `controller/energy_routing.py` | Controller chính: PacketIn, polling, FlowStats, Barrier, điều phối |
| `controller/routing_policy.py` | Tìm tuyến đơn giản, giữ tải dư, giới hạn tải và tối ưu công suất |
| `controller/link_control.py` | Liên thông, trạng thái, cooldown, rollback sleep lỗi |
| `controller/energy_aware_routing.py` | Entry point tương thích trỏ tới controller mới |
| `controller/dashboard.py` | Hiển thị trạng thái được controller xác nhận, báo dữ liệu cũ |
| `scripts/run_demo.py` / `scripts/traffic_demo.py` | Demo tự động hoặc CLI |
| `scripts/benchmark.py` | 24 lượt, log thô, CSV tổng hợp và so sánh |

## Kết quả mỗi phiên

Mỗi demo/benchmark tạo thư mục riêng trong `results/`, không ghi đè CSV cũ.
Controller xuất `state.json`, `traffic_stats.csv`, `flow_demands.csv`,
`power.csv`, `events.jsonl`, `controller.log`. Benchmark lưu thêm JSON iperf3
phía nhận/gửi, log ping, `result.json` cho từng lượt và `summary.csv`,
`comparison.csv`, `manifest.json` cho toàn bộ bộ đo.

`baseline` dùng định tuyến thông thường, không sleep; `energy` dùng tối ưu và
sleep/wake. Cả hai dùng cùng controller nền, topology, công suất và traffic.
Kết quả thiếu độ phủ năng lượng hoặc mất kết nối cuối lượt được đánh dấu
`incomplete`; không tự điền số liệu thiếu và không tính % tiết kiệm nếu thiếu
3 lượt hợp lệ ở một trong hai chế độ.

Chi tiết thiết kế, giới hạn, cách nghiệm thu và nguồn API: [docs/technical_v1.md](docs/technical_v1.md).

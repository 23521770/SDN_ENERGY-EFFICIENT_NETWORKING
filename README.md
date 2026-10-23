# SDN Energy-Efficient Networking

## 1. Giới thiệu dự án

Dự án **SDN Energy-Efficient Networking** nghiên cứu và triển khai cơ chế định tuyến nhận biết lưu lượng, hướng tới tối ưu hóa mức tiêu thụ năng lượng trong mạng Software-Defined Networking (SDN).

Hệ thống sử dụng:

- **Mininet:** Mô phỏng topology mạng và tạo lưu lượng.
- **Open vSwitch (OVS):** Chuyển tiếp gói tin theo OpenFlow.
- **Ryu Controller:** Điều khiển tập trung, khám phá topology và quản lý các Flow Rule.
- **OpenFlow 1.3:** Giao thức giao tiếp giữa Controller và Switch.
- **NetworkX:** Biểu diễn đồ thị mạng và tính toán đường đi.
- **Python:** Xây dựng thuật toán và các module điều khiển.

Mục tiêu là phát triển cơ chế định tuyến có khả năng thích nghi với tải mạng, hỗ trợ gom lưu lượng và xác định những liên kết có tiềm năng đưa vào chế độ ngủ nhằm tiết kiệm năng lượng.

## 2. Cấu trúc thư mục

```text
SDN_ENERGY-EFFICIENT_NETWORKING/
│
├── controller/
│   ├── __init__.py
│   ├── dashboard.py      
│   ├── network_graph.py
│   ├── topology_discovery.py
│   ├── host_discovery.py
│   ├── dynamic_routing.py
│   ├── traffic_monitor.py
│   ├── traffic_threshold.py
│   ├── energy_routing.py
│   ├── energy_aware_routing.py
│   └── link_manager.py
│
├── topology/
│   ├── __init__.py
│   └── topology.py
│
├── scripts/
│   ├── __init__.py
│   └── auto_host_discovery.py
│
├── results/
│   ├── hosts.csv
│   ├── traffic_stats.csv
│   ├── traffic_threshold.csv
│   ├── energy_traffic_stats.csv
│   ├── energy_routing_events.csv
│   └── energy_controller.log
│
├── .gitignore
└── README.md
```

**Lưu ý:** Sơ đồ trên mô tả các module đã được phát triển hoặc đang được bổ sung. Một số file kết quả chỉ xuất hiện sau khi chạy thử nghiệm. Không phải mọi file đều đã được commit lên GitHub.

## 3. Giải thích các module

### 3.1. `topology/` — Mô phỏng mạng

**`topology.py`**

Chịu trách nhiệm tạo môi trường mạng Mininet, bao gồm:

- Các host và Open vSwitch.
- Liên kết giữa các switch.
- Băng thông và độ trễ mô phỏng.
- Kết nối tới Ryu Controller thông qua port 6653.
- Khởi tạo cơ chế Automatic Host Discovery.

Topology Diamond được sử dụng trong các thí nghiệm ban đầu. Kiến trúc controller hướng tới khả năng hoạt động trên nhiều topology khác nhau như Linear, Ring và Mesh.

### 3.2. `controller/` — Điều khiển mạng SDN

**`dashboard.py` — Web Dashboard Monitoring**

Giao diện trực quan chạy tại `localhost:5000` giúp theo dõi hệ thống mạng SDN theo thời gian thực:
- **Trạng thái Liên kết (Links):** Hiển thị trạng thái kết nối (`ACTIVE` hoặc `SLEEP (IDLE)`) kèm theo mức tiêu thụ công suất tương ứng ($P$) của từng liên kết.
- **Biểu đồ Throughput (Mbps):** Theo dõi lưu lượng băng thông thời gian thực trên các tuyến (`s1-s2`, `s1-s3`, `s2-s4`, `s3-s4`).
- **Sự kiện Định tuyến Gần nhất:** Ghi nhận lịch sử các sự kiện tự động chuyển tuyến (`REROUTE`) dựa trên tải mạng từ Ryu Controller và file log thực tế.

**`network_graph.py` — Network Graph**

Biểu diễn topology bằng NetworkX.

Chức năng chính:

- Quản lý danh sách switch và link.
- Lưu thông tin cổng kết nối giữa các switch.
- Tìm đường đi ngắn nhất.
- Tìm nhiều đường đi khả dụng.
- Cập nhật thông tin khi topology thay đổi.

Đây là module dùng chung cho các thuật toán định tuyến.

**`topology_discovery.py` — Topology Discovery**

Ryu App dùng để thử nghiệm độc lập việc khám phá topology.

Sử dụng sự kiện LLDP và Ryu Topology API để phát hiện switch, link và cổng kết nối.

Chức năng này đã được tích hợp vào `dynamic_routing.py`, vì vậy không cần chạy riêng khi sử dụng controller định tuyến chính.

**`host_discovery.py` — Host Discovery**

Ryu App dùng để thử nghiệm khám phá host qua ARP và Packet-In.

Thu thập:

- MAC Address.
- IP Address.
- Switch kết nối.
- Port kết nối.
- Thời điểm phát hiện.

Chức năng học host cũng được tích hợp vào `dynamic_routing.py`.

**`dynamic_routing.py` — Dynamic Routing Controller**

Controller nền tảng của hệ thống.

Chức năng:

- Tự động khám phá topology.
- Tự động học host.
- Xử lý ARP và IPv4 Packet-In.
- Tính toán đường đi thông qua NetworkGraph.
- Cài Flow Rule xuống Open vSwitch.
- Cập nhật đường đi khi topology thay đổi.

Đây là controller cơ sở mà Energy-Aware Routing kế thừa.

**`traffic_monitor.py` — Traffic Monitoring**

Module Ryu thử nghiệm độc lập chức năng giám sát lưu lượng.

Sử dụng OpenFlow Port Statistics để thu thập số byte nhận/gửi và tính băng thông Mbps theo thời gian.

Kết quả được ghi vào `results/traffic_stats.csv`.

**`traffic_threshold.py` — Traffic Threshold Detection**

Phân loại mức sử dụng băng thông thành:

| Trạng thái | Ý nghĩa |
|---|---|
| LOW | Lưu lượng thấp |
| MEDIUM | Lưu lượng trung bình |
| HIGH | Lưu lượng cao |

Module sử dụng Moving Average và Hysteresis nhằm giảm sự thay đổi trạng thái liên tục khi tải dao động gần ngưỡng.

Đây là lớp Python được `energy_aware_routing.py` sử dụng trực tiếp.

**`energy_routing.py` — Phiên bản thử nghiệm ban đầu**

Chứa hướng tiếp cận Energy Routing ở giai đoạn đầu, phục vụ tham khảo và đối chiếu.

Phiên bản này có những phần gắn với topology Diamond, không phải controller chính để kiểm thử thuật toán tổng quát.

**`energy_aware_routing.py` — Energy-Aware Routing Controller**

Controller chính phục vụ các thí nghiệm tối ưu định tuyến theo tải.

Kế thừa từ `DynamicRouting` và bổ sung:

- Thu thập Port Statistics định kỳ.
- Phân loại tải bằng TrafficThreshold.
- Theo dõi các tuyến đang được quản lý.
- Phát hiện tuyến có tải cao.
- Đánh giá tuyến thay thế.
- Chuyển tuyến bằng OpenFlow.
- Hạn chế Route Oscillation bằng thời gian giữ tuyến và điều kiện chuyển.
- Ghi lịch sử quyết định định tuyến.

Các loại sự kiện chính:

| Sự kiện | Ý nghĩa |
|---|---|
| HIGH_REROUTE | Chuyển tuyến khi phát hiện tải cao |
| LOW_CONSOLIDATION | Chuyển về tuyến cơ sở khi tải thấp ổn định |

**`link_manager.py` — Link Management**

Module dành cho giai đoạn quản lý liên kết và tối ưu năng lượng.

Các chức năng dự kiến:

- Đếm số tuyến đang sử dụng từng link.
- Xác định link không được các tuyến hiện tại sử dụng.
- Kiểm tra khả năng duy trì kết nối khi loại bỏ một link.
- Xác định liên kết ứng viên cho Link Sleeping.
- Hỗ trợ ước tính năng lượng theo mô hình công suất.

Ở giai đoạn đầu, Link Sleeping chỉ nên được mô phỏng ở mức logic, chưa tắt cổng OVS thực tế.

### 3.3. `scripts/` — Công cụ tự động hóa

**`auto_host_discovery.py`**

Được gọi trong quá trình khởi tạo Mininet.

Module tự động yêu cầu các host phát gói ARP để controller nhận biết thông tin host ban đầu, giúp không phải ping từng host bằng tay.

### 3.4. `results/` — Kết quả thực nghiệm

| File | Nội dung |
|---|---|
| `hosts.csv` | Host và vị trí kết nối |
| `traffic_stats.csv` | Thống kê lưu lượng từ module monitor độc lập |
| `traffic_threshold.csv` | Kết quả phân loại LOW/MEDIUM/HIGH |
| `energy_traffic_stats.csv` | Thống kê traffic từ Energy-Aware Controller |
| `energy_routing_events.csv` | Lịch sử chuyển tuyến |
| `energy_controller.log` | Log hoạt động của controller khi được lưu bằng `tee` |

Những file này phục vụ phân tích và đánh giá thực nghiệm; có thể được tạo mới hoặc tiếp tục ghi dữ liệu tùy phiên bản controller.

## 4. Luồng hoạt động của hệ thống

```text
Mininet Topology
       |
       v
Open vSwitch
       |
       v
Ryu Controller
       |
       +--> Topology Discovery
       |
       +--> Host Discovery
       |
       +--> NetworkGraph
       |       |
       |       +--> Shortest Paths
       |
       +--> Traffic Monitoring
       |       |
       |       +--> Threshold Detection
       |
       +--> Energy-Aware Routing
       |       |
       |       +--> Path Selection
       |       +--> Anti-Oscillation
       |       +--> OpenFlow Rules
       |
       +--> Link Management
               |
               +--> Link Usage
               +--> Sleep Candidates
               +--> Energy Estimation
```

Lưu ý: Không phải mọi module trong sơ đồ đều là một Ryu App chạy độc lập. `energy_aware_routing.py` kế thừa `dynamic_routing.py` và sử dụng các lớp hỗ trợ.

## 5. Hướng dẫn chạy hệ thống

### Bước 1: Khởi động Ryu Controller

Mở Terminal thứ nhất:

```bash
cd ~/SDN_ENERGY-EFFICIENT_NETWORKING

PYTHONPATH="$PWD" /usr/bin/python3 /usr/bin/ryu-manager \
  --observe-links \
  --ofp-tcp-listen-port 6653 \
  controller/energy_aware_routing.py
```

Chỉ chạy controller chính này trong bài thử Energy-Aware Routing, không chạy đồng thời các controller thử nghiệm khác trên cùng switch.

### Bước 2: Khởi động Mininet

Mở Terminal thứ hai:

```bash
cd ~/SDN_ENERGY-EFFICIENT_NETWORKING

sudo mn -c

sudo /usr/bin/python3 -m topology.topology
```

Chờ Topology Discovery và Host Discovery hoàn tất.

### Bước 3: Kiểm tra kết nối

Tại `mininet>`:

```bash
pingall
```

Kết quả mục tiêu đối với topology Diamond hiện tại:

```text
*** Results: 0% dropped (12/12 received)
```

### Bước 4: Kiểm thử lưu lượng

Khởi động UDP iperf server tại h4:

```bash
h4 iperf -s -u -p 5001 &
```

Tạo traffic từ h1 tới h4:

```bash
h1 iperf -c 10.0.0.4 -u -b 8M -t 150 -p 5001
```

Thí nghiệm này tạo tải được yêu cầu khoảng 8 Mbps trên liên kết cấu hình 10 Mbps.

### Bước 5: Xem kết quả

Tại Terminal Ubuntu:

```bash
tail -n 20 results/energy_traffic_stats.csv
```

```bash
cat results/energy_routing_events.csv
```

Xem Flow Table:

```bash
sudo ovs-ofctl -O OpenFlow13 dump-flows s1
```

### Bước 6: Khởi động Web Dashboard

Mở một Terminal mới để chạy giao diện giám sát trực quan:
```bash
cd ~/SDN_ENERGY-EFFICIENT_NETWORKING

python3 controller/dashboard.py
```

Sau đó, mở trình duyệt web và truy cập vào địa chỉ:

```plaintext
http://localhost:5000
```

## 6. Trạng thái triển khai

| Thành phần | Trạng thái |
|---|---|
| Mô phỏng Diamond Topology | Đã kiểm thử |
| Topology Discovery | Đã kiểm thử |
| Host Discovery | Đã kiểm thử |
| Automatic Host Discovery | Đã kiểm thử |
| Dynamic Routing | Đã kiểm thử |
| Traffic Monitoring | Đã kiểm thử |
| Threshold Detection | Đã kiểm thử |
| Energy-Aware Routing | Đang hoàn thiện và đánh giá |
| Anti-Oscillation | Đã bổ sung, cần kiểm thử thêm |
| Link Management | Đang phát triển |
| Logical Link Sleeping | Chưa hoàn tất |
| Physical Link Sleeping/Wake-up | Chưa triển khai |
| Energy Saving Evaluation | Chưa hoàn tất |

## 7. Lưu ý cho thành viên nhóm

1. Không chạy nhiều Ryu Controller xử lý forwarding đồng thời trên cùng hệ thống Mininet.
2. Không sửa trực tiếp thuật toán định tuyến khi chưa kiểm thử lại `pingall`.
3. Sau khi cập nhật topology, cần kiểm tra lại host discovery và các Flow Rule.
4. Mọi thay đổi thuật toán nên được kiểm thử với traffic LOW, MEDIUM và HIGH.
5. Các kết quả tiết kiệm năng lượng phải có cơ sở đo lường hoặc mô hình công suất rõ ràng; thay đổi tuyến không đồng nghĩa điện năng đã giảm.
6. Trước khi push code lên GitHub, kiểm tra `git status` và bảo đảm không đưa cache Python, môi trường ảo, Mininet source hay log không cần thiết vào repository.

## 8. Hướng phát triển tiếp theo

- Hoàn thiện Link Usage Tracking.
- Xây dựng cơ chế Logical Link Sleeping.
- Bổ sung chính sách Wake-up khi tải tăng.
- Đánh giá độ ổn định khi thay đổi tuyến.
- Đo throughput, delay và packet loss.
- So sánh định tuyến thông thường với Energy-Aware Routing.
- Đánh giá mức tiết kiệm năng lượng theo mô hình công suất.
- Kiểm thử khả năng hoạt động trên Linear, Ring và Mesh.

---

**Project:** SDN Energy-Efficient Networking  
**Environment:** Ubuntu, Mininet, Open vSwitch, Ryu, OpenFlow 1.3, Python 3.8

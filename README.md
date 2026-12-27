# SDN Energy-Aware Routing & Link Sleeping

Đồ án môn **Công nghệ mạng khả lập trình — Nhóm 02**.

Hệ thống mô phỏng mạng SDN trên Mininet và Open vSwitch, sử dụng Ryu Controller để theo dõi lưu lượng, chuyển tuyến và đưa liên kết dư thừa vào trạng thái SLEEP. Khi lưu lượng tăng hoặc cần phục hồi kết nối, Controller đánh thức liên kết phù hợp.

- Repository: [SDN_ENERGY-EFFICIENT_NETWORKING](https://github.com/23521770/SDN_ENERGY-EFFICIENT_NETWORKING)
- Nhánh sử dụng: `main`
- Giao thức: OpenFlow 1.3
- Topology: 4 switch, 4 host, 4 liên kết inter-switch 100 Mbps
- Dashboard: [http://127.0.0.1:5000](http://127.0.0.1:5000)

## Khởi động nhanh (đã cài đủ môi trường)

```bash
cd ~/SDN_ENERGY-EFFICIENT_NETWORKING
sudo bash demo.sh
```

Mở **http://127.0.0.1:5000** trong lúc demo đang chạy. Để giữ Mininet CLI và dashboard cho phần thuyết trình, dùng `sudo bash demo.sh --interactive`. Nếu chưa cài môi trường, thực hiện từ mục 2.

## 1. Sơ đồ mạng

```text
                 h1 (10.0.0.1)
                       |
                      s1
                    /    \
         h2 ------ s2      s3 ------ h3
                    \    /
                      s4
                       |
                      h4

h2: 10.0.0.2   h3: 10.0.0.3   h4: 10.0.0.4
```

Các liên kết giữa switch: `s1-s2`, `s1-s3`, `s2-s4`, `s3-s4`. Mỗi host được nối trực tiếp với switch cùng số. Ryu kết nối tới các switch qua TCP 6653.

> Đây là mô hình công suất giả lập cho các liên kết logic, không phải phép đo điện năng tiêu thụ của switch vật lý.

## 2. Chuẩn bị môi trường Ubuntu

Khuyến nghị sử dụng máy ảo Linux chuyên dành cho lab. Môi trường trước đây của nhóm sử dụng Ubuntu 20.04 và Python 3.8. Nếu dùng Ubuntu/Python phiên bản khác, cần kiểm tra tương thích của Ryu và Eventlet trước khi chạy. Không chạy Mininet trực tiếp bằng Windows PowerShell.

### Bước 2.1 — Cài công cụ và thư viện

Trên Ubuntu:

```bash
sudo apt update

sudo apt install -y git curl python3 python3-venv \
  mininet openvswitch-switch iperf3 iputils-arping iputils-ping \
  python3-networkx python3-flask

sudo apt install -y python3-ryu

sudo systemctl enable --now openvswitch-switch
```

Lệnh này sử dụng các gói Python do Ubuntu cung cấp. Nếu bản Ubuntu hiện tại không có `python3-ryu`, dùng môi trường Ubuntu tương thích với Ryu của nhóm, hoặc cài Ryu vào một môi trường Python riêng đã kiểm tra tương thích; không nâng cấp tùy tiện Eventlet của môi trường đang hoạt động.

### Bước 2.2 — Kiểm tra đầy đủ dependency

```bash
python3 --version
mn --version
ovs-vsctl --version
iperf3 --version

sudo systemctl is-active openvswitch-switch
sudo ovs-vsctl show

sudo /usr/bin/python3 -c "from mininet.net import Mininet; import ryu, flask, networkx; print('Python dependencies: OK')"

sudo /usr/bin/python3 -m ryu.cmd.manager --help >/dev/null
```

### Bước 2.3 — Chỉ thực hiện nếu thiếu Mininet cho Python 3

Nếu kiểm tra trên báo `ModuleNotFoundError: No module named 'mininet'` nhưng lệnh `mn` đã có, có thể Mininet đang sử dụng Python 2. Cài Mininet từ nguồn với Python 3 (Mininet 2.3.0 hỗ trợ Python 3):

```bash
mkdir -p ~/sdn-tools
cd ~/sdn-tools

git clone --branch 2.3.0 --depth 1 https://github.com/mininet/mininet.git

sudo PYTHON=python3 mininet/util/install.sh -n

sudo /usr/bin/python3 -c "from mininet.net import Mininet; print('Mininet Python 3: OK')"
```

Tham khảo hướng dẫn chính thức: [Mininet Download/Get Started](https://mininet.org/download/).

## 3. Tải mã nguồn đồ án

```bash
cd ~

git clone --branch main https://github.com/23521770/SDN_ENERGY-EFFICIENT_NETWORKING.git

cd SDN_ENERGY-EFFICIENT_NETWORKING

git branch --show-current
git log -1 --oneline
ls
```

Nếu đã clone repository từ trước, không cần clone lần nữa. Chỉ cập nhật khi đã lưu các thay đổi cá nhân:

```bash
cd ~/SDN_ENERGY-EFFICIENT_NETWORKING

git status
git switch main
git pull --ff-only origin main
```

Nếu repository yêu cầu xác thực, đăng nhập GitHub hoặc sử dụng SSH key của tài khoản đã được cấp quyền. Không ghi token vào README.

## 4. Khởi động nhanh đồ án

### Terminal 1 — Chạy demo tự động

```bash
cd ~/SDN_ENERGY-EFFICIENT_NETWORKING

sudo bash demo.sh
```

**Chỉ cần một lệnh trên.** Script tự khởi động Ryu Controller, Web Dashboard, mạng Mininet, kiểm tra kết nối và chạy kịch bản lưu lượng. Không cần mở thêm Ryu hoặc Mininet bằng tay.

Nếu các thư viện được cài trong một môi trường Python riêng, truyền đúng đường dẫn Python (môi trường đó phải import được cả Mininet và Ryu):

```bash
sudo env PYTHON="$HOME/SDN_ENERGY-EFFICIENT_NETWORKING/.venv/bin/python" bash demo.sh
```

Chỉ dùng lệnh này khi đã thực sự tạo và kiểm tra môi trường `.venv`.

### Terminal 2 — Theo dõi Dashboard và Controller

Mở trình duyệt trên Ubuntu tại:

**http://127.0.0.1:5000**

Kiểm tra API:

```bash
curl -s http://127.0.0.1:5000/api/stats | python3 -m json.tool
```

Theo dõi phiên demo mới nhất:

```bash
cd ~/SDN_ENERGY-EFFICIENT_NETWORKING

RUN_DIR=$(ls -dt results/demo-*/ | head -n 1)

echo "$RUN_DIR"
sudo tail -f "${RUN_DIR}controller.log"
```

Nếu chạy trên máy Ubuntu qua SSH, thực hiện port-forward từ máy cá nhân và mở trình duyệt cục bộ. Thay `user@IP_VM` bằng tài khoản và địa chỉ máy Ubuntu của bạn:

```bash
ssh -L 5000:127.0.0.1:5000 user@IP_VM
```

Dashboard và Controller dừng cùng phiên demo; nếu muốn giữ giao diện mở để thuyết trình, chạy chế độ tương tác ở mục 6.

## 5. Quan sát demo và kiểm tra kết quả

Demo tự động chờ Controller sẵn sàng và một liên kết đi vào SLEEP, sau đó tạo hai luồng UDP theo ba pha:

| Pha | Lưu lượng mỗi luồng | Thời gian theo code hiện tại |
|---|---:|---:|
| 1 — Tải thấp | 5 Mbps | 55 giây |
| 2 — Tải cao | 75 Mbps | 55 giây |
| 3 — Tải thấp | 5 Mbps | 55 giây |

Quan sát:

1. Tải thấp: liên kết dư thừa chuyển từ ACTIVE sang SLEEP khi đủ điều kiện.
2. Tải cao: Controller đánh thức liên kết nếu việc này giúp giảm tải đỉnh.
3. Tải giảm: Controller có thể đưa liên kết vào SLEEP trở lại sau khi thỏa điều kiện.
4. Pingall cuối phiên kiểm tra khả năng liên thông của các host.

Sau khi demo kết thúc:

```bash
cd ~/SDN_ENERGY-EFFICIENT_NETWORKING

RUN_DIR=$(ls -dt results/demo-*/ | head -n 1)

ls -lh "$RUN_DIR"
sudo cat "${RUN_DIR}demo-result.json" | python3 -m json.tool
sudo cat "${RUN_DIR}demo-workload.json" | python3 -m json.tool
sudo tail -n 20 "${RUN_DIR}events.jsonl"
sudo tail -n 15 "${RUN_DIR}power.csv"
```

Kết quả kỳ vọng ở chế độ energy: `passed: true`, `wakes >= 1`, `sleeps >= 1` và `final_ping_loss_percent: 0`. Đối chiếu thêm `continuous_ping` để đánh giá mất kết nối trong lúc chuyển tuyến; demo PASS không đồng nghĩa mọi gói tin đều được truyền thành công.

## 6. Chạy demo tương tác để báo cáo

Dừng phiên demo đang chạy trước khi tạo phiên mới.

```bash
cd ~/SDN_ENERGY-EFFICIENT_NETWORKING

sudo bash demo.sh --interactive
```

Mở Dashboard: http://127.0.0.1:5000

### Kiểm tra trong Mininet CLI

Nhập các lệnh dưới đây tại dấu nhắc `mininet>`, không phải Ubuntu shell:

```text
nodes
net
links
dump
pingall
h1 ping -c 4 h4
```

### Kiểm tra kết nối OpenFlow và Flow Table

```text
sh ovs-vsctl show
sh ovs-vsctl --columns=target,is_connected list Controller
sh ovs-ofctl -O OpenFlow13 dump-flows s1
sh ovs-ofctl -O OpenFlow13 dump-flows s2
sh ovs-ofctl -O OpenFlow13 dump-flows s3
sh ovs-ofctl -O OpenFlow13 dump-flows s4
sh ovs-ofctl -O OpenFlow13 dump-ports-desc s1
```

### Tạo lưu lượng thủ công

Ví dụ chạy một luồng UDP 10 Mbps từ h1 đến h4:

```text
h4 iperf3 -s -1 -p 5201 > /tmp/sdn-h4-server.log 2>&1 &
h1 iperf3 -c 10.0.0.4 -u -b 10M -t 30 -p 5201
```

Một luồng 75 Mbps chưa chắc làm Controller đánh thức link: chuyển nguyên một luồng sang tuyến khác có thể không làm giảm tải cực đại. Để minh họa WAKE ổn định, ưu tiên demo tự động hai luồng ở mục 4.

Ví dụ minh họa hai luồng khi Dashboard cho thấy một cạnh nối s1 đang SLEEP (s1–s2 hoặc s1–s3):

```text
h2 iperf3 -s -1 -p 5201 > /tmp/sdn-h2-server.log 2>&1 &
h3 iperf3 -s -1 -p 5202 > /tmp/sdn-h3-server.log 2>&1 &
sh sleep 2
h1 iperf3 -c 10.0.0.2 -u -b 75M -t 55 -p 5201 > /tmp/sdn-h1-to-h2.log 2>&1 &
h1 iperf3 -c 10.0.0.3 -u -b 75M -t 55 -p 5202
pingall
```

Nếu cạnh ngủ không nối s1, dùng demo tự động để tự chọn host nguồn và đích phù hợp.

### Kiểm thử khôi phục khi liên kết lỗi (tùy chọn)

Chỉ chọn một liên kết đang ACTIVE trong Dashboard. Ví dụ nếu s1–s2 đang ACTIVE:

```text
link s1 s2 down
sh sleep 15
pingall
link s1 s2 up
sh sleep 15
pingall
```

Quan sát event recovery và khả năng liên thông sau khi Controller xử lý. Không đánh giá PASS nếu các host vẫn mất kết nối.

Thoát Mininet:

```text
exit
```

## 7. Chạy chế độ Baseline để đối chứng

```bash
cd ~/SDN_ENERGY-EFFICIENT_NETWORKING

sudo bash demo.sh --mode baseline --interactive
```

| Chế độ | Ý nghĩa |
|---|---|
| `baseline` | Định tuyến thông thường, không tối ưu Sleep/Wake. |
| `energy` | Định tuyến tối ưu công suất, chuyển tuyến và áp dụng Sleep/Wake khi đủ điều kiện. |

Chỉ chạy một phiên mạng tại một thời điểm.

## 8. Chạy benchmark 24 lượt

### Xem kế hoạch trước khi đo

```bash
cd ~/SDN_ENERGY-EFFICIENT_NETWORKING

python3 -m scripts.benchmark --plan
```

### Đo thực nghiệm

```bash
sudo bash benchmark.sh
```

| Kịch bản | Mức tải UDP |
|---|---|
| Low | 10 Mbps |
| Medium | 40 Mbps |
| High | 75 Mbps |
| Step | 10 → 75 → 10 Mbps |

Mỗi kịch bản chạy 2 chế độ × 3 lần lặp, tổng cộng 24 lượt. Mặc định mỗi lượt có 45 giây ổn định và 180 giây đo (riêng Step gồm 3 pha 60 giây). Toàn bộ benchmark mất ít nhất khoảng 90 phút, chưa tính thời gian khởi động và dọn từng lượt.

Kiểm tra kết quả thực nghiệm:

```bash
BENCH_DIR=$(ls -dt results/benchmark-*/ | head -n 1)

echo "$BENCH_DIR"
sudo cat "${BENCH_DIR}manifest.json"
sudo cat "${BENCH_DIR}comparison.csv"
sudo cat "${BENCH_DIR}summary.csv"
```

Chỉ sử dụng `saving_percent` khi đủ 3 lượt hợp lệ cho mỗi chế độ. Nếu có `failed` hoặc `incomplete`, kiểm tra log và chạy lại theo cùng một cấu hình; không điền dữ liệu đo thiếu bằng giá trị giả định.

## 9. Vị trí lưu kết quả

Mỗi phiên tạo thư mục riêng và không ghi đè dữ liệu cũ.

```text
results/
├── demo-YYYYMMDD-HHMMSS/
│   ├── state.json
│   ├── traffic_stats.csv
│   ├── flow_demands.csv
│   ├── power.csv
│   ├── events.jsonl
│   ├── controller.log
│   ├── dashboard.log
│   ├── demo-workload.json
│   ├── demo-ping.txt
│   └── demo-result.json
└── benchmark-YYYYMMDD-HHMMSS/
    ├── manifest.json
    ├── summary.csv
    ├── comparison.csv
    └── <scenario>-<mode>-<repeat>/
        ├── controller.log
        ├── power.csv
        ├── traffic_stats.csv
        ├── events.jsonl
        ├── ping.txt
        ├── iperf-server-*.json
        ├── iperf-client-*.json
        └── result.json
```

| File | Nội dung |
|---|---|
| `state.json` | Trạng thái mạng, liên kết và thông tin Controller. |
| `events.jsonl` | Sự kiện chuyển trạng thái và phục hồi. |
| `traffic_stats.csv` / `flow_demands.csv` | Thống kê tải và nhu cầu lưu lượng. |
| `power.csv` | Công suất và năng lượng theo mô hình giả lập. |
| `demo-result.json` | Kết quả nghiệm thu demo tự động. |
| `summary.csv` / `comparison.csv` | Kết quả từng lượt và so sánh hai chế độ benchmark. |

Các file có thể thuộc quyền root do chạy bằng sudo. Chỉ đổi quyền thư mục kết quả của chính đồ án khi cần đọc/chỉnh sửa từ user thường:

```bash
sudo chown -R "$USER:$(id -gn)" ~/SDN_ENERGY-EFFICIENT_NETWORKING/results
```

File kết quả cũ ở trực tiếp trong `results/` có thể thuộc các thử nghiệm trước v1.0; không trộn với phiên benchmark mới.

## 10. Xử lý lỗi thường gặp

### Port 6653 hoặc 5000 đang được sử dụng

```bash
sudo ss -lntp | grep -E ':6653|:5000'
sudo ovs-vsctl list-br
```

Dừng phiên Ryu/Mininet cũ bằng Ctrl+C hoặc `exit`. Chỉ dọn Mininet khi chắc chắn không có lab khác đang chạy:

```bash
sudo mn -c
```

Không dừng hoặc xóa bridge/cổng thuộc ứng dụng khác.

### Controller không khởi động

```bash
cd ~/SDN_ENERGY-EFFICIENT_NETWORKING

sudo /usr/bin/python3 -m ryu.cmd.manager --help >/dev/null

RUN_DIR=$(ls -dt results/demo-*/ | head -n 1)
sudo tail -n 100 "${RUN_DIR}controller.log"
```

### APT bị khóa

```bash
sudo fuser -v /var/lib/dpkg/lock-frontend
ps aux | grep -E 'apt|dpkg|unattended'
```

Chờ tiến trình cập nhật đang giữ khóa hoàn thành rồi chạy lại lệnh cài đặt. Không xóa file lock trực tiếp.

### Dashboard không truy cập được

```bash
sudo ss -lntp | grep ':5000'
curl -v http://127.0.0.1:5000/api/stats

RUN_DIR=$(ls -dt results/demo-*/ | head -n 1)
sudo tail -n 60 "${RUN_DIR}dashboard.log"
```

Dashboard chỉ chạy trong thời gian phiên demo hoạt động, mặc định bind vào loopback 127.0.0.1.

## 11. Dừng hệ thống và kiểm thử mã nguồn

- Demo tự động: chờ chương trình hoàn thành, hoặc nhấn Ctrl+C tại Terminal khởi động.
- Demo tương tác: nhập `exit` trong Mininet CLI.

Script tự dừng các tiến trình do chính nó tạo ra.

Kiểm tra lại:

```bash
sudo ovs-vsctl list-br
sudo ss -lntp | grep -E ':6653|:5000' || true
```

Chạy unit test logic độc lập với mạng Mininet:

```bash
cd ~/SDN_ENERGY-EFFICIENT_NETWORKING

python3 -m unittest discover -s tests -v
```

## 12. Cấu trúc mã nguồn

| Đường dẫn | Chức năng |
|---|---|
| `demo.sh` | Entry point khởi động demo. |
| `benchmark.sh` | Entry point chạy benchmark. |
| `topology/topology.py` | Dựng mạng Diamond và kết nối Ryu. |
| `controller/config.py` | Thông số mạng và các ngưỡng. |
| `controller/energy_routing.py` | Controller chính, xử lý thống kê và điều phối định tuyến. |
| `controller/routing_policy.py` | Tìm tuyến và chọn phương án gom lưu lượng. |
| `controller/link_control.py` | Điều khiển trạng thái liên kết, cooldown và rollback. |
| `controller/metrics.py` | Tính tải và năng lượng giả lập. |
| `controller/dashboard.py` | Web Dashboard theo dõi mạng. |
| `scripts/runtime.py` | Kiểm tra dependency và quản lý tiến trình. |
| `scripts/run_demo.py` | Điều phối phiên demo. |
| `scripts/traffic_demo.py` | Kịch bản hai luồng 5 → 75 → 5 Mbps. |
| `scripts/benchmark.py` | Đo 24 lượt và tổng hợp kết quả. |
| `docs/technical_v1.md` | Đặc tả kỹ thuật và quy trình nghiệm thu. |

## 13. Tài liệu tham khảo

- [Technical Specification v1.0](docs/technical_v1.md)
- [Ryu — OpenFlow v1.3 Messages and Structures](https://ryu.readthedocs.io/en/latest/ofproto_v1_3_ref.html)
- [Mininet Walkthrough](https://mininet.org/walkthrough/)
- [Open vSwitch Documentation](https://docs.openvswitch.org/en/latest/)
- [iperf3 Documentation](https://software.es.net/iperf/)
- [Flask Documentation](https://flask.palletsprojects.com/en/stable/)
- [NetworkX — Shortest Paths](https://networkx.org/documentation/stable/reference/algorithms/shortest_paths.html)

> Hướng dẫn căn cứ mã nguồn trên nhánh main. Kết quả PASS và các số đo chỉ được xác nhận sau khi thực hiện demo/benchmark trên máy Ubuntu thực tế.

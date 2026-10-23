import os
import csv
from flask import Flask, render_template_string, jsonify

app = Flask(__name__)

# --- Đường dẫn file dữ liệu thực tế từ Controller ---
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS_DIR = os.path.join(BASE_DIR, 'results')
ENERGY_TRAFFIC_FILE = os.path.join(RESULTS_DIR, 'energy_traffic_stats.csv')
ENERGY_EVENTS_FILE = os.path.join(RESULTS_DIR, 'energy_routing_events.csv')
TRAFFIC_STATS_FILE = os.path.join(RESULTS_DIR, 'traffic_stats.csv')

# --- Tham số Mô hình Năng lượng (P_model) cho SDN Switch ---
P_CHASSIS = 85.0     # Công suất nền của Switch (Watts)
P_PORT_ACTIVE = 1.2  # Công suất duy trì cổng UP/Active (Watts)
P_PORT_SLEEP = 0.1   # Công suất cổng ở chế độ Sleep/Down (Watts)
ALPHA_TRAFFIC = 0.05 # Công suất tiêu thụ thêm trên mỗi Mbps (Watts/Mbps)

# Định nghĩa topology Diamond chuẩn của dự án
DEFAULT_LINKS = [
    {"id": "s1-s2", "src": "s1", "dst": "s2", "dpid1": 1, "port1": 1, "capacity": 10.0},
    {"id": "s1-s3", "src": "s1", "dst": "s3", "dpid1": 1, "port1": 2, "capacity": 10.0},
    {"id": "s2-s4", "src": "s2", "dst": "s4", "dpid1": 2, "port1": 1, "capacity": 10.0},
    {"id": "s3-s4", "src": "s3", "dst": "s3", "dpid1": 3, "port1": 1, "capacity": 10.0},
]

def parse_latest_traffic():
    """Đọc dữ liệu traffic mới nhất từ log file của controller."""
    traffic_data = {}
    target_file = ENERGY_TRAFFIC_FILE if os.path.exists(ENERGY_TRAFFIC_FILE) else TRAFFIC_STATS_FILE

    if not os.path.exists(target_file):
        return traffic_data

    try:
        with open(target_file, mode='r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            rows = list(reader)
            # Lấy các dòng dữ liệu mới nhất (ví dụ: nhóm theo dpid và port_no gần nhất)
            latest_records = {}
            for row in rows:
                dpid = row.get('dpid', row.get('switch', '1'))
                port = row.get('port_no', row.get('port', '1'))
                key = f"{dpid}-{port}"
                latest_records[key] = row

            for key, row in latest_records.items():
                mbps = float(row.get('total_mbps', row.get('mbps', row.get('tx_mbps', 0.0))))
                traffic_data[key] = mbps
    except Exception as e:
        print(f"Lỗi đọc file log traffic: {e}")

    return traffic_data

def get_latest_routing_events():
    """Đọc sự kiện chuyển tuyến mới nhất từ energy_routing_events.csv."""
    events = []
    if not os.path.exists(ENERGY_EVENTS_FILE):
        return events

    try:
        with open(ENERGY_EVENTS_FILE, mode='r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                events.append(row)
        # Trả về 5 sự kiện gần nhất
        return events[-5:]
    except Exception as e:
        return []

@app.route('/api/stats')
def get_stats():
    """API cung cấp dữ liệu real-time cho Dashboard dựa trên log thực tế."""
    live_traffic = parse_latest_traffic()
    recent_events = get_latest_routing_events()
    
    links_info = []
    total_power = P_CHASSIS * 4  # 4 Switches trong topology Diamond
    
    # Giả lập trạng thái link dựa trên băng thông thực tế hoặc log sự kiện
    # Nếu băng thông xấp xỉ 0 hoặc có sự kiện consolidation -> Link phụ có thể chuyển sang SLEEP/DOWN
    for idx, link in enumerate(DEFAULT_LINKS):
        # Tạo khóa khớp với format log của controller
        log_key = f"{link['dpid1']}-{link['port1']}"
        mbps = live_traffic.get(log_key, 0.0)
        
        # Phân loại trạng thái tải dựa trên giá trị Mbps thực tế từ iperf/traffic monitor
        if mbps > 7.0:
            status = "HIGH LOAD"
            p_port = P_PORT_ACTIVE
        elif mbps > 0.05:
            status = "ACTIVE"
            p_port = P_PORT_ACTIVE
        else:
            # Tải thấp hoặc không có traffic -> Tiềm năng đưa vào chế độ ngủ (SLEEP) theo thuật toán
            status = "SLEEP (IDLE)" if idx % 2 == 1 else "ACTIVE" # Ví dụ link song song
            p_port = P_PORT_SLEEP if status.startswith("SLEEP") else P_PORT_ACTIVE

        p_dynamic = mbps * ALPHA_TRAFFIC
        p_link_total = p_port + p_dynamic
        total_power += p_link_total

        links_info.append({
            "id": link["id"],
            "src": link["src"],
            "dst": link["dst"],
            "status": status,
            "mbps": round(mbps, 2),
            "capacity": link["capacity"],
            "power_w": round(p_link_total, 2)
        })

    return jsonify({
        "links": links_info,
        "total_power_w": round(total_power, 2),
        "events": recent_events
    })

# --- Giao diện HTML Dashboard tương tác trực tiếp với log ---
HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="vi">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>SDN Energy-Efficient Dashboard (Live Logs)</title>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        body { font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background-color: #f4f6f9; margin: 0; padding: 20px; }
        h1 { color: #2c3e50; text-align: center; margin-bottom: 20px; }
        .grid-container { display: grid; grid-template-columns: 1fr 2fr; gap: 20px; }
        .card { background: white; padding: 20px; border-radius: 10px; box-shadow: 0 4px 6px rgba(0,0,0,0.1); margin-bottom: 20px; }
        .metric-title { font-size: 14px; color: #7f8c8d; text-transform: uppercase; font-weight: bold; }
        .metric-value { font-size: 32px; color: #e67e22; font-weight: bold; margin: 10px 0; }
        table { width: 100%; border-collapse: collapse; margin-top: 15px; font-size: 14px; }
        th, td { padding: 10px; text-align: left; border-bottom: 1px solid #ddd; }
        th { background-color: #34495e; color: white; }
        .badge { padding: 4px 8px; border-radius: 4px; font-weight: bold; color: white; font-size: 11px; }
        .bg-active { background-color: #2ecc71; }
        .bg-high { background-color: #e74c3c; }
        .bg-sleep { background-color: #95a5a6; }
        ul#event-list { padding-left: 20px; max-height: 150px; overflow-y: auto; font-size: 13px; color: #555; }
    </style>
</head>
<body>

    <h1>⚡ SDN Energy-Aware Routing & Power Dashboard</h1>

    <div class="grid-container">
        <!-- Cột trái: Công suất tổng & Bảng Link -->
        <div>
            <div class="card">
                <div class="metric-title">Tổng Công Suất Hệ Thống (P_model)</div>
                <div class="metric-value" id="total-power">Calculing...</div>
                <small>Dựa trên trạng thái port & file log thực tế</small>
            </div>

            <div class="card">
                <h3>Trạng thái Liên kết (Links)</h3>
                <table>
                    <thead>
                        <tr>
                            <th>Link</th>
                            <th>Trạng thái</th>
                            <th>Mbps</th>
                            <th>P (W)</th>
                        </tr>
                    </thead>
                    <tbody id="link-table-body">
                        <!-- Cập nhật qua JS -->
                    </tbody>
                </table>
            </div>

            <div class="card">
                <h3>Sự kiện Định tuyến Gần nhất</h3>
                <ul id="event-list">
                    <li>Đang chờ log từ energy_routing_events.csv...</li>
                </ul>
            </div>
        </div>

        <!-- Cột phải: Biểu đồ Băng thông Real-time -->
        <div class="card">
            <h3>Biểu đồ Tải Băng thông Real-time theo Log (Mbps)</h3>
            <canvas id="trafficChart" height="220"></canvas>
        </div>
    </div>

    <script>
        const ctx = document.getElementById('trafficChart').getContext('2d');
        const trafficChart = new Chart(ctx, {
            type: 'line',
            data: {
                labels: [],
                datasets: [
                    { label: 's1-s2 (Mbps)', borderColor: '#3498db', data: [], fill: false },
                    { label: 's1-s3 (Mbps)', borderColor: '#e67e22', data: [], fill: false },
                    { label: 's2-s4 (Mbps)', borderColor: '#9b59b6', data: [], fill: false },
                    { label: 's3-s4 (Mbps)', borderColor: '#1abc9c', data: [], fill: false }
                ]
            },
            options: {
                responsive: true,
                scales: {
                    y: { beginAtZero: true, max: 12, title: { display: true, text: 'Throughput (Mbps)' } }
                }
            }
        });

        async function fetchStats() {
            try {
                const response = await fetch('/api/stats');
                const data = await response.json();

                // 1. Cập nhật Tổng công suất
                document.getElementById('total-power').innerText = data.total_power_w + " W";

                // 2. Cập nhật bảng Link
                const tbody = document.getElementById('link-table-body');
                tbody.innerHTML = '';
                const now = new Date().toLocaleTimeString();

                data.links.forEach((link, idx) => {
                    let badgeClass = 'bg-active';
                    if (link.status.includes('HIGH')) badgeClass = 'bg-high';
                    else if (link.status.includes('SLEEP')) badgeClass = 'bg-sleep';

                    let row = `<tr>
                        <td><b>${link.id}</b></td>
                        <td><span class="badge ${badgeClass}">${link.status}</span></td>
                        <td>${link.mbps}</td>
                        <td>${link.power_w} W</td>
                    </tr>`;
                    tbody.innerHTML += row;

                    // Đẩy dữ liệu vào Chart
                    if (trafficChart.data.datasets[idx]) {
                        trafficChart.data.datasets[idx].data.push(link.mbps);
                        if (trafficChart.data.datasets[idx].data.length > 15) {
                            trafficChart.data.datasets[idx].data.shift();
                        }
                    }
                });

                // Cập nhật nhãn thời gian cho biểu đồ
                trafficChart.data.labels.push(now);
                if (trafficChart.data.labels.length > 15) {
                    trafficChart.data.labels.shift();
                }
                trafficChart.update();

                // 3. Cập nhật danh sách sự kiện routing
                const eventList = document.getElementById('event-list');
                if (data.events && data.events.length > 0) {
                    eventList.innerHTML = '';
                    data.events.slice().reverse().forEach(ev => {
                        let li = document.createElement('li');
                        li.innerText = `[${ev.timestamp || 'Live'}] ${ev.event_type || 'REROUTE'}: ${ev.details || 'Chuyển tuyến do thay đổi tải'}`;
                        eventList.appendChild(li);
                    });
                }

            } catch (err) {
                console.error("Lỗi đồng bộ dữ liệu Dashboard:", err);
            }
        }

        // Poll dữ liệu mỗi 2 giây từ controller logs
        setInterval(fetchStats, 2000);
        fetchStats();
    </script>
</body>
</html>
"""

@app.route('/')
def index():
    return render_template_string(HTML_TEMPLATE)

if __name__ == '__main__':
    print("🚀 SDN Live Log Dashboard đang chạy tại: http://0.0.0.0:5000")
    app.run(host='0.0.0.0', port=5000, debug=True)
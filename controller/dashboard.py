"""Dashboard for confirmed state.json telemetry. No synthetic sleep states."""
import os
from pathlib import Path
from flask import Flask, jsonify, render_template_string
if __package__:
    from .dashboard_data import read_state
else:
    from dashboard_data import read_state

app = Flask(__name__)
BASE = Path(__file__).resolve().parents[1]
STATE = Path(os.environ.get('SDN_RESULTS_DIR', str(BASE / 'results/live'))) / 'state.json'


@app.route('/api/stats')
def stats():
    return jsonify(read_state(STATE))


HTML_TEMPLATE = """
<!doctype html><html lang="vi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SDN Energy-Aware v1.0</title>
<style>
body{font:16px system-ui;background:#f3f6fa;color:#16304b;margin:32px auto;padding:0 20px;max-width:1100px}
h1{font-size:28px}section{background:white;border-radius:12px;padding:22px;margin:18px 0}
.metrics{display:flex;gap:35px;flex-wrap:wrap}.value{font-size:28px;font-weight:650}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:12px;border-bottom:1px solid #dde4ec}
#status{padding:12px;background:#e5edf5}.bad{color:#a12222}small{color:#52657a}canvas{width:100%;height:260px}
li{margin:8px 0} .legend{display:flex;gap:20px;flex-wrap:wrap}
</style><h1>SDN Energy-Aware Routing & Link Sleeping</h1>
<p id="status">Đang chờ controller…</p>
<section><div class="metrics"><div>Công suất mô hình<div id="power" class="value">—</div></div>
<div>Năng lượng đã tích phân<div id="energy" class="value">—</div></div>
<div>Link Active<div id="active" class="value">—</div></div></div>
<p><small>Mô hình giả lập trên 4 link logic: ACTIVE = 2 + utilization (W); SLEEP = 0.2 W.
Không phải số đo điện phần cứng. Năng lượng chỉ cộng các khoảng có dữ liệu hợp lệ.</small></p></section>
<section><table><thead><tr><th>Link</th><th>Trạng thái xác nhận</th><th>Mbps</th><th>Tải</th><th>W</th></tr></thead><tbody id="links"></tbody></table></section>
<section><h2>Lưu lượng theo mẫu controller</h2><div class="legend" id="legend"></div><canvas id="chart" width="1000" height="260"></canvas></section>
<section><h2>Sự kiện gần nhất</h2><ul id="events"></ul></section>
<script>
const colors=['#1266b5','#bf5b14','#7c3fb0','#008372'];
let history=[],session=null,lastTime=null;
const number=(v,unit='')=>v==null?'—':Number(v).toFixed(2)+unit;
function graph(){
 const c=document.getElementById('chart'),ctx=c.getContext('2d');ctx.clearRect(0,0,c.width,c.height);
 ctx.fillStyle='#52657a';[0,50,100].forEach(v=>{const y=235-v*2;ctx.fillText(v+' Mbps',0,y);ctx.strokeStyle='#dce4ed';ctx.beginPath();ctx.moveTo(75,y);ctx.lineTo(990,y);ctx.stroke();});
 for(let j=0;j<4;j++){ctx.strokeStyle=colors[j];ctx.beginPath();let pen=false;
 history.forEach((r,i)=>{const v=r[j];if(v==null){pen=false;return;}const x=75+i*915/Math.max(history.length-1,1),y=235-Math.min(v,110)*2;if(pen)ctx.lineTo(x,y);else ctx.moveTo(x,y);pen=true;});ctx.stroke();}
}
async function refresh(){
 try{
 const response=await fetch('/api/stats');if(!response.ok)throw Error('HTTP '+response.status);
 const d=await response.json(),status=document.getElementById('status');
 status.textContent=d.stale?'Mất dữ liệu hoặc dữ liệu quá hạn; không suy đoán trạng thái link.':
 `${d.mode} | ${d.ready?'Sẵn sàng':'Đang khôi phục'}${d.degraded?' | Có lỗi điều khiển':''} | Mẫu cách đây ${d.age_seconds}s | Thời gian tích phân ${number(d.covered_seconds,' s')}`;
 status.className=d.stale||d.degraded?'bad':'';
 document.getElementById('power').textContent=number(d.total_power_w,' W');
 document.getElementById('energy').textContent=number(d.energy_j,' J');
 document.getElementById('active').textContent=d.stale?'—':d.active_links+' / 4';
 const tbody=document.getElementById('links');tbody.replaceChildren();
 (d.links||[]).forEach(l=>{const tr=document.createElement('tr');[l.id,l.status,number(l.mbps),number(l.utilization==null?null:l.utilization*100,'%'),number(l.power_w)].forEach(v=>{const td=document.createElement('td');td.textContent=v;tr.appendChild(td);});tbody.appendChild(tr);});
 const ul=document.getElementById('events');ul.replaceChildren();
 (d.events||[]).slice().reverse().forEach(e=>{const li=document.createElement('li');li.textContent=new Date(e.timestamp*1000).toLocaleTimeString()+' '+e.reason+' '+(e.link?e.link.join('–'):'')+(e.new_path?' '+(e.old_path||[]).join('→')+' → '+e.new_path.join('→'):'');ul.appendChild(li);});
 if(d.stale){history=[];lastTime=null;graph();return;}
 if(session!==d.session){history=[];session=d.session;lastTime=null;}
 if(lastTime!==d.timestamp){history.push(d.links.map(l=>l.mbps));history=history.slice(-60);lastTime=d.timestamp;graph();}
 const legend=document.getElementById('legend');legend.replaceChildren();d.links.forEach((l,i)=>{const span=document.createElement('span');span.textContent=l.id;span.style.color=colors[i];legend.appendChild(span);});
 }catch(e){document.getElementById('status').textContent='Không kết nối được dashboard: '+e.message;
 ['power','energy','active'].forEach(id=>document.getElementById(id).textContent='—');document.getElementById('links').replaceChildren();history=[];graph();}
}
refresh();setInterval(refresh,2000);
</script></html>
"""


@app.route('/')
def index():
    return render_template_string(HTML_TEMPLATE)


if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5000, debug=False)

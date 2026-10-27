"""Dashboard showing confirmed SDN link SLEEP/WAKE states from state.json."""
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
<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SDN — SLEEP / WAKE</title>
<style>
 body{font:16px system-ui,sans-serif;background:#f3f6fa;color:#16304b;max-width:800px;margin:30px auto;padding:0 16px}
 h1{font-size:25px}section{background:white;border-radius:12px;padding:20px;margin-top:16px}
 #status{padding:12px;background:#e5edf5;border-radius:8px}
 #status.warning{color:#a12222;background:#fce9e9}
 svg{width:100%;height:auto;display:block}
 .node{fill:#174b82}.node-text{fill:white;text-anchor:middle;font-size:15px;font-weight:600}
 .host{fill:#52657a;font-size:14px;text-anchor:middle}
 .edge{stroke-width:7;stroke-linecap:round}
 .link-label{font-size:12px;fill:#334155;text-anchor:middle}
 .legend{display:flex;gap:20px;flex-wrap:wrap;font-size:14px}
 .dot{display:inline-block;width:12px;height:12px;border-radius:50%;margin-right:6px}
 #events{padding-left:20px}#events li{margin:8px 0}
</style>
</head>
<body>
<h1>SDN Energy-Aware — Cơ chế SLEEP / WAKE</h1>
<p id="status">Đang chờ Controller...</p>
<section>
 <h2>Trạng thái liên kết thực tế</h2>
 <svg viewBox="0 0 420 310" role="img" aria-label="Topology Diamond gồm 4 switch và 4 liên kết">
  <g id="edges"></g>
  <g>
   <line x1="210" y1="35" x2="210" y2="55" stroke="#94a3b8" stroke-dasharray="3 3"/>
   <line x1="58" y1="155" x2="91" y2="155" stroke="#94a3b8" stroke-dasharray="3 3"/>
   <line x1="330" y1="155" x2="365" y2="155" stroke="#94a3b8" stroke-dasharray="3 3"/>
   <line x1="210" y1="254" x2="210" y2="279" stroke="#94a3b8" stroke-dasharray="3 3"/>
   <text class="host" x="210" y="27">h1</text>
   <text class="host" x="40" y="160">h2</text>
   <text class="host" x="383" y="160">h3</text>
   <text class="host" x="210" y="296">h4</text>
  </g>
  <g>
   <rect class="node" x="185" y="55" width="50" height="38" rx="8"/>
   <rect class="node" x="91" y="136" width="50" height="38" rx="8"/>
   <rect class="node" x="279" y="136" width="50" height="38" rx="8"/>
   <rect class="node" x="185" y="216" width="50" height="38" rx="8"/>
   <text class="node-text" x="210" y="80">s1</text>
   <text class="node-text" x="116" y="161">s2</text>
   <text class="node-text" x="304" y="161">s3</text>
   <text class="node-text" x="210" y="241">s4</text>
  </g>
 </svg>
 <div class="legend">
  <span><span class="dot" style="background:#15976b"></span>ACTIVE</span>
  <span><span class="dot" style="background:#e05252"></span>SLEEP</span>
  <span><span class="dot" style="background:#94a3b8"></span>Chưa xác nhận / DOWN</span>
 </div>
 <p id="count">Đang chờ dữ liệu...</p>
</section>
<section>
 <h2>Sự kiện SLEEP / WAKE</h2>
 <ul id="events"><li>Chưa có sự kiện xác nhận.</li></ul>
</section>
<script>
const NS='http://www.w3.org/2000/svg';
const nodes={s1:[210,74],s2:[116,155],s3:[304,155],s4:[210,235]};
const links=[['s1','s2'],['s1','s3'],['s2','s4'],['s3','s4']];
function drawLinks(data){
 const layer=document.getElementById('edges');
 layer.replaceChildren();
 const byId=new Map((data||[]).map(l=>[l.id,l]));
 for(const [a,b] of links){
  const record=byId.get(a+'-'+b);
  const state=record ? record.status : 'UNKNOWN';
  const color=state==='ACTIVE'?'#15976b':state==='SLEEP'?'#e05252':'#94a3b8';
  const line=document.createElementNS(NS,'line');
  line.setAttribute('x1',nodes[a][0]);line.setAttribute('y1',nodes[a][1]);
  line.setAttribute('x2',nodes[b][0]);line.setAttribute('y2',nodes[b][1]);
  line.setAttribute('stroke',color);line.setAttribute('class','edge');
  if(state==='SLEEP') line.setAttribute('stroke-dasharray','9 8');
  const title=document.createElementNS(NS,'title');
  title.textContent=a+'–'+b+': '+(record?state:'Chưa có dữ liệu');
  line.appendChild(title);layer.appendChild(line);
 }
}
function clearView(message){
 document.getElementById('status').textContent=message;
 document.getElementById('status').className='warning';
 drawLinks([]);
 document.getElementById('count').textContent='Không có trạng thái link được xác nhận.';
 document.getElementById('events').replaceChildren();
}
async function refresh(){
 try{
  const response=await fetch('/api/stats',{cache:'no-store'});
  if(!response.ok)throw Error('HTTP '+response.status);
  const data=await response.json();
  if(data.stale){clearView('Dữ liệu Controller không có hoặc đã quá hạn; không suy đoán trạng thái link.');return;}
  const status=document.getElementById('status');
  status.textContent=(data.mode||'SDN')+' | '+(data.ready?'Controller sẵn sàng':'Controller chưa sẵn sàng')+
    (data.degraded?' | Có lỗi điều khiển':'');
  status.className=data.degraded||!data.ready?'warning':'';
  drawLinks(data.links);
  document.getElementById('count').textContent='Liên kết ACTIVE: '+data.active_links+' / 4';
  const ul=document.getElementById('events');ul.replaceChildren();
  const events=(data.events||[]).filter(e=>e.reason==='SLEEP'||e.reason==='WAKE').slice(-10).reverse();
  if(!events.length){const li=document.createElement('li');li.textContent='Chưa có sự kiện SLEEP / WAKE.';ul.appendChild(li);}
  for(const e of events){
   const li=document.createElement('li');
   const name=Array.isArray(e.link)?e.link.map(n=>'s'+n).join('–'):'Link không xác định';
   li.textContent=new Date(e.timestamp*1000).toLocaleTimeString('vi-VN')+' — '+e.reason+' — '+name;
   ul.appendChild(li);
  }
 }catch(error){clearView('Không kết nối được Dashboard: '+error.message);}
}
refresh();setInterval(refresh,2000);
</script>
</body>
</html>
"""


@app.route('/')
def index():
    return render_template_string(HTML_TEMPLATE)


if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5000, debug=False)


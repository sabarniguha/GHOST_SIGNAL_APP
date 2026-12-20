const $ = id => document.getElementById(id);
let overview = null;
let previousAlertIds = new Set();
let firstRefresh = true;
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function getJSON(url){const response=await fetch(url,{headers:{'Accept':'application/json'}});if(!response.ok)throw new Error(`${response.status} ${response.statusText}`);return response.json();}
function renderAlerts(alerts){$('alert-count').textContent=`${alerts.length} ACTIVE`;$('alerts').innerHTML=alerts.length?alerts.map(a=>`<div class="alert ${a.severity==='high'?'high':''}"><div class="alert-type">${esc(a.severity)} · ${esc(a.type.replaceAll('_',' '))}</div><div class="alert-title">${esc(a.message)}</div><div class="alert-meta">${esc(a.entity)} / ${esc(a.topic)}</div></div>`).join(''):'<div class="empty">No active alerts. Evidence monitoring is clear.</div>';}
function renderRows(rows){$('group-count').textContent=`${rows.length} groups`;$('analysis-rows').innerHTML=rows.length?rows.map(r=>`<tr><td><div class="entity">${esc(r.entity)}</div><div class="topic">${esc(r.topic)}</div></td><td>${r.reports}</td><td class="confidence">${(r.confidence*100).toFixed(1)}%</td><td><span class="status ${esc(r.status)}">${esc(r.status.replaceAll('_',' '))}</span></td></tr>`).join(''):'<tr><td colspan="4" class="empty">No signals yet. Load the demo dataset or POST a signal to /signals.</td></tr>';}
function fillSelectors(rows){const e=$('entity-select'),t=$('topic-select'),oldE=e.value,oldT=t.value;const entities=[...new Set(rows.map(r=>r.entity))];e.innerHTML='<option value="">Select entity</option>'+entities.map(v=>`<option>${esc(v)}</option>`).join('');if(entities.includes(oldE))e.value=oldE;updateTopics(rows,oldT);}
function updateTopics(rows,preferred=''){const entity=$('entity-select').value;const topics=[...new Set(rows.filter(r=>!entity||r.entity===entity).map(r=>r.topic))];const t=$('topic-select');t.innerHTML='<option value="">Select topic</option>'+topics.map(v=>`<option>${esc(v)}</option>`).join('');if(topics.includes(preferred))t.value=preferred;}
function nodeColor(kind){return ({source:'#69c7df',signal:'#a78bfa',claim:'#69d6a0',dependency:'#f1b963',url:'#f1b963'})[kind]||'#8fa2ba';}
function drawGraph(data){const root=$('graph');if(!data.nodes.length){root.innerHTML='<div class="empty">No graph nodes for this selection.</div>';return;}const W=1000,H=380,n=data.nodes.length;const columns={source:0,dependency:0,url:0,signal:1,claim:2};const groups=[[],[],[]];data.nodes.forEach(node=>groups[columns[node.kind]??1].push(node));const pos={};groups.forEach((arr,col)=>arr.forEach((node,i)=>{pos[node.id]={x:col===0?170:col===1?500:830,y:(i+1)*H/(arr.length+1)};}));const lines=data.edges.map(edge=>{const a=pos[edge.source],b=pos[edge.target];if(!a||!b)return '';return `<line class="graph-edge" x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}"/>`;}).join('');const nodes=data.nodes.map(node=>{const p=pos[node.id],label=node.id.replace(/^(source|signal|claim|dependency|url):/,'');const short=label.length>24?label.slice(0,22)+'…':label;return `<g class="graph-node"><circle cx="${p.x}" cy="${p.y}" r="9" fill="${nodeColor(node.kind)}"/><text x="${p.x}" y="${p.y+25}">${esc(short)}</text></g>`;}).join('');root.innerHTML=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Evidence provenance graph">${lines}${nodes}</svg>`;}
async function loadGraph(){const entity=$('entity-select').value,topic=$('topic-select').value;if(!entity||!topic){$('graph').innerHTML='<div class="empty">Select an entity and topic to inspect its evidence graph.</div>';return;}try{drawGraph(await getJSON(`/dashboard/graph?entity=${encodeURIComponent(entity)}&topic=${encodeURIComponent(topic)}`));$('graph-note').textContent=`${entity} · ${topic} · source → signal → claim provenance`; }catch(err){$('graph').innerHTML=`<div class="empty">Graph unavailable: ${esc(err.message)}</div>`;}}

async function loadAdvancedPanels(){
  try{
    const [incidents,timeline]=await Promise.all([getJSON('/incidents'),getJSON('/timeline?limit=12')]);
    $('incidents').innerHTML=incidents.length?incidents.map(i=>`<div class="alert ${i.severity==='critical'||i.severity==='high'?'high':''}"><div class="alert-type">${esc(i.severity)} · ${i.triage_score}/100</div><div class="alert-title">${esc(i.entity)} / ${esc(i.topic)}</div><div class="alert-meta">${esc(i.status)} · ${i.report_count} reports · ${Math.round(i.confidence*100)}% score</div></div>`).join(''):'<div class="empty">No incidents recorded yet.</div>';
    $('timeline').innerHTML=timeline.length?timeline.map(e=>`<div class="alert"><div class="alert-type">${new Date(e.observed_at).toLocaleString()}</div><div class="alert-title">${esc(e.value)}</div><div class="alert-meta">${esc(e.entity)} / ${esc(e.topic)} · ${esc(e.source)}${e.evidence_url?` · <a href="${esc(e.evidence_url)}" target="_blank" rel="noopener noreferrer">Evidence ↗</a>`:''}</div><div class="review-actions"><button class="quiet review-btn" data-id="${esc(e.event_id)}" data-verdict="verified">Verify</button><button class="quiet review-btn" data-id="${esc(e.event_id)}" data-verdict="incorrect">Mark incorrect</button><button class="quiet review-btn" data-id="${esc(e.event_id)}" data-verdict="inconclusive">Inconclusive</button></div></div>`).join(''):'<div class="empty">No signal events recorded yet.</div>';
    document.querySelectorAll('.review-btn').forEach(button=>button.addEventListener('click',()=>submitReview(button.dataset.id,button.dataset.verdict)));
  }catch(err){$('incidents').innerHTML=`<div class="empty">Incident data unavailable: ${esc(err.message)}</div>`;}
}

async function refresh(){try{overview=await getJSON('/dashboard/overview');syncChatScope();await loadAdvancedPanels();$('connection').textContent='LIVE · API CONNECTED';$('updated').textContent='Updated '+new Date(overview.generated_at).toLocaleTimeString();$('m-reports').textContent=overview.totals.reports;$('m-entities').textContent=overview.totals.entities;$('m-conflicts').textContent=overview.totals.contradictions;$('m-alerts').textContent=overview.totals.alerts;renderAlerts(overview.alerts);if(!firstRefresh && 'Notification' in window && Notification.permission==='granted'){for(const alert of overview.alerts){if(!previousAlertIds.has(alert.id)){new Notification(`GHOST SIGNAL · ${alert.severity.toUpperCase()}`,{body:alert.message});}}}previousAlertIds=new Set(overview.alerts.map(a=>a.id));firstRefresh=false;renderRows(overview.analyses);const previous=$('entity-select').value;fillSelectors(overview.analyses);if(previous&&$('entity-select').value)await loadGraph();}catch(err){$('connection').textContent='API OFFLINE';$('alerts').innerHTML=`<div class="empty">Cannot reach GHOST SIGNAL API: ${esc(err.message)}. Start the server with uvicorn app.main:app --reload.</div>`;}}

async function submitReview(signalId, verdict){
  const reviewer=$('reviewer').value.trim();if(!reviewer){alert('Enter a reviewer name before submitting a review.');return;}
  const response=await fetch(`/signals/${encodeURIComponent(signalId)}/review`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({reviewer,verdict})});
  if(!response.ok){alert(`Review failed: ${response.status}`);return;}await refresh();
}

$('investigate-form').addEventListener('submit',async event=>{
  event.preventDefault();const output=$('investigate-result');output.textContent='Investigating evidence…';
  const payload={entity:$('investigate-entity').value,topic:$('investigate-topic').value,question:$('investigate-question').value||'What does the available evidence indicate?'};
  try{const response=await fetch('/investigate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});const data=await response.json();if(!response.ok)throw new Error(data.detail||response.statusText);output.textContent=`Mode: ${data.mode}\n\n${data.explanation||JSON.stringify(data.findings,null,2)}`;}catch(error){output.textContent=`Investigation failed: ${error.message}`;}
});

$('rss-form').addEventListener('submit',async event=>{
  event.preventDefault();const result=$('rss-result');result.textContent='Importing feed…';
  const payload={feed_url:$('rss-url').value,entity:$('rss-entity').value,topic:$('rss-topic').value,source_name:$('rss-source').value,source_type:'official',max_items:25};
  try{const response=await fetch('/ingest/rss',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});const data=await response.json();if(!response.ok)throw new Error(data.detail||response.statusText);result.textContent=`Imported ${data.ingested} signal(s).`;await refresh();}catch(error){result.textContent=`Import failed: ${error.message}`;}
});

$('refresh').addEventListener('click',refresh);$('entity-select').addEventListener('change',()=>{updateTopics(overview?.analyses||[]);loadGraph();});$('topic-select').addEventListener('change',loadGraph);$('notify').addEventListener('click',async()=>{if(!('Notification'in window)){alert('Browser notifications are not supported.');return;}const permission=await Notification.requestPermission();$('notify').textContent=permission==='granted'?'Alerts enabled':'Alerts blocked';});
refresh();setInterval(refresh,10000);


// Groq-powered analyst chat. Conversation history is kept in this browser tab only.
let chatHistory=[];
function addChatMessage(role, content, extraClass=''){
  const wrap=document.createElement('div');wrap.className=`chat-message ${role} ${extraClass}`;
  const label=document.createElement('div');label.className='chat-role';label.textContent=role==='assistant'?'GHOST SIGNAL AI':'YOU';
  const body=document.createElement('div');body.className='chat-body';body.textContent=content;
  wrap.append(label,body);$('chat-messages').appendChild(wrap);$('chat-messages').scrollTop=$('chat-messages').scrollHeight;return wrap;
}
async function loadGroqStatus(){
  try{const status=await getJSON('/chat/status');$('groq-status').textContent=status.configured?`GROQ · ${status.model}`:'GROQ KEY REQUIRED';$('groq-status').classList.toggle('configured',status.configured);$('chat-send').disabled=!status.configured;$('chat-input').disabled=!status.configured;if(!status.configured){$('chat-input').placeholder='Add GROQ_API_KEY to .env, then restart the server…';}}
  catch(error){$('groq-status').textContent='CHAT STATUS UNAVAILABLE';$('chat-send').disabled=true;}
}
function syncChatScope(){
  const entity=$('chat-entity'),topic=$('chat-topic');const currentEntity=entity.value,currentTopic=topic.value;
  const entities=[...new Set((overview?.analyses||[]).map(x=>x.entity))];
  entity.innerHTML='<option value="">All entities</option>'+entities.map(x=>`<option value="${esc(x)}">${esc(x)}</option>`).join('');
  if(entities.includes(currentEntity))entity.value=currentEntity;
  const topics=[...new Set((overview?.analyses||[]).filter(x=>!entity.value||x.entity===entity.value).map(x=>x.topic))];
  topic.innerHTML='<option value="">All topics</option>'+topics.map(x=>`<option value="${esc(x)}">${esc(x)}</option>`).join('');
  if(topics.includes(currentTopic))topic.value=currentTopic;
}
$('chat-entity').addEventListener('change',syncChatScope);
$('chat-clear').addEventListener('click',()=>{chatHistory=[];$('chat-messages').innerHTML='<div class="chat-welcome"><strong>GHOST SIGNAL AI</strong><p>Conversation cleared. Ask a new question about your evidence.</p></div>';});
$('chat-form').addEventListener('submit',async event=>{
  event.preventDefault();const input=$('chat-input'),send=$('chat-send'),message=input.value.trim();if(!message)return;
  addChatMessage('user',message);const history=[...chatHistory];input.value='';send.disabled=true;const pending=addChatMessage('assistant','Reviewing the stored evidence…','pending');
  try{const response=await fetch('/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message,entity:$('chat-entity').value||null,topic:$('chat-topic').value||null,history})});const data=await response.json();if(!response.ok)throw new Error(data.detail||`Request failed (${response.status})`);pending.querySelector('.chat-body').textContent=data.answer;pending.classList.remove('pending');chatHistory.push({role:'user',content:message},{role:'assistant',content:data.answer});chatHistory=chatHistory.slice(-8);}
  catch(error){pending.querySelector('.chat-body').textContent=`Chat unavailable: ${error.message}`;pending.classList.remove('pending');}
  finally{send.disabled=false;input.focus();}
});
loadGroqStatus();


// Kolkata real-world dataset connectors. All imports are pull-triggered by the analyst.
async function loadDatasetStatus(){
  try{const [data,impact]=await Promise.all([getJSON('/datasets/status'),getJSON('/datasets/kolkata/impact-context')]);const cats=data.datasets.categories||{};const summary=Object.entries(cats).map(([k,v])=>`${k}: ${v.records}`).join(' · ');$('dataset-status').textContent=summary||'No external datasets imported yet. Use the sync controls below.';$('dataset-impact').textContent=`KOLKATA CONTEXT · Local NDMA alerts: ${impact.local_disaster_alert_count} · Current weather metrics: ${Object.keys(impact.weather_current).length} · Transport reference datasets: ${Object.keys(impact.transport_reference_counts).length}\n${impact.interpretation}`;}
  catch(error){$('dataset-status').textContent=`Dataset status unavailable: ${error.message}`;}
}
async function runDatasetSync(path, label, body=null){
  const output=$('dataset-result');output.textContent=`${label}: contacting source…`;
  try{const response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},...(body?{body:JSON.stringify(body)}:{})});const data=await response.json();if(!response.ok)throw new Error(data.detail||response.statusText);output.textContent=JSON.stringify(data,null,2);await loadDatasetStatus();await refresh();}
  catch(error){output.textContent=`${label} failed: ${error.message}`;}
}
function initDatasetControls(){
  const today=new Date();const yesterday=new Date(today.getTime()-86400000);const end=yesterday.toISOString().slice(0,10);const start=new Date(yesterday.getTime()-6*86400000).toISOString().slice(0,10);
  $('weather-start').value=start;$('weather-end').value=end;
  $('sync-weather-live').addEventListener('click',()=>runDatasetSync('/datasets/weather/live','Live Kolkata weather sync'));
  $('sync-weather-history').addEventListener('click',()=>{const a=$('weather-start').value,b=$('weather-end').value;if(!a||!b){$('dataset-result').textContent='Select both historical dates.';return;}runDatasetSync(`/datasets/weather/historical?start_date=${encodeURIComponent(a)}&end_date=${encodeURIComponent(b)}`,'Historical weather import');});
  $('sync-transport-static').addEventListener('click',()=>runDatasetSync('/datasets/transport/static','Kolkata GTFS import'));
  $('sync-transport-live').addEventListener('click',()=>runDatasetSync('/datasets/transport/live-network','OpenStreetMap mapped transport sync'));
  $('sync-ndma').addEventListener('click',()=>runDatasetSync('/datasets/disaster/ndma?max_items=100','NDMA SACHET CAP sync'));
  loadDatasetStatus();
}
initDatasetControls();

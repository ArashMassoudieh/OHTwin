import http.server,json,urllib.request,urllib.parse,datetime,pathlib,time,threading,math
ROOT=pathlib.Path(__file__).parent;DATA=json.loads((ROOT/'data.json').read_text());SERIES={s['id']:s for s in DATA['series']};SERIES.update({'temperature':SERIES['temperature_2m'],'precip_amount':SERIES['precipitation'],'precip_prob':SERIES['precipitation_probability']});RAW={'staging_moisture_sensor_raw':('staging_moisture_sensor',17155,5600),'staging_moisture_a1_raw':('staging_moisture_a1',17155,2400),'staging_moisture_a2_raw':('staging_moisture_a2',17155,6400)}
# Minute-resolution test values fill partial-hour outages, not only empty hours.
expanded_objects=set()
for key,series in list(SERIES.items()):
 if key in RAW or id(series) in expanded_objects:continue
 # Only moisture needs minute-resolution rows (the bridge medians >=5 voltages per 15 min).
 # Ponding, head and flow stay hourly, matching the twin's 1 h save interval, so they are not over-weighted.
 if key not in ('staging_moisture_sensor','staging_moisture_a1','staging_moisture_a2'):continue
 expanded_objects.add(id(series))
 points=series['projection']; expanded=[]
 for i,(t,value) in enumerate(points):
  begin=datetime.datetime.fromisoformat(t.replace('Z','+00:00'))
  nxt=points[i+1][1] if i+1<len(points) else value
  for minute in range(60):expanded.append([(begin+datetime.timedelta(minutes=minute)).isoformat(),value+(nxt-value)*minute/60])
 series['projection']=expanded
# Recompute Q after minute interpolation so every generated head/flow pair agrees.
coef=(8/15)*.25*math.sqrt(2*9.80665)*math.tan(math.radians(59.4)/2)*1000
SERIES['staging_inflow_flow_rate']['projection']=[[t,coef*(max(0,h)*.0254)**2.5] for t,h in SERIES['staging_inflow_weir_head']['projection'] if coef*(max(0,h)*.0254)**2.5>=.001*28.316846592]
for raw,(base,dry,wet) in RAW.items():
 SERIES[raw]={'unit':'V','projection':[[t,(dry-value*(dry-wet)/100)*.000125] for t,value in SERIES[base]['projection']]}
CACHE={};LOCK=threading.Lock()
def fetch(path):
 with LOCK:cached=CACHE.get(path)
 if cached and time.time()-cached[0]<45:return cached[1]
 with urllib.request.urlopen('http://127.0.0.1:5000'+path,timeout=30) as r:value=json.load(r)
 with LOCK:CACHE[path]=(time.time(),value)
 return value
def stamp(t):
 d=datetime.datetime.fromisoformat(t.replace('Z','+00:00'))
 return d.replace(tzinfo=datetime.timezone.utc).timestamp() if d.tzinfo is None else d.timestamp()
class Handler(http.server.BaseHTTPRequestHandler):
 def do_GET(self):
  try:
   url=urllib.parse.urlsplit(self.path);sid=urllib.parse.unquote(url.path.removeprefix('/sensor/'));q=urllib.parse.parse_qs(url.query);rows=([] if sid.startswith('virtual_') else fetch(self.path)) if not sid.startswith('health_jm_test_view_') else [{'sensor_id':sid,'project':'John-McCormack','timestamp':datetime.datetime.now(datetime.timezone.utc).isoformat(),'value':0 if time.time()<=stamp(DATA['expires']) else 2,'unit':'virtual_feed_ready' if time.time()<=stamp(DATA['expires']) else 'test_forecast_expired'}]
   if sid in SERIES and isinstance(rows,list):
    s=SERIES[sid];start=stamp(q.get('start',['2000-01-01'])[0]);end=stamp(q.get('end',[datetime.datetime.now(datetime.timezone.utc).isoformat()])[0]);now=time.time();cut=stamp(DATA['cutoff'])
    # Preserve actual API rows. Test values only fill hour bins with no actual reading.
    step=60
    bins={int(stamp(r['timestamp'])//step) for r in rows if 'timestamp' in r};rows=list(rows)
    for t,v in s['projection']:
     ts=stamp(t)
     if cut<=ts<=min(end,now) and ts>=start and int(ts//step) not in bins:
      rows.append({'sensor_id':sid,'project':'John-McCormack','timestamp':t,'value':v,'unit':s['unit'],'source':'generated_test_projection','weather_snapshot':DATA['generated'],'sensor_role':s.get('role','temporary generated outage-gap scenario')})
    rows.sort(key=lambda r:stamp(r['timestamp']))
   body=json.dumps(rows).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
  except Exception as e:
   self.send_error(502,'Test view data unavailable')
 def log_message(self,*args):pass
http.server.ThreadingHTTPServer(('127.0.0.1',5001),Handler).serve_forever()

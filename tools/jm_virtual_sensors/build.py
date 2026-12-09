import json,urllib.request,datetime,statistics,math,concurrent.futures,pathlib
out=pathlib.Path(__file__).parent
now=datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None);cut=datetime.datetime(2026,11,24,5,0);start=cut-datetime.timedelta(days=7)
def get(url):
 with urllib.request.urlopen(url,timeout=45) as r:return json.load(r)
def history(s):
 rows=get('http://127.0.0.1:5000/sensor/'+s+'?project=John-McCormack&start='+start.isoformat()+'&end='+cut.isoformat())
 groups={}
 for r in rows:
  try:
   t=datetime.datetime.fromisoformat(r['timestamp'].replace('Z',''));v=float(r['value'])
   if not math.isfinite(v) or v<0:continue
   groups.setdefault(t.replace(minute=0,second=0,microsecond=0),[]).append(v)
  except (ValueError,KeyError):continue
 return [(t,statistics.median(v)) for t,v in sorted(groups.items())]
ids=['staging_inflow_weir_head','staging_maxbotix_depth','staging_moisture_sensor','staging_moisture_a1','staging_moisture_a2','staging_inflow_flow_rate']
with concurrent.futures.ThreadPoolExecutor(max_workers=6) as e:hist=dict(zip(ids,e.map(history,ids)))
weather_cached=False
weather_fetch_error=None
try:
 past_days=min(92,max(7,(now-cut).days+2)) # reach back to the cutoff so there is no gap after it
 with urllib.request.urlopen('https://api.open-meteo.com/v1/forecast?latitude=38.91088&longitude=-76.98569&hourly=temperature_2m,precipitation,precipitation_probability,et0_fao_evapotranspiration&past_days=%d&forecast_days=7&timezone=GMT'%past_days,timeout=12) as response:
  w=json.load(response)
 weather_fetched=now.isoformat()+'Z'
 (out/'weather-source.json').write_text(json.dumps(w))
except Exception as error:
 weather_cached=True;weather_fetch_error=str(error)
 w=json.loads((out/'weather-source.json').read_text())
 weather_fetched=datetime.datetime.fromtimestamp((out/'weather-source.json').stat().st_mtime,datetime.timezone.utc).isoformat()
 if datetime.datetime.fromisoformat(w['hourly']['time'][-1])<=now:
  raise RuntimeError('Cached real weather forecast expired; refusing to fabricate weather') from error
(out/'historical-source.json').write_text(json.dumps({k:[[t.isoformat(),v] for t,v in a] for k,a in hist.items()}))
weather={datetime.datetime.fromisoformat(t):{k:vals[i] for k,vals in w['hourly'].items() if k!='time'} for i,t in enumerate(w['hourly']['time'])}
series=[]
names=['Inflow Weir Head','Ponding Depth','Soil Moisture 1 · A0','Soil Moisture 2 · A1','Soil Moisture 3 · A2','Inflow Flow Rate']
units=['in','in','%','%','%','L/s'];colors=['#26c6da','#26a69a','#b39372','#66bb6a','#ffa726','#29b6f6']
for idx,s in enumerate(ids):
 a=hist[s]
 if not a:continue
 # Stable historical baseline: fixed median over last 24 available hourly medians.
 # A2 dry-limit data is unsuitable; use its latest non-saturated historical values.
 valid=[v for t,v in a if idx not in (2,3,4) or 1<v<99]
 base=statistics.median(valid[-24:]) if valid else statistics.median(v for t,v in a[-24:])
 base_real=base
 if idx in (0,1):base=0.0 # dry weather = zero head and zero ponding; real baselines are unsurveyed sensor offsets
 spread=statistics.pstdev(valid[-168:]) if len(valid)>1 else 0
 state=base;projection=[]
 for t,z in sorted(weather.items()):
  if t<cut:continue
  rain=float(z['precipitation'] or 0);et=float(z['et0_fao_evapotranspiration'] or 0)
  # response parameters fitted to the twin's own forward model (hourly, Nov 10-Dec 16 2026) -- see provenance
  if idx in (2,3,4):state=max(0,min(100,state+rain*8.0-et*8.0+(base-state)*.06))
  elif idx==0:state=max(0,state*.3+.5*math.sqrt(max(rain,0)))
  elif idx==1:state=max(0,.1*max(0,rain-5))
  else:state=max(0,(state-base)*.45+base+rain*.025)
  projection.append([(t+datetime.timedelta(hours=1)).isoformat()+'Z',round(state,4)]) # end-of-hour stamp: the hour's accumulation is complete at t+1h
 series.append({'id':s,'name':names[idx],'unit':units[idx],'color':colors[idx],'baseline':base,'real_offset_not_used':(base_real if idx in (0,1) else None),'history':[[t.isoformat()+'Z',v] for t,v in a],'projection':projection})
# Generated head and derived flow share the recovered V-notch equation.
head_series=next(s for s in series if s['id']=='staging_inflow_weir_head')
flow_series=next(s for s in series if s['id']=='staging_inflow_flow_rate')
coefficient=(8/15)*.25*math.sqrt(2*9.80665)*math.tan(math.radians(59.4)/2)*1000
threshold=.001*28.316846592
flow_series['projection']=[[t,round(coefficient*(max(0,h)*.0254)**2.5,6)] for t,h in head_series['projection'] if coefficient*(max(0,h)*.0254)**2.5>=threshold]
# Independent virtual instrument identities: never publish these as physical
# pressure or MB readings. Ponding retains the earlier generated scenario;
# Both instruments view the same surface ponding, referenced to soil surface.
pond=next(s for s in series if s['id']=='staging_maxbotix_depth')
series.append({'id':'virtual_pressure_ponding_depth','name':'Surface Ponding Depth · Pressure',
 'unit':'in','color':'#26a69a','history':[],
 'projection':[list(point) for point in pond['projection']],
 'role':'Cell 1 surface ponding; generated pressure-depth scenario, no current calibration implied'})
series.append({'id':'virtual_mb_surface_ponding_depth','name':'Surface Ponding Depth · MaxBotix',
 'unit':'in','color':'#5c6bc0','history':[],
 'projection':[list(point) for point in pond['projection']],
 'role':'Same Cell 1 surface ponding as pressure; shallow stilling well; soil-surface zero. Cross-check only, not a second independent calibration target.'})
for key,name,unit,color in [('temperature_2m','Temperature','°C','#ef5350'),('precipitation','Precipitation','mm','#42a5f5'),('precipitation_probability','Rain probability','%','#ab47bc')]:
 series.append({'id':key,'name':name,'unit':unit,'color':color,'history':[[t.isoformat()+'Z',z[key]] for t,z in weather.items() if t<cut and z[key] is not None],'projection':[[t.isoformat()+'Z',z[key]] for t,z in weather.items() if t>=cut and z[key] is not None]})
result={'generated':now.isoformat()+'Z','cutoff':cut.isoformat()+'Z','expires':w['hourly']['time'][-1]+'Z','series':series,'provenance':{'purpose':'Isolated development view. Generated values are not measurements.','weather':'Open-Meteo forecast fetched '+weather_fetched,'weather_cached':weather_cached,'weather_fetch_error':weather_fetch_error,'method':'Historical hourly medians; ponding depth and weir head start from zero in dry weather (real offsets not carried over); weather window reaches back to the cutoff; the precipitation response (ponding threshold ~5 mm/h, head, moisture) is FITTED TO THE TWIN OWN FORWARD MODEL output, with end-of-hour timestamps, so the virtual feed validates the data pipeline and calibration plumbing, not model accuracy against reality. Moisture uses unsaturated historical baseline. Forecast snapshot is fixed, never treated as live readings.','raw_storage_modified':False,'virtual_roles':{'ponding':'virtual_pressure_ponding_depth -> Pond 1 water depth','maxbotix':'virtual_mb_surface_ponding_depth -> same Pond 1 water depth, diagnostic cross-check only; no independent groundwater signal','moisture':'A0/A2 fixed shallow index; A1 diagnostic','inflow':'HC head -> recovered weir equation; fit flow only, avoid double counting'}}}
(out/'data.json.next').write_text(json.dumps(result));(out/'data.json.next').replace(out/'data.json');print([(s['name'],len(s['history']),len(s['projection'])) for s in series])

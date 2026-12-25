import sys,os,uuid,json,time,threading,subprocess,shutil,secrets,re,traceback,tempfile
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit,unquote
APP=Path(__file__).resolve().parent
sys.path.insert(0,str(APP))
import engine
import numpy as np,soundfile as sf
HOME=APP.parent
DB=HOME/'Projects'; OUT=HOME/'Exports'; MEDIA=DB/'Audio';TMP=HOME/'Cache'
for p in (DB,OUT,MEDIA,TMP):p.mkdir(parents=True,exist_ok=True)
keys=engine.models()
models={k:[x if isinstance(x,str) else x['name'] for x in m['runtime']['stems']] for k,m in keys.items()}
token=secrets.token_hex(24)
def uid():return uuid.uuid4().hex
def valid(k):
 if not re.fullmatch('[a-f0-9]{32}',k):raise ValueError('Invalid ID')
 return k
def path(k):return MEDIA/(valid(k)+'.wav')
def clean(s):return re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',s).strip('. ')[:65] or 'Audio'
def register(src,name,parent='',via='Imported'):
 k=uid();dest=path(k)
 info=sf.info(src)
 if info.channels>2 or info.duration<=0 or info.duration>3600:raise ValueError('Choose mono or stereo audio up to one hour.')
 a,sr=sf.read(src,dtype='float32',always_2d=True)
 if sr!=44100:
  from scipy.signal import resample_poly
  a=resample_poly(a,44100,sr,axis=0)
 if a.shape[1]==1:a=np.repeat(a,2,axis=1)
 if not np.isfinite(a).all():raise ValueError('Invalid signal')
 sf.write(dest,a,44100,subtype='FLOAT')
 return dict(id=k,name=name[:120],via=via,parent=parent,dur=len(a)/44100,gain=0,pan=0,mute=False,solo=False)
def save(p):
 if not p['name'].strip():raise ValueError('Name your session')
 for t in p['tracks']:
  if not path(t['id']).exists():raise ValueError('Media unavailable')
 dest=DB/(valid(p['id'])+'.json')
 tmp=TMP/(uid()+'.tmp');tmp.write_text(json.dumps(p,ensure_ascii=False),encoding='utf8');os.replace(tmp,dest)
def sessions():
 return [json.loads(f.read_text(encoding='utf8')) for f in sorted(DB.glob('*.json'),key=lambda p:p.stat().st_mtime,reverse=True) if re.fullmatch('[a-f0-9]{32}',f.stem)]
def seed():
 if sessions():return
 loc=Path.home()/'Downloads'
 folder=next(loc.glob('*bs-roformer-sw-6stem_1798160854177'),None)
 if not folder:return
 orig=loc/(folder.name.split('_bs-roformer')[0]+'.mp3')
 ts=[]
 if orig.exists():
  t=register(orig,'Original mix',via='Source');t['mute']=True;ts.append(t)
 for stem in ('vocals','guitar','other'):
  f=next(folder.glob('*_'+stem+'.wav'),None)
  if f:ts.append(register(f,stem.capitalize(),ts[0]['id'] if orig.exists() else '','BS-RoFormer SW'))
 if ts:save(dict(id=uid(),name='Кӱреҥ кӱс',tracks=ts))
def render(obj):
 ts=obj['tracks'];op=obj['mode']
 if not ts or op not in ['mix','merge','individual']:raise ValueError('Select tracks first')
 name=clean(obj['name'])
 folder=OUT/(time.strftime('%Y-%m-%d %H%M%S')+' '+name+' '+uid()[:4]);folder.mkdir()
 if op=='individual':
  for i,t in enumerate(ts):shutil.copyfile(path(t['id']),folder/(f'{i+1:02} '+clean(t['name'])+'.wav'))
 else:
  dest=folder/(name+'.wav')
  from contextlib import ExitStack
  with ExitStack() as stack:
   inputs=[stack.enter_context(sf.SoundFile(path(t['id']))) for t in ts]
   writer=stack.enter_context(sf.SoundFile(dest,'w',44100,2,subtype='FLOAT'))
   for _ in range(0,max(map(len,inputs)),65536):
    chunk=np.zeros((65536,2),'f');n=0
    for t,f in zip(ts,inputs):
     a=f.read(65536,dtype='float32');n=max(n,len(a));p=t['pan']/100
     chunk[:len(a)]+=a*np.array([1-max(p,0),1+min(p,0)])*10**(t['gain']/20)
    writer.write(chunk[:n])
  if op=='merge':return register(dest,name,','.join(t['id'] for t in ts),'Merged')
 return dict(folder=str(folder))
job={};lock=threading.Lock()
def split(o):
 if o['model'] not in models or not o['stems'] or any(i not in models[o['model']] for i in o['stems']):raise ValueError('Choose at least one output')
 src=path(o['id'])
 if not lock.acquire(False):raise ValueError('Separation already running')
 job.clear();job.update(state='running',progress='Starting',cancel=False)
 def worker():
  try:
   with tempfile.TemporaryDirectory(dir=TMP) as d:
    proc=subprocess.Popen([sys.executable,'-u',str(APP/'engine.py')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,creationflags=subprocess.CREATE_NO_WINDOW)
    job['proc']=proc;proc.stdin.write(json.dumps(dict(source=str(src),out=d,model=o['model'],gpu=o['gpu'],stems=o['stems']))+'\n');proc.stdin.close()
    for line in proc.stdout:job['progress']=line.strip()[:220]
    rc=proc.wait()
    if job['cancel']:job.update(state='cancelled');return
    if rc:raise RuntimeError(job['progress']+' (worker '+str(rc)+')')
    tracks=[]
    for k in o['stems']:
     tr=register(Path(d)/(k+'.wav'),k.replace('-',' ').replace('_',' ').title(),o['id'],'Mega 53' if 'mega' in o['model'] else 'BS-RoFormer SW')
     tracks.append(tr)
    job.update(state='done',tracks=tracks)
  except Exception as e:job.update(state='failed',error=str(e))
  finally:lock.release()
 threading.Thread(target=worker,daemon=True).start()
 return {}
def spec(k):
 from PIL import Image
 a,sr=sf.read(path(k),dtype='float32')
 step=max(1,len(a)//1800);y=a.mean(axis=1)
 frames=np.lib.stride_tricks.sliding_window_view(np.pad(y,2048),4096)[::step][:1800]
 power=abs(np.fft.rfft(frames*np.hanning(4096)))
 im=np.clip((20*np.log10(power[:,np.rint(np.geomspace(18000,40,225)*4096/sr).astype(int)]+1e-6)+52)/88,0,1).T
 rgb=np.stack([np.interp(im,[0,.3,.55,.8,1],pal) for pal in ([12,51,132,246,255],[17,41,72,131,239],[25,102,167,115,162])],axis=2)
 Image.fromarray(rgb.astype('uint8')).save(TMP/(k+'.png'))
def gpu():
 try:return subprocess.check_output(['nvidia-smi','--query-gpu=name,memory.used,memory.total','--format=csv,noheader,nounits'],text=True,creationflags=subprocess.CREATE_NO_WINDOW,timeout=3).splitlines()[0].split(',')
 except Exception:return []
class Web(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def send(self,data,mime='application/json',status=200):
  if mime=='application/json':data=json.dumps(data).encode()
  size=data.stat().st_size if isinstance(data,Path) else len(data)
  self.send_response(status);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(size));self.send_header('Cache-Control','no-store');self.send_header('X-Frame-Options','DENY');self.end_headers()
  if isinstance(data,Path):
   with data.open('rb') as f:shutil.copyfileobj(f,self.wfile)
  else:self.wfile.write(data)
 def serve(self):
  if self.headers['Host']!=address:return self.send_error(403)
  if self.path=='/':return self.send((APP/'index.html').read_text(encoding='utf8').replace('TOKEN_HERE',token).encode(),'text/html;charset=utf-8')
  if self.headers.get('X-Session')!=token:return self.send_error(403)
  action,_,param=urlsplit(self.path).path[1:].partition('/')
  if action=='audio':return self.send(path(param),'audio/wav')
  if action=='spec':
   f=TMP/(valid(param)+'.png')
   if not f.exists():spec(param)
   return self.send(f,'image/png')
  if action=='import':
   size=int(self.headers['Content-Length'])
   if not 0<size<1500000000:raise ValueError('File too large or empty')
   with tempfile.TemporaryDirectory(dir=TMP) as d:
    f=Path(d)/'audio'
    with f.open('wb') as out:
     while size:
      part=self.rfile.read(min(1048576,size))
      if not part:raise ValueError('Upload interrupted')
      out.write(part);size-=len(part)
    return self.send(register(f,unquote(param)))
  o=json.loads(self.rfile.read(int(self.headers.get('Content-Length',0))) or b'{}')
  if action=='start':return self.send(dict(projects=sessions(),models=models))
  if action=='gpu':return self.send(gpu())
  if action=='save':save(o);return self.send({})
  if action=='export':return self.send(render(o))
  if action=='folder':os.startfile(OUT);return self.send({})
  if action=='split':return self.send(split(o))
  if action=='status':return self.send({k:v for k,v in job.copy().items() if k!='proc'})
  if action=='cancel':
   job['cancel']=True
   if job.get('proc') and job['proc'].poll() is None:job['proc'].terminate()
   return self.send({})
  if action=='exit':threading.Thread(target=self.server.shutdown,daemon=True).start();return self.send({})
  self.send_error(404)
 def do_GET(self):
  try:self.serve()
  except (ConnectionResetError,BrokenPipeError,ConnectionAbortedError):pass
  except Exception as e:traceback.print_exc();self.send(dict(error=str(e)),status=400)
 do_POST=do_GET
if __name__=='__main__':
 seed()
 server=ThreadingHTTPServer(('127.0.0.1',0),Web)
 address='127.0.0.1:'+str(server.server_port)
 url='http://'+address
 (TMP/'address.txt').write_text(url)
 print(url,flush=True)
 if '--test' not in sys.argv:
  import webbrowser
  webbrowser.open(url)
 server.serve_forever()

"""Isolated ONNX Runtime worker. Audio and models stay local."""
import os, sys, json, ctypes as c, hashlib, math
from pathlib import Path
import numpy as np
import soundfile as sf
ROOT=Path(os.environ['APPDATA'])/'INTERSECT'
def models():
    if not (ROOT/'models').exists(): return {}
    files=sorted((ROOT/'models').glob('*manifest*.json'))
    if not files: return {}
    return {m['model_id']:m for m in json.loads(files[-1].read_text(encoding='utf-8-sig'))['models'] if m['model_id'] in ('bs-roformer-sw-6stem','mvsep-mega-53') and (ROOT/'models'/m['artifacts']['release_asset_name']).is_file()}

# OrtApi 24, from the bundled onnxruntime_c_api.h
P,I,S,Z=c.c_void_p,c.c_int,c.c_char_p,c.c_size_t
def engine(m,gpu):
    lib=sorted((ROOT/'ort'/'win-x64-directml').glob('*/lib/onnxruntime.dll'))[-1]
    mod=ROOT/'models'/m['artifacts']['release_asset_name']
    with mod.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=m['artifacts']['sha256']['onnx']:raise RuntimeError('Model checksum mismatch')
    d=c.WinDLL(str(lib))
    d.OrtGetApiBase.restype=c.POINTER(P)
    api=c.WINFUNCTYPE(c.POINTER(P),I)(d.OrtGetApiBase()[0])(24)
    if not api:raise RuntimeError('ONNX Runtime 1.24 or later required')
    def check(status):
        if status:raise RuntimeError(c.WINFUNCTYPE(S,P)(api[2])(status).decode(errors='replace'))
    def call(idx,types,*args):check(c.WINFUNCTYPE(P,*types)(api[idx])(*args))
    env,opt,sess,mem=P(),P(),P(),P()
    call(3,[I,S,P],3,b'StemLab',c.byref(env))
    call(6,[P],env)
    call(10,[P],c.byref(opt))
    call(17,[P],opt)
    call(24,[P,I],opt,4)
    if gpu:
        fn=d.OrtSessionOptionsAppendExecutionProvider_DML
        fn.restype=P;fn.argtypes=[P,I];check(fn(opt,0))
    call(7,[P,c.c_wchar_p,P,P],env,str(mod),opt,c.byref(sess))
    call(69,[I,I,P],1,0,c.byref(mem))
    n=m['runtime']['chunk_size_samples']
    x=np.empty((1,2,n),'f');y=np.empty((1,len(m['runtime']['stems']),2,n),'f')
    def tensor(a):
        obj=P()
        call(49,[P,P,Z,P,Z,I,P],mem,a.ctypes.data,a.nbytes,(c.c_int64*a.ndim)(*a.shape),a.ndim,1,c.byref(obj))
        return obj
    ins,outs=tensor(x),tensor(y)
    def separate(chunk):
        x[0]=chunk.T
        call(9,[P,P,P,P,Z,P,Z,P],sess,None,(S*1)(b'audio'),c.byref(ins),1,(S*1)(b'stems'),1,c.byref(outs))
        if not np.isfinite(y).all():raise ValueError('Invalid model output')
        return y[0]
    return separate

def main(job):
    m=models()[job['model']];rt=m['runtime'];sr=rt['sample_rate_hz']
    names=job['stems'];idx=[[a['name'] if isinstance(a,dict) else a for a in rt['stems']].index(k) for k in names]
    audio,rate=sf.read(job['source'],dtype='float32',always_2d=True,frames=job.get('frames',-1))
    if rate!=sr:
        from scipy.signal import resample_poly
        audio=resample_poly(audio,sr,rate,axis=0)
    if audio.shape[1]==1:audio=np.repeat(audio,2,axis=1)
    n=rt['chunk_size_samples'];h=n//2
    size=len(audio);total=math.ceil(size/h)+1
    audio=np.pad(audio[:,:2],((h,2*h),(0,0)),mode='reflect')
    win=np.hanning(n+1)[:-1].astype('f')
    print('Loading model',flush=True)
    infer=engine(m,job.get('gpu',True))
    from contextlib import ExitStack
    with ExitStack() as stack:
        files=[stack.enter_context(sf.SoundFile(str(Path(job['out'])/(k+'.wav')),'w',sr,2,subtype='FLOAT')) for k in names]
        prev=None
        for i in range(total):
            cur=infer(audio[i*h:i*h+n])[idx]*win
            if prev is not None:
                out=(prev+cur[:,:,:h])[:,:,:min(h,size-(i-1)*h)]
                for f,a in zip(files,out):f.write(a.T)
            prev=cur[:,:,h:].copy()
            print(f'{i+1}/{total}',flush=True)
if __name__=='__main__':
    main(json.loads(sys.stdin.readline()))


"""Isolated ONNX Runtime worker. Audio and models stay local."""
import sys, json, math
from pathlib import Path
import numpy as np
import soundfile as sf
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from model_registry import discover, runtime_path, INTERSECT
from onnx_engine import engine as create_engine

def models():
    folder = INTERSECT / "models"
    found, _ = discover(folder / "local")
    return {k: item["record"] for k, item in found.items() if item["source"] == "INTERSECT"}

def engine(m, gpu):
    return create_engine(m, gpu, runtime_path(), INTERSECT / "models" / m["artifacts"]["release_asset_name"])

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

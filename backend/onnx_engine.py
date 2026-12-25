"""ONNX Runtime C API adapter. Keep in a disposable child process."""
import ctypes as c
import hashlib
import numpy as np
from processors import shapes, adapt

# OrtApi 24, from the bundled onnxruntime_c_api.h
P,I,S,Z=c.c_void_p,c.c_int,c.c_char_p,c.c_size_t
def engine(m, gpu, lib, mod):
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
    input_shape,output_shape=shapes(m['runtime'],len(m['runtime']['stems']))
    x=np.empty(input_shape,'f');y=np.empty(output_shape,'f')
    def tensor(a):
        obj=P()
        call(49,[P,P,Z,P,Z,I,P],mem,a.ctypes.data,a.nbytes,(c.c_int64*a.ndim)(*a.shape),a.ndim,1,c.byref(obj))
        return obj
    ins,outs=tensor(x),tensor(y)
    def separate(chunk):
        x[:]=chunk
        call(9,[P,P,P,P,Z,P,Z,P],sess,None,(S*1)(m['runtime']['input_name'].encode()),c.byref(ins),1,(S*1)(m['runtime']['output_name'].encode()),1,c.byref(outs))
        if not np.isfinite(y).all():raise ValueError('Invalid model output')
        return y
    return adapt(separate, m["runtime"], len(m["runtime"]["stems"]))

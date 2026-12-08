"""Causal adaptive local-linear Kalman features and annually refit filtered HMM."""
import numpy as np
import pandas as pd

def kalman(close):
    """Only previous innovation estimates enter the next prediction variance."""
    out=np.full((len(close),2),np.nan)
    x=None;p=None;r=1e-4;q=1e-6;last=None
    F=np.array([[1.,1.],[0.,1.]])
    H=np.array([1.,0.]);I=np.eye(2)
    for i,v in enumerate(close.to_numpy(float)):
        if not np.isfinite(v) or v<=0:
            x=None;last=None;continue
        z=np.log(v)
        if x is None:
            x=np.array([z,0.]);p=np.diag([1e-3,1e-4]);r=1e-4;q=1e-6;last=z
            continue
        pred=F@x;cov=F@p@F.T+np.diag([q,q*.05])
        err=z-pred[0];s=max(cov[0,0]+r,1e-10);g=cov[:,0]/s
        x=pred+g*err;J=I-np.outer(g,H)
        p=J@cov@J.T+np.outer(g,g)*r
        out[i]=[x[1],err/np.sqrt(s)]
        # Bounded EWMA updates after observing the current close.
        r=float(np.clip(.97*r+.03*err**2,1e-8,.04))
        q=float(np.clip(.98*q+.02*(z-last)**2*.03,1e-9,.004))
        last=z
    return pd.DataFrame(out,index=close.index,columns=["ak_slope","ak_innovation"])

def emissions(x,mean,var):
    z=-.5*(np.log(2*np.pi*var)[None,:,:]+(x[:,None,:]-mean[None,:,:])**2/var[None,:,:]).sum(axis=2)
    return np.exp(np.clip(z-z.max(axis=1,keepdims=True),-650,0))

def forward(e,A,initial):
    f=np.empty_like(e);scale=np.empty(len(e));p=initial
    for i in range(len(e)):
        z=p*e[i];scale[i]=z.sum()
        if scale[i]<=0 or not np.isfinite(scale[i]):raise ValueError("HMM_SCALE")
        f[i]=z/scale[i];p=f[i]@A
    return f,scale

def fit_hmm(x,iterations=10):
    """Two-state diagonal Gaussian HMM, fixed iterations, train observations only."""
    x=np.asarray(x,float)
    if x.ndim!=2 or x.shape[1]!=2 or len(x)<252 or not np.isfinite(x).all():raise ValueError("HMM_SUPPORT")
    loc=x.mean(axis=0);sd=np.maximum(x.std(axis=0),1e-8);z=(x-loc)/sd
    split=z[:,1]>=np.median(z[:,1]);mean=np.stack([z[~split].mean(0),z[split].mean(0)])
    var=np.maximum(np.stack([z[~split].var(0),z[split].var(0)]),.05)
    A=np.array([[.96,.04],[.08,.92]]);pi=np.array([.5,.5])
    for _ in range(iterations):
        e=emissions(z,mean,var);f,s=forward(e,A,pi);b=np.ones_like(f)
        for i in range(len(z)-2,-1,-1):b[i]=A@(e[i+1]*b[i+1])/s[i+1]
        g=f*b;g/=g.sum(axis=1,keepdims=True)
        xi=f[:-1,:,None]*A[None,:,:]*(e[1:]*b[1:])[:,None,:]
        xi/=xi.sum(axis=(1,2),keepdims=True)
        counts=xi.sum(axis=0)+.5
        A=counts/counts.sum(axis=1,keepdims=True)
        mass=g.sum(axis=0)
        if np.any(mass<1):raise ValueError("HMM_EMPTY_STATE")
        mean=(g.T@z)/mass[:,None]
        var=np.maximum((g[:,:,None]*(z[:,None,:]-mean[None,:,:])**2).sum(axis=0)/mass[:,None],.05)
        pi=(g[0]+.1);pi/=pi.sum()
    high=int(np.argmax(mean[:,1]))
    return loc,sd,mean,var,A,pi,high

def filter_hmm(x,params):
    loc,sd,mean,var,A,pi,high=params
    e=emissions((np.asarray(x,float)-loc)/sd,mean,var)
    return forward(e,A,pi)[0][:,high]

def regime_features(spy):
    r=spy.pct_change(fill_method=None)
    x=pd.DataFrame({"ret":r,"logvol":np.log(r.rolling(20,min_periods=20).std().clip(lower=1e-8))}).dropna()
    out=pd.Series(np.nan,index=spy.index,name="hmm_stress")
    receipts=[]
    for year in range(2012,2027):
        lo=pd.Timestamp(f"{year}-01-01");hi=pd.Timestamp(f"{year+1}-01-01")
        train=x[(x.index>=pd.Timestamp(f"{year-2}-01-01"))&(x.index<lo)]
        test=x[(x.index>=lo)&(x.index<hi)]
        if len(test)==0:continue
        params=fit_hmm(train.to_numpy())
        # Warm up on training observations; forward filter only, no backward smoothing of test.
        z=pd.concat([train,test]);q=filter_hmm(z.to_numpy(),params)
        out.loc[test.index]=q[-len(test):]
        receipts.append({"year":year,"training_days":len(train),"train_end":str(train.index.max().date()),"test_start":str(test.index.min().date()),"test_days":len(test),"high_vol_state":params[-1],"state_logvol_separation":float(abs(params[2][0,1]-params[2][1,1]))})
    return out,receipts

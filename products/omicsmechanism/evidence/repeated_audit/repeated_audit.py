"""Synthetic two-visit host/microbe association audit; no biological inference."""
import itertools
import json
import platform
from pathlib import Path
import numpy as np
import scipy
from scipy.stats import pearsonr, binomtest

SEED = 12070909
N = 24
R = 400
B = 399
ALPHA = .05


def unit(x):
    x = np.asarray(x, dtype=float)
    if x.ndim != 1 or not np.isfinite(x).all() or len(x) < 4:
        raise ValueError('invalid vector')
    z = x-x.mean()
    norm = np.linalg.norm(z)
    if norm == 0:
        raise ValueError('constant vector')
    return z/norm


def change_test(x, y, permutations):
    """Independent subjects, two aligned visits, exchangeable change vectors only."""
    x, y = np.asarray(x), np.asarray(y)
    if x.shape != y.shape or x.ndim != 2 or x.shape[1] != 2:
        raise ValueError('two complete aligned visits required')
    a, b = unit(x[:,1]-x[:,0]), unit(y[:,1]-y[:,0])
    r = float(a@b)
    p = (1+np.sum(np.abs(b[permutations]@a) >= abs(r)-1e-12))/(len(permutations)+1)
    return r, float(p)


def summary(records, method):
    p = np.array([r[method][1] for r in records]); effect = np.array([r[method][0] for r in records])
    k = int((p <= ALPHA).sum())
    ci = binomtest(k,len(p)).proportion_ci(.95,method='exact')
    return dict(rejections=k, rate=k/len(p), ci95=[ci.low,ci.high], median_r=float(np.median(effect)))


def run():
    rng = np.random.default_rng(SEED)
    scenarios = {'clustered_null': (0.,0.,0.), 'between_subject_only': (.8,0.,0.),
                 'shared_time_trend_only': (0.,0.,4.), 'within_change_signal': (0.,.6,0.)}
    results = {}; checks = 0
    for name,(rho_between,rho_change,trend) in scenarios.items():
        records=[]
        for i in range(R):
            a, b, c, d, e, f = rng.normal(size=(6,N))
            hx = 3*a; my = 3*(rho_between*a+np.sqrt(1-rho_between**2)*b)
            dx = c+trend; dy = rho_change*c+np.sqrt(1-rho_change**2)*d+trend
            x = np.column_stack((hx+.2*e,hx+.2*e+dx))
            y = np.column_stack((my+.2*f,my+.2*f+dy))
            perm = np.argsort(rng.random((B,N)),axis=1)
            change = change_test(x,y,perm)
            oracle = pearsonr(x[:,1]-x[:,0], y[:,1]-y[:,0])
            assert abs(change[0]-oracle.statistic)<1e-12
            checks += 1
            pooled = pearsonr(x.ravel(),y.ravel())
            between = pearsonr(x.mean(1),y.mean(1))
            records.append(dict(pooled=[float(pooled.statistic),float(pooled.pvalue)],between=[float(between.statistic),float(between.pvalue)],change_permutation=list(change),change_parametric=[float(oracle.statistic),float(oracle.pvalue)]))
        results[name] = dict(rho_between=rho_between,rho_change=rho_change,common_trend=trend,
                             summary={m:summary(records,m) for m in records[0]},records=records)
    # Exact independent small-n oracle: count all allocations against direct scipy correlation.
    x=np.array([0.,1.,3.,8.]); y=np.array([1.,4.,2.,9.]); a,b=unit(x),unit(y)
    perms=np.array(list(itertools.permutations(range(4))))
    observed=abs(pearsonr(x,y).statistic)
    reference=sum(abs(pearsonr(x,y[p]).statistic)>=observed-1e-12 for p in perms)/len(perms)
    exact=float(np.mean(np.abs(b[perms]@a)>=abs(a@b)-1e-12))
    assert abs(exact-reference)<1e-12
    return dict(scope='synthetic independent subjects, two complete visits; distinct estimands',seed=SEED,subjects_per_experiment=N,visits=2,replicates_per_scenario=R,permutations=B,alpha=ALPHA,versions=dict(python=platform.python_version(),numpy=np.__version__,scipy=scipy.__version__),pearson_oracle_checks=checks,exact_small_oracle=dict(allocations=len(perms),p=exact),results=results,limitations=['Pooled p-values intentionally naive; between and change associations are different estimands.','Change permutation assumes exchangeable independent subjects and complete aligned visits; no covariates, irregular visits, missingness, compositional transform, multiplicity or production integration.','Synthetic sensitivity audit only; no causal or biological inference.'])

if __name__ == '__main__':
    report=run()
    Path(__file__).with_suffix('.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:v['summary'] for k,v in report['results'].items()},indent=2))

import hashlib, json, platform, time
from pathlib import Path
import numpy as np
import scipy
from scipy.stats import norm
import statsmodels
from statsmodels.stats.multitest import multipletests
from deseq2_mask_prototype import audit

rng = np.random.default_rng(1207)
results = []
for n in (100, 1000, 20000):
    z = rng.normal(0, 2, n)
    lfc = z / 3
    reason = rng.choice(['tested','independent_filter','all_zero','cooks_outlier'], n, p=[.65,.2,.1,.05])
    p = 2 * norm.sf(abs(z))
    family = reason == 'tested'
    rank = family | (reason == 'independent_filter')
    q = np.full(n, np.nan); q[family] = multipletests(p[family], method='fdr_bh')[1]
    ids = [f'ENSG{i+1:011d}' for i in range(n)]
    rows = [dict(gene_id=g, base_mean=0 if reason[i]=='all_zero' else 10, log2fc=None if reason[i]=='all_zero' else float(lfc[i]), statistic=None if reason[i]=='all_zero' else float(z[i]), pvalue=float(p[i]) if rank[i] else None, padj=float(q[i]) if family[i] else None, reason=str(reason[i])) for i,g in enumerate(ids)]
    t = time.perf_counter()
    a = audit(rows, ids, data_class='synthetic', method='unshrunk_wald_z_two_sided_zero_null_bh', contrast=('KD','SCR'), alpha=.05, min_abs_fc=.36, comparison='strict', background='bh_family', correction_family='joint_directions')
    elapsed = time.perf_counter()-t
    selected = family & (q < .05) & (abs(lfc) > .36)
    assert a['rank_eligible']==list(np.asarray(ids)[rank])
    assert a['bh_family']==list(np.asarray(ids)[family])
    assert a['selected']==list(np.asarray(ids)[selected])
    assert a['ora_universe']==list(np.asarray(ids)[family])
    assert a['rows']==rows
    results.append(dict(n=n,rank=int(rank.sum()),bh=int(family.sum()),selected=int(selected.sum()),excluded=int((~rank).sum()),seconds=elapsed,checks=5))
files=['deseq2_mask_prototype.py','test_deseq2_mask_prototype.py','audit_masks.py']
report=dict(base='4d8fe9506b7f88a32d3a56934ba1fd0e3559f9e6',scope='synthetic mask and policy contract only; no real data or ORA execution',unit_tests=12,unit_test_exit=0,command='python -B -m unittest -v test_deseq2_mask_prototype; python -B audit_masks.py',seed=1207,versions=dict(python=platform.python_version(),numpy=np.__version__,scipy=scipy.__version__,statsmodels=statsmodels.__version__),results=results,rows_total=sum(x['n'] for x in results),checks=sum(x['checks'] for x in results),source_sha256={p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in files},limitations=['Explicit missing reasons are caller assertions, not authenticated DESeq2 lineage. No actual DESeq2 run.','No ORA calculation; background and correction family are declared policies only. No ranking enrichment or integration.','Narrow unshrunk two-sided Wald zero null, BH, unversioned Ensembl, positive p/q; rejects extreme tails.','No external ingestion, full regression, deployment, or scientific claim.'])
Path('audit_masks.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report,indent=2))

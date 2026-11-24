"""Run one canonical Stygian calculation, at no more than eight workers."""
import os,sys,argparse
from pathlib import Path
for name in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS'):
    os.environ[name] = '1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage',choices=['a','correct_a','rescore','energy','tradeoff','b','deep','share','scenarios','validate','report','all'])
    p.add_argument('--target',choices=['Sandrone','Vesna','both'],default='both')
    p.add_argument('--workers',type=int,default=min(8,max(1,(os.cpu_count() or 2)//2)))
    p.add_argument('--refresh',action='store_true')
    p.add_argument('--skip-workbook',action='store_true')
    a = p.parse_args()
    if not 1<=a.workers<=8:
        p.error('workers must be between 1 and 8')
    from gdu.unified_pipeline import stage_a,stage_b,deepen,share_readings
    if a.stage=='correct_a':
        from gdu.unified_pipeline import reconcile_screen_corrections
        reconcile_screen_corrections(a.workers)
        return
    if a.stage=='rescore':
        from gdu.unified_pipeline import final_rescore
        final_rescore(a.workers)
        return
    if a.stage=='energy':
        from gdu.unified_analysis import replay_vody_scores,fine_energy
        replay_vody_scores(a.workers)
        fine_energy(a.workers)
        return
    if a.stage=='tradeoff':
        from gdu.unified_analysis import energy_tradeoff
        energy_tradeoff(a.workers)
        return
    targets = ['Sandrone','Vesna'] if a.target=='both' else [a.target]
    for target in targets:
        if a.stage in ('a','all'):
            stage_a(target,a.workers,not a.refresh)
        if a.stage in ('b','all'):
            stage_b(target,a.workers,not a.refresh)
        if a.stage in ('deep','all'):
            deepen(target,a.workers,count=8)
        if a.stage in ('share','all'):
            share_readings(target,a.workers)
    if a.stage in ('scenarios','all'):
        from gdu.unified_analysis import scenarios,fine_energy,investment_efficiency,energy_tradeoff
        if a.stage=='all':
            fine_energy(a.workers)
            for target in targets:
                share_readings(target,a.workers)
        scenarios(a.workers)
        investment_efficiency()
        energy_tradeoff(a.workers)
    if a.stage in ('validate','all'):
        from gdu.unified_validation import validate
        validate()
    if a.stage in ('report','all'):
        from gdu.unified_reporting import export
        export()
        if not a.skip_workbook:
            import subprocess
            root = Path(__file__).resolve().parents[1]
            node = Path(os.environ.get('GDU_NODE',str(Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe')))
            completed = subprocess.run([str(node),str(root/'scripts/build_unified_workbook.mjs')],stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace')
            print(completed.stdout,end='')
            completed.check_returncode()
            subprocess.run([sys.executable,str(root/'scripts/verify_unified_outputs.py')],check=True)

if __name__=='__main__':
    main()

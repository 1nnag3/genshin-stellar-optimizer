"""One-time additive migration; never edits either original implementation."""
from pathlib import Path
import hashlib,json,shutil,sys

ROOT = Path(__file__).resolve().parents[1]
PARENT = ROOT.parent
DEST = ROOT/'src/gdu'
if DEST.exists():
    raise SystemExit('gdu already exists; setup is deliberately not destructive')
DEST.mkdir(parents=True)
for p in (ROOT/'src/gdo').glob('*.py'):
    shutil.copy2(p,DEST/p.name)
data = ROOT/'data/unified'
data.mkdir(parents=True)
for name in ('characters','weapons','artifacts','mechanics'):
    shutil.copytree(ROOT/'data'/name,data/name)
research = json.loads((PARENT/'vesna/data/research.json').read_text(encoding='utf-8'))
shutil.copy2(PARENT/'vesna/data/model_assumptions.json',data/'vesna_assumptions.json')
shutil.copy2(PARENT/'vesna/data/research.json',data/'vesna_transcription.json')
shutil.copy2(ROOT/'data/sources.json',data/'sandrone_sources.json')
vchars = {c['name']:c for c in research['characters']}
for name in ('Vesna','Vody','CMC','Faruzan'):
    c = vchars[name]
    char = dict(name=name,element=c['element'].lower(),weapon_type=c['weapon_type'].lower(),rarity=4 if name in ('CMC','Faruzan') else 5,
              base={'atk':c['base_atk'],'hp':c['base_hp'],'def':c['base_def']},
              ascension={'stat':c['ascension_stat'],'value':c['ascension_value']},
              energy_cost=c['timers']['burst_cost'],burst_cd=c['timers']['burst_cd'],skill_cd=c['timers']['skill_cd'],
              talents_lv10=c['multipliers'],talent_group={},passives=c['passives'],constellations=c['constellations'],
              kit=c,source=c['source'],confidence='beta_transcription_with_assumed_timing')
    char['passives']['jubilee_per_100_atk'] = c['passives'].get('jubilee_atk_coefficient',0)*100
    if name in ('Vesna','CMC'):
        char['passives'].setdefault('jubilee_cap',.14 if name=='Vesna' else .07)
    char['signature'] = {'Vesna':'Beyond the Chrysalis','Vody':'Hymn of the Maelstrom'}.get(name)
    (data/'characters'/f'{name.lower()}.json').write_text(json.dumps(char,indent=2))
for name in ('Odette','Tsaritsa'):
    path = data/'characters'/f'{name.lower()}.json'
    char = json.loads(path.read_text())
    char['swirl_kit'] = vchars[name]
    (path).write_text(json.dumps(char,indent=2))
art = data/'artifacts/artifacts.json'
a = json.loads(art.read_text())
a['main_stats']['hp_pct'] = .466
a['sets']['SP'] = {'name':'Scarlet Proof','piece2':{'atk_pct':.18},'piece4':{'swirl_bonus':.40,'cr_on_trigger':.16,'duration_s':10},'confidence':'transcribed_live'}
a['sets']['VV'] = {'name':'Viridescent Venerer','piece2':{'anemo':.15},'piece4':{'swirl_bonus':.20,'ordinary_swirl_bonus':.60,'swirled_res':.40,'duration_s':10},'confidence':'KQM TCL live description retrieved 2026-11-05'}
art.write_text(json.dumps(a,indent=2))
weap = data/'weapons/weapons.json'
w = json.loads(weap.read_text())
sys.path.insert(0,str(PARENT))
from vesna.src.simulation import WEAPONS
existing = {r['name'] for r in w['alternatives']}|set(w['signature_weapons'])
for name,entry in WEAPONS.items():
    if name in existing or name=='Amos Bow':
        continue
    r = dict(name=name,type=entry['type'].lower(),star=entry['star'],base=entry['base'],sub=[entry['sub'],entry['value']],
           effect={},confidence='transcribed; conditional passives see unified handlers')
    if 'owner' in entry:
        r['owner'] = entry['owner']
        r['refinement'] = 1
        r['effect'] = next(x['passive'] for x in research['weapons'] if x['name']==name)
        w['signature_weapons'][name] = r
    else:
        r['class'] = {'permanent_reward':'story_reward'}.get(entry.get('acquisition'),entry.get('acquisition','standard'))
        r['effect'] = {k:v for k,v in entry.items() if k not in ('star','type','base','sub','value','owner','acquisition')}
        w['alternatives'].append(r)
weap.write_text(json.dumps(w,indent=2))
out = ROOT/'results/unified'
out.mkdir(parents=True,exist_ok=True)
manifest = {}
for tree in (ROOT/'src/gdo',ROOT/'data/characters',ROOT/'data/weapons',ROOT/'data/artifacts',ROOT/'data/mechanics',ROOT/'tests',PARENT/'vesna'):
    for p in tree.rglob('*'):
        if p.is_file() and '__pycache__' not in p.parts and p.suffix in ('.py','.json','.csv','.md','.xlsx'):
            manifest[str(p.relative_to(PARENT))] = hashlib.sha256(p.read_bytes()).hexdigest()
for p in (ROOT/'results').glob('*'):
    if p.is_file():
        manifest[str(p.relative_to(PARENT))] = hashlib.sha256(p.read_bytes()).hexdigest()
(out/'original_manifest.json').write_text(json.dumps(manifest,indent=2))
(out/'historical_references.md').write_text('# Preserved historical references\n\nThe original `src/gdo`, `data` (outside `data/unified`), `tests`, and original root `results` files remain in place. The entire sibling `vesna/` tree remains unchanged. Their reports are superseded for cross-target Stygian comparison by `results/unified/comparison_report.md`. Original hashes are recorded in `original_manifest.json`.\n')
print('Created additive canonical gdu migration; originals preserved.')

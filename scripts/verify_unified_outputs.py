"""Independent CSV and serialized XLSX verification; no spreadsheet authoring."""
import csv,json,math,re,posixpath
from pathlib import Path
from zipfile import ZipFile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'results/unified'
NS = {'m':'http://schemas.openxmlformats.org/spreadsheetml/2006/main','r':'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}

def rows(path):
    with path.open(encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))

def main():
    for target,count in (('Sandrone',1526),('Vesna',876)):
        folder = OUT/target.lower()
        allrows = rows(folder/'all_allocations.csv')
        rank = rows(folder/'rankings.csv')
        assert len(allrows)==count and len(rank)==20
        assert len({r['configuration'] for r in allrows})==count
        for i,r in enumerate(allrows):
            assert int(r['rank'])==i+1 and float(r['fight_seconds'])==120
            value = float(r['team_dps'])
            assert math.isfinite(value) and value>0
            assert abs(float(r['total_damage'])-120*value)<1e-5
            if i:
                assert value<=float(allrows[i-1]['team_dps'])
            cost = 0
            members = {}
            for part in r['configuration'].split(' / '):
                m = re.fullmatch(r'(\w+) C([0-6])R([01])',part)
                assert m,part
                name,c,s = m.groups()
                c = int(c)
                s = int(s)
                members[name] = (c,s)
                if name in ('CMC','Faruzan','Alyosha'):
                    assert (c,s)==(6,0)
                elif name=='Yae':
                    assert c==1
                    cost += 1+s
                else:
                    cost += 1+c+s
            assert cost==8 and len(members)==4 and target in members
            if 'Alyosha' in members:
                assert members.get('Odette',(-1,0))[0]>=2
        assert [r['configuration'] for r in rank]==[r['configuration'] for r in allrows[:20]]
        damage = rows(folder/'character_damage.csv')
        packets = rows(folder/'damage_breakdown.csv')
        for i,r in enumerate(rank,1):
            chars = [x for x in damage if int(x['rank'])==i]
            assert len(chars)==4
            assert abs(sum(float(x['dps']) for x in chars)-float(r['team_dps']))<1e-6
            assert abs(sum(float(x['total_damage']) for x in packets if int(x['rank'])==i)-float(r['total_damage']))<1e-5
        for b in rows(folder/'builds.csv'):
            liquid = json.loads(b['rolls'])
            assert sum(liquid.values())<=20 and all(0<=v<=10 for v in liquid.values())
            assert 0<=float(b['mean_crit_rate'])<=1
        energy = rows(folder/'energy.csv')
        capacities = {(int(r['rank']),r['character']):float(r['capacity']) for r in energy}
        state = {}
        previous = {}
        for e in rows(folder/'energy_events.csv'):
            rankno = int(e['rank'])
            name = e['character']
            t = float(e['t'])
            assert 0<=t<120
            assert t>=previous.get(rankno,-1.)-1e-8
            previous[rankno] = t
            before = float(e['before'])
            after = float(e['after'])
            amount = float(e['amount'])
            cap = capacities[(rankno,name)]
            assert abs(before-state.get((rankno,name),0.))<1e-6
            assert -1e-8<=after<=cap+1e-8
            if e['event']=='burst':
                assert before>=cap-1e-8 and abs(after-before+cap)<1e-6
            if amount>0:
                assert abs(after-min(cap,before+amount))<1e-6
            state[(rankno,name)] = after
        for r in energy:
            key = (int(r['rank']),r['character'])
            assert float(r['starting_energy'])==0
            assert abs(state[key]-float(r['end_energy']))<1e-6
            assert float(r['minimum_er_for_recorded_successful_casts'])<=float(r['er_built'])+1e-6
        for e in rows(folder/'rotations.csv'):
            assert 0<=float(e['start'])<120
            if e['end']:
                assert float(e['start'])<=float(e['end'])<=120
    with ZipFile(OUT/'rankings.xlsx') as book:
        shared = []
        if 'xl/sharedStrings.xml' in book.namelist():
            for item in ET.fromstring(book.read('xl/sharedStrings.xml')):
                shared.append(''.join(item.itertext()))
        def cells(filename):
            out = {}
            for c in ET.fromstring(book.read(filename)).findall('.//m:sheetData/m:row/m:c',NS):
                assert c.get('t')!='e',(filename,c.get('r'),c.findtext('m:v',namespaces=NS))
                raw = c.findtext('m:v',namespaces=NS)
                if c.get('t')=='s':
                    value = shared[int(raw)]
                elif c.get('t')=='inlineStr':
                    value = ''.join(c.find('m:is',NS).itertext())
                else:
                    value = raw
                out[c.get('r')] = value
            return out
        rels = {r.get('Id'):r.get('Target') for r in ET.fromstring(book.read('xl/_rels/workbook.xml.rels'))}
        sheets = {}
        for s in ET.fromstring(book.read('xl/workbook.xml')).find('m:sheets',NS):
            target = rels[s.get('{'+NS['r']+'}id')]
            filename = target.lstrip('/') if target.startswith('/') else posixpath.normpath('xl/'+target)
            sheets[s.get('name')] = cells(filename)
        summary = sheets['Comparison']
        assert [int(float(summary[c])) for c in ('F9','F10')]==[1526,876]
        for target,address in (('Sandrone','C6'),('Vesna','C7')):
            ranked = rows(OUT/target.lower()/'rankings.csv')
            assert abs(float(summary[address])-float(ranked[0]['team_dps']))<1e-6
            for i,r in enumerate(ranked,6):
                assert sheets[target][f'B{i}']==r['configuration']
                assert abs(float(sheets[target][f'F{i}'])-float(r['team_dps']))<1e-6
    result = dict(exact_eight_allocations=2402,top_twenty_per_target_reconciled=True,independent_gold_checks=True,
        zero_start_chronological_energy_verified=True,no_illegal_burst_in_exported_top_twenty=True,
        actual_end_energy_verified=True,artifact_roll_caps_verified=True,xlsx_numeric_caches_verified=True,
        workbook_error_cells=0,excel_desktop_opened=False)
    (OUT/'output_verification.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))

if __name__=='__main__':
    main()

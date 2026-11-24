import fs from 'node:fs/promises';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath,pathToFileURL} from 'node:url';

const runtime=process.env.GDU_NODE_MODULES??'C:/Users/dangd/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules';
const require=createRequire(path.join(runtime,'../gdu-artifact-resolver.cjs'));
const {Workbook,SpreadsheetFile}=await import(pathToFileURL(require.resolve('@oai/artifact-tool')).href);
const out=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../results/unified');
const d=JSON.parse(await fs.readFile(path.join(out,'workbook_data.json'),'utf8'));
const wb=Workbook.create(),sheets=new Map();
const names=['Comparison','Sandrone','Vesna','Case comparison','Damage','Builds','Energy','Energy events','Rotations','Sensitivity','Investment','ER tradeoff','Inputs','Assumptions','Reconciliation'];
for(const n of names){const sh=wb.worksheets.add(n);sh.showGridLines=false;sheets.set(n,sh);}
const navy='#203D57',ink='#243746',font={name:'Arial',size:10,color:ink};
function col(n){let s='';for(;n;n=Math.floor((n-1)/26))s=String.fromCharCode(65+(n-1)%26)+s;return s;}
function title(sh,name,note,n=7){
 sh.getRange(`A1:${col(n)}4`).format.font=font;sh.getRange('A2').values=[[name]];
 sh.getRange('A2').format.font={...font,size:15,bold:true};sh.getRange('A2:A3').format.rowHeight=24;
 sh.getRange(`A2:${col(n)}2`).format.borders={bottom:{style:'thin',color:navy}};
 sh.getRange('A3').values=[[note]];sh.getRange('A3').format.font={...font,italic:true};
}
let tableIndex=0;
function block(sh,start,headers,rows,widths,height=28){
 const end=start+rows.length,range=sh.getRange(`A${start}:${col(headers.length)}${end}`);
 range.values=[headers,...rows];range.format={font,rowHeight:height,verticalAlignment:'center'};
 sh.getRange(`A${start}:${col(headers.length)}${start}`).format={fill:navy,font:{...font,bold:true,color:'#FFFFFF'},rowHeight:38,wrapText:true,horizontalAlignment:'center',verticalAlignment:'center'};
 widths.forEach((w,i)=>sh.getRange(`${col(i+1)}${start}:${col(i+1)}${end}`).format.columnWidth=w);
 if(rows.length)sh.tables.add(`A${start}:${col(headers.length)}${end}`,true,'ResultsTable'+(++tableIndex)).showFilterButton=true;
 return end;
}
function table(name,headers,rows,widths,note,height=28){
 const sh=sheets.get(name);title(sh,name,note,headers.length);block(sh,5,headers,rows,widths,height);
 sh.freezePanes.freezeRows(5);sh.freezePanes.freezeColumns(2);return sh;
}
function number(sh,columns,count,format='#,##0',start=6){for(const c of columns.split(','))sh.getRange(`${c}${start}:${c}${start+count-1}`).setNumberFormat(format);}
function wrap(sh,columns,count,start=6){for(const c of columns.split(','))sh.getRange(`${c}${start}:${c}${start+count-1}`).format.wrapText=true;}
function literal(v){return v==null?null:typeof v==='object'?JSON.stringify(v):v;}
const damage=table('Damage',['Target','Rank','Character','Total damage','Fight (s)','DPS','Team share','Ordinary DPS','Direct SSC DPS','Direct SSW DPS','Triggered SSW DPS','Vortex DPS','Other Swirl DPS'],
 d.damage.map(r=>[r.target,r.rank,r.character,r.total_damage,120,null,null,r.ordinary_dps,r.direct_conduct_dps,r.direct_swirl_dps,r.triggered_swirl_dps,r.vortex_dps,r.ordinary_swirl_dps]),
 [16,8,20,21,12,17,16,19,20,20,22,18,22],
 'Top twenty per target. Reaction damage is credited to its weighted participants; all damage is inside 120 seconds.');
damage.getRange(`F6:F${d.damage.length+5}`).formulas=d.damage.map((r,i)=>[`=D${i+6}/E${i+6}`]);
damage.getRange(`G6:G${d.damage.length+5}`).formulas=d.damage.map((r,i)=>[`=F${i+6}/INDEX('${r.target}'!F6:F25,B${i+6})`]);
number(damage,'D,F,H,I,J,K,L,M',d.damage.length);number(damage,'G',d.damage.length,'0.0%');
for(const target of ['Sandrone','Vesna']){
 const rows=d.rankings[target];
 const sh=table(target,['Rank','Configuration','Gold','Total fight damage','Fight (s)','Team DPS','Scenario low','Scenario high','Mean loop (s)','Search stage'],
  rows.map(r=>[r.rank,r.configuration,r.gold,null,120,null,r.scenario_low,r.scenario_high,r.rotation_seconds,r.stage]),
  [8,83,8,22,12,18,18,18,18,17],
  'Additive Jubilee. Exact 120-second cold start. Scenario ranges are deterministic and exclude highest-only Jubilee / weaker artifacts.',46);
 wrap(sh,'B',20);number(sh,'D,F,G,H',20);number(sh,'I',20,'0.00');
 sh.getRange('D6:D25').formulas=rows.map((r,i)=>[`=SUMIFS(Damage!D6:D${d.damage.length+5},Damage!A6:A${d.damage.length+5},"${target}",Damage!B6:B${d.damage.length+5},A${i+6})`]);
 sh.getRange('F6:F25').formulas=rows.map((r,i)=>[`=D${i+6}/E${i+6}`]);
}
const cases=table('Case comparison',['Shared case','Target','Winning configuration','Team DPS','Search scope','Artifact quality'],
 d.scenario_winners.map(r=>[r.scenario,r.target,r.configuration,r.dps,r.scenario==='jubilee_highest'?'All allocations screened; leaders refined':'Finalists and composition leaders; fixed builds',r.artifact_quality]),
 [40,16,85,19,63,20],
 'Same named assumptions for both targets. Additive Jubilee also has a full-allocation screen and separate refinement.',47);
wrap(cases,'A,C,E',d.scenario_winners.length);number(cases,'D',d.scenario_winners.length);
const builds=table('Builds',['Target','Rank','Character','C','Weapon','R','Artifacts','Sands / goblet / circlet','ER built','Mean ATK','Mean HP','Mean EM','Mean CR','Mean Stellar CD','Liquid rolls'],
 d.builds.map(r=>[r.target,r.rank,r.character,r.constellation,r.weapon,r.refinement,r.artifact_set,`${r.sands} / ${r.goblet} / ${r.circlet}`,r.er,r.mean_atk,r.mean_hp,r.mean_em,r.mean_crit_rate,r.mean_crit_damage,JSON.stringify(r.rolls)]),
 [16,8,18,7,34,7,39,38,15,16,18,16,15,20,48],
 'Two fixed rolls/type plus twenty liquid; maximum twelve total/type. Dynamic stat means are sampled at own hits.',48);
wrap(builds,'E,G,H,O',d.builds.length);number(builds,'I,M,N',d.builds.length,'0.0%');number(builds,'J,K,L',d.builds.length);
const energy=table('Energy',['Target','Rank','Character','Start energy','Capacity','ER built','ER for recorded casts','Bursts cast','Energy misses','First Burst (s)','End energy','Energy received','Energy wasted','Burst times (s)'],
 d.energy.map(r=>[r.target,r.rank,r.character,r.starting_energy,r.capacity,r.er_built,r.minimum_er_for_recorded_successful_casts,r.burst_count,r.missed_energy_requests,r.first_burst,r.end_energy,r.energy_received,r.energy_wasted,JSON.stringify(r.burst_times)]),
 [16,8,18,16,14,16,23,16,17,20,17,22,21,58],
 'Conditional ER holds successful cast times and inflows fixed; it does not make missed requests affordable.',43);
number(energy,'F,G',d.energy.length,'0.0%');number(energy,'J,K,L,M',d.energy.length,'0.00');wrap(energy,'N',d.energy.length);
const eventRows=d.events.filter(r=>r.rank===1);
const events=table('Energy events',['Target','Rank','Time (s)','Character','Event','Source','Before','Change','After','Overflow'],
 eventRows.map(r=>[r.target,r.rank,r.t,r.character,r.event,r.source,r.before,r.amount,r.after,r.wasted]),
 [16,8,17,19,23,35,18,18,18,18],
 'Full chronological ledgers for both primary winners. All top twenty ledgers are also in each target CSV folder.');
number(events,'C,G,H,I,J',eventRows.length,'0.00');
const rotations=table('Rotations',['Target','Rank','Event','Character','Start (s)','End (s)','Action','Loop index'],
 d.timeline.map(r=>[r.target,r.rank,r.event,r.character,r.start,r.end,r.action,r.cycle]),
 [16,8,20,20,17,17,32,17],
 'Top twenty per target. Field turns have end times; cast rows identify their actual scheduled moment. Timings are assumed.');
number(rotations,'E,F',d.timeline.length,'0.00');
const sens=table('Sensitivity',['Target','Shared case','Configuration','Team DPS','Baseline DPS','Change','Quality','Search scope'],
 d.sensitivity.map(r=>[r.target,r.scenario,r.configuration,r.dps,r.baseline_dps,null,r.artifact_quality,r.scope]),
 [16,40,85,18,19,16,18,79],
 'Detailed finalist/core-best replays. Changing a mechanics input requires a Python rerun; these are calculated snapshots.',48);
wrap(sens,'B,C,H',d.sensitivity.length);number(sens,'D,E',d.sensitivity.length);number(sens,'F',d.sensitivity.length,'+0.0%;-0.0%;0.0%');
sens.getRange(`F6:F${d.sensitivity.length+5}`).formulas=d.sensitivity.map((r,i)=>[`=D${i+6}/E${i+6}-1`]);
const investment=table('Investment',['Target','Upgrade on leader','Gold before','Gold after','DPS before','DPS after','Marginal DPS','Gain'],
 d.investment.map(r=>[r.target,`${r.character} ${r.upgrade}`,r.before_gold,r.after_gold,r.before_dps,r.after_dps,null,null]),
 [16,32,17,17,20,20,22,17],
 'Remove one gold from a primary leader; the lower endpoint is reoptimized. These are local comparisons, not universal upgrade values.',34);
number(investment,'E,F,G',d.investment.length);number(investment,'H',d.investment.length,'+0.0%;-0.0%;0.0%');
investment.getRange(`G6:H${d.investment.length+5}`).formulas=d.investment.map((r,i)=>[`=F${i+6}-E${i+6}`,`=F${i+6}/E${i+6}-1`]);
const trade=table('ER tradeoff',['Target','Carry Burst cadence','ER liquid rolls','ER built','Team DPS','Carry DPS','Bursts cast','Energy misses','First Burst (s)'],
 d.er_tradeoff.map(r=>[r.target,r.carry_burst_policy,r.er_rolls,r.er_built,r.team_dps,r.carry_dps,r.bursts_cast,r.missed_requests,r.first_burst]),
 [17,25,20,19,20,20,18,20,23],
 'Winning investment with fixed equipment, varying carry ER rolls and Burst cadence. 0 = never, 1 = every loop, 2 = alternate loops.',31);
number(trade,'D',d.er_tradeoff.length,'0.0%');number(trade,'E,F',d.er_tradeoff.length);number(trade,'I',d.er_tradeoff.length,'0.00');
const assumptions=table('Assumptions',['Parameter','Value / rule','Unit','Evidence / limitation','Source'],
 d.assumptions.map(r=>[r.parameter,literal(r.value),r.unit,r.status,r.source]),[32,110,34,76,85],
 'Numerical fight conditions are mandatory. Timing, application and several beta mechanics remain explicitly provisional.',69);
wrap(assumptions,'A,B,C,D,E',d.assumptions.length);
const inputs=[];
function flatten(category,name,object,prefix='',confidence='transcribed',source='Unified data'){
 for(const [key,value]of Object.entries(object)){
  if(key.startsWith('_')||value===null)continue;
  const field=prefix?prefix+'.'+key:key;
  if(value!==null&&typeof value==='object'&&!Array.isArray(value))flatten(category,name,value,field,confidence,source);
  else inputs.push([category,name,field,literal(value),'raw input',confidence,source]);
 }
}
for(const c of d.characters)flatten('Character',c.name,{base:c.base,ascension:c.ascension,talents:c.talents_lv10,passives:c.passives,constellations:c.constellations},'',c.confidence,c.source);
for(const [name,w]of Object.entries(d.equipment.signature_weapons))flatten('Weapon',name,{base:w.base,sub:w.sub,refinement:1,acquisition:'own signature',effect:w.effect},'',w.confidence??'transcribed','Beta database / unified weapon policy');
for(const w of d.equipment.alternatives)flatten('Weapon',w.name,{base:w.base,sub:w.sub,refinement:w.star===5?1:5,acquisition:w.class,effect:w.effect},'',w.r5_inferred?'New R5 progression inferred':'transcribed','Unified weapon database');
for(const [key,s]of Object.entries(d.artifact_inputs.sets))flatten('Artifact',s.name,{key,piece2:s.piece2,piece4:s.piece4},'',s.confidence,'Unified artifact inputs');
flatten('Artifacts','Roll budgets',d.artifact_inputs.roll_budgets,'','user-mandated','User specification');
flatten('Artifacts','Main stats',d.artifact_inputs.main_stats,'','transcribed','Shared artifact standard');
flatten('Artifacts','Substat tiers',d.artifact_inputs.substat_rolls.tiers,'','transcribed','Shared artifact standard');
const sourceStart=inputs.length+6;
for(const s of d.sources)inputs.push(['Source',s.title,'URL',s.url,'reference',s.classification,'Retrieved 2026-11-05']);
const input=table('Inputs',['Category','Character / item','Parameter','Value','Unit','Evidence class','Source ID / provenance'],inputs,
 [18,39,51,95,20,55,48],'One parameter per row, with typed numeric values. Source URLs appear in the Source records at the end.',29);
wrap(input,'B,C,D,F,G',inputs.length);
for(let i=0;i<inputs.length;i++){
 if(typeof inputs[i][3]==='number')input.getRange(`D${i+6}`).setNumberFormat(Number.isInteger(inputs[i][3])?'#,##0':'0.0000');
 if(inputs[i][0]==='Source')input.getRange(`A${i+6}:G${i+6}`).format.rowHeight=62;
}
const recon=sheets.get('Reconciliation');title(recon,'Mechanical reconciliation','Original engines/results preserved. Common mechanics are reconciled by explicit rules and numerical controls.',7);
block(recon,5,['Topic','Previous difference','Unified resolution','Evidence class'],d.reconciliation.map(r=>[r.topic,r.previous,r.resolution,r.evidence]),[32,76,115,55],96);
wrap(recon,'A,B,C,D',d.reconciliation.length);
const oldStart=d.investment.length+10;
block(investment,oldStart,['Reference flex','Original replay DPS','Original legal-roll DPS','Unified additive DPS','Unified highest DPS'],d.legacy_controls.map(r=>[r.flex,r.original_engine_replay,r.original_engine_legal_rolls,r.unified_same_build_additive,r.unified_same_build_highest]),[16,32,17,17,20],34);
number(investment,'B,C,D,E',d.legacy_controls.length,'#,##0',oldStart+1);
const c1Start=oldStart+d.legacy_controls.length+5;
block(investment,c1Start,['C1 fixture flex','Sandrone C','Team DPS','Gain vs C0','Beam plan','C1 buff removed DPS','Inclusive threshold DPS'],
 d.c1.map(r=>[r.flex,r.sandrone_c,r.dps,r.team_gain_from_c0,JSON.stringify(r.ca_beams),r.c1_buff_removed_dps,r.inclusive_prism_dps]),[16,32,17,17,20,20,22],34);
number(investment,'C,F,G',d.c1.length,'#,##0',c1Start+1);number(investment,'D',d.c1.length,'+0.0%;-0.0%;0.0%',c1Start+1);
recon.freezePanes.freezeRows(5);

const summary=sheets.get('Comparison');title(summary,'Sandrone and Vesna Stygian comparison','November 5, 2026. Exactly 120s, zero starting energy, no enemy drops, level-100 single target at 10% RES.',7);
summary.getRange('A5:C7').values=[['Target','Additive Jubilee configuration','Team DPS'],['Sandrone',null,null],['Vesna',null,null]];
summary.getRange('A5:C5').format={fill:navy,font:{...font,bold:true,color:'#FFFFFF'},rowHeight:32,horizontalAlignment:'center'};
summary.getRange('A6:C7').format={font,rowHeight:48,wrapText:true,verticalAlignment:'center'};
summary.getRange('B6:C7').formulas=[["=Sandrone!B6","=Sandrone!F6"],["=Vesna!B6","=Vesna!F6"]];summary.getRange('C6:C7').setNumberFormat('#,##0');
summary.getRange('A5:A22').format.columnWidth=17;summary.getRange('B5:B22').format.columnWidth=80;summary.getRange('C5:C22').format.columnWidth=20;
summary.getRange('D5:D22').format.columnWidth=3;summary.getRange('E5:E22').format.columnWidth=31;summary.getRange('F5:G22').format.columnWidth=20;
summary.getRange('E5:G7').values=[['Jubilee case','Sandrone DPS','Vesna DPS'],['Additive',null,null],['Highest-only',null,null]];
summary.getRange('E5:G5').format={fill:navy,font:{...font,bold:true,color:'#FFFFFF'},rowHeight:32,horizontalAlignment:'center'};
summary.getRange('E6:G7').format={font,rowHeight:48,verticalAlignment:'center'};
summary.getRange('F6:G6').formulas=[['=C6','=C7']];
const lastCase=d.scenario_winners.length+5;
summary.getRange('F7:G7').formulas=[[`=SUMIFS('Case comparison'!D6:D${lastCase},'Case comparison'!A6:A${lastCase},"jubilee_highest",'Case comparison'!B6:B${lastCase},"Sandrone")`,`=SUMIFS('Case comparison'!D6:D${lastCase},'Case comparison'!A6:A${lastCase},"jubilee_highest",'Case comparison'!B6:B${lastCase},"Vesna")`]];
summary.getRange('F6:G7').setNumberFormat('#,##0');
summary.getRange('A10:B16').format={font,rowHeight:35,wrapText:true,verticalAlignment:'center'};
summary.getRange('A10:B10').values=[['Interpretation','The primary gap is small. Additive Jubilee reverses the cross-team order. Stacking is unresolved.']];
summary.getRange('A12:B12').values=[['Energy','Bursts require accumulated energy. Opening setup, missed opportunities, and the final partial loop count.']];
summary.getRange('A14:B14').values=[['C1 limitation','Zero-start C1 gains stay below the generic published 8–10%; unlimited-energy Yae and Odette sweeps come close. See the audit report.']];
summary.getRange('A16:B16').values=[['Refresh','Computed simulation snapshots. Rerun Python for changed mechanics; workbook formulas summarize the saved damage.']];
summary.getRange('E9:F11').values=[['Sandrone allocations',null],['Vesna allocations',null],['Vesna primary margin',null]];
summary.getRange('E9:F11').format={font,rowHeight:30,verticalAlignment:'center'};
// Counts are direct source controls, not a gate from a terminal audit sheet.
summary.getRange('F9:F10').values=[[1526],[876]];
summary.getRange('F11').formulas=[['=C7/C6-1']];summary.getRange('F11').setNumberFormat('+0.00%;-0.00%;0.00%');
summary.getRange('E13:G13').values=[['Character DPS','Sandrone team','Vesna team']];
summary.getRange('E13:G13').format={fill:navy,font:{...font,bold:true,color:'#FFFFFF'},rowHeight:30,horizontalAlignment:'center'};
const charNames=['Sandrone','Vesna','Tsaritsa','Yae','Odette','CMC','Vody'];
summary.getRange('E14:G20').values=charNames.map(n=>[n,null,null]);summary.getRange('E14:G20').format={font,rowHeight:27};
summary.getRange('F14:G20').formulas=charNames.map((n,i)=>['Sandrone','Vesna'].map(t=>`=SUMIFS(Damage!F6:F${d.damage.length+5},Damage!A6:A${d.damage.length+5},"${t}",Damage!B6:B${d.damage.length+5},1,Damage!C6:C${d.damage.length+5},E${i+14})`));
summary.getRange('F14:G20').setNumberFormat('#,##0');

// All source records are retained on one appended sheet after the primary views.
const all=wb.worksheets.add('All allocations');sheets.set('All allocations',all);all.showGridLines=false;
title(all,'All exact-eight allocations','All 2,402 investments scored by the same 120-second engine. A is approximate screening; B is refined.',8);
block(all,5,['Target','Rank','Configuration','Gold','Team DPS','Total damage','Mean loop (s)','Stage'],
 d.all.map(r=>[r.target,r.rank,r.configuration,r.gold,r.team_dps,r.total_damage,r.rotation_seconds,r.stage]),[16,8,85,9,19,23,21,18],45);
wrap(all,'C',d.all.length);number(all,'E,F',d.all.length);number(all,'G',d.all.length,'0.00');all.freezePanes.freezeRows(5);all.freezePanes.freezeColumns(2);
summary.getRange('F9:F10').formulas=[[`=COUNTIFS('All allocations'!A6:A${d.all.length+5},"Sandrone",'All allocations'!D6:D${d.all.length+5},8)`],[`=COUNTIFS('All allocations'!A6:A${d.all.length+5},"Vesna",'All allocations'!D6:D${d.all.length+5},8)`]];

wb.recalculate();
function cell(sh,a){return sh.getRange(a).values[0][0];}
if(cell(summary,'F9')!==1526||cell(summary,'F10')!==876)throw new Error('Allocation counts do not reconcile');
for(const [target,row]of [['Sandrone',6],['Vesna',7]]){
 if(Math.abs(cell(summary,`C${row}`)-d.rankings[target][0].team_dps)>1e-6)throw new Error('Leader DPS mismatch');
 for(let i=0;i<20;i++)if(Math.abs(cell(sheets.get(target),`F${i+6}`)-d.rankings[target][i].team_dps)>1e-6)throw new Error('Top-twenty damage reconciliation failed');
}
const original=cell(damage,'D6');damage.getRange('D6').values=[[original+120]];wb.recalculate();
if(Math.abs(cell(summary,'C6')-d.rankings.Sandrone[0].team_dps-1)>1e-6)throw new Error('Damage-to-summary recalculation failed');
damage.getRange('D6').values=[[original]];wb.recalculate();
const inspect=await wb.inspect({kind:'table',range:'Comparison!A5:C7',include:'values,formulas',tableMaxRows:3,tableMaxCols:3,maxChars:1800});console.log(inspect.ndjson);
const errors=await wb.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!',options:{useRegex:true,maxResults:30},maxChars:1000});console.log(errors.ndjson);
await fs.mkdir(path.join(out,'previews'),{recursive:true});
const renderNames=process.env.GDU_RENDER_SHEETS?.split(',')??[...names,'All allocations'];
for(const name of renderNames){
 const range=name==='Comparison'?'A1:G21':name==='Sandrone'||name==='Vesna'?'A1:J12':name==='Inputs'?'A1:G12':name==='Assumptions'?'A1:E10':name==='Reconciliation'?'A1:D9':name==='Builds'?'A1:I10':name==='Damage'?'A1:G10':name==='Energy'?'A1:J10':name==='Rotations'?'A1:H12':name==='Energy events'?'A1:J12':name==='Case comparison'?'A1:F10':name==='Sensitivity'?'A1:H10':name==='All allocations'?'A1:H10':name==='ER tradeoff'?'A1:I12':'A1:H10';
 const blob=await wb.render({sheetName:name,range,scale:1,format:'png'});await fs.writeFile(path.join(out,'previews',name.replaceAll(' ','_')+'.png'),new Uint8Array(await blob.arrayBuffer()));
}
for(const [sheet,range,file]of [['Builds','J5:O10','Build_stats'],['Inputs',`A${sourceStart}:G${sourceStart+3}`,'Sources'],['Investment',`A${oldStart}:G${c1Start+4}`,'Legacy_and_C1_controls']]){
 if(!renderNames.includes(sheet))continue;
 const blob=await wb.render({sheetName:sheet,range,scale:1,format:'png'});await fs.writeFile(path.join(out,'previews',file+'.png'),new Uint8Array(await blob.arrayBuffer()));
}
const file=await SpreadsheetFile.exportXlsx(wb);await file.save(path.join(out,'rankings.xlsx'));
await fs.writeFile(path.join(out,'workbook_validation.json'),JSON.stringify({all_top_twenty_damage_reconciled:true,counts:[1526,876],damage_summary_recalculation:true,temporary_input_restored:true,formula_error_scan:errors.ndjson,sheets_rendered:renderNames,excel_desktop_opened:false},null,2));
console.log('Saved '+path.join(out,'rankings.xlsx'));

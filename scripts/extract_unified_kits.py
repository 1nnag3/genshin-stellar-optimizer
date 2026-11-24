"""Mechanical source-only split into character modules, checked by method ASTs."""
import ast,hashlib,json
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT/'src/gdu'
kits = PACKAGE/'kits'
if kits.exists():
    raise SystemExit('Kit extraction already completed')
kits.mkdir()
header = 'from __future__ import annotations\nfrom typing import *\nimport numpy as np\nfrom ..constants import *\nfrom ..data import character,frame,frames,mechanics,talent\n\n\n'
before = {}
created = []
groups = {}
for filename,classname,first in (('rotation.py','Simulator','turn_yae'),('new_characters.py','NewCharacterActions','turn_vesna')):
    path = PACKAGE/filename
    source = path.read_text()
    lines = source.splitlines(True)
    tree = ast.parse(source)
    cls = next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name==classname)
    current = None
    selected = []
    for method in cls.body:
        if not isinstance(method,(ast.FunctionDef,ast.AsyncFunctionDef)):
            continue
        before[method.name] = ast.dump(method,include_attributes=False)
        if method.name.startswith('turn_'):
            current = method.name.removeprefix('turn_')
        if current:
            groups.setdefault(current,[]).extend(lines[method.lineno-1:method.end_lineno]+['\n'])
            selected.append(method)
    if filename=='rotation.py':
        source = ''.join(lines[:selected[0].lineno-1]+lines[cls.end_lineno:])
        source = source.replace('from .new_characters import NewCharacterActions','from .new_characters import NewCharacterActions\nfrom .kits import YaeActions,OdetteActions,TsaritsaActions,DanicaActions,MityaActions,AlyoshaActions,SandroneActions')
        source = source.replace('class Simulator(ReactionEvents,NewCharacterActions):','class Simulator(ReactionEvents,NewCharacterActions,YaeActions,OdetteActions,TsaritsaActions,DanicaActions,MityaActions,AlyoshaActions,SandroneActions):')
    else:
        source = '"""Compatibility aggregation of the four character action modules."""\nfrom .kits import VesnaActions,FaruzanActions,CmcActions,VodyActions\n\nclass NewCharacterActions(VesnaActions,FaruzanActions,CmcActions,VodyActions):\n    pass\n'
    path.write_text(source)
for name,body in groups.items():
    classname = name.title()+'Actions'
    path = kits/(name+'.py')
    path.write_text('"""'+name.title()+' actions on the shared chronological engine."""\n'+header+'class '+classname+':\n'+''.join(body))
    created.append((name,classname))
(kits/'__init__.py').write_text('\n'.join(f'from .{name} import {cls}' for name,cls in created)+'\n')
after = {}
for path in [PACKAGE/'rotation.py',*kits.glob('*.py')]:
    for cls in ast.parse(path.read_text()).body:
        if isinstance(cls,ast.ClassDef) and (cls.name=='Simulator' or cls.name.endswith('Actions')):
            for method in cls.body:
                if isinstance(method,(ast.FunctionDef,ast.AsyncFunctionDef)):
                    after[method.name] = ast.dump(method,include_attributes=False)
assert before==after,'Character split changed a method AST'
digest = hashlib.sha256(json.dumps(before,sort_keys=True).encode()).hexdigest()
(ROOT/'results/unified/character_refactor_proof.json').write_text(json.dumps(dict(methods_preserved=len(before),method_ast_digest=digest,character_modules=[n for n,c in created],method_bodies_identical=True),indent=2))
print('Extracted',len(created),'character modules;',len(before),'method bodies unchanged.')

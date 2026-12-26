"""High-fidelity material indexing for the declarative cleaning workflow."""
from __future__ import annotations
import hashlib, json, csv, sqlite3, math, os, re
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
if str(HERE) not in sys.path: sys.path.insert(0,str(HERE))
from cleaning import rows, ABSENT, Token
from table_probe import probe_encoding, _detect_preamble_and_delimiter

DATA_EXTS={'.csv','.tsv','.txt','.dat','.json','.jsonl','.ndjson','.db','.sqlite','.sqlite3'}
META_NAMES={'clean-spec.json','material-index.json'}
RULE_WORDS=('dict','dictionary','schema','glossary','rule','rules','qc','threshold','unit','lookup','mapping')
META_WORDS=('case','result','readme','note','instruction','workorder','work_order','task','resource','license')

def _sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def _json(v): return json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False)+'\n'
def _token(v):
    if v is ABSENT: return {'kind':'absent'}
    if v is None: return {'kind':'null','value':None}
    item={'kind':'empty' if isinstance(v,str) and not v.strip() else 'value','value':str(v),'type':type(v).__name__,'raw_token':str(v)}
    if isinstance(v,Token):
        mantissa,marker,exp=re.split(r'([eE])',str(v),maxsplit=1) if re.search(r'[eE]',str(v)) else (str(v),None,None)
        fraction=mantissa.partition('.')[2]
        item.update(json_number=True,has_exponent=bool(marker),exponent=exp if marker else None,trailing_zero_digits=len(fraction)-len(fraction.rstrip('0')) if fraction else 0)
    return item
def _rel(p,root): return Path(os.path.relpath(p,root)).as_posix()

def _files(root,work,explicit=None):
    paths=[explicit] if explicit else list(root.rglob('*'))
    return sorted({p.resolve() for p in paths if p and p.is_file() and work.resolve() not in p.resolve().parents and p.name.lower() not in META_NAMES and not any(x in {'.git','__pycache__'} for x in p.resolve().parts)})

def _role(p):
    n=p.name.lower(); stem=p.stem.lower()
    if n in {'case.json','result.json','quality-gold.md'} or any(w in stem for w in META_WORDS): return 'metadata'
    if any(w in stem for w in RULE_WORDS): return 'rules'
    return 'table' if p.suffix.lower() in DATA_EXTS else 'other'

def _numeric(v):
    if isinstance(v,Token) or (isinstance(v,(int,float)) and not isinstance(v,bool)): return True
    if not isinstance(v,str) or not v.strip(): return False
    try: return Decimal(v.strip().replace('−','-')).is_finite()
    except (InvalidOperation,ValueError): return False

def _sqlite_tables(p):
    with sqlite3.connect(p) as db:
        return [r[0] for r in db.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%' order by name")]

def _candidate(p,root):
    base={'path':_rel(p,root),'sha256':_sha(p),'bytes':p.stat().st_size}
    if p.suffix.lower() in {'.db','.sqlite','.sqlite3'}:
        tables=_sqlite_tables(p); base.update(format='sqlite',tables=tables)
        for t in tables:
            try: base.setdefault('table_stats',[]).append(_scan(p,root,t))
            except Exception as e: base.setdefault('diagnostics',[]).append(f'{t}: {e}')
        return base
    raw=p.read_bytes(); text,info=probe_encoding(raw); base.update(format=p.suffix.lower().lstrip('.'),encoding=info.get('detected_encoding'),bom=info.get('has_bom'),line_endings=info.get('line_endings',[]))
    if p.suffix.lower() in {'.csv','.tsv','.txt','.dat'}:
        lines=text.splitlines(); skip,sep=_detect_preamble_and_delimiter(lines,p.suffix.lower()); base.update(delimiter=sep,skip=skip)
    try: base.update(_scan(p,root))
    except Exception as e: base['diagnostics']=[str(e)]
    return base

def _scan(p,root,table=None):
    rs=list(rows(p,table=table,source=_rel(p,root)))
    fields=sorted(set().union(*(r.keys() for r in rs))) if rs else []
    field_stats={}
    for f in fields:
        c=Counter(); examples=[]; dot_n=comma_n=long_id_n=0
        for r in rs:
            v=r.get(f,ABSENT); k='absent' if v is ABSENT else 'null' if v is None else 'empty' if v=='' else 'value'
            c[k]+=1
            if k=='value':
                sv=str(v).strip()
                if re.fullmatch(r'[+\-−]?\d+\.\d+(?:[eE][+\-]?\d+)?',sv): dot_n+=1
                if re.fullmatch(r'[+\-−]?\d+,\d+(?:[eE][+\-]?\d+)?',sv): comma_n+=1
                if re.fullmatch(r'\d{16,}',sv) or (re.fullmatch(r'0\d+',sv) and len(sv)>1): long_id_n+=1
            if len(examples)<5: examples.append({'row':r.number,'ref':r.ref,'raw':_token(v)})
        field_stats[f]={'counts':dict(c),'decimal_hints':{'dot':dot_n,'comma':comma_n},'identifier_or_leading_zero_count':long_id_n,'examples':examples}
    return {'table':table,'rows':len(rs),'fields':fields,'field_stats':field_stats}

def initialize(input_path,workdir,case_path=None):
    root=Path(input_path).resolve(); work=Path(workdir).resolve(); work.mkdir(parents=True,exist_ok=True)
    if not root.is_dir(): raise ValueError('input must be a directory')
    candidates=[_candidate(p,root) for p in _files(root,work)]
    plausible=[x for x in candidates if not x.get('diagnostics') and x.get('rows',0)>0]
    selected=[]
    if len(plausible)==1 and not plausible[0].get('tables'):
        selected=[{'path':plausible[0]['path'],'encoding':plausible[0].get('encoding'),'sep':plausible[0].get('delimiter'),'skip':plausible[0].get('skip')}]
    case_summary=None
    cp=Path(case_path) if case_path else (root/'case.json' if (root/'case.json').is_file() else None)
    if cp and cp.is_file():
        try:
            cobj=json.loads(cp.read_text(encoding='utf-8-sig'))
            if isinstance(cobj,dict):
                case_summary={k:cobj.get(k) for k in ('case_id','output_contract','status') if k in cobj}
        except Exception:
            pass
    index={'input_root':'.','case_summary':case_summary,'files':candidates,'candidate_sources':plausible,'selected_sources':selected}
    (work/'material-index.json').write_text(_json(index),encoding='utf-8')
    summary_lines=['# Input Profile Summary','','| Path | Format | Encoding | Sep | Rows | Decimal (./,) | LongID/ZeroPad |','| --- | --- | --- | --- | ---: | --- | ---: |']
    for c in plausible:
        fs=c.get('field_stats',{})
        dots=sum(v.get('decimal_hints',{}).get('dot',0) for v in fs.values())
        commas=sum(v.get('decimal_hints',{}).get('comma',0) for v in fs.values())
        lids=sum(v.get('identifier_or_leading_zero_count',0) for v in fs.values())
        summary_lines.append(f"| `{c['path']}` | {c.get('format','')} | {c.get('encoding','')} | `{c.get('delimiter','')}` | {c.get('rows',0)} | {dots}/{commas} | {lids} |")
    (work/'profile-summary.md').write_text('\n'.join(summary_lines)+'\n',encoding='utf-8')
    spec_path=work/'clean-spec.json'
    if spec_path.exists():
        spec=json.loads(spec_path.read_text(encoding='utf-8-sig'))
    else:
        contract={'cleaned_table':'cleaned.csv','change_log':'change-log.csv','record_map':'record-map.csv','quality_report':'quality-report.json','reproduce':'reproduce_clean.py'}
        if isinstance(case_summary,dict) and case_summary.get('case_id'):
            contract['result']={'path':'result.json','metadata':{'case_id':case_summary['case_id'],'status':'success'},'links':{'cleaned_table':'cleaned_table','change_log':'change_log','record_map':'record_map','quality_report':'quality_report'}}
        spec={'input':'.','sources':selected,'key':[],'keep':[],'fields':{},'layout':'wide','output_contract':contract}
        spec_path.write_text(_json(spec),encoding='utf-8')
    return {'workdir':str(work),'files':len(candidates),'candidate_sources':len(plausible),'selected_sources':len(selected),'spec':spec_path.name,'index':'material-index.json','summary':'profile-summary.md'}

if __name__=='__main__':
    import argparse
    a=argparse.ArgumentParser(); a.add_argument('input'); a.add_argument('workdir'); args=a.parse_args(); print(_json(initialize(args.input,args.workdir)))

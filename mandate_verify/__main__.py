import argparse
import json
from pathlib import Path
import time
from evidence_format import loads
from .engine import verify


def main():
    parser=argparse.ArgumentParser(description='Independent MANDATE OS simulation evidence verifier')
    parser.add_argument('--bundle',required=True);parser.add_argument('--trust',required=True);parser.add_argument('--checkpoint')
    parser.add_argument('--json',action='store_true');parser.add_argument('--strict',action='store_true')
    args=parser.parse_args();start=time.perf_counter()
    try:
        def read(path):
            p=Path(path)
            if p.stat().st_size>64*1024*1024:raise ValueError('bundle exceeds 64 MiB bound')
            return loads(p.read_bytes())
        try:b=read(args.bundle)
        except ValueError:
            # Old diagnostic JSON contains floating timing measurements. Inspect
            # only its format to report missing evidence, never verify its math.
            if Path(args.bundle).stat().st_size>64*1024*1024:raise
            candidate=json.loads(Path(args.bundle).read_bytes())
            if type(candidate) is dict and 'schema_version' not in candidate and any(k in candidate for k in ('attack_id','initial_nav','verification')):b=candidate
            else:raise
        trust=read(args.trust);cp=read(args.checkpoint) if args.checkpoint else None
        parse_seconds=time.perf_counter()-start;result=verify(b,trust,cp,args.strict);result['parse_seconds']=parse_seconds
    except Exception as error:result={'verdict':'UNSUPPORTED_FORMAT','message':type(error).__name__}
    print(json.dumps(result,sort_keys=True) if args.json else result['verdict']+(': '+result['message'] if 'message' in result else f" — {result['decisions']} decisions, {result['fills']} fills"))
    return 0 if result['verdict']=='VERIFIED' else 3 if result['verdict'] in ('INCONCLUSIVE','INCOMPLETE_EVIDENCE') else 2


if __name__=='__main__':raise SystemExit(main())

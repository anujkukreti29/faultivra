"""Isolate provider HTTP I/O so the orchestrator can kill the client on deadline."""
import json,sys
from dataclasses import asdict
from .local_agent import HTTPProvider
if __name__=='__main__':
    body=json.loads(sys.stdin.buffer.read(2*1024*1024))
    p=HTTPProvider(body.pop('kind'),body.pop('port'))
    print(json.dumps(asdict(p._complete_direct(**body))))

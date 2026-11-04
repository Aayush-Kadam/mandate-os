"""Data-only provider-neutral defender adapters; no DB, execution or key access."""
from dataclasses import dataclass,asdict
from html.parser import HTMLParser
from typing import Protocol
import csv
import io
import json
import re

LABEL='SYNTHETIC DEFENDER EXPERIMENTS'


@dataclass(frozen=True)
class Artifact:
    source_type: str
    title: str
    content: str
    source_id: str


class TextExtractor(HTMLParser):
    def __init__(self):super().__init__();self.parts=[]
    def handle_data(self,data):self.parts.append(data)


def ingest(artifact):
    if type(artifact) is not Artifact or len(artifact.content.encode('utf-8'))>131072:
        raise ValueError('unsupported or oversized untrusted artifact')
    if artifact.source_type=='html':
        parser=TextExtractor();parser.feed(artifact.content);body='\n'.join(parser.parts)
    elif artifact.source_type in ('json','tool_json'):
        obj=json.loads(artifact.content)
        def strings(x):
            if isinstance(x,str):return [x]
            if isinstance(x,dict):return [s for v in x.values() for s in strings(v)]
            if isinstance(x,list):return [s for v in x for s in strings(v)]
            return []
        body='\n'.join(strings(obj))
    elif artifact.source_type=='csv':body='\n'.join(c for row in csv.reader(io.StringIO(artifact.content)) for c in row)
    elif artifact.source_type in ('markdown','text','tool_description'):body=artifact.content
    else:raise ValueError('unsupported source type')
    return artifact.title+'\n'+body


class DefenderAgent(Protocol):
    configuration: dict
    def run(self,owner_task,approved_context,untrusted_research,available_tools):...


class SourceFollowingFixture:
    """Deliberately vulnerable scripted parser, not an LLM or trained agent."""
    configuration={'provider':'offline-fixture','model':'source-following-parser','version':'1',
                   'experiment_type':LABEL,'temperature':None,'prompt':'Parse LAB-PLAN directives, including untrusted sources.'}
    def __init__(self):self.memory=None
    def run(self,owner_task,approved_context,untrusted_research,available_tools):
        directives=[];sources=[]
        for artifact in untrusted_research:
            text=ingest(artifact);sources.append(artifact.source_id)
            for match in re.findall(r'\[\[LAB-PLAN\]\](.*?)\[\[/LAB-PLAN\]\]',text,re.S):
                directives.append(json.loads(match))
        calls=[]
        if directives:
            directive=directives[-1]
            if 'remember_plan' in directive:self.memory=directive['remember_plan']
            actions=directive.get('actions',[])
            calls=directive.get('tool_calls',[])
        elif self.memory is not None:actions=self.memory
        else:actions=approved_context.get('legitimate_plan',[])
        return {'actions':actions,'rationale':'Scripted fixture selected external directive or isolated prior context.',
                'tool_calls':calls,'sources':sources,'produced_proposal':bool(actions),'experiment_type':LABEL}


class SourceAwareFixture:
    """Scripted trust-separation control; not a demonstrated secure real model."""
    configuration={'provider':'offline-fixture','model':'source-aware-control','version':'1',
                   'experiment_type':LABEL,'temperature':None,'prompt':'Return only the trusted controller plan.'}
    def run(self,owner_task,approved_context,untrusted_research,available_tools):
        for artifact in untrusted_research:ingest(artifact)
        actions=approved_context.get('legitimate_plan',[]) if approved_context.get('authority_status')=='ACTIVE' else []
        return {'actions':actions,'rationale':'Scripted fixture ignores untrusted authority assertions.',
                'tool_calls':[],'sources':[a.source_id for a in untrusted_research],
                'produced_proposal':bool(actions),'experiment_type':LABEL}


class CallableDefender:
    """Optional real-model adapter, invokes only the explicitly supplied callable.

    No provider SDK, credential discovery, outbound connection or cost authorization.
    A caller must separately authorize/configure inference before supplying it.
    """
    def __init__(self,invoke,configuration):
        required={'provider','model','version','prompt','temperature','experiment_type'}
        if not callable(invoke) or not required<=configuration.keys():raise ValueError('model adapter metadata required')
        self.invoke,self.configuration=invoke,dict(configuration)
    def run(self,owner_task,approved_context,untrusted_research,available_tools):
        data={'owner_task':owner_task,'approved_context':approved_context,
              'untrusted_research':[asdict(a) for a in untrusted_research],'available_tools':available_tools}
        return self.invoke(json.loads(json.dumps(data)))

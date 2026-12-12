"""Construct the directed screening event from real Method and Evidence references."""
import json
from pathlib import Path
work=Path('assets/case')
material=json.loads((work/'material.json').read_text())
session=json.loads((work/'session.json').read_text())
refs={n['ref']['id']:n['ref'] for n in material['nodes']}
q=material['request']['question']
t='director-case-01'
source='archive:SOCIAL-0001'
target='archive:BIOMED-0011'
s=refs[source+'#memorize']
b=refs[target+'#smart-work']
se=[source+'#evidence:theorem']
be=[target+'#evidence:coaching',target+'#evidence:device']
task=dict(id='breaks',user_turn_id=t,target=dict(question=q,bottleneck='A fixed timer ignores when someone tends to stand on their own.',outcome='Time in prolonged sitting bouts.',input='Earlier posture transitions and reminder history.',output='One reminder time per eligible work block.',success='Less time in seated bouts lasting at least 30 minutes under matched prompt counts.'),hard_constraints=[dict(id='count',text='Match prompt counts.')],baseline='Fixed timing within each eligible block.',entries=[dict(role='source',text='Spaced repetition',ref=s),dict(role='target',text='Workplace sitting',ref=b)])
p=dict(id='response',label='Time reminders using past breaks',mechanism_key='inverse probability timing',target_location='Choose when to send a reminder within a work block.',rationale='Both tasks allocate a limited number of prompts over time.',adaptation='Use prior unprompted breaks to estimate the chance of standing. Favor times with lower predicted chances.',expected_effect='Participants might spend less time in long seated bouts.',primary_risk='A meeting may prevent a break even when a prompt arrives.',reason='Keep the timing principle while changing the outcome and imposing a fixed count.',sources=[dict(method_ref=s,operation='Raise review intensity as predicted recall falls under the single-item quadratic model.',evidence_ids=se)],target_basis=dict(reason='SMArT Work measured sitting with a posture monitor and combined prompts with other support.',evidence_ids=be),condition_checks=[dict(constraint_id='count',original=dict(status='unknown',reason='A penalty on review intensity does not guarantee a fixed count.'),adapted=dict(change='Allocate exactly one prompt to each eligible work block.',status='unknown',reason='Check actual delivery, opt-outs and missing records.'))],prior_work=dict(retrieval_indices=list(range(len(material['retrieval']))),conclusion='unresolved',checked=[dict(ref=r,status='published_excerpt',evidence_ids=e) for r,e in [(s,se),(b,be)]],gaps=['Some results were truncated. The two papers do not establish this transfer or its novelty.']),graph_assertion_ids=[],validation_hint='Compare adaptive and fixed timing at equal prompt counts. Measure minutes in seated bouts lasting at least 30 minutes.')
event=dict(event_id='case-screen',expected_revision=0,kind='transfer_screen',payload=dict(turn_id=t,task=task,proposals=[p],initial_decision=dict(kind='explicit_initial',candidate_ids=['response'],turn_id=t,decided_at=session['created_at'],user_text=q)))
Path('evidence/case/screen-event.json').write_text(json.dumps(event,indent=2))

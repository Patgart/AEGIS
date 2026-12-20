# SPDX-License-Identifier: AGPL-3.0-only
# Evidence extraction (COORD-20261220-PO-006): compact SEC-009 record from a deployment-suite CI job log.
# python3 -I sec009-record.py <job-log> <job-id> <run-id> <revision> > sec009-record.txt
"""Compact SEC-009 record (sections 35, 38 and 90) from a deployment-suite job log."""
import re, sys
log, job, run, rev = sys.argv[1:5]
def section(name):
    out=[]; on=False
    for l in open(log, errors="replace"):
        l=re.sub(r'^\S+Z ','',l.rstrip('\n')); l=re.sub(r'\x1b\[[0-9;]*m','',l)
        if l==f'##[group]{name}': on=True; continue
        if on and l.startswith('##[endgroup]'): break
        if on: out.append(l)
    return out
s90=section('90-sbom-and-scan.log'); s35=section('35-containers-and-network.log')
P=print
P(f"# SEC-009 record: deployment job {job} (run {run}), tested revision {rev}")
P("# Extracted from the CI job log (sections 35 and 90); full-length match tables omitted, raw lines quoted verbatim")
P()
P("## Image identities")
for l in s90:
    if l.startswith(('id=sha256','app image id=')) or l.startswith('# app-image:') or l.startswith('# image-') : P(l)
P()
P("## Scanner and database")
seen=set()
for l in s90:
    if re.match(r'--- \[.*\] \$ (timeout 900 )?docker run .*anchore/(syft|grype)@sha256:', l):
        m=re.search(r'anchore/(syft|grype)@sha256:[0-9a-f]+', l)
        if m.group(0) not in seen: seen.add(m.group(0)); P(m.group(0))
for l in s90:
    if l.startswith('scanner ') and l not in seen: seen.add(l); P(l)
P()
P("## Gate per report (check-scan.py on the production dispositions; F-018 official-image results reported separately)")
cur=None; prod=None
for i,l in enumerate(s90):
    m=re.search(r'check-scan\.py \S*/scratch/([a-z-]+)\.grype\.json (\S+)', l)
    if m: cur=m.group(1); prod=m.group(2).endswith('deploy/security/vulnerability-dispositions.json'); sev=None; continue
    if cur and re.match(r'\d+ matches in the raw report \{', l): sev=l
    if cur and l.startswith('fixable Critical/High:'):
        nxt=next((x for x in s90[i+1:i+3] if x.startswith('--- exit=')), '')
        if prod:
            tag = " (negative control of the gate)" if "expected==1" in nxt else ""
            P(f"{cur + tag}\n    {sev}\n    {l}  [{nxt.replace('--- ','')}]")
        cur=None
P()
P("## App image (app-image report): Critical/High findings and their dispositions")
cur=False
for l in s90:
    if re.search(r'check-scan\.py \S*/scratch/app-image\.grype\.json \S*deploy/security/vulnerability-dispositions\.json', l): cur=True; continue
    if cur and l.startswith('fixable Critical/High:'): break
    if cur and re.match(r'(Critical|High) ', l): P(l)
P()
P("## Perl Module::Load applicability (section 90)")
on=False
for l in s90:
    if l.startswith('# Perl Module::Load applicability'): on=True
    elif on and l.startswith('# ') and 'Perl' not in l: break
    if on and not l.startswith('--- ['): P(l)
P()
P("## SQLite CLI applicability (section 90)")
on=False
for l in s90:
    if l.startswith('# SQLite applicability'): on=True
    elif on and l.startswith('# '): break
    if on and (l.startswith(('PASS','FAIL','installed SQLite','executable sqlite3','app image id=','# SQLite','libsqlite3-0 ')) or l.startswith('--- exit')): P(l)
P()
P("## SQLite runtime applicability: library maps of the running app of the main installation (section 35; at this point it runs fixture release f2, the product image plus a fixture package)")
on=False; done=False
for l in s35:
    if l.startswith('# SQLite applicability'): on=True
    if on and (l.startswith(('#','PASS','FAIL','control:','container /')) or 'gunicorn processes checked' in l or l.startswith('--- exit')): P(l)
    if on and l.startswith('PASS: SQLite library'): done=True
    elif done and l.startswith('--- exit'): break
P()
P("## Finding map (F-038) for the Perl and SQLite findings, every report of this run")
on=False
for l in s90:
    if l.startswith('# F-038: per-finding mapping'): on=True; continue
    if on and l.startswith('# Scope enforcement'): break
    if on and (l.startswith(('report ','== ')) or re.match(r'  \S+: ', l)): P(l)
s38=section('38-packaged-preview.log')
P()
P("## Exact product app image in a running installation (section 38: svc_image binding, SQLite library maps if run)")
take=0; found=False
for l in s38:
    if '$ svc_image app ' in l: P(l.split('$ ',1)[1]); take=2; continue
    if take and not l.startswith('--- ['): P(l); take-=1; continue
    if '$ sqlite_maps ' in l: found=True; P(l.split('$ ',1)[1]); take=0; continue
    if found and (l.startswith(('container /','PASS','control:')) or 'gunicorn processes checked' in l): P(l)
    if found and l.startswith('--- exit'): P(l); found=False

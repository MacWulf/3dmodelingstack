"""Conservative promotion policy for an explicitly reviewed bend test."""
from math import isfinite

def decide(ref, trial=None):
    if len(ref) < 7 or (trial is not None and len(trial) != len(ref)):
        return 'review', 'insufficient shared samples'
    for samples in (ref, trial or []):
        for row in samples:
            if (not all(isfinite(row[k]) and row[k] >= 0 for k in ('pairs','faces','affected','strain'))
                or row['affected'] > row['faces'] or row['faces'] < 60):
                return 'review', 'insufficient or invalid local geometry'
    if ref[0]['pairs']:
        return 'review', 'intersection already present at the neutral pose'
    strong = [x['pairs'] >= 20 and x['affected']/x['faces'] >= .05 for x in ref[1:]]
    severe = any(all(strong[i:i+3]) for i in range(len(strong)-2))
    if not severe:
        return ('review','localized or uncertain deformation') if any(x['pairs'] or x['strain'] >= .50 for x in ref) else ('keep','no clear severe defect')
    if trial is None:
        return 'review', 'severe intersection; no correction candidate'
    for a,b in zip(ref,trial):
        if b['faces'] != a['faces'] or b['pairs'] or b['strain'] > a['strain'] + .01:
            return 'review','candidate leaves an intersection or worsens local strain'
    return 'eligible','persistent severe intersection removed at every measured pose'

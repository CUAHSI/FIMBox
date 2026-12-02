# FIMBox

FIMBox runs flood inundation jobs and supports collaboration around their results.
Workspace terminology describes the collaboration model.

## Language

**Workspace**:
A persistent collaboration space containing job history, logs, and results shared
by users with access to it.
_Avoid_: User history, history location (when referring to the collaboration space)

**Active workspace**:
The workspace a user has selected as the context for their current work.

**Job submitter**:
The user who submitted a job, regardless of which collaborators can access it.
_Avoid_: Job owner (when referring only to the person who submitted it)

**Job history**:
The retained record of jobs, their submission details when available, and their
outcomes; it is distinct from the output files produced by those jobs.

### Flood mapping

**HAND-FIM**:
Flood inundation mapping that converts a streamflow at a river reach into a flood extent using Height Above Nearest Drainage terrain data.
_Avoid_: FIM model, flood model

**Reach**:
A single National Water Model river segment, identified by its NWM identifier and the HUC-8 watershed that contains it, to which one streamflow is assigned.
_Avoid_: Stream, segment, river section

**Scenario**:
A named group of reaches with assigned streamflows that together produce one flood inundation map.
_Avoid_: Run, event, case

**Levee-protected area**:
An area behind a levee that HAND-FIM masks from inundation, so it shows no flooding regardless of streamflow.
_Avoid_: Leveed area, protected zone

### Dam-break case study

**Dam-break scenario**:
A scenario in which a dam failure is assumed to release one streamflow onto every reach downstream of the dam at once.
_Avoid_: Breach run, failure event

**Downstream distance**:
The minimum distance, measured along the river from the dam, that the dam-break scenario covers; the traced reaches may extend somewhat beyond it.
_Avoid_: Reach length, flood length

**Uniform flow**:
The same streamflow applied to every reach of a dam-break scenario, with no attenuation along the river and no tributary inflow.
_Avoid_: Constant discharge, flat hydrograph

**Observed-peak flow**:
The highest streamflow recorded at a stream gauge during a real event, used as the dam-break scenario's streamflow.
_Avoid_: Gauge flow, historical flow

**Breach peak flow**:
The peak streamflow estimated for a dam failure from the dam's characteristics, such as reservoir volume and dam height.
_Avoid_: Computed flow, dam-break flow

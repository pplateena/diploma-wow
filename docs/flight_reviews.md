
## eval_v1_gated_d03  [PROTOCOL v1 - not comparable]  (2026-08-24 18:21:04)

```
gates passed: alot yaw aggression    : about right 
close range: worse
no-detection      : drifted 
opposite steering : none unattended finish : no 
notes :  big issues on the multiple chekcpoints, ruined default route because had to recover in ankward spots, not promising
```

## eval_v1_vector_d03  [PROTOCOL v1 - not comparable]  (2026-08-24 18:37:52)

```
gates_passed      : a lot, failures from ankward positions after recovery
yaw_aggression    : about right
close_range       : better than reference
no_detection      : spun / lost control
two_rings         : hesitates briefly then commits
opposite_steering : none
unattended_finish : no
notes             : can't handle no detections, tries to do something, but can't probably incorrect detection drives decision, but nothing in result
```

## eval_gated_d03  (2026-08-24 18:51:03)

```
gates_cleared     : count later
gates_missed      : count later
yaw_aggression    : about right
close_range       : worse than reference
no_detection      : drifted straight
two_rings         : oscillates between them
opposite_steering : none
unattended_finish : no
notes             : 
```

## eval_vector_d03  (2026-08-24 18:54:46)

```
gates_cleared     : later
gates_missed      : later
yaw_aggression    : about right
close_range       : better than reference
no_detection      : random detections probably make vector do random movements, generally random behaviour
two_rings         : hesitates briefly then commits
opposite_steering : once on finish ring
unattended_finish : no
notes             : 
```

## eval_vector_d10  (2026-08-24 18:58:47)

```
gates_cleared     : later
gates_missed      : later
yaw_aggression    : too little
close_range       : same
no_detection      : same as lower decay, nothing
two_rings         : commits to the WRONG one + almost close to optimal decision when next overlaps, sometimes far from correct when next ring is close in size
opposite_steering : once on finish
unattended_finish : no
notes             : seemed bit better than lower decay, weird patterns - tried to avoid close to collide objects, unseen in previous or random seed
```

## eval_gated_d10  (2026-08-24 19:02:14)

```
gates_cleared     : later
gates_missed      : later
yaw_aggression    : too little
close_range       : same
no_detection      : drifted straight, no reason, no tactic to find, random
two_rings         : decisive - commits to the right one
opposite_steering : once on finish
unattended_finish : no
notes             : close to best hybrid so far in terms of rings following
```

## eval_r60_vakthros  (2026-08-25 00:15:48)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : aggresive, sometimes in a bad way, sometimes in good. Major hitting ground moments
close_range       : not bad, still missed
no_detection      : no precedents
two_rings         : no precedents
opposite_steering : none
unattended_finish : no
notes             : almost no control, complete ignorance of ground and water surface, lost flight insane amout of times, couldn't handle speed on tight corners with no detection and small see through informative data
```

## eval_r40_vakthros  (2026-08-25 00:21:51)

```
gates_cleared     : much better gates fixation
gates_missed      : i think 2 or 3 because of understeer, marginally better than 60
yaw_aggression    : same incident of too low negative  yaw on same cp as 60
close_range       : good
no_detection      : better, slided on walls, lost a lot of speed
two_rings         : no issues on this course, sevaral low-risk possibilities
opposite_steering : none
unattended_finish : no
notes             : muuuch better than r60, close calls on close quarters, many kissthewalls incidents, but times better, recovered in terms of continuation of flight several times, less amount of landings probably because paid more attention for ring centers. Best model yet ever i think
```

## eval_r40_riverrapids  (2026-08-25 00:28:31)

```
gates_cleared     : most
gates_missed      : made 2-4 last second corrections on several occasion where not enough negative yaw happened
yaw_aggression    : not bad, but not enough sometimes when big altitude change
close_range       : good
no_detection      : recovered several times
two_rings         : hesitates briefly then commits
opposite_steering : none
unattended_finish : no
notes             : not bad, some weird situations when clear ring visibility created completely unreasoneble turn, some kissthewall incidents, look slow flight, was generally impressive in some hard cases in the midrace
```

## eval_r60_riverrapids  (2026-08-25 00:32:56)

```
gates_cleared     : better
gates_missed      : 
yaw_aggression    : very aggresive
close_range       : good
no_detection      : hard to judge, random behavior, recovered in easy cases, failed in hard, close to 40
two_rings         : hesitates more than 40 then commits
opposite_steering : none
unattended_finish : no
notes             : slightly worse but similar to the r40 in general
```

## eval_r40_facing_wild_preserve  (2026-08-25 10:59:46)

```
gates_cleared     : -
gates_missed      : -
yaw_aggression    : best yet, precise and fast
close_range       : probaly best yet, very snappy
no_detection      : one of the best yet
two_rings         : made mistake single time, great in other conflict secotrs
opposite_steering : none
unattended_finish : closest to the unattended ever
notes             : very-very good
```

## eval_r40_vec512_wild_preserve  (2026-08-25 11:06:03)

```
gates_cleared     : -
gates_missed      : -
yaw_aggression    : bit smaller than ctl
close_range       : similar to ctl
no_detection      : very interesting behaviour, often recovers by 180+ degree turn in same direction, recovers more than half of times
two_rings         : oscillates between them
opposite_steering : occasional
unattended_finish : no
notes             : not stable, fixation worse, snapinness worse, interesting behavior around obstacles and good direction on the hard recoverys
```

## eval_r40_a03_wild_preserve  (2026-08-25 11:09:51)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : close to good, but bad directions and unstable
close_range       : worse than avg
no_detection      : not bad, recovers most of times
two_rings         : very indecisive
opposite_steering : frequent
unattended_finish : no
notes             : very unstable, sometimes starts to spin off even on clear rings on screen, i suggest testing 0.1 and 0.2 models, 0.7 is no go
```

## evalrr40_facing_vec256_wild_preserve  (2026-08-25 11:28:26)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : fails recovery because commits to the full turns too much and overspins, even when rings are visible again spins again. Probably biased towards frame info without detection, ?might the image passthrough leak in this test somehow?
didn't finish, worse than both standalone models
```

## eval_r40_facing_vec512_wild_preserve  (2026-08-25 11:32:26)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : bad, slightly better than 256 because more stable, similar issue with overcommit to recovery, starts recovery behaviour on clearly present checkpoints. Worse than sinle models changes
```

## eval2_r40_facing_vec512_wild_preserve  (2026-08-25 11:42:43)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : this might be the best live performance wide model ever. Has tendency to start recovery on present checkpoint - bad. but - recovery when completely mistaken is best ever, circles around till cp is found addressing the pitch correctly mostly too many overspins, but fixates on captures.

failed with understeer once in conflict part with next cp being close to center and big, while current very close and overlaps - mine major takeover back to line, and secondly at hardest detection spot on finish cp - started random recovery(here i want frame 0.1 to leak inside based on intuition)
```

## eval_r40_facing_vec512_sundapple  (2026-08-25 11:46:51)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : bad results, recovery behaviour on present cps, got stuck a lot, rerunning
```

## eval1_r40_facing_vec512_sundapple  (2026-08-25 11:49:18)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : worse than facing, better than first run, bad overall
```

## eval1_r40_facing_vec512_vakthros  (2026-08-25 11:57:26)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : failed on hardest part because of bad recovery decision, indecisive on multiple detection, slow to react.

Generally very bad performance with few good tendancies - tried to recover at all(hard to recover because of terrain), went through first tight area not bad
```

## eval2_r40_facing_vec512_vakthros  (2026-08-25 12:01:22)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : better run, same bad and good tendancies. additionaly want to note understeer in early parts of coarse(a lot of takeovers to keep the line), and unstable behavior in sections with a lot if big trees(maybe vector tradeoff?)
```

## eval_r40_facing_vakthros  (2026-08-25 12:20:30)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : bad decisions on hard detection parts, slight undercommittment for some unteached rings, very good focus and direction on easy-medium detections
```

## ev2_facing_river  (2026-08-25 14:14:45)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : had to overtake a lot, decent ring fixation, decent yaw amount, decent pitch, very slow terrain reaction, no-detection recovery moments don't available here -- they have to be performed almost instantly after ring is passed because terrain is very tight and altitude is low
```

## ev2_nonext_river  (2026-08-25 14:19:48)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : against facing comparison:
generally bad as well
fixation on current is snappier, some interesting fragments with best behaviour on incorrect line
hard to test on this course
```

## ev2_facing_sundapple  (2026-08-25 14:24:39)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : generally not bad, but:
-minor understeer in negative pitch cases -- results in terrain crashes
-minor understeer on 2 rings, decides to go in middle, and slighly overshoots current
-great recovery in some no ring cases, bad/no recovery on cases not dagered before
```

## ev2_nonext_sundapple  (2026-08-25 14:29:07)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : generally better performance, much better line on multiple cases
minor overshoots on multiple detections,  debatable
would do rerun just to check whether the line and other observations hold
```

## ev2_nonext_sundapple2  (2026-08-25 14:31:31)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : reinforced first review, same good tendancies
```

## ev2_facing_wild  (2026-08-25 14:35:25)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : very good, i assume dagger and eval takeover took great affect, closest to unattended ever recorded

single time incorrect recovery in the tight no part of course
```

## ev2_facbase_wild  (2026-08-25 14:39:01)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : comparing against facing:
less stable, worse fixation, ignores terrain almost completely, worse recovery, bolted in walls and obstaclas on several occasions

dagger effect here as well, because generally was able to get into most of the cps
```

## ev2_facing_vakthros  (2026-08-25 14:47:14)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : generally it flew better than prior sess, supposed dagger effect. Not bad run 1 major current/next cp error near coarse end, struggles at start, 1 major issue in very hard area in the mid course
```

## ev2_nonext_vakthros  (2026-08-25 14:51:08)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : generally worse than facing, very unstable.
worse line, though passed start struggles bit better

opposite steering occurs sometimes where actually on screen only next ring presents

low hesitation, might commit to next for short time, then redirects to current

worse tight space flight, worse line, same error in the hard middle
```

## ev3_facing_vakthros  (2026-08-25 16:27:11)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : worse baseline facing performace i've ever seen. woul re record
```

## ev3_facing_vakthros2  (2026-08-25 16:29:36)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : better than first vakthros run, but generally bad, same issues as previously stated in evals
```

## ev3_facbase_vakthros  (2026-08-25 16:32:43)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : generally best first run of facing branches tree, had issues with decisions several times, but should be tested forward on different courses, promising results
```

## ev3_gateany_vakthros  (2026-08-25 16:37:24)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : this might be best model that ever flew this course yet.

Almost solved start without help
minor understeer on pitch with rings
almost solved hard mid-end part.

needs further testing
```

## ev3_facing_frostland  (2026-08-25 16:48:22)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : okayish, almost all takeovers are recovery from no rings, abilities used to gain speed mostly, sometimes to gather speed after kissthewall(happened several times)
```

## ev3_getany_frostland  (2026-08-25 16:53:32)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : felt generally better, had issue with recovery several times, recovered some parts facing failed, i think
```

## ev3_getany_sundapple  (2026-08-25 17:00:18)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : not bad, not best, hard to note something specific
```

## ev3_facing_sundapple  (2026-08-25 17:03:09)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : failures felt worse than getany, nothing impressive, a lot of run failing mistakes
```

## ev3_facing_wild  (2026-08-25 17:10:50)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : seems like recoveries are memorized, close to unattended run
```

## ev3_getany_wild  (2026-08-25 17:20:50)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : 
```

## ev4_base_vakthros  (2026-08-26 02:42:19)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : felt better thaan v1 detection(i assume v2 detection is used on old policies as well), don't use as reference, might be just good run. Tried to solve mid part very interestingelly, tried to enter inside holes in the wall and weaved across 2 of them(first time seen behavior) wasn't enough to clear the section though, tried to solve the second mid-end part not bad as well but failed, generally good, similar to old results, maybe better. I suggest cross section review, if recording are available for vakthros for this model specifically, or against best present(then select best report+metric but don't gather too deep in there, select old baseline if hard to find in devlog/context )
```

## ev4_slide_a00_vakthros  (2026-08-26 02:47:58)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : very interesting, generally similar in vibe with policy_fac_gateany_a01, but feels much smoother, and made some impressive recoveries and tries.
at start showed signs of trying to not touch the ground on low speed, not lowering the camera(needs to be tested),  made very impressive recovery on start(very bad detection there, proven from labeling session), tried to gather altitude on hardest mid part bolting into ceiling, very interesting recovery choice in canyon area in at mid-end hard section.

felt good
```

## ev4_slide_a01_vakthros  (2026-08-26 02:53:31)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : very interesting behavior, smoother than  policy_fac_gateany_a01 but more aggresive than 00 slide, either luckiest run ever or best start section ever(minor correction takeover there, and good fixation where others failed), tends to look at sky, made interesting recovery on low speed when falling basically on same spot where cp was barely missed, tried to bolt on hardest mid section, was bit worse than all mid-end, but not by big margin
```

## ev4_minnone_vakthros  (2026-08-26 03:14:07)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : generally felt worse, incredible start after that very bad, good mid-end, didn't solved hard moments, made single mistake in the mid-end, bolted into the sky 2 times while trying to recover
```

## ev4_slide_a01_vakthros2  (2026-08-26 03:29:46)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : felt worse than first run, to be fair i let her fail and fail completely, with plenty of time to recover, worst deed of the run repeated at mid hardest point, bolted to ceiling.

seems terrain aware, жвавий(idk the eng word) behaviour, most interesting for me to watch
```

## ev4_base_vakthros2  (2026-08-26 03:49:21)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : not bad start, start to quarter(25% of race from now on) very bad, seems like unluck mid run, first ever hardest mid part recovery done via incrrect turn(course goes to left, turned right and succeeded), okayish mid to end

generally good, but not the best run
```

## ev4_minmid_vakthros  (2026-08-26 03:53:55)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : generally not bad, but had big failures, start all recovery done through right, okayish quarter, quarter to mid part good, interesting behaviour on hardest mid - tried to recover via incorrect right turn, while actively avoiding hard terrain ceiling not succeeded, okayish/bit good mid-end
```

## ev4_pass_wild  (2026-08-26 13:26:57)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : went off the line very often, but made recoveries almost always, very good rotation agreement - commits to eiter right or left, but almost always prefers to recover via right turn. feedback loop between recovering-ring fixation is very clearly visible.

weaving before checkpoints left-right-left-right but enters the cp,  those weaves cause very weird unseen trajectories often which carries high amount of recovery cause

looks very promising, because clear recovery-fixation behaviour, close to zero recover start hesitancy, aggresive but smooth

advocate for lowering constant passthrough below 0.1 range
```

## ev4_min_wild  (2026-08-26 13:32:05)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : closer to good trajectory, less aggresive, no weaving, impressive recoveries but seems to be a lag between recovery start if compared to a01, not big as well as not looking so "self-sufficient" because it sees and recovers from less ankward spots, commitment to recovery in single direction close to same, prefers right as well

on vibe-check i prefer a01
```

## ev4_a00_wild  (2026-08-26 13:43:43)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : weaving is lower and not right-left-right-left-right but right-left when ring close to centre.

worse recoveries, bolts into walls and sky, recoveries are most aggresive ever, still made some good ones

least self-sufficient and worst tested accross 3 on wild
```

## g2_a005t10_vakthros  (2026-08-26 18:33:54)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : one of the best fligts yet, consistent, not too much aggresion, correct behaviour arround corners, if i pressed speed more times would have not cause several takeovers
```

## g2_a005t05_wild  (2026-08-26 18:46:51)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : tested with hard fails
bit undecisive on 2 rings, lost trajectory mid bad, good recovery, sometimes recoveries performed opposite the optimal way never seen here(probably because data is larger now)
```

## g2_a005t10_wild  (2026-08-26 18:50:33)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : bad run, recovery started bit too late, felt lost in recovery, non existence of speed control in model start to hurt badly now i think, generally not bad, but run not even good
```

## g2_pass_wild  (2026-08-26 18:53:45)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : good run, good recoveries, better than other tested near close rings, dealt with several walls colision, kissawelled a lot
```

## g2_pass_wild_latency_compensate  (2026-08-26 19:09:12)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : felt delayed, not better, mid to last quarter part felt good
```

## g2_pass_wild_0.0199plan  (2026-08-26 19:14:29)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : had some lost recoveries not usual for this model, while having some very good, felt more responsive
```

## g2_pass_glide_wild2  (2026-08-26 20:22:24)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : slightly better start, still lost 2 recovers there, worse then first test mid-end part, okayish in general still bad run
```

## g2_a005t10_glide_wild  (2026-08-26 20:26:50)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : better than no passthrough in terms of recovery, very good recovery, trajectory fixes on mid-end part.

generally good behaviour shown in tight spaces in second part of course in terms of trajectore and trajectory recovery

both policies are hesitant too full rotation when need to change direction when compared to non glide models, feels like speed affects the decision there worth checking whether it's normalized correctly
```

## g2_pass_h4_wild  (2026-08-26 20:34:47)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : became more aggressive and snappier in detection situations, best first part yet, bit less hesitant then glide on recovery full rotation, mid part was very bad because high speed resulted in understeer and it lost cp, then lost cp again, mid-end okayish, one of the best trajectories for "catch side of cp turn rapidly in selected side of cp right after passing" but it didn't do rapid no detection decisions to change trajectory to catch new direction. Passthrough and lower tau would be interesting to compare on this set, glide speed is interesting to see here as well
```

## g2_pass_glide2_wild2  (2026-08-26 20:56:40)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : better than first run, but has very weird spikes in amplitutede never seen before.

very good recovery and trajectory on hardest tighest mid part, 1 important precendent-hit a in the mid section terrain(correct decision is to move mouse down) and it reproduced correct behaviour

at the end when received speed boost made mouse amplitude spikes(though in correct directions) investigate keypresses areas
```

## g2_a005t10_glide2_wild  (2026-08-26 21:00:29)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : confirmed - speed ramps cause amplitude jumps on mouse movements, but not always in correct directions

bit better recovery on no detection, but behaviour is slow, slow rotation in selected direction, not always enough

generally worth keeping, but probably needs more ponder on input
```

## g2_pass_glide2_river  (2026-08-26 22:16:49)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : landed a lot of times, good behaviour generally, very hard course
```

## g2_a005t10_glide2_river  (2026-08-26 22:19:30)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : felt better at the close to ground segments, marginally better.

probably best ever close to ground behavior ever recorded.

better than other glide
```

## g2_pass_glide2_azure_span_stalom  (2026-08-26 22:26:41)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : generelly first part felt really bad, because often hit a terrain(giant tress course) while trying to get cp, but made some great recoveries and felt really good at mid to end part
```

## g3_pass_split_wild  (2026-08-26 22:32:12)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : probably best ever recorded recoveries, two failures on hardest parts:
mid part which requires lowering alt, while no dect(it did it briefly but not enough glide speed caused understeer and slight miss of cp) and last quick turn which requires no detect sharp right turn
```

## g3_nopass_split_wild  (2026-08-26 22:35:17)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : felt worse on recovery, same slow recovery, probably best mid part ever recorded, precise correct trajectory, exactly same hit a wall last turn
```

## g3speed_pass_split_wild  (2026-08-27 00:26:00)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : passed, might be best ever recorded, performed well at recoveries
```

## g3_pass_split_h4_wild  (2026-08-27 00:29:49)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : felt completely off, bad at recovery just kept the angle not moving - very weird, by the 50% mark speed control seemed to fell off, need active live metrics on ruling state in ui control
```

## g3_pass_split_h4_wild2  (2026-08-27 00:33:09)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : seems like steering stopped working midway here as well didn't finish 

felt bit better, but same no turn in recovery behaviour
```

## g3_h4_rearm_wild  (2026-08-27 00:45:08)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : didnt intervene, resulted in failing in the middle hard part, because understeered on cp after terrain part and completely bad recovery there.

This run recovery was bit better, but majorly worse then best seen
```

## g3speed_wild2  (2026-08-27 00:49:23)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : better recovery compared to h4.

worse than first run, speed rules are either bugged, because was falling right in front of cp for long time with no glide speed, or dont understand that its falling.

Not worst ever, but far worse than first run
```

## g3_a005_wild  (2026-08-27 00:52:28)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : much better recoveries compared to bigger tau, much more reactive to appearing ring.

mine intuition for new baseline. speed rules should be retested and readjusted
```

## g4_t10_wild  (2026-08-27 01:32:14)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : recovery is hesitant for full turns in open areas, good tight mid-end part, lost cp focused next then retracked active, then i took over after catched current

okayish, not best recovery
```

## g3_a005_wild2  (2026-08-27 01:35:07)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : generally same, feels bad, slow recovery while interesting behaviour in closed spaces, okayish
```

## g5f_pass_wild  (2026-08-27 03:47:50)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : lacks the knowledge of possible bad scenarios, has good recovery tendency, yet doesn't commit enough. Evidence for dagger+takeover dataset model train inclusion
```

## g5f_t10_wild  (2026-08-27 03:49:27)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : need rerun, failed badly, tried to avoid ground, hit a waterfall which was seen on another course which required to move upwards, did that look wild2
```

## g5f_t10_wild2  (2026-08-27 03:51:55)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : good tendancies in behaviour with not enough of commitment, unawareness for different failures possibilities
```

## g5f_a005_wild  (2026-08-27 03:55:52)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : bad, evidance for the aug
```

## g5_optonly_wild  (2026-08-27 04:04:02)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : better than other gen5, worse than gen3, pretty sure recovery can't happen here
```

## eval_show_g3pass_vak  (2026-08-27 22:19:38)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : 
```

## eval_show_g5g3c_vak2  (2026-08-27 22:30:09)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : candidate
```

## eval_show_g5big_vak2  (2026-08-27 22:33:32)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : candidate 2
```

## eval_show_g5big_vak3  (2026-08-27 22:45:56)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : dnf
```

## eval_show_g5big_vak4  (2026-08-27 22:47:45)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : actually best self recovering model ever
```

## eval_show_g5big_vak5  (2026-08-27 22:48:36)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : dnf all times but super good recoveries on start
```

## eval_show_g5big_vak6  (2026-08-27 22:50:43)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : its insanely good in recoveries, which make it put itself in very ankward unseen previously trajectories, dnf
```

## eval_show_g5big_wild  (2026-08-27 22:55:17)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : bad, hesitant to recover, not good on performance and fixation, dnf
```

## eval_show_g5c_wild  (2026-08-27 22:57:46)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : dnf
```

## eval_show_g5c_wild3  (2026-08-27 22:59:07)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : bad
```

## eval_show_g3_pass_split_wild  (2026-08-27 23:01:22)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : best in current session recorded with obs as well
```

## g6_wildStalom_default_eval1  (2026-09-10 20:17:36)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : very reactive on rings, several good sectors when space is tight and turn needs to be aggresive.

Honestly some checkpoints felt like course memory, double-check that this course didn't leak into training data

good perfo,amce on detection.

Doesn't recover pretty much at all, just goes in straigh line
```

## g6_wildStalom_default_eval2  (2026-09-10 20:21:01)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : very reactive, good current-next ring transitions cases, commits to correct ring.

recovery - missing

very interesting patterns on some cps, where it felt like course-memory again, maybe it's just that good with bigger data
```

## g6_wildStalom_default_eval3  (2026-09-10 22:13:27)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : i would say it flew bit worse then full.

marginally close, same course memo feeling for same cps

no recovery

slightly hesitant on 2 rings
```

## g6_wildStalom_default_eval4  (2026-09-10 22:17:37)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : generally felt better than default worse then combined.

Reactive, similar to combined, bit hesitant on multi detections, made close missses, therefore takeovers required more time to recover, because often had to recover trajectory via 2 takeovers not single

felt better than default
```

## g6_wildStalom_default_eval5  (2026-09-10 22:20:57)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : generally same issues, this felt like better run than first.

not that reactive but took some good decisions on real optimal line which resulted to near-misses.

good performace generally if had recovery behaviour would be 0% takeover -- i  think this is same for all gen6 no dagger models
```

## g6_wildStalom_default_eval6  (2026-09-10 22:27:39)

```
gates_cleared     : 
gates_missed      : 
yaw_aggression    : 
close_range       : 
no_detection      : 
two_rings         : 
opposite_steering : 
unattended_finish : 
notes             : worse run than first run. 

generally not bad, same issue with close-misses.

seems like reverse is tendant to beeline into some obstacles(terrain pillar)

i think both models have biases towards turning right when losing detection
reverse seem to have tendancy to raise yaw(move camera upwards) when wall that has to be passed via raising altitude.
```

## g6_wildCircuit_default_dag1  (2026-09-16 10:34:05)

```
notes             : 
```

## g6_wildStalom_default_eval7  (2026-09-16 20:28:15)

```
notes             : recovery is genuinely bad, hesitant to start move camera, doesn't recover in correct direction, doesn't recover by itself too much.

when ring on screen not bad as always

generally recovery behaviour is sometimes can be noticed, but isn't too effectife. Some good patterns like gather altitude, move camera down when looking at sky were noticed.
```

## g6_wildStalom_default_eval8  (2026-09-16 20:32:22)

```
notes             : genuinely not bad first quarter, misses middle low altitude+hard terrain part. okayish 3rd quarter.

Recovery behavior worked correctly several times(at start), noticed that when hitting walls it starts rotates enough to start moving again, but stops rotation and starts flying forward near wall without rotating enough close to finish line
```

## g6_wildStalom_default_eval9  (2026-09-16 20:36:36)

```
notes             : aggresive recovery, starts with a lag then is very aggresive, and changes direction.

Sometimes still continues to fly forward when losing ring.

Almost solved very hard middle part.

speed policy bugged on last quarter, rotated fully after hitting a wall

Genuinely very promising behavior
```

## g6_wildStalom_default_eval10  (2026-09-16 20:39:59)

```
notes             : best ever patterns of recovery behavior. solved the middle part going off the route completely, didn't hit a last wall

Very good behaviour on ring present, best seen recovery behavior off holdout course
```

## g6_emberflow_default_eval12  (2026-09-16 20:46:00)

```
notes             : recovered on last seconds, signaling that has very low knowledge on how to recover in this location

genuinely very good
```

## g6_emberflow_default_eval13  (2026-09-16 20:48:24)

```
notes             : biased toward turning right on lost cp.

close to none recovery

hesitant to act on detection loss

genuinely bad
```

## g6_emberflow_default_eval14  (2026-09-16 20:50:15)

```
notes             : same issues as first flight
```

## g6_vakthros_default_eval15  (2026-09-16 21:26:47)

```
notes             : felt bad, maybe bad run seed.

tried to recover, but very hard spots to actually succeed in it. 

need retry
```

## g6_vakthros_default_eval16  (2026-09-16 21:30:55)

```
notes             : okay this felt much better

1 big issue that is noticable here, has known hardship with intentianolly losing a lot of altitude, aligns for rotation, but doesn't aling altitude enough.

bad detection at the start causes misbehaving i guess - similar to old models

not bad at avoiding obstacles at hard mid, very reactive, not bad, not best run though, but at the top of what ive witnessed
```

## g6_wildStalom_default_eval17  (2026-09-16 23:34:49)

```
notes             : very aggresive on the recoveries. made some really good ones. Probably best ever seen recovery.

generally felt not bad
```## g6_wildStalom_default_eval18  (2026-09-16 23:55:26)

```
notes             : it's very aggresive therefore sometimes very good on recoveries, but it's very unstable because of that
```

## g6_wildStalom_default_eval19  (2026-09-16 23:51:35)

```
notes             : somethings bugged
```

## g6_uktulut_default_eval19  (2026-09-16 23:58:36)

```
notes             : it's very unstablee, doesn't remember the course very good, only sometimes very aggresive turns related to course.

genuinely bad
```

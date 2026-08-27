


model state:
- facing only was baseline 
- facing gateany considered as best performing
- new discovery is that facing gateany passthrough 0.1 has very good performance everywhere, especially on vakthros solves many issues no passthrough models did
it as well enhances the recovery
and creates interesting behaviours around obstacles, sometimes even optimal

what we forgot with old trained gen:
- strip vector of none used inputs, we trained a lot of models, that weren't useful and didnt change offline metrics - this would be mentioned in strategy

passthrough was a sitting duck, ignored, but secretly being most universal and aggresive in recovery and recapture at odd angles and rings invisible.
passthrough should be knobbed around 0.1 * new theories would be mentioning this

strategy:
i want to shift from playing around old models and create new one, main idea is to interconnect new redesigned more reliable detection, make vector as small as possible initially 
and always provide some amount of frame passthrough

rough overview of i want 

vector + frame concatanated(frame data should always have some passthrough)

vec should be simplified. best telemetry + best detection info that describes both current and next cp with smallest expectancy of reliable stream of correct responses
so inputs like area/size change rate, age, reliability should be removed.

this model should be trained on dagger + clean data with best weighting we found long ago(smallest course preference for takeovers, best variance)
arguably i should select other holdout course, so recorded takeovers with majority of the currently stored data being eval become roster for training  

this we consider a new baseline measure it, and start pondering

theories:
add legacy detections with smallest amount of data, list in vector with xy of detection and it's type indication
maybe we can somehow unfreeze the resnet and allow it to train as well for the context? is this a possibility?





"""Offline subset of the Early provider boundary and state classifier."""
import re
from typing import Protocol
from dataclasses import dataclass

PROVIDERS={"simulation":{"capabilities":["hold","resume","takeover","end"]}}

def explicit_number(value):
    if not isinstance(value,str):
        return None
    value=value.strip()
    if re.fullmatch(r"(?:(?:\+?1)[ .-]?)?(?:\([2-9][0-9]{2}\)|[2-9][0-9]{2})[ .-]?[2-9][0-9]{2}[ .-]?[0-9]{4}",value):
        return "+1"+re.sub("[^0-9]","",value)[-10:]
    if re.fullmatch(r"\+[2-9][0-9]{7,14}",value):
        return value

class Transport(Protocol):
    def events(self): ...
    def transmit(self, pcm: bytes): ...
    def control(self, action: str): ...

@dataclass
class Simulation:
    frames: list
    def events(self):
        yield from self.frames
    def transmit(self, pcm):
        return {"simulated":True,"bytes":len(pcm),"transmissionVerified":False}
    def control(self, action):
        return {"simulated":True,"executed":action in PROVIDERS["simulation"]["capabilities"]}

def recognize(frame):
    words=frame.get("speech","").lower()
    phase=frame.get("phase")
    if phase in ("idle","preparing","awaiting_authorization","connecting","ringing","failed","disconnected","completed"):
        return phase,"telemetry"
    if frame.get("echo") or frame.get("outgoingText","").lower()==words and words:
        return "uncertain","echo"
    if frame.get("dtmf"):
        return "ivr","tone"
    if frame.get("music"):
        return "hold","acoustic"
    if frame.get("playing") and words and frame.get("voiceActivity"):
        return "interruption","probable"
    for pattern,label in [(r"mailbox.*full","mailbox_full"),(r"mailbox.*(unavailable|not set up)|cannot accept","mailbox_unavailable"),
                          (r"disconnected|not in service|cannot be completed","carrier"),
                          (r"transfer|connecting you","transfer"),(r"screening|reason for calling","screening"),
                          (r"state your name|who.s calling","identification"),(r"press (one|two|\d)|enter your","ivr")]:
        if re.search(pattern,words):
            return label,"probable"
    greeting=bool(re.search("record|message|voicemail|forwarded",words))
    if frame.get("toneMs",0) in range(160,1681):
        return ("recording_opportunity","high") if greeting and frame.get("silence",0)>=.12 else ("recording_tone","uncertain")
    if greeting:
        if frame.get("silence",0)>=2.3 and re.search("leave a message|start recording",words):
            return "recording_opportunity","moderate"
        return "voicemail_greeting","probable"
    if re.fullmatch(r"hello|hi|hey|speaking|yes",words) and frame.get("silence",0)>=1:
        return "human_greeting","probable"
    return "uncertain","unknown"

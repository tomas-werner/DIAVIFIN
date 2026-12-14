"""Existing RFC 6238 TOTP calculation and replay counter matching; no I/O."""
import hashlib, hmac, re, struct


def code_at(secret, counter):
    raw=hmac.new(secret,struct.pack('>Q',counter),hashlib.sha1).digest()
    offset=raw[-1]&15
    return f'{(struct.unpack(">I",raw[offset:offset+4])[0]&0x7fffffff)%1000000:06d}'


def matching_counter(secret, code, now, last=-1):
    if not isinstance(code,str) or not re.fullmatch(r'[0-9]{6}',code):return None
    step=int(now)//30
    matches=[n for n in range(max(0,step-1),step+2) if hmac.compare_digest(code_at(secret,n),code) and n>last]
    return max(matches) if matches else None

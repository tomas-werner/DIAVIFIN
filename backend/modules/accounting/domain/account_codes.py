"""Pure account-code format rules. No provider or HTTP dependency."""
import re

def digits(v,maximum=80):
    return isinstance(v,str) and 1<=len(v)<=maximum and re.fullmatch(r'[0-9]+',v) is not None

def exact(v,n):
    return digits(v,n) and len(v)==n


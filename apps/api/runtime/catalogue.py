"""Compile merchant vocabulary for one workflow revision, without global mutations."""
import re

from .engine import WorkflowError
from .rojak import normalize

SERVICES = {
    "haircut": ["hair cut", "potong rambut", "gunting rambut", "trim rambut"],
    "hair colouring": ["hair coloring", "warna rambut", "dye hair", "colour rambut"],
    "hair wash": ["cuci rambut", "wash hair"],
    "oil change": ["tukar minyak hitam", "tukar minyak enjin", "change engine oil"],
    "tyre replacement": ["tukar tayar", "change tyres", "change tires"],
    "brake inspection": ["check brake", "periksa brek", "check brek"],
    "dental checkup": ["dental check-up", "check gigi", "periksa gigi", "dental check up"],
    "scaling": ["cuci gigi", "teeth cleaning", "clean my teeth"],
    "consultation": ["jumpa doktor", "see a doctor", "konsultasi"],
    "chemical wash": ["cuci kimia", "cuci chemical", "chem wash"],
    "gas top-up": ["isi gas", "tambah gas", "top up gas"],
}
AREAS = (("kuala lumpur","kl"), ("johor bahru","jb"), ("petaling jaya","pj"))


def compile_names(options, raw, *, areas=False):
    if not isinstance(raw,str) or len(raw)>4000:
        raise WorkflowError("Use at most 4000 characters for alternate names.")
    canonical = {normalize(s):s for s in options}
    if len(canonical)!=len(options):
        raise WorkflowError("Use distinct service names and distinct area names.")
    owners = canonical.copy()
    result = {s:[] for s in options}

    def register(key, phrase):
        phrase = normalize(phrase)
        if not phrase or not re.search(r"\w", phrase) or len(phrase)>100:
            raise WorkflowError("Check the spelling and length of each alternate name.")
        if owners.setdefault(phrase,key) != key:
            raise WorkflowError("One alternate name matches two entries. Use a unique name for each.")
        if phrase != normalize(key) and phrase not in result[key]:
            result[key].append(phrase)

    for name,key in canonical.items():
        defaults = (next((g for g in AREAS if name in g),()) if areas else SERVICES.get(name,()))
        for alias in defaults:
            register(key,alias)
    for line in raw.splitlines():
        if not line.strip():
            continue
        left,sep,right = line.partition("=")
        if not sep or normalize(left) not in canonical:
            raise WorkflowError("Each alias line must start with a listed name followed by = and its alternatives.")
        for alias in right.split(","):
            register(canonical[normalize(left)],alias)
    return result

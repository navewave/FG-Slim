"""Game module registry for FG-Slim."""

from __future__ import annotations

from typing import List

from fg_slim.core.base import GameModule
from fg_slim.games.bbcf import BBCFModule
from fg_slim.games.bbtag import BBTAGModule
from fg_slim.games.cotw import CotWModule
from fg_slim.games.gbvsr import GBVSRModule
from fg_slim.games.ggst import GGSTModule
from fg_slim.games.kofxv import KOFXVModule
from fg_slim.games.mbtl import MBTLModule
from fg_slim.games.p4au import P4AUModule
from fg_slim.games.samsho import SamShoModule
from fg_slim.games.sc6 import SC6Module
from fg_slim.games.sf6 import SF6Module
from fg_slim.games.sfv import SFVModule
from fg_slim.games.tekken7 import Tekken7Module
from fg_slim.games.tekken8 import Tekken8Module
from fg_slim.games.uni2 import UNI2Module
from fg_slim.games.usf4 import USF4Module

ALL_MODULES: List[GameModule] = [
    GBVSRModule(),
    GGSTModule(),
    SF6Module(),
    SFVModule(),
    USF4Module(),
    P4AUModule(),
    MBTLModule(),
    UNI2Module(),
    BBCFModule(),
    BBTAGModule(),
    KOFXVModule(),
    CotWModule(),
    SC6Module(),
    SamShoModule(),
    Tekken7Module(),
    Tekken8Module(),
]

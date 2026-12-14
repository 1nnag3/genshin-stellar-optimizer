"""Character kits: one mixin class per character, combined into the Simulator in gdu.rotation.

Each kit adds that character's turn (`turn_<name>`) and its delayed hits and buffs to the shared event queue.
To add a character: write a kit module here, export its class below, add it to Simulator's bases and to
gdu.constants.ELEMENT, and put its data in data/unified/characters/<name>.json.
"""
from .yae import YaeActions
from .odette import OdetteActions
from .tsaritsa import TsaritsaActions
from .danica import DanicaActions
from .mitya import MityaActions
from .alyosha import AlyoshaActions
from .sandrone import SandroneActions
from .vesna import VesnaActions
from .faruzan import FaruzanActions
from .cmc import CmcActions
from .vody import VodyActions
from .qiqi import QiqiActions
from .diona import DionaActions
from .valeriy import ValeriyActions
from .beidou import BeidouActions
from .carries import CarryActions
from .sucrose import SucroseActions
from .mizuki import MizukiActions
from .escoffier import EscoffierActions
from .pingmo import PingmoActions
from .pyro_liyue import PyroLiyueActions
from .keqing import KeqingActions
from .yelan import YelanActions
from .qingping import QingpingActions
from .xianyun import XianyunActions
from .shenhe import ShenheActions
from .xiao import XiaoActions
from .ganyu import GanyuActions
from .chongyun import ChongyunActions
from .zhongli import ZhongliActions
from .bennett import BennettActions
from .xiangling import XianglingActions
from .furina import FurinaActions
from .mavuika import MavuikaActions
from .ayaka import AyakaActions

"""Character kits: registered action handlers bound onto Simulator in gdu.rotation.

To add a character:
1. Write a kit module in src/gdu/kits/<name>.py defining `<Name>Actions` with `turn_<name>` (and optional `<name>_init`).
2. Import and call `register_kit(...)` below (no edits to Simulator's inheritance list or __init__ needed).
3. Add character metadata in data/unified/characters/<name>.json and gdu.constants.ELEMENT.

A character whose data file has a "script" block needs no code at all: see gdu.kits.scripted.
"""
from ..data import character, scripted_names
from .alyosha import AlyoshaActions
from .ayaka import AyakaActions
from .beidou import BeidouActions
from .bennett import BennettActions
from .carries import CarryActions
from .chongyun import ChongyunActions
from .cmc import CmcActions
from .danica import DanicaActions
from .diona import DionaActions
from .escoffier import EscoffierActions
from .faruzan import FaruzanActions
from .furina import FurinaActions
from .ganyu import GanyuActions
from .keqing import KeqingActions
from .mavuika import MavuikaActions
from .mitya import MityaActions
from .mizuki import MizukiActions
from .odette import OdetteActions
from .pingmo import PingmoActions
from .pyro_liyue import PyroLiyueActions
from .qingping import QingpingActions
from .qiqi import QiqiActions
from .registry import (
    KIT_BY_NAME,
    KIT_SPECS,
    KitSpec,
    base_ranks,
    bind_kits,
    init_kits,
    register_kit,
    turn_method,
)
from .sandrone import SandroneActions
from .scripted import ScriptedActions
from .shenhe import ShenheActions
from .sucrose import SucroseActions
from .tsaritsa import TsaritsaActions
from .valeriy import ValeriyActions
from .vesna import VesnaActions
from .vody import VodyActions
from .xiangling import XianglingActions
from .xianyun import XianyunActions
from .xiao import XiaoActions
from .yae import YaeActions
from .yelan import YelanActions
from .zhongli import ZhongliActions

register_kit('Yae', YaeActions, base_rank={'Yae': 0})
register_kit('Odette', OdetteActions, base_rank={'Odette': 1})
register_kit('Qingping', QingpingActions, init_method='qingping_init', base_rank={'Qingping': 1})
register_kit('Alyosha', AlyoshaActions, base_rank={'Alyosha': 2})
register_kit('Diona', DionaActions, base_rank={'Diona': 2})
register_kit('Escoffier', EscoffierActions, base_rank={'Escoffier': 2})
register_kit('Shenhe', ShenheActions, init_method='shenhe_init', base_rank={'Shenhe': 2})
register_kit('Zhongli', ZhongliActions, init_method='zhongli_init', base_rank={'Zhongli': 2})
register_kit('Furina', FurinaActions, init_method='furina_init', base_rank={'Furina': 2})
register_kit('Danica', DanicaActions, base_rank={'Danica': 3})
register_kit('CMC', CmcActions, base_rank={'CMC': 3}, carry_turn={'CMC': 'turn_cmc_field'})
register_kit('Beidou', BeidouActions, base_rank={'Beidou': 3})
register_kit('Tsaritsa', TsaritsaActions, base_rank={'Tsaritsa': 4})
register_kit('Faruzan', FaruzanActions, base_rank={'Faruzan': 4})
register_kit('Xianyun', XianyunActions, init_method='xianyun_init', base_rank={'Xianyun': 4})
register_kit('Bennett', BennettActions, init_method='bennett_init', base_rank={'Bennett': 4})
register_kit('Mitya', MityaActions, base_rank={'Mitya': 5})
register_kit('Valeriy', ValeriyActions, base_rank={'Valeriy': 5})
register_kit('Pingmo', PingmoActions, init_method='pingmo_init', always_init=True, base_rank={'Pingmo': 5})
register_kit('Xiangling', XianglingActions, init_method='xiangling_init', base_rank={'Xiangling': 5})
register_kit('Mavuika', MavuikaActions, init_method='mavuika_init', base_rank={'Mavuika': 5})
register_kit('Vody', VodyActions, base_rank={'Vody': 6})
register_kit('Sucrose', SucroseActions, init_method='suc_init', always_init=True, base_rank={'Sucrose': 6})
register_kit('Qiqi', QiqiActions, base_rank={'Qiqi': 7})
register_kit('Sandrone', SandroneActions, base_rank={'Sandrone': 9})
register_kit('Vesna', VesnaActions, base_rank={'Vesna': 9})
register_kit(('Wriothesley', 'Cyno'), CarryActions, init_method='init_carries', always_init=True,
             base_rank={'Wriothesley': 9, 'Cyno': 9})
register_kit('Mizuki', MizukiActions, init_method='miz_init', always_init=True, base_rank={'Mizuki': 9})
register_kit('Xiao', XiaoActions, init_method='xiao_init', base_rank={'Xiao': 9})
register_kit('Ayaka', AyakaActions, init_method='ayaka_init', base_rank={'Ayaka': 9})
register_kit(('Hu Tao', 'Yanfei'), PyroLiyueActions, init_method='init_pyro_liyue')
register_kit('Ganyu', GanyuActions, init_method='ganyu_init')
register_kit('Chongyun', ChongyunActions, init_method='chongyun_init')
register_kit('Keqing', KeqingActions, init_method='keqing_init')
register_kit('Yelan', YelanActions, init_method='yelan_init')
register_kit(scripted_names(), ScriptedActions, init_method='script_init', always_init=True,
             base_rank={n: character(n)['script'].get('rank', 5) for n in scripted_names()})

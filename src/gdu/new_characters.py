"""Compatibility aggregation of the four character action modules."""
from .kits import VesnaActions, FaruzanActions, CmcActions, VodyActions, QiqiActions, DionaActions


class NewCharacterActions(VesnaActions, FaruzanActions, CmcActions, VodyActions, QiqiActions, DionaActions):
    pass

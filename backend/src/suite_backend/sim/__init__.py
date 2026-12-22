"""Simulated brains for testing BCI pipelines end to end. Every output of this package is SIMULATED EEG, never a
measurement; results obtained with it must be reported as simulated."""
from .brain import MONTAGES, Subject, VirtualBrain, population
from .scenario import Schedule

__all__ = ["MONTAGES", "Subject", "VirtualBrain", "population", "Schedule"]

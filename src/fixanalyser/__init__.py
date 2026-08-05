"""fixanalyser -- extract, correlate and report on FIX message flows.

Pipeline: log/ (raw engine logs) -> extract+sort -> data/ (merged flow) ->
kpi+charts+report -> output/.
"""

__version__ = "1.0.0"

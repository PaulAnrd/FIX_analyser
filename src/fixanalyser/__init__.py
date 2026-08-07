"""fixanalyser -- extract, correlate and diagram FIX message flows.

Pipeline: data/ (raw engine logs) -> extract+sort+dedup -> output/<id>/report.html
(a sequence diagram of the flow).
"""

__version__ = "1.0.0"

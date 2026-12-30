from typing import List

from osdagbridge_core import __version__
from osdagbridge_core.core.reports.chap3 import _analysis_notes
from osdagbridge_core.core.reports.report_utils import _render_value, _tex, render_report_table
from osdagbridge_core.core.utils.common import (
    KEY_ANALYSIS_MESH, KEY_DECK_CONCRETE_GRADE_BASIC, KEY_DESIGN_MODE,
    KEY_DO_GAMMA_M0, KEY_DO_GAMMA_M1, KEY_DO_GAMMA_MF, KEY_DO_GAMMA_S, KEY_DS_REINF_MATERIAL,
)


def ch8_design_log(log_entries: List[str], input_dict: dict, output_dict=None) -> str:
    """Render Chapter 8 using real log_entries, matching Osdag color convention."""

    lines_tex = []
    if log_entries:
        for entry in log_entries:
            for raw_line in entry.split('\n'):
                line = raw_line.strip()
                if not line:
                    continue
                escaped = (line
                    .replace('_', r'\_')
                    .replace('%', r'\%')
                    .replace('&', r'\&')
                    .replace('#', r'\#'))
                upper = line.upper()
                if 'WARNING' in upper:
                    lines_tex.append(
                        rf'\textcolor{{blue}}{{{escaped}}}\\')
                elif 'ERROR' in upper:
                    lines_tex.append(
                        rf'\textcolor{{red}}{{{escaped}}}\\')
                elif 'INFO' in upper:
                    lines_tex.append(
                        rf'\textcolor{{osdagGreen}}{{{escaped}}}\\')
                else:
                    continue  # skip lines without a known level — Osdag patter

    mode = str(input_dict.get(KEY_DESIGN_MODE, 'Optimized')).strip().lower()
    is_custom = mode in {'custom', 'customized'}
    return _ch8_assumptions(is_custom, input_dict, output_dict or {})


def _ch8_assumptions(is_custom: bool, inputs, outputs) -> str:
    irc_table = render_report_table(
        "IRC Codes",
        [
            ["IRC 5", "2015", "General Features of Design - carriageway widths, kerb, footpath dimensions"],
            ["IRC 6", "2017", "Loads and Load Combinations - dead load, live load, impact, wind, temperature, etc."],
            ["IRC 22", "2015", "Composite Construction (LS) - Composite section properties, ULS/SLS design, shear connectors"],
            ["IRC 24", "2010", "Steel Road Bridges (LS) - Stiffener design, skew angle limits, diaphragm requirements"],
            ["IRC 112", "2020", "Concrete Road Bridges - Deck slab flexure, shear, crack width, reinforcement"],
            ["IRC SP 114", "2018", "Seismic Design of Road Bridges"],
        ],
        headers=["Code", "Year", "Title / Scope"], widths=[2.2, 1.4, 11.9],
        align=["C", "C", "L"])
    is_table = render_report_table(
        "IS Codes",
        [
            ["IS 800", "2007", "Steel construction - tension, compression, bending, shear, LTB, stiffeners, combined checks"],
            ["IS 456", "2000", "Concrete - simplified stress-block for deck moment capacity"],
            ["IS 1786", "2008", "Reinforcement steel properties"],
            ["IS 1893 (Part 3)", "2014", "Earthquake resistant design"],
            ["IS 2062", "2011", "Structural steel - yield and ultimate strength by grade"],
        ],
        headers=["Code", "Year", "Scope"], widths=[2.8, 1.4, 11.3],
        align=["C", "C", "L"])
    assumptions = [
        r"""
\chapter{Standards \& Assumptions}
\label{ch:Design Standards}

This section provides references to standards used to calibrate the OsdagBridge
design modules, and notes the limitations of OsdagBridge Core """ + _tex(__version__) + r""".

\section{Design Standards}
\label{sec:design_standards}

The following Indian Road Congress (IRC) codes and Indian Standards (IS) 
form the basis of all design calculations in this software.

\vspace{0.5cm}

""" + irc_table + "\n\n" + is_table + r"""

\clearpage
\section{Analysis and Design Assumptions of This Version}
\label{sec:assumptions}

\textbf{Structural Analysis}

Solver: """ + _tex(outputs.get("analysis_solver", "Not recorded")) + r""".\\
Analysis mesh: """ + _render_value(outputs, KEY_ANALYSIS_MESH) + r""".
""" + _analysis_notes(outputs) + r"""

\textbf{Composite Action}

\begin{itemize}
    \item Full shear connection is assumed at ULS with headed stud connectors designed per IRC 22:2015 Cl.606.
    \item Short-term composite section properties (modular ratio $n = E_s/E_{cm}$) are used for ULS checks.
    \item Long-term composite section properties (with creep-adjusted modular ratio) are used for SLS deflection and crack-width checks.
    \item Pre-composite stage: the steel girder alone resists all construction loads prior to concrete gaining strength.
\end{itemize}
"""
    ]

    if not is_custom:
        assumptions.append(r"""
\textbf{Material Properties (IRC 22:2015 Annex III)}

\begin{itemize}
\item Concrete deck grade: """ + _render_value(inputs, KEY_DECK_CONCRETE_GRADE_BASIC) + r""".
\item Reinforcement grade: """ + _render_value(inputs, KEY_DS_REINF_MATERIAL) + r""".
\end{itemize}

\textbf{Partial Safety Factors (IRC 22:2015 Cl.601.4)}

\begin{itemize}
\item $\gamma_{m0}$ (steel yield, ULS) = """ + _render_value(inputs, KEY_DO_GAMMA_M0) + r"""
\item $\gamma_{m1}$ (steel ultimate, ULS) = """ + _render_value(inputs, KEY_DO_GAMMA_M1) + r"""
\item Reinforcement (ULS) = """ + _render_value(inputs, KEY_DO_GAMMA_S) + r"""
\item Fatigue ($\gamma_{mft}$) = """ + _render_value(inputs, KEY_DO_GAMMA_MF) + r"""
\end{itemize}

\textbf{Loading}

\begin{itemize}
\item Dead load densities per IRC 6:2017 Cl.203: structural steel $78.5 \ \text{kN/m}^3$, concrete $25.0 \ \text{kN/m}^3$, bituminous wearing course $24.0 \ \text{kN/m}^3$.
\item Reduction in longitudinal live load effects per IRC 6:2017 Cl.205 Table 8, applied to each live load case according to the number of lanes it loads: two lanes or fewer --- no reduction; three lanes --- 10\%; four or more lanes --- 20\%.
\item Impact factor (dynamic load allowance) computed from span per IRC 6:2017 Cl.208.2/208.3.
\item Wind load applied as transverse, longitudinal, and vertical components per IRC 6:2017 Cl.209.3.3--209.3.5. Wind on live load per Cl.209.3.6 (transverse, with 25\% longitudinal, acting 1.5 m above the roadway) is included in combinations that contain both live load and wind load.
\end{itemize}

\textbf{Serviceability Limits}

\begin{itemize}
\item Deflection limits (IRC 22:2015 Cl.604.3.2): live load + impact $\leq L/800$; total $\leq L/600$.
\item SLS stress limits: concrete $\sigma_c \leq 0.48 f_{ck}$; rebar $\sigma_s \leq 0.80 f_{yk}$; steel $f_e \leq 0.9 f_y$.
\item Permissible crack width: $w_k \leq 0.3 \ \text{mm}$ (bridge deck, exposure class XS2/XD2 per IRC 112:2020 Cl.12.3.2).
\end{itemize}

\textbf{Fatigue}

\begin{itemize}
\item Reference fatigue life: $N_{sc} = 2 \times 10^6$ cycles (IRC 22:2015 Cl.605).
\item Constant stress range is assumed. A thickness correction factor $\mu_r$ is applied for plate thickness $> 25 \ \text{mm}$.
\end{itemize}

\textbf{Stiffener Design}

\begin{itemize}
\item Intermediate transverse stiffener and bearing stiffener design follows IS 800:2007 Cl.8.7.2/8.7.3 and IRC 24:2010 Cl.509.7.2/509.7.3.
\end{itemize}
""")

    assumptions.append(r"""
\section{Known Limitations of This Version}
\label{sec:limitations}

\begin{itemize}
\item Substructure (piers, pile caps, foundations) and bearing design are not included.
\item Splice connection design is not implemented.
\item Skew angle $>$ 15 degrees requires independent manual analysis (IRC 24 Cl. 504.8).
\item Construction stage sequence analysis is approximate; detailed staged analysis
  should be performed for long-term deflection checks.
\end{itemize}
""")

    return "\n".join(assumptions)



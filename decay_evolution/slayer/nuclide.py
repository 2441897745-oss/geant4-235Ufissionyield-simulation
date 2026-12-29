"""
nuclide.py — Human-readable nuclide name ↔ ZA converter for Slayer.

Accepted input formats (all case-insensitive):
    "H-3"       "H3"        "Tritium"
    "He-4"      "He4"       "Alpha"      (common names)
    "U-235"     "U235"
    "Co-60"     "Co60"
    "Am-241m"   "Am241m"    (metastable m1, also possible m2/m3)
    "Am-241m1"  "Am241m2"

State keys:
    0 = ground state, 1 = m1, 2 = m2, ...
    state_id = (Z*1000 + A) * STATE_ID_FACTOR + state

``name_to_za`` keeps its historical behavior and returns the ground-state ZA
for compatibility; ``name_to_state`` preserves the isomer state.
"""

import re

# ---------------------------------------------------------------------------
# Element symbol → Z mapping (Z = 1..118)
# ---------------------------------------------------------------------------
_SYMBOL_TO_Z = {
    "H": 1, "He": 2, "Li": 3, "Be": 4, "B": 5, "C": 6, "N": 7, "O": 8,
    "F": 9, "Ne": 10, "Na": 11, "Mg": 12, "Al": 13, "Si": 14, "P": 15,
    "S": 16, "Cl": 17, "Ar": 18, "K": 19, "Ca": 20, "Sc": 21, "Ti": 22,
    "V": 23, "Cr": 24, "Mn": 25, "Fe": 26, "Co": 27, "Ni": 28, "Cu": 29,
    "Zn": 30, "Ga": 31, "Ge": 32, "As": 33, "Se": 34, "Br": 35, "Kr": 36,
    "Rb": 37, "Sr": 38, "Y": 39, "Zr": 40, "Nb": 41, "Mo": 42, "Tc": 43,
    "Ru": 44, "Rh": 45, "Pd": 46, "Ag": 47, "Cd": 48, "In": 49, "Sn": 50,
    "Sb": 51, "Te": 52, "I": 53, "Xe": 54, "Cs": 55, "Ba": 56, "La": 57,
    "Ce": 58, "Pr": 59, "Nd": 60, "Pm": 61, "Sm": 62, "Eu": 63, "Gd": 64,
    "Tb": 65, "Dy": 66, "Ho": 67, "Er": 68, "Tm": 69, "Yb": 70, "Lu": 71,
    "Hf": 72, "Ta": 73, "W": 74, "Re": 75, "Os": 76, "Ir": 77, "Pt": 78,
    "Au": 79, "Hg": 80, "Tl": 81, "Pb": 82, "Bi": 83, "Po": 84, "At": 85,
    "Rn": 86, "Fr": 87, "Ra": 88, "Ac": 89, "Th": 90, "Pa": 91, "U": 92,
    "Np": 93, "Pu": 94, "Am": 95, "Cm": 96, "Bk": 97, "Cf": 98, "Es": 99,
    "Fm": 100, "Md": 101, "No": 102, "Lr": 103, "Rf": 104, "Db": 105,
    "Sg": 106, "Bh": 107, "Hs": 108, "Mt": 109, "Ds": 110, "Rg": 111,
    "Cn": 112, "Nh": 113, "Fl": 114, "Mc": 115, "Lv": 116, "Ts": 117,
    "Og": 118,
}

_Z_TO_SYMBOL = {v: k for k, v in _SYMBOL_TO_Z.items()}

# ---------------------------------------------------------------------------
# Common/trivial names → ZA
# ---------------------------------------------------------------------------
_COMMON_NAMES = {
    # Hydrogen isotopes
    "protium":    1001,
    "deuterium":  1002,
    "tritium":    1003,
    # Helium isotopes
    "alpha":      2004,
    # Carbon
    "carbon14":   6014,
    # Specific well-known nuclides
    "radon":      86222,
    "radium":     88226,
    "thorium":    90232,
    "uranium":    92238,
    "plutonium":  94239,
}

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

STATE_ID_FACTOR = 100


def encode_state_id(za: int, state: int = 0) -> int:
    """Encode (ZA, state) as one integer key; state=0 is the ground state."""
    if za < 0 or state < 0 or state >= STATE_ID_FACTOR:
        raise ValueError(f"invalid za/state: {za}/{state}")
    return za * STATE_ID_FACTOR + state


def decode_state_id(state_id: int):
    """Return (ZA, state) for an encoded state id."""
    return divmod(state_id, STATE_ID_FACTOR)


def state_id_to_za(state_id: int) -> int:
    return state_id // STATE_ID_FACTOR


def state_id_to_state(state_id: int) -> int:
    return state_id % STATE_ID_FACTOR


def name_to_state(name: str):
    """Convert a nuclide name to (ZA, state).

    ``state`` is 0 for ground state, 1 for m1, 2 for m2, ...
    """
    original = name
    name_clean = name.strip()

    # --- 1. Try common/trivial names first (case-insensitive) ---
    common_key = name_clean.lower().replace("-", "").replace(" ", "")
    if common_key in _COMMON_NAMES:
        return _COMMON_NAMES[common_key], 0

    # --- 2. Parse standard notation: Symbol[-]Mass[m[N]] ---
    # Accepts: "Co-60", "Co60", "co-60", "CO60", "Am-241m", "Am-241m1"
    pattern = re.compile(
        r'^([A-Za-z]{1,3})'   # element symbol (1–3 letters)
        r'-?'                  # optional hyphen
        r'(\d{1,3})'          # mass number
        r'(?:m(\d*))?$',      # optional metastable suffix: m -> 1, m1 -> 1
        re.IGNORECASE
    )
    match = pattern.match(name_clean)
    if not match:
        raise ValueError(
            f"Cannot parse nuclide name '{original}'. "
            "Expected formats: 'Co-60', 'Co60', 'U-235', 'Tritium', etc."
        )

    symbol_raw, mass_str, isomer_str = match.groups()
    symbol = symbol_raw.capitalize()  # normalise e.g. "co" → "Co", "U" → "U"

    if symbol not in _SYMBOL_TO_Z:
        raise ValueError(
            f"Unknown element symbol '{symbol}' in '{original}'. "
            "Check spelling — symbols are case-insensitive (e.g. 'co', 'CO', 'Co')."
        )

    Z = _SYMBOL_TO_Z[symbol]
    A = int(mass_str)
    state = 0
    if isomer_str is not None:
        state = int(isomer_str) if isomer_str else 1
    if A == 0:
        raise ValueError(f"Mass number cannot be 0 in '{original}'.")
    if not (0 <= state < STATE_ID_FACTOR):
        raise ValueError(f"Invalid isomer state in '{original}'.")
    return Z * 1000 + A, state


def name_to_za(name: str) -> int:
    """
    Convert a nuclide name string to an integer ZA code (Z*1000 + A).

    Raises ValueError if the name cannot be parsed or the element is unknown.

    Examples
    --------
    >>> name_to_za("H-3")
    1003
    >>> name_to_za("Co-60")
    27060
    >>> name_to_za("U235")
    92235
    >>> name_to_za("Tritium")
    1003
    >>> name_to_za("Am-241m")   # metastable suffix stripped
    95241
    """
    za, _state = name_to_state(name)
    return za


def za_to_name(za: int) -> str:
    """
    Convert an integer ZA code back to a human-readable nuclide name.

    Examples
    --------
    >>> za_to_name(1003)
    'H-3'
    >>> za_to_name(27060)
    'Co-60'
    """
    Z = za // 1000
    A = za % 1000
    symbol = _Z_TO_SYMBOL.get(Z)
    if symbol is None:
        raise ValueError(f"No element found for Z={Z} (ZA={za}).")
    return f"{symbol}-{A}"


def state_id_to_name(state_id: int) -> str:
    """Convert encoded state id to a human-readable name (e.g. Xe-135m1)."""
    za, state = decode_state_id(state_id)
    name = za_to_name(za)
    if state > 0:
        name += f"m{state}"
    return name


def resolve_nuclide(name: str, za_tensor) -> int:
    """
    Parse a nuclide name, convert to ZA, and verify it exists in the
    loaded library tensor.  Returns the ZA integer on success.

    Parameters
    ----------
    name      : str         — human-readable nuclide name
    za_tensor : torch.Tensor — the ZA tensor returned by parse_decay_library()

    Raises ValueError if the nuclide is unknown or absent from the library.
    """
    za = name_to_za(name)
    za_list = za_tensor.tolist()
    if za not in za_list:
        friendly = za_to_name(za)
        raise ValueError(
            f"Nuclide '{name}' → ZA {za} ({friendly}) was parsed successfully "
            f"but is not present in the loaded decay library. "
            f"Check that the correct ENDF file is loaded."
        )
    return za
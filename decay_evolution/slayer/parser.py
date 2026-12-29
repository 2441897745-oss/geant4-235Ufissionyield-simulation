"""ENDF-6 radioactive decay library parser.

Adapted from Slayer (https://github.com/approx-infinity/Slayer).
Local changes for ENDF/B-VIII.1:
  * accept a single ENDF file, a directory, or a .tar/.tar.gz archive;
  * by default prefer ground-state files over metastable (m1, m2, ...) files;
  * optionally keep ground and isomer states separately (include_isomers=True);
  * decode fractional RTYP decay modes (1.5 = beta-delayed neutron, 1.55 = 2n, ...);
  * sum branches that feed the same daughter state;
  * register daughters / extra nuclides missing from the library as stable.
"""

import glob
import math
import os
import re
import tarfile
import torch

from slayer.nuclide import encode_state_id, decode_state_id, STATE_ID_FACTOR


def parse_endf_float(text):
    """Parse an ENDF-6 fixed-field float (e.g. '2.2208+8' or '-1.234-10')."""
    text = text.strip()
    if not text:
        return 0.0
    match = re.match(r'^([+\-]?\d*\.?\d+)([+\-]\d+)$', text)
    if match:
        base, exp = match.groups()
        text = f"{base}e{exp}"
    try:
        return float(text)
    except ValueError:
        return 0.0


def _rtyp_daughter(za, rtyp):
    """Return the residual nucleus ZA for an ENDF decay mode RTYP.

    RTYP is an integer primary mode followed by optional digits for
    additional emitted particles:
      1 = beta- (Z+1), 2 = EC/beta+ (Z-1), 3 = IT,
      4 = alpha (Z-2, A-4), 5 = neutron (A-1), 6 = spontaneous fission,
      7 = proton (Z-1, A-1).
    Examples: 1.5 = beta-delayed neutron, 1.55 = beta-2n, 2.7 = EC-p.
    Returns None when the mode has no single residual daughter.
    """
    scaled = int(round(rtyp * 10000))
    ops = [scaled // 10000]
    frac = scaled % 10000
    for place in (1000, 100, 10, 1):
        digit = (frac // place) % 10
        if digit:
            ops.append(digit)

    Z = za // 1000
    A = za % 1000
    for op in ops:
        if op == 1:
            Z += 1
        elif op == 2:
            Z -= 1
        elif op == 3:
            pass
        elif op == 4:
            Z -= 2
            A -= 4
        elif op == 5:
            A -= 1
        elif op == 6:
            return None
        elif op == 7:
            Z -= 1
            A -= 1
        else:
            return None
    if Z <= 0 or A <= 0 or A < Z:
        return None
    return Z * 1000 + A


def _find_457_head(lines, start):
    for i in range(start, len(lines)):
        line = lines[i]
        if len(line) < 75:
            continue
        if line[70:72].strip() == '8' and line[72:75].strip() == '457':
            return i
    return None


def _skip_457_section(lines, start):
    """Advance past the current MF=8/MT=457 section."""
    i = start
    while i < len(lines):
        line = lines[i]
        if len(line) >= 75:
            mf = line[70:72].strip()
            mt = line[72:75].strip()
            if mf != '8' or mt != '457':
                return i
        i += 1
    return i


def _parse_section(lines, head_idx):
    """Parse one MF=8/MT=457 HEAD record and its decay mode list."""
    head = [parse_endf_float(lines[head_idx][k:k + 11]) for k in range(0, 66, 11)]
    za = int(round(head[0]))
    if za <= 0:
        return None

    if head_idx + 1 >= len(lines):
        return None
    hl_line = lines[head_idx + 1]
    half_life = parse_endf_float(hl_line[0:11])
    npl = int(parse_endf_float(hl_line[44:55]))
    if npl < 0:
        return None

    branch_header_idx = head_idx + 2 + math.ceil(npl / 6.0)
    if branch_header_idx >= len(lines):
        return za, half_life, []

    br_line = lines[branch_header_idx]
    npl_br = int(parse_endf_float(br_line[44:55]))
    ndk = int(parse_endf_float(br_line[55:66]))
    if ndk <= 0:
        return za, half_life, []

    fields = []
    for j in range(1, math.ceil(npl_br / 6.0) + 1):
        idx = branch_header_idx + j
        if idx >= len(lines):
            break
        lb = lines[idx]
        for start in range(0, 66, 11):
            fields.append(parse_endf_float(lb[start:start + 11]))

    modes = []
    for k in range(ndk):
        base = k * 6
        if base + 4 >= len(fields):
            break
        rtyp = fields[base]
        rfs = fields[base + 1]
        q = fields[base + 2]
        br = fields[base + 4]
        if rtyp > 0 and br > 0:
            modes.append((rtyp, rfs, q, br))
    return za, half_life, modes


def _parse_lines(lines):
    """Parse all MF=8/MT=457 sections in one ENDF file."""
    results = []
    pos = 0
    while pos < len(lines):
        head_idx = _find_457_head(lines, pos)
        if head_idx is None:
            break
        parsed = _parse_section(lines, head_idx)
        next_pos = _skip_457_section(lines, head_idx + 1)
        if parsed is not None:
            results.append(parsed)
        pos = max(next_pos, head_idx + 1)
    return results


def _iter_endf_sources(path):
    if os.path.isdir(path):
        for fp in sorted(glob.glob(os.path.join(path, '*.endf'))):
            with open(fp, 'r', errors='replace') as f:
                yield os.path.basename(fp), f.readlines()
        return

    if os.path.isfile(path) and tarfile.is_tarfile(path):
        with tarfile.open(path, 'r:*') as tf:
            for member in tf.getmembers():
                if not member.isfile() or not member.name.endswith('.endf'):
                    continue
                f = tf.extractfile(member)
                if f is None:
                    continue
                yield os.path.basename(member.name), f.read().decode(
                    'utf-8', errors='replace').splitlines(True)
        return

    with open(path, 'r', errors='replace') as f:
        yield os.path.basename(path), f.readlines()


def _isomer_state_from_filename(name):
    match = re.search(r'm(\d+)\.endf$', name, re.IGNORECASE)
    return int(match.group(1)) if match else 0


def _is_isomer_file(name):
    return _isomer_state_from_filename(name) > 0


def parse_decay_library_with_info(file_path, extra_za=None, include_isomers=False):
    """Parse an ENDF-6 decay library.

    Parameters
    ----------
    include_isomers : bool
        If False (default), collapse m1/m2/... states onto their ground-state
        ZA key, matching the historical Slayer behavior. If True, keep each
        state separately and return encoded state IDs
        ``(Z*1000 + A) * 100 + state``.

    Returns (za_tensor, decay_properties, branching_matrix, info), where
    decay_properties[:, 0] is half-life in seconds and [:, 1] is the decay
    constant in 1/s. Stable nuclides have both values equal to zero.
    """
    candidates = {}
    seen_isomers = set()
    for name, lines in _iter_endf_sources(file_path):
        file_isomer_state = _isomer_state_from_filename(name)
        file_state = file_isomer_state if include_isomers else 0
        is_isomer = file_isomer_state > 0
        for za, half_life, modes in _parse_lines(lines):
            if za <= 0:
                continue
            if is_isomer:
                seen_isomers.add(za)
            key = (encode_state_id(za, file_state)
                   if include_isomers else za)
            old = candidates.get(key)
            if old is None or (old['is_isomer'] and not is_isomer):
                candidates[key] = {
                    'za': za,
                    'state': file_state if include_isomers else 0,
                    'half_life': max(half_life, 0.0),
                    'modes': modes,
                    'is_isomer': is_isomer,
                }

    if not candidates:
        raise ValueError(f"No MF=8 MT=457 decay data found in {file_path}")

    raw_nuclides = {}
    for key, data in candidates.items():
        raw_nuclides[key] = {
            'za': data['za'],
            'state': data['state'],
            'half_life': data['half_life'],
            'decay_constant': (math.log(2) / data['half_life']
                               if data['half_life'] > 0 else 0.0),
            'branches': data['modes'],
        }

    missing_extra = []
    for za in (extra_za or ()):
        key = encode_state_id(za, 0) if include_isomers else za
        if key not in raw_nuclides:
            raw_nuclides[key] = {
                'za': za,
                'state': 0,
                'half_life': 0.0,
                'decay_constant': 0.0,
                'branches': [],
            }
            missing_extra.append(key)

    # Register decay daughters absent from the library as stable.
    families = {}
    for key, data in list(raw_nuclides.items()):
        za = data['za']
        daughters = {}
        for rtyp, rfs, _q, br in data['branches']:
            daughter_za = _rtyp_daughter(za, rtyp)
            if daughter_za is None:
                continue
            daughter_state = 0
            if include_isomers and rfs > 0.5:
                daughter_state = int(round(rfs))
                if daughter_state >= STATE_ID_FACTOR:
                    daughter_state = 0
            daughter_key = (encode_state_id(daughter_za, daughter_state)
                            if include_isomers else daughter_za)
            daughters[daughter_key] = daughters.get(daughter_key, 0.0) + br
        families[key] = daughters

    for daughters in families.values():
        for daughter in daughters:
            if daughter not in raw_nuclides:
                if include_isomers:
                    d_za, d_state = decode_state_id(daughter)
                else:
                    d_za, d_state = daughter, 0
                raw_nuclides[daughter] = {
                    'za': d_za,
                    'state': d_state,
                    'half_life': 0.0,
                    'decay_constant': 0.0,
                    'branches': [],
                }

    sorted_keys = sorted(raw_nuclides.keys())
    key_to_idx = {key: i for i, key in enumerate(sorted_keys)}
    num_elements = len(sorted_keys)

    za_tensor = torch.tensor(sorted_keys, dtype=torch.int64)
    decay_properties = torch.zeros((num_elements, 2), dtype=torch.float64)
    branching_matrix = torch.zeros((num_elements, num_elements), dtype=torch.float64)

    for i, key in enumerate(sorted_keys):
        data = raw_nuclides[key]
        decay_properties[i, 0] = data['half_life']
        decay_properties[i, 1] = data['decay_constant']
        for daughter, br in families.get(key, {}).items():
            d_idx = key_to_idx.get(daughter)
            if d_idx is not None:
                branching_matrix[d_idx, i] += br

    if include_isomers:
        isomer_state_count = sum(
            1 for key in sorted_keys if decode_state_id(key)[1] > 0)
    else:
        isomer_state_count = 0
    info = {
        'missing_extra': missing_extra,
        'isomer_za_count': len(seen_isomers),
        'nuclide_count': num_elements,
        'state_resolved': include_isomers,
        'isomer_state_count': isomer_state_count,
    }
    return za_tensor, decay_properties, branching_matrix, info


def parse_decay_library(file_path, extra_za=None, include_isomers=False):
    """Slayer-compatible parser entry point."""
    za_tensor, decay_properties, branching_matrix, _info = (
        parse_decay_library_with_info(file_path, extra_za,
                                      include_isomers=include_isomers))
    return za_tensor, decay_properties, branching_matrix
